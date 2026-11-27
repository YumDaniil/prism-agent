#!/usr/bin/env python3
"""Skill Manager Tool — agent-managed skill creation & editing.

Skills are the agent's procedural memory (narrow "how to do X"; MEMORY.md/USER.md are
broad, declarative). New skills land in ~/.hermes/skills/ (or ``skills.create_dir``);
existing skills (bundled, hub, user) are modified in place. Layout:
``<skills>/[category/]<skill>/SKILL.md`` + optional ``references/ templates/ scripts/ assets/``.
"""

import contextvars as _ctxvars
import hashlib
import json
from contextlib import ExitStack, suppress
from datetime import datetime, timezone
import logging
import os
import re
import shutil
import stat
import tempfile
import threading
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import yaml

from hermes_constants import get_hermes_home, display_hermes_home
from utils import atomic_write_text, is_truthy_value
from hermes_cli.config import cfg_get
from agent.skill_utils import (
    extract_skill_description,
    is_skill_description_truncated_for_prompt,
    parse_frontmatter as _parse_frontmatter,
    SKILL_PROMPT_DESC_LIMIT)
from tools.skill_manager_guards import (
    _background_review_preflight, _background_review_read_before_write_guard, _background_review_write_guard,
    _containing_skills_root, _curator_consolidation_delete_guard, _maybe_auto_propose_org_edit,
    _org_mirror_write_guard, _pinned_guard, _validate_delete_target, _is_background_review, _refusal as _err)
from tools.skill_manager_batch import _skill_manage_batch
from tools.skills_guard import scan_skill, should_allow_install, format_scan_report

logger = logging.getLogger(__name__)


def _guard_agent_created_enabled() -> bool:
    """Scan by default in Prism; elsewhere honor the merged config's existing opt-in default."""
    prism_session = _is_prism_session()
    try:
        from hermes_cli.config import load_config
        if prism_session:
            # load_config() merges DEFAULT_CONFIG, whose False value hides whether the user
            # explicitly opted out. The raw reader preserves that distinction.
            from hermes_cli.config import read_raw_config
            missing = object()
            configured = cfg_get(read_raw_config(), "skills", "guard_agent_created", default=missing)
            if configured is missing:
                return True
            if configured is False:
                return False
            if isinstance(configured, str) and configured.strip().lower() in {"false", "0", "no", "off"}:
                return False
            if isinstance(configured, (int, float)) and not isinstance(configured, bool) and configured == 0:
                return False
            return True
        return is_truthy_value(cfg_get(load_config(), "skills", "guard_agent_created"), default=False)
    except Exception:
        # A Prism config-read failure must not silently disable the pre-publication scanner.
        return prism_session


def _security_scan_skill(skill_dir: Path, *, required_files=()) -> Optional[str]:
    """Security scan (opt-in); error string if blocked, else None. An "ask" verdict
    (dangerous findings) is surfaced as an error so the agent can retry without them."""
    if not _guard_agent_created_enabled():
        return None
    try:
        if required_files:
            result = scan_skill(skill_dir, source="agent-created", required_files=required_files)
        else:
            result = scan_skill(skill_dir, source="agent-created")
        if _is_prism_session():
            from tools.skills_guard import Finding, ScanResult, _determine_verdict
            if (not isinstance(result, ScanResult)
                    or result.skill_name != skill_dir.name
                    or result.source != "agent-created"
                    or result.trust_level != "agent-created"
                    or result.verdict not in {"safe", "caution", "dangerous"}
                    or not isinstance(result.findings, list)
                    or any(not isinstance(finding, Finding)
                           or finding.severity not in {"critical", "high", "medium", "low"}
                           for finding in result.findings)
                    or result.verdict != _determine_verdict(result.findings)):
                raise ValueError("scanner returned an invalid or inconsistent result")
        allowed, reason = should_allow_install(result)
        if allowed is None:
            logger.warning("Agent-created skill blocked (dangerous findings): %s", reason)
        if allowed is not True:
            return f"Security scan blocked this skill ({reason}):\n{format_scan_report(result)}"
    except Exception as e:
        logger.warning("Security scan failed for %s: %s", skill_dir, e, exc_info=True)
        if _is_prism_session():
            return "Security scan failed; the skill change was blocked."
    return None


# All skills live in ~/.hermes/skills/ (single source of truth)
HERMES_HOME = get_hermes_home()
SKILLS_DIR = HERMES_HOME / "skills"
_SKILLS_DIR_AT_IMPORT = SKILLS_DIR


def _skills_dir() -> Path:
    """Active profile's skills dir at call time (multi-profile runtimes rebind per session).
    An explicitly patched module-level ``SKILLS_DIR`` (tests) wins over the live HERMES_HOME.

    Long-lived multi-profile runtimes (Dashboard/TUI/Desktop backend, cron, kanban workers) import this
    module once under the launch HERMES_HOME and later bind a different profile per session (#40677).
    """
    configured = Path(SKILLS_DIR)
    return configured if configured != _SKILLS_DIR_AT_IMPORT else get_hermes_home() / "skills"


# --- Prism batch-snapshot retention -------------------------------------------
# Every Prism batch leaves a ``.skill_batch_<rand>`` directory in the runtime home
# for manual recovery. They are valuable for a while, not forever: a busy agent
# accumulates hundreds of them next to the live skills. Only the snapshot
# directories are touched here; skill packages (``skills/``) never are.
_SKILL_SNAPSHOT_PREFIX = ".skill_batch_"
_SKILL_SNAPSHOT_MAX_AGE_DAYS = 7
_SKILL_SNAPSHOT_KEEP_PER_SKILL = 20
_SKILL_SNAPSHOT_PRUNE_INTERVAL_S = 300.0
_SKILL_SNAPSHOT_PRUNE_LOCK = threading.Lock()
_SKILL_SNAPSHOT_PRUNE_LAST = float("-inf")


def _snapshot_skill_ids(snapshot_dir: Path) -> list[str]:
    """Skill identities captured in one snapshot (URL-quoted directory names)."""
    ids: list[str] = []
    try:
        entries = list(snapshot_dir.iterdir())
    except OSError:
        return ids
    for entry in entries:
        if not entry.name or entry.name.startswith("."):
            continue
        try:
            info = entry.lstat()
        except OSError:
            continue
        if stat.S_ISDIR(info.st_mode):
            ids.append(entry.name)
    return ids


def prune_skill_snapshots(home=None, *, max_age_days=_SKILL_SNAPSHOT_MAX_AGE_DAYS,
                          keep_per_skill=_SKILL_SNAPSHOT_KEEP_PER_SKILL,
                          now: float | None = None) -> Dict[str, Any]:
    """Delete stale ``.skill_batch_*`` snapshots; never touches live skills.

    Two independent rules, both applied newest-first:

    * a snapshot whose directory mtime is older than *max_age_days* is removed;
    * for every skill, only the *keep_per_skill* newest snapshots containing it
      are kept. One snapshot can hold several skills, so it is removed as soon
      as either rule says so for any skill inside it.

    Only direct children of the runtime home carrying the private snapshot
    prefix qualify; anything else (including everything under ``skills/``) is
    outside this sweep. Returns a small report for tests and diagnostics.
    """
    root = Path(home) if home is not None else Path(get_hermes_home())
    try:
        keep_per_skill = max(1, int(keep_per_skill))
    except (TypeError, ValueError):
        keep_per_skill = _SKILL_SNAPSHOT_KEEP_PER_SKILL
    cutoff = None
    if max_age_days is not None and float(max_age_days) > 0:
        cutoff = (time.time() if now is None else float(now)) - float(max_age_days) * 86400.0

    snapshots: list[tuple[Path, float, list[str]]] = []
    try:
        entries = list(root.iterdir())
    except OSError:
        return {"scanned": 0, "removed": 0, "kept": 0, "errors": 0, "removed_names": []}
    for entry in entries:
        if not entry.name.startswith(_SKILL_SNAPSHOT_PREFIX):
            continue
        try:
            info = entry.lstat()
        except OSError:
            continue
        # Never follow a symlink out of the runtime home and never delete a file.
        if stat.S_ISLNK(info.st_mode) or not stat.S_ISDIR(info.st_mode):
            continue
        snapshots.append((entry, info.st_mtime, _snapshot_skill_ids(entry)))

    # Newest first: age and per-skill caps both retain the latest snapshots.
    snapshots.sort(key=lambda item: (item[1], item[0].name), reverse=True)
    doomed: set[Path] = set()
    if cutoff is not None:
        doomed.update(path for path, mtime, _ in snapshots if mtime < cutoff)
    kept_per_skill: dict[str, int] = {}
    for path, _mtime, skill_ids in snapshots:
        if path in doomed:
            continue
        # Check every skill BEFORE counting this snapshot: a snapshot dropped for
        # one skill must not consume another skill's budget on its way out.
        if any(kept_per_skill.get(skill_id, 0) >= keep_per_skill for skill_id in skill_ids):
            doomed.add(path)
            continue
        for skill_id in skill_ids:
            kept_per_skill[skill_id] = kept_per_skill.get(skill_id, 0) + 1

    removed: list[str] = []
    errors = 0
    for path in sorted(doomed):
        try:
            shutil.rmtree(path)
        except OSError as exc:
            errors += 1
            logger.debug("Could not remove stale skill snapshot %s: %s", path, exc)
            continue
        removed.append(path.name)
    if removed:
        logger.info("Pruned %d stale skill batch snapshot(s) under %s", len(removed), root)
    return {
        "scanned": len(snapshots),
        "removed": len(removed),
        "kept": len(snapshots) - len(removed),
        "errors": errors,
        "removed_names": removed,
    }


def _prune_skill_snapshots_quietly() -> None:
    """Best-effort sweep, throttled so repeated skill calls stay cheap.

    Never raises into a skill operation: retention is maintenance, not a gate.
    """
    global _SKILL_SNAPSHOT_PRUNE_LAST
    if time.monotonic() - _SKILL_SNAPSHOT_PRUNE_LAST < _SKILL_SNAPSHOT_PRUNE_INTERVAL_S:
        return
    if not _SKILL_SNAPSHOT_PRUNE_LOCK.acquire(blocking=False):
        return
    try:
        _SKILL_SNAPSHOT_PRUNE_LAST = time.monotonic()
        prune_skill_snapshots()
    except Exception:  # noqa: BLE001 — cleanup must never break a skill write
        logger.debug("Skill batch snapshot prune failed", exc_info=True)
    finally:
        _SKILL_SNAPSHOT_PRUNE_LOCK.release()


def _prune_skill_snapshots_at_startup() -> None:
    """Run the first sweep when the tools registry imports this module at boot."""
    if is_truthy_value(os.environ.get("PRISM_SKIP_SNAPSHOT_PRUNE")):
        return
    with suppress(Exception):
        _prune_skill_snapshots_quietly()


# --- Prism user overrides for bundled skills ---------------------------------
# Bundled skills are shipped read-only, but the agent must still be able to fix them when the system
# prompt tells it to (`skill_manage(action='patch')`). A patch therefore materialises a user-owned
# copy under ``<skills>/_overrides/<original relative path>`` and edits that copy; the shipped
# directory is never touched. The marker is the provenance proof the Prism gate checks.
_OVERRIDE_DIR_NAME = "_overrides"
_OVERRIDE_MARKER_NAME = ".prism-override.json"


class _OverrideError(RuntimeError):
    """A safe, user-facing reason an override could not be created."""


def _resolved_under(path: Path, root: Path) -> Optional[Path]:
    """Resolve *path* and return it only when it stays under *root* (both must exist)."""
    try:
        resolved_root = Path(root).resolve(strict=True)
        resolved = Path(path).resolve(strict=True)
        resolved.relative_to(resolved_root)
        return resolved
    except (OSError, RuntimeError, ValueError):
        return None


def _local_skills_root() -> Optional[Path]:
    try:
        return _skills_dir().resolve(strict=True)
    except (OSError, RuntimeError):
        return None


def _is_local_skill_dir(skill_dir: Path) -> bool:
    root = _local_skills_root()
    return root is not None and _resolved_under(skill_dir, root) is not None


def _override_root() -> Path:
    return _skills_dir() / _OVERRIDE_DIR_NAME


def _skill_relative_path(skill_dir: Path) -> Optional[str]:
    """POSIX path of a local skill relative to the skills root (None for overrides/externals)."""
    root = _local_skills_root()
    if root is None:
        return None
    try:
        relative = Path(skill_dir).resolve(strict=True).relative_to(root)
    except (OSError, RuntimeError, ValueError):
        return None
    if not relative.parts or relative.parts[0] == _OVERRIDE_DIR_NAME:
        return None
    return relative.as_posix()


def _override_path_for(skill_dir: Path) -> Optional[Path]:
    relative = _skill_relative_path(skill_dir)
    return _override_root() / relative if relative else None


def _read_override_marker(skill_dir: Path) -> Optional[Dict[str, Any]]:
    """The verified ``origin=user`` marker of an override directory, else None."""
    root = _override_root()
    if not root.exists():
        return None
    resolved = _resolved_under(skill_dir, root)
    if resolved is None:
        return None
    marker = resolved / _OVERRIDE_MARKER_NAME
    try:
        if marker.is_symlink() or not marker.is_file():
            return None
        data = json.loads(marker.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError):
        return None
    if not isinstance(data, dict) or data.get("origin") != "user":
        return None
    if not isinstance(data.get("override_of"), str) or not data["override_of"].strip():
        return None
    return data


def _is_override_skill(skill_dir) -> bool:
    return _read_override_marker(Path(skill_dir)) is not None


def _builtin_pack_relative_paths() -> frozenset:
    """Relative paths of the starter pack shipped inside the Prism runtime.

    Older Prism builds seeded these skills without writing ``.bundled_manifest``; the pack is
    immutable app content and is therefore trustworthy provenance evidence for the gate.
    """
    try:
        from prism_cli.skills_seed import builtin_skills_dir
        root = Path(builtin_skills_dir()).resolve(strict=True)
    except Exception:
        return frozenset()
    if not root.is_dir():
        return frozenset()
    paths = set()
    try:
        for skill_md in root.rglob("SKILL.md"):
            relative = skill_md.parent.relative_to(root)
            if any(part in {"__pycache__", ".git"} for part in relative.parts):
                continue
            paths.add(relative.as_posix())
    except OSError:
        return frozenset()
    return frozenset(paths)


def _classify_existing_skill(name: str, skill_dir: Path) -> str:
    """Provenance bucket for an existing skill: override/user/agent/bundled/external/unknown.

    Only local, positively identified skills are mutable. ``unknown`` stays fail-closed so an
    arbitrary directory dropped into the profile (or a foreign skill dir) never gains write access.
    """
    if _is_override_skill(skill_dir):
        return "override"
    if not _is_local_skill_dir(skill_dir):
        return "external"
    from tools import skill_usage
    try:
        status = skill_usage.bundled_skill_status(name, skill_dir)
    except Exception:
        logger.warning("Prism could not verify skill ownership", exc_info=True)
        return "unknown"
    if status is True:
        return "bundled"
    if status is False:
        return "user"
    relative = _skill_relative_path(skill_dir)
    if relative and relative in _builtin_pack_relative_paths():
        return "bundled"
    # A local record written by this agent's own create path is trusted; a bundled skill is
    # rejected above because the manifest/pack check runs first.
    try:
        canonical = skill_usage._read_skill_name(
            Path(skill_dir) / "SKILL.md", fallback=Path(skill_dir).name)
        record = skill_usage.load_usage().get(canonical)
    except Exception:
        record = None
    if isinstance(record, dict) and record.get("created_by") == "agent":
        return "agent"
    return "unknown"


def _find_override_skill(name: str) -> Optional[Path]:
    """One verified override matching *name* (bare or categorized), else None."""
    root = _override_root()
    if not root.is_dir():
        return None
    matches: List[Path] = []
    try:
        for skill_dir in _iter_skill_dirs(root):
            if _read_override_marker(skill_dir) is None:
                continue
            if skill_dir.name == name:
                matches.append(skill_dir)
                continue
            if "/" in name:
                with suppress(ValueError, OSError, RuntimeError):
                    if skill_dir.resolve().relative_to(root.resolve()).as_posix() == name:
                        matches.append(skill_dir)
    except OSError:
        return None
    return matches[0] if len(matches) == 1 else None


def _override_info(skill_dir: Path, *, created: bool) -> Optional[Dict[str, Any]]:
    marker = _read_override_marker(skill_dir)
    if marker is None:
        return None
    original = marker.get("original_path")
    if not isinstance(original, str) or not original:
        original = str(_skills_dir() / marker["override_of"])
    return {"created": bool(created), "path": str(skill_dir), "original": original,
            "override_of": marker["override_of"], "origin": "user",
            "source_kind": marker.get("source_kind") if marker.get("source_kind") in {"bundled", "agent"}
            else "bundled"}


def _ensure_override_copy(name: str, source_dir: Path, *, source_kind: str = "bundled") -> Tuple[Path, bool]:
    """Create the user-owned copy of a bundled skill; return ``(override_dir, created)``.

    Never overwrites anything: an existing verified override is reused, an unverified path is refused.
    """
    target = _override_path_for(source_dir)
    if target is None:
        raise _OverrideError(
            f"BLOCKED: skill '{name}' is outside the active skills directory and cannot be overridden; nothing was changed")
    if target.exists() or target.is_symlink():
        if _is_override_skill(target):
            return target, False
        raise _OverrideError(
            "BLOCKED: the user override path already exists but is not a verified override; nothing was changed")
    try:
        state, files, directories = _prism_capture_path_state(source_dir, [0])
    except _PrismPreviewError as exc:
        raise _OverrideError(f"BLOCKED: the bundled skill could not be copied safely ({exc}); nothing was changed")
    except Exception:
        logger.warning("Prism could not snapshot bundled skill for override", exc_info=True)
        raise _OverrideError("BLOCKED: the bundled skill could not be copied safely; nothing was changed")
    created = False
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        target.mkdir(exist_ok=False)  # fail rather than replace a concurrently created path
        created = True
        for directory in sorted(directories, key=lambda item: (item.count("/"), item)):
            if directory != ".":
                (target / directory).mkdir(parents=True, exist_ok=True)
        modes = {entry[0]: entry[3] for entry in state["entries"]}
        for relative, payload in files.items():
            destination = target / relative
            destination.parent.mkdir(parents=True, exist_ok=True)
            destination.write_bytes(payload)
            destination.chmod(stat.S_IMODE(modes.get(relative, 0o644)))
        canonical = _read_skill_name_quiet(source_dir, fallback=source_dir.name)
        marker = {
            "origin": "user",
            "override_of": _skill_relative_path(source_dir) or source_dir.name,
            "source_kind": source_kind,
            "bundled_skill": canonical,
            "original_path": str(Path(source_dir).resolve()),
            "created_at": datetime.now(timezone.utc).isoformat(),
        }
        atomic_write_text(target / _OVERRIDE_MARKER_NAME,
                          json.dumps(marker, ensure_ascii=False, indent=2) + "\n",
                          create_mode=0o600)
    except Exception as exc:
        if created:
            shutil.rmtree(target, ignore_errors=True)
        logger.warning("Prism could not create a user override", exc_info=True)
        raise _OverrideError(f"BLOCKED: the user override could not be created ({type(exc).__name__}); nothing was changed")
    return target, True


def _read_skill_name_quiet(skill_dir: Path, *, fallback: str) -> str:
    try:
        from tools import skill_usage
        return skill_usage._read_skill_name(Path(skill_dir) / "SKILL.md", fallback=fallback)
    except Exception:
        return fallback


def _skill_lock_path(name: str) -> Path:
    """Per-skill lock file under ``<skills>/.locks/`` (same idiom as the usage ledger's
    ``.usage.json.lock``), never inside the skill dir so delete/recreate cannot unlink it under a
    waiting writer. Keyed by a digest of the basename so ``foo`` and ``category/foo`` share one
    lock and no name can hit a filesystem limit (callers validate the basename first)."""
    digest = hashlib.sha256(Path(name).name.encode("utf-8", "surrogatepass")).hexdigest()
    return _skills_dir() / ".locks" / f"{digest}.lock"


def _skill_mutation_lock(name: str):
    """Exclusive lock held across one skill's whole read-modify-write; thread-re-entrant."""
    from tools.skill_usage import skill_file_lock
    return skill_file_lock(_skill_lock_path(name))


def _skill_mutation_locks(names):
    """Every lock of an atomic batch, acquired in one stable path order (deadlock-free across batches)."""
    from tools.skill_usage import skill_file_lock
    stack = ExitStack()
    for lock_path in sorted({_skill_lock_path(n) for n in names}):
        stack.enter_context(skill_file_lock(lock_path))
    return stack


MAX_NAME_LENGTH = 64
MAX_DESCRIPTION_LENGTH = 1024
MAX_SKILL_CONTENT_CHARS = 100_000   # ~36k tokens at 2.75 chars/token
MAX_SKILL_FILE_BYTES = 1_048_576    # 1 MiB per supporting file
VALID_NAME_RE = re.compile(r'^[a-z0-9][a-z0-9._-]*$')  # filesystem-safe, URL-friendly
ALLOWED_SUBDIRS = {"references", "templates", "scripts", "assets"}  # for write_file/remove_file
_FRONTMATTER_END_RE = re.compile(r'\n---\s*\n')
_NAME_RULE = "Use lowercase letters, numbers, hyphens, dots, and underscores."

# Frontmatter is a small, intentionally bounded schema: every key must be a
# Latin identifier, and unknown keys are rejected rather than silently ignored.
# The list covers the documented authoring fields plus the legacy keys that
# bundled skills still carry, so editing an existing skill keeps working.
ALLOWED_FRONTMATTER_KEYS = frozenset({
    "allowed-tools", "author", "authors", "category", "compatibility",
    "dependencies", "description", "environments", "index", "license",
    "metadata", "name", "platforms", "prerequisites", "required_commands",
    "required_credential_files", "required_environment_variables", "requires",
    "setup", "tags", "title", "toolsets", "triggers", "version",
    "when_not_to_use", "when_to_use",
})
_KEY_FORMAT_RE = re.compile(r"^[A-Za-z][A-Za-z0-9_-]*$")


def _allowed_frontmatter_keys_text() -> str:
    return ", ".join(sorted(ALLOWED_FRONTMATTER_KEYS))


def _frontmatter_key_error(frontmatter_text: str) -> Optional[str]:
    """Reject a non-Latin or unknown top-level frontmatter key.

    Uses ``yaml.compose`` (not the parsed mapping) so the error can name the
    exact source line. Line numbers are 1-based file lines, counting the
    opening ``---`` as line 1.
    """
    try:
        root = yaml.compose(frontmatter_text)
    except yaml.YAMLError:
        return None  # the caller already surfaced the parse error
    if not isinstance(root, yaml.MappingNode):
        return None
    allowed = _allowed_frontmatter_keys_text()
    for key_node, _value_node in root.value:
        if not isinstance(key_node, yaml.ScalarNode):
            line = key_node.start_mark.line + 1
            return (f"Invalid frontmatter key on line {line}: keys must be plain "
                    f"text. Allowed keys: {allowed}")
        key = str(key_node.value)
        line = key_node.start_mark.line + 1
        if not _KEY_FORMAT_RE.fullmatch(key):
            return (f"Invalid frontmatter key '{key}' on line {line}: keys must use "
                    f"only ASCII Latin letters, digits, hyphens, and underscores. "
                    f"Allowed keys: {allowed}")
        if key not in ALLOWED_FRONTMATTER_KEYS:
            return (f"Unknown frontmatter field '{key}' on line {line}. "
                    f"Allowed keys: {allowed}")
    return None


def _display_create_dir() -> str:
    """Skill-creation dir for schema/instruction text; follows ``skills.create_dir``."""
    try:
        from agent.skill_utils import display_skill_create_dir
        return display_skill_create_dir()
    except Exception:
        return f"{display_hermes_home()}/skills/"


# --- Validation helpers -------------------------------------------------------

def _check_identifier(value: str, label: str, invalid: str) -> Optional[str]:
    if len(value) > MAX_NAME_LENGTH:
        return f"{label} exceeds {MAX_NAME_LENGTH} characters."
    return None if VALID_NAME_RE.match(value) else invalid


def _validate_name(name: str) -> Optional[str]:
    if not name:
        return "Skill name is required."
    return _check_identifier(
        name, "Skill name", f"Invalid skill name '{name}'. {_NAME_RULE} Must start with a letter or digit.")


def _validate_category(category: Optional[str]) -> Optional[str]:
    if category is None or (isinstance(category, str) and not category.strip()):
        return None
    if not isinstance(category, str):
        return "Category must be a string."
    category = category.strip()
    invalid = (f"Invalid category '{category}'. {_NAME_RULE} "
               "Categories must be a single directory name.")
    if "/" in category or "\\" in category:
        return invalid
    return _check_identifier(category, "Category", invalid)


def _validate_frontmatter(content: str, *, new_skill: bool = False) -> Optional[str]:
    """Validate frontmatter (name + description) and a non-empty body.

    ``new_skill`` is retained for callers that distinguish creation, but the
    routing-budget length is no longer a creation blocker: a valid YAML skill
    with a longer description is still a valid skill.  ``_add_description_prompt_preview``
    warns about index truncation instead of turning it into "preview could not be built".
    """
    if not content.strip():
        return "Content cannot be empty."
    content = content.lstrip("\ufeff")  # tolerate a Windows UTF-8 BOM
    if not content.startswith("---"):
        return "SKILL.md must start with YAML frontmatter (---). See existing skills for format."
    end_match = _FRONTMATTER_END_RE.search(content[3:])
    if not end_match:
        return "SKILL.md frontmatter is not closed. Ensure you have a closing '---' line."
    try:
        parsed = yaml.safe_load(content[3:end_match.start() + 3])
    except yaml.YAMLError as e:
        return f"YAML frontmatter parse error: {e}"
    if not isinstance(parsed, dict):
        return "Frontmatter must be a YAML mapping (key: value pairs)."
    if key_error := _frontmatter_key_error(content[3:end_match.start() + 3]):
        return key_error
    for field in ("name", "description"):
        if field not in parsed:
            return f"Frontmatter must include '{field}' field."
    desc = str(parsed["description"])
    if len(desc) > MAX_DESCRIPTION_LENGTH:
        return f"Description exceeds {MAX_DESCRIPTION_LENGTH} characters."
    if not content[end_match.end() + 3:].strip():
        return "SKILL.md must have content after the frontmatter (instructions, procedures, etc.)."
    return None


def _validate_content_size(content: str, label: str = "SKILL.md") -> Optional[str]:
    if len(content) > MAX_SKILL_CONTENT_CHARS:
        return (
            f"{label} content is {len(content):,} characters (limit: {MAX_SKILL_CONTENT_CHARS:,}). "
            f"Consider splitting into a smaller SKILL.md with supporting files in references/ "
            f"or templates/.")
    return None


def _description_preview(content: str) -> str:
    """First 120 chars of the frontmatter description; '' on any failure."""
    with suppress(Exception):
        fm_end = _FRONTMATTER_END_RE.search(content[3:])
        if fm_end:
            return str(yaml.safe_load(content[3:fm_end.start() + 3]).get("description", ""))[:120]
    return ""


def _resolve_skill_dir(name: str, category: str = None) -> Path:
    """New-skill dir; honors ``skills.create_dir`` (e.g. a shared fleet dir)."""
    base = _skills_dir()
    try:
        from agent.skill_utils import get_skill_create_dir
        base = get_skill_create_dir() or base
    except Exception:
        logger.debug("skills.create_dir lookup failed", exc_info=True)
    return base / (category or "") / name


def _iter_skill_dirs(root: Path):
    from agent.skill_utils import is_excluded_skill_path
    for skill_md in root.rglob("SKILL.md"):
        if not is_excluded_skill_path(skill_md):
            yield skill_md.parent


def _find_skill(name: str) -> Optional[Dict[str, Any]]:
    """Find a skill (verified user override, local skills dir, then skills.external_dirs) -> ``{"path": Path}`` | None.

    A verified override shadows the bundled original, so every action after the first patch targets
    the user-owned copy. Accepts the bare dir name (``axolotl``; matches category-nested skills too)
    and the categorized relative path (``mlops/axolotl``) — the two forms skill_view resolves. The
    categorized form matches RELATIVE to the local root only (relative_to raises for external dirs)."""
    override = _find_override_skill(name)
    if override is not None:
        return {"path": override}
    from agent.skill_utils import get_all_skills_dirs
    local_root = None
    if "/" in name or "\\" in name:
        try:
            local_root = _skills_dir().resolve()
        except OSError:
            logger.debug(
                "skills dir resolve failed; categorized lookups fall back to the unresolved path",
                exc_info=True)
            local_root = _skills_dir()
    for skills_dir in get_all_skills_dirs():
        if not skills_dir.exists():
            continue
        for skill_dir in _iter_skill_dirs(skills_dir):
            if skill_dir.name == name:
                return {"path": skill_dir}
            if local_root is not None:
                resolved = skill_dir.resolve()
                if (resolved.is_relative_to(local_root)
                        and resolved.relative_to(local_root).as_posix() == name):  # POSIX form
                    return {"path": skill_dir}
    return None


def _find_skill_in_other_profiles(name: str) -> List[Tuple[str, Path]]:
    """``(profile, skill_dir)`` pairs for OTHER profiles holding ``name`` (so the not-found
    error can explain a wrong-profile mistake). Fail-quiet."""
    matches: List[Tuple[str, Path]] = []
    try:
        from hermes_constants import get_default_hermes_root
        root = get_default_hermes_root()
    except Exception:
        return matches
    _active = _skills_dir()
    active_dir = _active.resolve() if _active.exists() else _active
    # Every profile's skills dir EXCEPT the active one (already searched). A candidate whose
    # path cannot be resolved is skipped (not a fatal error); is_dir() checks stay unguarded.
    candidates: List[Tuple[str, Path]] = []
    with suppress(OSError, RuntimeError):
        if (root / "skills").resolve() != active_dir:
            candidates.append(("default", root / "skills"))
    if (root / "profiles").is_dir():
        with suppress(OSError):
            for entry in (root / "profiles").iterdir():
                if not entry.is_dir():
                    continue
                try:
                    if (entry / "skills").resolve() == active_dir:
                        continue
                except (OSError, RuntimeError):
                    continue
                candidates.append((entry.name, entry / "skills"))
    for profile_name, skills_dir in candidates:
        if not skills_dir.is_dir():
            continue
        with suppress(OSError):
            hit = next((d for d in _iter_skill_dirs(skills_dir) if d.name == name), None)
            if hit is not None:
                matches.append((profile_name, hit))  # one match per profile is enough
    return matches


def _skill_not_found_error(name: str, suffix: str = "") -> str:
    """Not-found error naming other profiles that hold the skill, plus ``suffix``."""
    from agent.file_safety import _resolve_active_profile_name
    base = f"Skill '{name}' not found in active profile '{_resolve_active_profile_name()}'."
    others = _find_skill_in_other_profiles(name)
    if len(others) == 1:
        other_profile, other_path = others[0]
        base += (
            f" A skill by that name exists in profile '{other_profile}' ({other_path}). To edit "
            f"it, switch profiles (`hermes -p {other_profile}`) or edit the file directly "
            f"(file tools / terminal).")
    elif others:
        names = ", ".join(f"'{p}'" for p, _ in others)
        base += (
            f" Skills by that name exist in other profiles: {names}. Switch profiles (`hermes -p "
            f"<name>`) to edit there, or edit the files directly (file tools / terminal).")
    else:
        base += " Use skills_list() to see available skills."
    return base + suffix


def _validate_file_path(file_path: str) -> Optional[str]:
    """Validate a write_file/remove_file path: under an allowed subdir, no escape."""
    from tools.path_security import has_traversal_component
    if not file_path:
        return "file_path is required."
    parts = Path(file_path).parts
    # Check traversal first to return a consistent error before allowed-directory checks.
    if has_traversal_component(file_path):
        return "Path traversal ('..') is not allowed."
    if not parts or parts[0] not in ALLOWED_SUBDIRS:
        allowed = ", ".join(sorted(ALLOWED_SUBDIRS))
        return f"File must be under one of: {allowed}. Got: '{file_path}'"
    if len(parts) < 2:
        return f"Provide a file path, not just a directory. Example: '{parts[0]}/myfile.md'"
    return None


def _resolve_supporting_file(skill_dir: Path, file_path: str):
    """Validate ``file_path`` and resolve it inside ``skill_dir``
    -> ``(target, None)`` | ``(None, error_dict)``."""
    from tools.path_security import validate_within_dir
    target = skill_dir / (file_path or "")
    err = _validate_file_path(file_path) or validate_within_dir(target, skill_dir)
    return (None, _err(err)) if err else (target, None)


def _locate_for_write(name: str, action: str, not_found_suffix: str = "", *,
                      org_guard: bool = True):
    """Find the skill; run the org-mirror (unless ``org_guard=False``) and background-review
    write guards -> ``(skill_dir, None)`` | ``(None, error_dict)``."""
    existing = _find_skill(name)
    if not existing:
        return None, _err(_skill_not_found_error(name, not_found_suffix))
    skill_dir = existing["path"]
    guard = ((org_guard and _org_mirror_write_guard(name, skill_dir, action))
             or _background_review_write_guard(name, skill_dir, action))
    return (None, guard) if guard else (skill_dir, None)


def _locate_for_patch(name: str):
    """Resolve the patch target, planning a user override for a bundled skill.

    Returns ``(skill_dir, error_dict, override_info)``. ``override_info["needs_create"]`` means the
    caller must materialise the copy only after the patch has been computed and validated, so a bad
    patch never leaves an override behind. Outside Prism the historical in-place behavior is unchanged.
    """
    try:
        prism = _is_prism_session()
    except _PrismContextUnavailable:
        prism = True
    if not prism:
        skill_dir, guard = _locate_for_write(name, "patch")
        return skill_dir, guard, None
    existing = _find_skill(name)
    if not existing:
        return None, _err(_skill_not_found_error(name)), None
    skill_dir = Path(existing["path"])
    if guard := ((_org_mirror_write_guard(name, skill_dir, "patch"))
                 or _background_review_write_guard(name, skill_dir, "patch")):
        return None, guard, None
    kind = _classify_existing_skill(name, skill_dir)
    if kind == "override":
        return skill_dir, None, _override_info(skill_dir, created=False)
    if kind in {"bundled", "agent"}:
        override_path = _override_path_for(skill_dir)
        if override_path is None:
            return None, _err(
                f"BLOCKED: skill '{name}' is outside the active skills directory and cannot be modified; "
                "nothing was changed"), None
        if override_path.exists() or override_path.is_symlink():
            if _is_override_skill(override_path):
                return override_path, None, _override_info(override_path, created=False)
            return None, _err(
                "BLOCKED: the user override path already exists but is not a verified override; "
                "nothing was changed"), None
        return skill_dir, None, {
            "needs_create": True,
            "path": str(override_path),
            "original": str(Path(skill_dir).resolve()),
            "override_of": _skill_relative_path(skill_dir) or skill_dir.name,
            "origin": "user",
            "source_kind": kind,
            "created": False,
        }
    if kind == "user":
        return skill_dir, None, None
    if kind == "external":
        return None, _err(
            f"BLOCKED: skill '{name}' is outside the active skills directory and cannot be modified; nothing was changed"), None
    return None, _err("BLOCKED: Prism could not verify that this is a user skill; nothing was changed"), None


def _prism_scan_prepared(skill_dir: Path, target: Path, content: str) -> Optional[Dict[str, Any]]:
    """Scan a bounded, symlink-free copy before publishing a Prism file mutation."""
    import tempfile

    try:
        if skill_dir.is_symlink():
            return _err('BLOCKED: security scanning cannot safely reproduce a symbolic-link skill directory; nothing was written')
        state, files, directories = _prism_capture_path_state(skill_dir, [0])
        if any(entry[7] == 'symlink' for entry in state['entries']):
            return _err('BLOCKED: security scanning cannot safely reproduce symbolic links; nothing was written')
        relative = target.relative_to(skill_dir)
        if _prism_has_relative_symlink(skill_dir, target):
            return _err('BLOCKED: security scanning cannot safely reproduce symbolic links; nothing was written')
        runtime_home = Path(get_hermes_home())
        runtime_home.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(prefix='.skill_scan_', dir=runtime_home) as temp:
            staged = Path(temp) / skill_dir.name
            staged.mkdir()
            for directory in sorted(directories, key=lambda item: (item.count('/'), item)):
                if directory != '.':
                    (staged / directory).mkdir(parents=True, exist_ok=True)
            modes = {entry[0]: entry[3] for entry in state['entries']}
            for relative_name, data in files.items():
                dest = staged / relative_name
                dest.parent.mkdir(parents=True, exist_ok=True)
                dest.write_bytes(data)
                dest.chmod(stat.S_IMODE(modes[relative_name]))
            dest = staged / relative
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_text(content, encoding='utf-8', newline='')
            from tools.skills_guard import _load_skill_ignore
            required_files = (relative.as_posix(),) if _load_skill_ignore(staged)(relative.as_posix()) else ()
            error = (_security_scan_skill(staged, required_files=required_files)
                     if required_files else _security_scan_skill(staged))
            if error:
                return _err(error)
            current, _, _ = _prism_capture_path_state(skill_dir, [0])
            if current != state:
                return _err('BLOCKED: skill changed during security scanning; nothing was written')
    except Exception:
        logger.warning('Could not prepare a safe Prism security scan', exc_info=True)
        return _err('BLOCKED: security scan could not be prepared or completed; nothing was written')
    return None


def _guarded_write(name: str, skill_dir: Path, target: Path, action: str, label: str,
                   content: str) -> Optional[Dict[str, Any]]:
    """Read-before-write guard (existing targets only), atomic write, then the security scan;
    a blocked scan restores the original (or unlinks a new file). Error dict or None."""
    original = None
    if target.exists():
        if read_guard := _background_review_read_before_write_guard(name, target, action, label):
            return read_guard
        if _is_prism_session():
            with target.open(encoding="utf-8", newline="") as original_file:
                original = original_file.read()
        else:
            original = target.read_text(encoding="utf-8")
    if _is_prism_session():
        if error := _prism_scan_prepared(skill_dir, target, content):
            return error
        target.parent.mkdir(parents=True, exist_ok=True)
        atomic_write_text(target, content, preserve_mode=True, create_mode=0o644)
        return None
    target.parent.mkdir(parents=True, exist_ok=True)
    atomic_write_text(target, content, preserve_mode=True, create_mode=0o644)
    scan_error = _security_scan_skill(skill_dir)
    if not scan_error:
        return None
    if original is not None:
        atomic_write_text(target, original, preserve_mode=True)
    else:
        target.unlink(missing_ok=True)
    return _err(scan_error)


def _attach_org_note(result: Dict[str, Any], name: str, skill_dir: Path) -> Dict[str, Any]:
    if org_note := _maybe_auto_propose_org_edit(name, skill_dir):
        result["org_sharing"] = org_note
        result["message"] = f"{result['message']} {org_note}"
    return result


def _add_description_prompt_preview(result: Dict[str, Any], content: str) -> Dict[str, Any]:
    fm, _ = _parse_frontmatter(content)
    if is_skill_description_truncated_for_prompt(fm):
        result["system_prompt_preview"] = (
            f"System prompt will show: \"{extract_skill_description(fm)}\" — keep the trigger "
            f"self-contained in the first {SKILL_PROMPT_DESC_LIMIT - 3} chars.")
    return result


def _attach_lint_findings(result: Dict[str, Any], skill_md: Path) -> None:
    """Attach ADVISORY authoring findings (hard rejects already ran in _validate_frontmatter)."""
    try:
        from tools.skill_linter import lint_skill  # local import: optional path
        findings = lint_skill(skill_md)
    except Exception:
        findings = None
    if not findings:
        return
    result["lint_warnings"] = [
        {"severity": f.severity, "rule": f.rule, "message": f.message} for f in findings]
    result["lint_hint"] = (
        "The skill was created. These are advisory authoring-convention findings (not blockers) "
        "— fix them with skill_manage(action='patch') to match Hermes skill standards.")


def _clip(text: str, n: int, ellipsis: str) -> str:
    return text[:n] + (ellipsis if len(text) > n else "")


# --- Core actions -------------------------------------------------------------

def _create_skill(name: str, content: str, category: str = None) -> Dict[str, Any]:
    if err := (_validate_name(name) or _validate_category(category)
               or _validate_frontmatter(content, new_skill=True) or _validate_content_size(content)):
        return _err(err)
    if existing := _find_skill(name):
        return _err(f"A skill named '{name}' already exists at {existing['path']}.")
    skill_dir = _resolve_skill_dir(name, category)
    existed = skill_dir.exists()
    skill_md = skill_dir / "SKILL.md"
    if _is_prism_session():
        if error := _prism_scan_prepared(skill_dir, skill_md, content):
            return error
        skill_dir.mkdir(parents=True, exist_ok=True)
        atomic_write_text(skill_md, content, preserve_mode=True, create_mode=0o644)
        scan_error = None
    else:
        skill_dir.mkdir(parents=True, exist_ok=True)
        atomic_write_text(skill_md, content, preserve_mode=True, create_mode=0o644)
        try:
            scan_error = _security_scan_skill(skill_dir)
        except Exception:
            skill_md.unlink(missing_ok=True)
            if not existed:
                with suppress(OSError):
                    skill_dir.rmdir()
            raise
    if scan_error:
        skill_md.unlink(missing_ok=True)
        if not existed:
            with suppress(OSError):
                skill_dir.rmdir()
        return _err(scan_error)
    root = _skills_dir()  # display relative under the profile dir; absolute under skills.create_dir
    display = skill_dir.relative_to(root) if skill_dir.is_relative_to(root) else skill_dir
    result = {
        "success": True, "message": f"Skill '{name}' created.", "path": str(display),
        "skill_md": str(skill_md), "file_path": str(skill_md.resolve()),
        "_change": {"description": _description_preview(content)},
        **({"category": category} if category else {}),
        "hint": "To add reference files, templates, or scripts, use "
                f"skill_manage(action='write_file', name='{name}', file_path='references/example.md', "
                "file_content='...')"}
    _attach_lint_findings(_add_description_prompt_preview(result, content), skill_md)
    return result


def _edit_skill(name: str, content: str, *, allow_bundled_override: bool = False) -> Dict[str, Any]:
    """Replace the SKILL.md of any existing skill (full rewrite).

    ``allow_bundled_override`` is set only for ``action='patch'`` with a full replacement:
    like a targeted patch, a bundled skill is copied to a user override instead of edited in place.
    """
    if err := _validate_frontmatter(content) or _validate_content_size(content):
        return _err(err)
    override = None
    if allow_bundled_override:
        skill_dir, guard, override = _locate_for_patch(name)
    else:
        skill_dir, guard = _locate_for_write(name, "edit")
    if guard:
        return guard
    target = skill_dir / "SKILL.md"
    if override and override.get("needs_create"):
        try:
            skill_dir, created = _ensure_override_copy(
                name, skill_dir, source_kind=override.get("source_kind", "bundled"))
        except _OverrideError as exc:
            return _err(str(exc))
        target = skill_dir / "SKILL.md"
        override = _override_info(skill_dir, created=created)
    # SKILL.md always exists here (_find_skill requires it), so a blocked scan restores it.
    if guard := _guarded_write(name, skill_dir, target, "edit", "SKILL.md", content):
        if override and override.get("created"):
            shutil.rmtree(skill_dir, ignore_errors=True)
        return guard
    result = {
        "success": True, "message": f"Skill '{name}' updated (full rewrite).",
        "path": str(skill_dir), "_change": {"description": _description_preview(content)}}
    if override:
        result["override"] = override
        managed = "bundled" if override.get("source_kind") == "bundled" else "application-managed"
        result["message"] = (
            f"Skill '{name}' updated (full rewrite) in a new user override of the {managed} skill. "
            f"Created override: {override['path']}. The {managed} original at {override['original']} "
            f"was left unchanged." if override.get("created") else
            f"Skill '{name}' updated (full rewrite) in the user override of the {managed} skill. "
            f"The {managed} original at {override['original']} was left unchanged.")
    return _add_description_prompt_preview(_attach_org_note(result, name, skill_dir), content)


def _patch_skill(name: str, old_string: str, new_string: str, file_path: str = None,
                 replace_all: bool = False) -> Dict[str, Any]:
    """Targeted find-and-replace in SKILL.md (default) or a supporting file; unique match unless replace_all."""
    # An explicit SKILL.md path is still the main document: normalize it to the
    # default branch so the resulting file goes through frontmatter validation.
    if file_path and len(Path(file_path).parts) <= 2 and Path(file_path).name == "SKILL.md":
        file_path = None
    if not old_string:
        # A bare "required" error is a dead end: the model retries blindly and often
        # escapes to action='write_file', clobbering the whole file.
        return _err(
            "old_string is required for 'patch' and must be the EXACT text currently in the file. "
            "Read the target file first (read_file on the skill's SKILL.md, or the file named by "
            "file_path) and copy the snippet verbatim, then retry 'patch'. Do NOT fall back to "
            "action='write_file' — that rewrites the entire file and destroys unrelated content.")
    if new_string is None:
        return _err("new_string is required for 'patch'. Use an empty string to delete matched text.")
    # No old_string == new_string guard here: fuzzy_find_and_replace rejects that with a
    # richer error (file_preview) this layer cannot produce.
    skill_dir, guard, override = _locate_for_patch(name)
    if guard:
        return guard
    target_label = file_path or "SKILL.md"
    if file_path:
        target, err = _resolve_supporting_file(skill_dir, file_path)
        if err:
            return err
    else:
        target = skill_dir / "SKILL.md"
    if not target.exists():
        return _err(f"File not found: {target.relative_to(skill_dir)}")
    if read_guard := _background_review_read_before_write_guard(name, target, "patch", target_label):
        return read_guard
    content = target.read_text(encoding="utf-8")
    # Same fuzzy engine as the file patch tool (whitespace/indent/escape normalization,
    # block anchors) so minor formatting mismatches don't fail.
    from tools.fuzzy_match import fuzzy_find_and_replace
    new_content, match_count, _strategy, match_error = fuzzy_find_and_replace(
        content, old_string, new_string, replace_all)
    if match_error:
        with suppress(Exception):
            from tools.fuzzy_match import format_no_match_hint
            match_error += format_no_match_hint(match_error, match_count, old_string, content)
        return _err(match_error) | {"file_preview": _clip(content, 500, "...")}
    if err := _validate_content_size(new_content, label=target_label):
        return _err(err)
    if not file_path and (err := _validate_frontmatter(new_content)):
        return _err(f"Patch would break SKILL.md structure: {err}")
    if override and override.get("needs_create"):
        try:
            skill_dir, created = _ensure_override_copy(
                name, skill_dir, source_kind=override.get("source_kind", "bundled"))
        except _OverrideError as exc:
            return _err(str(exc))
        target = skill_dir / (file_path or "SKILL.md")
        override = _override_info(skill_dir, created=created)
    if guard := _guarded_write(name, skill_dir, target, "patch", target_label, new_content):
        if override and override.get("created"):
            # The override was created by this failed call; do not leave an unpatched copy behind.
            shutil.rmtree(skill_dir, ignore_errors=True)
        return guard
    result = {
        "success": True,
        "message": f"Patched {target_label} in skill '{name}' ({match_count} replacement{'s' if match_count > 1 else ''}).",
        "file_path": str(target.resolve()),
        "_change": {"old": _clip(old_string, 200, "…"), "new": _clip(new_string, 200, "…")}}
    if override:
        result["override"] = override
        managed = "bundled" if override.get("source_kind") == "bundled" else "application-managed"
        if override.get("created"):
            result["message"] = (
                f"Patched {target_label} in a new user override of {managed} skill '{name}' "
                f"({match_count} replacement{'s' if match_count > 1 else ''}). "
                f"Created override: {override['path']}. The {managed} original at {override['original']} "
                f"was left unchanged.")
        else:
            result["message"] = (
                f"Patched {target_label} in the user override of {managed} skill '{name}' "
                f"({match_count} replacement{'s' if match_count > 1 else ''}). "
                f"The {managed} original at {override['original']} was left unchanged.")
    return _attach_org_note(result, name, skill_dir)


def _delete_skill(name: str, absorbed_into: Optional[str] = None) -> Dict[str, Any]:
    """Delete a skill. ``absorbed_into``: None = undeclared (legacy, accepted); "" = explicit prune;
    "<skill>" = absorbed into that umbrella, which must exist (so the model can't claim one)."""
    skill_dir, guard = _locate_for_write(name, "delete")
    if guard := guard or _curator_consolidation_delete_guard(name, absorbed_into):
        return guard
    if pinned_err := _pinned_guard(name):
        return _err(pinned_err)
    absorbed_target = absorbed_into.strip() if isinstance(absorbed_into, str) else ""
    if absorbed_target:
        if absorbed_target == name:
            return _err(f"absorbed_into='{absorbed_target}' cannot equal the skill being deleted.")
        if not _find_skill(absorbed_target):
            return _err(f"absorbed_into='{absorbed_target}' does not exist. "
                        f"Create or patch the umbrella skill first, then retry the delete.")
    skills_root = _containing_skills_root(skill_dir)
    if unsafe := _validate_delete_target(skill_dir):  # defense-in-depth before rmtree
        return _err(unsafe)
    # Curator consolidations must be RECOVERABLE (`hermes curator restore`): archive instead
    # of rmtree. Foreground deletes keep hard-delete semantics.
    absorbed_note = f" Content absorbed into '{absorbed_target}'." if absorbed_target else ""
    if _is_background_review():
        try:
            from tools.skill_usage import archive_skill
            ok, archive_msg = archive_skill(name)
        except Exception as e:
            return _err(f"failed to archive '{name}': {e}")
        if not ok:
            return _err(archive_msg)
        return {"success": True,
                "message": f"Skill '{name}' archived ({archive_msg}).{absorbed_note}",
                "_archived": True}
    shutil.rmtree(skill_dir)
    _rmdir_if_empty(skill_dir.parent, skills_root)  # empty category dir, never the root
    return {"success": True, "message": f"Skill '{name}' deleted.{absorbed_note}"}


def _rmdir_if_empty(parent: Path, stop: Path) -> None:
    if parent != stop and parent.exists() and not any(parent.iterdir()):
        parent.rmdir()


def _write_file(name: str, file_path: str, file_content: str) -> Dict[str, Any]:
    """Add or overwrite a supporting file within any skill directory."""
    if err := _validate_file_path(file_path):
        return _err(err)
    if not file_content and file_content != "":
        return _err("file_content is required.")
    if (content_bytes := len(file_content.encode("utf-8"))) > MAX_SKILL_FILE_BYTES:
        return _err(f"File content is {content_bytes:,} bytes (limit: {MAX_SKILL_FILE_BYTES:,} "
                    f"bytes / 1 MiB). Consider splitting into smaller files.")
    if err := _validate_content_size(file_content, label=file_path):
        return _err(err)
    skill_dir, guard = _locate_for_write(name, "write_file", " Create it first with action='create'.")
    if guard:
        return guard
    target, err = _resolve_supporting_file(skill_dir, file_path)
    if guard := err or _guarded_write(name, skill_dir, target, "write_file", file_path, file_content):
        return guard
    result = _attach_org_note({"success": True, "message": f"File '{file_path}' written to skill '{name}'.",
                               "path": str(target), "file_path": str(target.resolve())}, name, skill_dir)
    # references/ is where per-session hoarding shows up; surface the sprawl finding on the write
    # that crosses the line so the review fork sees it in the same turn.
    if file_path.startswith("references/") and (skill_dir / "SKILL.md").exists():
        _attach_lint_findings(result, skill_dir / "SKILL.md")
    return result


def _remove_file(name: str, file_path: str) -> Dict[str, Any]:
    """Remove a supporting file from any skill directory."""
    if err := _validate_file_path(file_path):
        return _err(err)
    skill_dir, guard = _locate_for_write(name, "remove_file", org_guard=False)
    if guard:
        return guard
    target, err = _resolve_supporting_file(skill_dir, file_path)
    if err:
        return err
    if not target.exists():  # list what IS there so the model can pick the right path
        available = [str(f.relative_to(skill_dir)) for subdir in ALLOWED_SUBDIRS
                     if (skill_dir / subdir).exists() for f in (skill_dir / subdir).rglob("*") if f.is_file()]
        return _err(f"File '{file_path}' not found in skill '{name}'.", available_files=available or None)
    if read_guard := _background_review_read_before_write_guard(name, target, "remove_file", file_path):
        return read_guard
    target.unlink()
    _rmdir_if_empty(target.parent, skill_dir)
    return {"success": True, "message": f"File '{file_path}' removed from skill '{name}'."}


# --- Main entry point ---------------------------------------------------------

# Set while replaying an approved staged skill write so skill_manage() does not re-gate it.
_skill_gate_bypass: "_ctxvars.ContextVar[bool]" = _ctxvars.ContextVar(
    "skill_gate_bypass", default=False)
_prism_approved_batch_scope: "_ctxvars.ContextVar[Optional[Dict[str, Any]]]" = _ctxvars.ContextVar(
    "prism_approved_batch_scope", default=None)
_prism_batch_no_scanner_rollback = _ctxvars.ContextVar('prism_batch_no_scanner_rollback', default=False)


class _PrismContextUnavailable(RuntimeError):
    """Prism context could not be resolved, so a skill write cannot proceed safely."""


def _is_prism_session() -> bool:
    """True only for a Prism execution context; unresolved context is an error, not False."""
    try:
        from gateway.session_context import get_session_env
        return get_session_env("HERMES_SESSION_PLATFORM", "").strip().lower() == "prism"
    except Exception as exc:
        logger.warning("Could not determine Prism skill-management context")
        raise _PrismContextUnavailable("Prism context is unavailable") from exc


def _prism_system_skill_guard(name: str, action: Optional[str] = None,
                              content: Optional[str] = None) -> Optional[str]:
    """Keep bundled and protected system skills read-only in Prism, even after approval.

    New skill creation is allowed only when no matching skill exists. Existing skills require either
    manifest evidence that blocks the canonical name or a path-bound record of explicit user creation;
    uncertain ownership is not permission to mutate.
    """
    try:
        from tools import skill_usage
        existing = _find_skill(name)
        if existing is None:
            if action == "create":
                candidate_names = {name}
                if content:
                    canonical_name = skill_usage._skill_name_from_text(content, fallback="")
                    if canonical_name:
                        candidate_names.add(canonical_name)
                if any(skill_usage.is_protected_builtin(candidate)
                       for candidate in candidate_names):
                    return f"BLOCKED: system/bundled skill '{name}' is read-only in Prism; nothing was changed"
                try:
                    manifest_names = skill_usage._read_bundled_manifest_entries(fail_closed=True)
                except (OSError, UnicodeError):
                    return "BLOCKED: Prism could not verify bundled skill names; nothing was changed"
                if manifest_names is None:
                    return "BLOCKED: Prism could not verify bundled skill names; nothing was changed"
                if candidate_names.intersection(manifest_names):
                    return f"BLOCKED: system/bundled skill '{name}' is read-only in Prism; nothing was changed"
            return None
        skill_dir = Path(existing["path"])
        canonical_name = skill_usage._read_skill_name(
            skill_dir / "SKILL.md", fallback=skill_dir.name)
        if (skill_usage.is_protected_builtin(name)
                or skill_usage.is_protected_builtin(canonical_name)):
            return f"BLOCKED: system/bundled skill '{name}' is read-only in Prism; nothing was changed"
        batch_scope = _prism_approved_batch_scope.get()
        if batch_scope is not None and str(skill_dir.resolve()) in batch_scope.get("created_paths", set()):
            return None
        kind = _classify_existing_skill(name, skill_dir)
        if kind in {"override", "user"}:
            return None
        if kind in {"bundled", "agent"}:
            # A patch is safe: it never touches the managed directory, it materialises a verified
            # user override and edits that copy. Every other action keeps the read-only rule.
            if action == "patch":
                return None
            return (f"BLOCKED: {'system/bundled' if kind == 'bundled' else 'application-managed'} "
                    f"skill '{name}' is read-only in Prism; nothing was changed")
        if kind == "external":
            return (f"BLOCKED: skill '{name}' is outside the active skills directory and cannot be "
                    "modified; nothing was changed")
        return "BLOCKED: Prism could not verify that this is a user skill; nothing was changed"
    except Exception:
        logger.warning("Prism could not verify skill ownership", exc_info=True)
        return "BLOCKED: Prism could not verify that this is a user skill; nothing was changed"
    return None


class _PrismPreviewError(ValueError):
    """A safe, user-facing reason a complete approval plan could not be built."""


def _prism_check_resulting_skill_name(content: str) -> None:
    """Reject a proposed canonical name protected by the builtin list or manifest."""
    from tools import skill_usage
    canonical = skill_usage._skill_name_from_text(content, fallback="")
    try:
        manifest = skill_usage._read_bundled_manifest_entries(fail_closed=True)
    except (OSError, UnicodeError) as exc:
        raise _PrismPreviewError("Prism could not verify bundled skill names.") from exc
    if manifest is None:
        raise _PrismPreviewError("Prism could not verify bundled skill names.")
    if canonical and (skill_usage.is_protected_builtin(canonical) or canonical in manifest):
        raise _PrismPreviewError("The resulting canonical skill name belongs to a system/bundled skill.")


_PRISM_PREVIEW_MAX_CHARS = MAX_SKILL_CONTENT_CHARS + 20_000
_PRISM_SNAPSHOT_MAX_BYTES = 20 * MAX_SKILL_FILE_BYTES


def _prism_path_signature(path: Path):
    """Filesystem identity/metadata for one path, kept only in the approval call's memory."""
    try:
        info = path.lstat()
    except FileNotFoundError:
        return None
    except OSError as exc:
        raise _PrismPreviewError("A target path could not be safely inspected.") from exc
    return (str(path), int(info.st_dev), int(info.st_ino), int(info.st_mode), int(info.st_size),
            int(info.st_mtime_ns), int(info.st_ctime_ns))


def _prism_path_chain(path: Path):
    chain = []
    for item in [*reversed(path.parents), path]:
        signature = _prism_path_signature(item)
        chain.append((str(item), None) if signature is None else signature[:4])
    return tuple(chain)


def _prism_capture_path_state(path: Path, byte_budget: list[int]):
    """Capture resolved identity plus an exact, bounded tree snapshot without persisting hashes."""
    requested = Path(os.path.abspath(os.fspath(path)))
    try:
        resolved = requested.resolve(strict=False)
        before_chain = _prism_path_chain(requested)
        resolved_chain = _prism_path_chain(resolved)
    except (OSError, RuntimeError, ValueError) as exc:
        raise _PrismPreviewError("A target path could not be safely resolved.") from exc

    entries = []
    files = {}
    directories = set()

    def visit(item: Path, relative: str):
        try:
            before = item.lstat()
        except OSError as exc:
            raise _PrismPreviewError("A target tree changed while it was being inspected.") from exc
        common = (relative, int(before.st_dev), int(before.st_ino), int(before.st_mode),
                  int(before.st_size), int(before.st_mtime_ns), int(before.st_ctime_ns))
        if stat.S_ISLNK(before.st_mode):
            try:
                payload = os.readlink(item)
            except OSError as exc:
                raise _PrismPreviewError("A target tree changed while it was being inspected.") from exc
            entries.append((*common, "symlink", payload))
            return
        if stat.S_ISDIR(before.st_mode):
            directories.add(relative)
            entries.append((*common, "directory", None))
            try:
                children = sorted(item.iterdir(), key=lambda child: child.name)
            except OSError as exc:
                raise _PrismPreviewError("A target tree could not be safely inspected.") from exc
            for child in children:
                child_rel = child.name if relative == "." else f"{relative}/{child.name}"
                visit(child, child_rel)
            after = _prism_path_signature(item)
            if after != (str(item), *common[1:]):
                raise _PrismPreviewError("A target tree changed while it was being inspected.")
            return
        if stat.S_ISREG(before.st_mode):
            try:
                payload = item.read_bytes()
                after = item.lstat()
            except OSError as exc:
                raise _PrismPreviewError("A target file could not be safely inspected.") from exc
            after_sig = (str(item), int(after.st_dev), int(after.st_ino), int(after.st_mode),
                         int(after.st_size), int(after.st_mtime_ns), int(after.st_ctime_ns))
            if after_sig != (str(item), *common[1:]) or len(payload) != before.st_size:
                raise _PrismPreviewError("A target file changed while it was being inspected.")
            byte_budget[0] += len(payload)
            if byte_budget[0] > _PRISM_SNAPSHOT_MAX_BYTES:
                raise _PrismPreviewError("The target tree is too large to snapshot safely for approval.")
            files[relative] = payload
            entries.append((*common, "file", payload))
            return
        raise _PrismPreviewError("The target tree contains a special file that cannot be previewed safely.")

    if resolved.exists():
        visit(resolved, ".")
    try:
        after_chain = _prism_path_chain(requested)
        after_resolved_chain = _prism_path_chain(resolved)
    except (OSError, RuntimeError, ValueError) as exc:
        raise _PrismPreviewError("A target path changed while it was being inspected.") from exc
    if before_chain != after_chain or resolved_chain != after_resolved_chain:
        raise _PrismPreviewError("A target path changed while it was being inspected.")
    state = {
        "requested": str(requested),
        "resolved": str(resolved),
        "requested_chain": after_chain,
        "resolved_chain": after_resolved_chain,
        "entries": tuple(entries),
    }
    return state, files, directories


def _prism_resolve_unique_skill(name: str) -> Optional[Path]:
    """Resolve the exact skill instance; a bare duplicate name is not safe to approve."""
    from agent.skill_utils import get_all_skills_dirs

    try:
        local_root = _skills_dir().resolve(strict=False)
        categorized = "/" in name or "\\\\" in name
        matches = {}
        for skills_root in get_all_skills_dirs():
            root = Path(skills_root)
            if not root.exists():
                continue
            for skill_dir in _iter_skill_dirs(root):
                try:
                    resolved = Path(skill_dir).resolve(strict=True)
                except (OSError, RuntimeError, ValueError) as exc:
                    raise _PrismPreviewError("A matching skill path could not be safely resolved.") from exc
                is_match = skill_dir.name == name
                if categorized and resolved.is_relative_to(local_root):
                    is_match = is_match or resolved.relative_to(local_root).as_posix() == name
                if is_match:
                    matches.setdefault(str(resolved), Path(skill_dir))
    except _PrismPreviewError:
        raise
    except Exception as exc:
        raise _PrismPreviewError("The skill search paths could not be safely inspected.") from exc
    if len(matches) > 1:
        # A verified user override intentionally shadows the bundled original. Ignore the
        # shadowed copy, but never let two overrides (or an override plus a project skill)
        # resolve silently.
        overrides = [path for path in matches.values() if _is_override_skill(path)]
        if len(overrides) == 1:
            return overrides[0]
        raise _PrismPreviewError("Skill name is ambiguous because multiple instances match; use a category-qualified name.")
    return next(iter(matches.values())) if matches else None


def _prism_text_file(files: dict, relative: str) -> str:
    payload = files.get(relative)
    if payload is None:
        raise _PrismPreviewError("The requested target file does not exist as a regular file.")
    try:
        return payload.decode("utf-8")
    except UnicodeError as exc:
        raise _PrismPreviewError("The target file is not UTF-8 text and cannot be safely previewed.") from exc


def _prism_has_relative_symlink(root: Path, target: Path) -> bool:
    try:
        relative = target.relative_to(root)
    except ValueError:
        return True
    current = root
    for part in relative.parts:
        current = current / part
        try:
            info = current.lstat()
        except FileNotFoundError:
            break
        except OSError as exc:
            raise _PrismPreviewError("A supporting-file path could not be safely inspected.") from exc
        if stat.S_ISLNK(info.st_mode):
            return True
    return False


def _prism_absolute(path: Path) -> str:
    try:
        absolute = str(Path(path).resolve(strict=False))
    except (OSError, RuntimeError, ValueError) as exc:
        raise _PrismPreviewError("A target path could not be safely resolved.") from exc
    if any(ord(char) < 32 for char in absolute):
        raise _PrismPreviewError("A target path contains control characters and cannot be reviewed safely.")
    return absolute


def _prism_content_section(label: str, content: str) -> str:
    longest = max((len(run) for run in re.findall(r"`+", content)), default=0)
    fence = "`" * max(3, longest + 1)
    ending = "" if content.endswith("\n") else "\n"
    return f"{label}\n{fence}text\n{content}{ending}{fence}"


def _prism_inventory_lines(record: dict) -> list[str]:
    root = Path(record["tree"]["resolved"])
    result = []
    for entry in record["tree"]["entries"]:
        relative, _dev, _ino, _mode, size, _mtime, _ctime, kind, payload = entry
        if relative == ".":
            continue
        absolute = _prism_absolute(root / relative)
        if kind == "file":
            result.append(f"- {absolute} (file, {size} bytes)")
        elif kind == "directory":
            result.append(f"- {absolute} (directory)")
        else:
            result.append(f"- {absolute} (symbolic link to {json.dumps(payload, ensure_ascii=False)})")
    return result or ["- (empty skill directory)"]


def _prism_make_skill_record(name: str, action: str, category: Optional[str], byte_budget: list[int],
                             state_by_name: dict, path_owners: dict, records: dict) -> dict:
    if name in records:
        record = records[name]
        if action == "create":
            raise _PrismPreviewError("A skill with this name already exists.")
        return record

    existing = _prism_resolve_unique_skill(name)
    if existing is None:
        if action != "create":
            raise _PrismPreviewError("The requested skill does not exist in the active skill paths.")
        if err := _validate_category(category):
            raise _PrismPreviewError("The create category is invalid and cannot be previewed safely.")
        skill_path = _resolve_skill_dir(name, category or "")
        override_source = override_canonical = None
        override_created = False
        override_source_kind = None
    else:
        if action == "create":
            raise _PrismPreviewError("A skill with this name already exists.")
        skill_path = existing
        override_source = override_canonical = None
        override_created = False
        override_source_kind = None
        if action == "patch":
            kind = _classify_existing_skill(name, existing)
            if kind in {"bundled", "agent"}:
                override_source_kind = kind
                override_path = _override_path_for(existing)
                if override_path is None:
                    raise _PrismPreviewError(
                        "The bundled skill is outside the active skills directory and cannot be overridden.")
                override_source = existing
                override_canonical = _read_skill_name_quiet(existing, fallback=existing.name)
                if _is_override_skill(override_path):
                    skill_path = override_path
                elif override_path.exists() or override_path.is_symlink():
                    raise _PrismPreviewError(
                        "The user override path already exists but is not a verified override.")
                else:
                    skill_path = override_path
                    override_created = True

    if override_created:
        source_state, source_files, source_dirs = _prism_capture_path_state(override_source, byte_budget)
        state, files, directories = _prism_capture_path_state(skill_path, byte_budget)
        files, directories = dict(source_files), set(source_dirs)
        state_by_name[f"override-source:{name}"] = source_state
    else:
        state, files, directories = _prism_capture_path_state(skill_path, byte_budget)
    resolved_key = state["resolved"]
    previous_owner = path_owners.get(resolved_key)
    if previous_owner is not None and previous_owner != name:
        raise _PrismPreviewError("Batch operations resolve different names to the same skill instance; no safe plan was built.")
    path_owners[resolved_key] = name
    state_by_name[name] = state
    is_override = override_created or _is_override_skill(skill_path)
    if is_override and override_source is None:
        marker = _read_override_marker(skill_path)
        if marker is not None:
            override_source = _skills_dir() / marker["override_of"]
            override_canonical = _read_skill_name_quiet(skill_path, fallback=skill_path.name)
            override_source_kind = (marker.get("source_kind")
                                    if marker.get("source_kind") in {"bundled", "agent"} else "bundled")
    record = {
        "name": name,
        "path": Path(state["requested"]),
        "root": Path(state["resolved"]),
        "tree": state,
        "files": files,
        "directories": directories,
        "created_in_plan": override_created,
        "override_created": override_created,
        "override_source": str(override_source) if override_source is not None else None,
        "override_source_kind": override_source_kind,
        "override_canonical": override_canonical,
        "is_override": is_override,
    }
    records[name] = record
    return record


def _prism_check_patched_skill_name(record: dict, content: str) -> None:
    """A user override may keep the bundled canonical name, but must not claim another skill's."""
    if not record.get("is_override"):
        _prism_check_resulting_skill_name(content)
        return
    from tools import skill_usage
    canonical = skill_usage._skill_name_from_text(content, fallback="")
    expected = record.get("override_canonical") or ""
    if canonical and expected and canonical != expected:
        raise _PrismPreviewError(
            "A user override cannot change the bundled skill's canonical name.")


def _prism_plan_one(action: str, name: str, args: dict, *, index: int, records: dict,
                    state_by_name: dict, path_owners: dict, byte_budget: list[int]) -> tuple[str, list[str]]:
    if not isinstance(name, str) or not name:
        raise _PrismPreviewError("A skill name is required to build a safe preview.")
    name_to_validate = name if action == "create" else Path(name).name
    if _validate_name(name_to_validate):
        raise _PrismPreviewError("The skill name is invalid and cannot be previewed safely.")
    category = args.get("category")
    record = _prism_make_skill_record(
        name, action, category, byte_budget, state_by_name, path_owners, records)
    root = record["root"]
    target_paths = []
    lines = [f"Operation {index} — {action} skill '{name}'", f"Target skill: {_prism_absolute(root)}"]
    if record.get("override_created"):
        managed = "bundled" if record.get("override_source_kind") == "bundled" else "application-managed"
        lines.append(
            f"User override: creates a user-owned copy from the {managed} skill at "
            f"{record['override_source']}; the {managed} original is left unchanged.")
    elif record.get("is_override") and record.get("override_source"):
        managed = "bundled" if record.get("override_source_kind") == "bundled" else "application-managed"
        lines.append(
            f"User override of the {managed} skill: {record['override_source']} "
            f"(the {managed} original is left unchanged).")

    if action == "create":
        content = args.get("content")
        if not isinstance(content, str):
            raise _PrismPreviewError("The new skill content must be text.")
        reason = _validate_frontmatter(content, new_skill=True) or _validate_content_size(content)
        if reason:
            # Surface the real validator verdict (description budget, missing
            # frontmatter, empty body) instead of "content is invalid".
            raise _PrismPreviewError(reason)
        _prism_check_resulting_skill_name(content)
        if record["tree"]["entries"] and not stat.S_ISDIR(record["tree"]["entries"][0][3]):
            raise _PrismPreviewError("The create target exists but is not a directory.")
        if "SKILL.md" in record["files"] or any(
                entry[0] == "SKILL.md" for entry in record["tree"]["entries"]):
            raise _PrismPreviewError("The create target already contains SKILL.md.")
        target = root / "SKILL.md"
        target_path = _prism_absolute(target)
        target_paths.extend((_prism_absolute(root), target_path))
        lines.extend((f"Target file: {target_path}", "Effect: add new skill and file"))
        if record["tree"]["entries"]:
            lines.append("Existing target-directory inventory preserved:")
            lines.extend(_prism_inventory_lines(record))
        lines.append(_prism_content_section("New complete content:", content))
        record["files"]["SKILL.md"] = content.encode("utf-8")
        record["directories"].add(".")
        record["created_in_plan"] = True
        return "\n".join(lines), target_paths

    if action == "edit":
        content = args.get("content")
        if not isinstance(content, str):
            raise _PrismPreviewError("The replacement skill content must be text.")
        reason = _validate_frontmatter(content) or _validate_content_size(content)
        if reason:
            raise _PrismPreviewError(reason)
        _prism_check_patched_skill_name(record, content)
        relative = "SKILL.md"
        target = record["path"] / relative
        if _prism_has_relative_symlink(record["path"], target):
            raise _PrismPreviewError("The skill file is a symbolic link and cannot be previewed safely.")
        _prism_text_file(record["files"], relative)
        record["files"][relative] = content.encode("utf-8")
        target_path = _prism_absolute(root / relative)
        target_paths.append(target_path)
        lines.extend((f"Target file: {target_path}", "Effect: replace existing file"))
        lines.append(_prism_content_section("Proposed complete content:", content))
        return "\n".join(lines), target_paths

    if action == "patch" and args.get("content"):
        content = args["content"]
        if args.get("old_string") or args.get("new_string") is not None:
            raise _PrismPreviewError(
                "Pass either content (full SKILL.md rewrite) or old_string/new_string, not both.")
        if not isinstance(content, str):
            raise _PrismPreviewError("The full replacement must be text.")
        reason = _validate_frontmatter(content) or _validate_content_size(content)
        if reason:
            raise _PrismPreviewError(reason)
        _prism_check_patched_skill_name(record, content)
        relative = "SKILL.md"
        target = record["path"] / relative
        if _prism_has_relative_symlink(record["path"], target):
            raise _PrismPreviewError("The skill file is a symbolic link and cannot be previewed safely.")
        _prism_text_file(record["files"], relative)
        record["files"][relative] = content.encode("utf-8")
        target_path = _prism_absolute(root / relative)
        target_paths.append(target_path)
        lines.extend((f"Target file: {target_path}",
                      "Effect: " + ("create user override with full replacement" if record.get("override_created")
                                    else "replace existing file")))
        lines.append(_prism_content_section("Proposed complete content:", content))
        return "\n".join(lines), target_paths

    if action == "patch":
        file_path = args.get("file_path")
        if file_path is not None and not isinstance(file_path, str):
            raise _PrismPreviewError("The patch file path is invalid and cannot be previewed safely.")
        if file_path:
            if _validate_file_path(file_path):
                raise _PrismPreviewError("The patch file path is invalid and cannot be previewed safely.")
            target, path_error = _resolve_supporting_file(record["path"], file_path)
            if path_error is not None or target is None:
                raise _PrismPreviewError("The patch file path is not safely contained in the skill.")
            relative = target.relative_to(record["path"]).as_posix()
        else:
            relative = "SKILL.md"
            target = record["path"] / relative
        if _prism_has_relative_symlink(record["path"], target):
            raise _PrismPreviewError("The patch target is a symbolic link and cannot be previewed safely.")
        current = _prism_text_file(record["files"], relative)
        old_string, new_string = args.get("old_string"), args.get("new_string")
        if not isinstance(old_string, str) or not old_string or not isinstance(new_string, str):
            raise _PrismPreviewError("The patch inputs are incomplete and cannot be safely previewed.")
        from tools.fuzzy_match import fuzzy_find_and_replace
        changed, match_count, _strategy, match_error = fuzzy_find_and_replace(
            current, old_string, new_string, bool(args.get("replace_all", False)))
        if match_error:
            raise _PrismPreviewError("The patch did not produce a unique, valid result; no approval was requested.")
        size_problem = _validate_content_size(changed, label=relative)
        if size_problem:
            raise _PrismPreviewError(size_problem)
        if relative == "SKILL.md":
            frontmatter_problem = _validate_frontmatter(changed)
            if frontmatter_problem:
                raise _PrismPreviewError(frontmatter_problem)
            _prism_check_patched_skill_name(record, changed)
        record["files"][relative] = changed.encode("utf-8")
        target_path = _prism_absolute(root / relative)
        target_paths.append(target_path)
        lines.extend((f"Target file: {target_path}",
                      "Effect: " + (f"create user override with computed patch result ({match_count} replacements)"
                                    if record.get("override_created")
                                    else f"replace existing file with computed patch result ({match_count} replacements)")))
        lines.append(_prism_content_section("Proposed complete content:", changed))
        return "\n".join(lines), target_paths

    if action == "write_file":
        file_path, content = args.get("file_path"), args.get("file_content")
        if not isinstance(file_path, str) or _validate_file_path(file_path) or not isinstance(content, str):
            raise _PrismPreviewError("The supporting-file operation is incomplete or invalid.")
        if len(content.encode("utf-8")) > MAX_SKILL_FILE_BYTES:
            raise _PrismPreviewError(
                f"{file_path} content exceeds the {MAX_SKILL_FILE_BYTES:,}-byte supporting-file limit.")
        size_problem = _validate_content_size(content, label=file_path)
        if size_problem:
            raise _PrismPreviewError(size_problem)
        target, path_error = _resolve_supporting_file(record["path"], file_path)
        if path_error is not None or target is None or _prism_has_relative_symlink(record["path"], target):
            raise _PrismPreviewError("The supporting-file target is not safely contained in the skill.")
        relative = target.relative_to(record["path"]).as_posix()
        if relative in record["directories"]:
            raise _PrismPreviewError("The supporting-file target is a directory, not a file.")
        if relative == "SKILL.md":
            _prism_check_patched_skill_name(record, content)
        previous = record["files"].get(relative)
        target_path = _prism_absolute(root / relative)
        target_paths.append(target_path)
        lines.append(f"Target file: {target_path}")
        if previous is None:
            lines.append("Effect: add new file")
        else:
            lines.append("Effect: replace existing file")
            lines.append(_prism_content_section("Existing file content:", _prism_text_file(record["files"], relative)))
        lines.append(_prism_content_section("New complete content:", content))
        record["files"][relative] = content.encode("utf-8")
        parent = Path(relative).parent
        while str(parent) not in (".", ""):
            record["directories"].add(parent.as_posix())
            parent = parent.parent
        return "\n".join(lines), target_paths

    if action == "remove_file":
        file_path = args.get("file_path")
        if not isinstance(file_path, str) or _validate_file_path(file_path):
            raise _PrismPreviewError("The supporting-file path is invalid and cannot be safely previewed.")
        target, path_error = _resolve_supporting_file(record["path"], file_path)
        if path_error is not None or target is None or _prism_has_relative_symlink(record["path"], target):
            raise _PrismPreviewError("The supporting-file target is not safely contained in the skill.")
        relative = target.relative_to(record["path"]).as_posix()
        old_content = _prism_text_file(record["files"], relative)
        target_path = _prism_absolute(root / relative)
        target_paths.append(target_path)
        lines.extend((f"Target file: {target_path}", "Effect: remove existing file"))
        lines.append(_prism_content_section("Existing file content:", old_content))
        record["files"].pop(relative)
        parent = Path(relative).parent
        parent_rel = parent.as_posix()
        if parent_rel != ".":
            prefix = parent_rel + "/"
            has_file = any(path.startswith(prefix) for path in record["files"])
            has_subdir = any(path.startswith(prefix) and path != parent_rel for path in record["directories"])
            if not has_file and not has_subdir:
                record["directories"].discard(parent_rel)
                lines.append(f"Also remove empty directory: {_prism_absolute(root / parent_rel)}")
        return "\n".join(lines), target_paths

    if action == "delete":
        from tools.skill_manager_guards import _validate_delete_target
        if _validate_delete_target(record["path"]) or _pinned_guard(name):
            raise _PrismPreviewError("The skill is not a valid delete target.")
        absorbed_into = args.get("absorbed_into")
        if absorbed_into is not None and not isinstance(absorbed_into, str):
            raise _PrismPreviewError("The absorption target is invalid and cannot be previewed safely.")
        absorbed_path = None
        absorbed_display = None
        absorbed_name = None
        if isinstance(absorbed_into, str) and absorbed_into.strip():
            absorbed_name = absorbed_into.strip()
            if absorbed_name == name:
                raise _PrismPreviewError("A skill cannot be declared absorbed into itself.")
            absorbed_path = _prism_resolve_unique_skill(absorbed_name)
            if absorbed_path is None:
                raise _PrismPreviewError("The absorption target does not resolve to an existing skill.")
            absorbed_state, _absorbed_files, _absorbed_dirs = _prism_capture_path_state(
                absorbed_path, byte_budget)
            if absorbed_state["resolved"] == str(root):
                raise _PrismPreviewError("A skill cannot be declared absorbed into the same instance.")
            state_by_name[f"absorption:{name}"] = absorbed_state
            absorbed_display = _prism_absolute(Path(absorbed_state["resolved"]))
        archive = _is_background_review()
        target_paths.append(_prism_absolute(root))
        lines.extend((f"Target skill: {_prism_absolute(root)}",
                      "Effect: recoverably archive skill package" if archive
                      else "Effect: permanently delete skill package"))
        if absorbed_display is not None and absorbed_name is not None:
            target_paths.append(absorbed_display)
            lines.extend((f"Additional effect: declare it absorbed into '{absorbed_name}'.",
                          f"Absorption target skill: {absorbed_display}"))
        lines.append("Delete inventory:")
        lines.extend(_prism_inventory_lines(record))
        return "\n".join(lines), target_paths

    raise _PrismPreviewError("This skill action cannot be previewed safely.")


def _build_prism_skill_plan(action: str, name: str, args: dict, operations=None):
    """Build a concrete, redacted UI preview plus a private path/tree snapshot."""
    try:
        import copy
        state_by_name, records, path_owners = {}, {}, {}
        byte_budget = [0]
        if operations is None:
            normalized = [{"action": action, "name": name, "args": dict(args)}]
            request_operations = None
        else:
            if not isinstance(operations, list) or not operations or len(operations) > 20:
                raise _PrismPreviewError("The batch is empty, malformed, or exceeds the supported operation limit.")
            request_operations = copy.deepcopy(operations)
            if any(isinstance(op, dict) and op.get("action") == "delete" for op in request_operations):
                if len(request_operations) != 1 or not isinstance(request_operations[0], dict):
                    raise _PrismPreviewError("Delete must be the sole batch operation.")
                op = request_operations[0]
                if op.get("action") != "delete":
                    raise _PrismPreviewError("The batch cannot be safely previewed.")
                target_name = op.get("name") or name
                if not target_name:
                    raise _PrismPreviewError("The delete operation needs a skill name.")
                normalized = [{"action": "delete", "name": target_name, "args": dict(op)}]
            else:
                from tools.skill_manager_batch import _validate_batch_ops
                from tools.registry import tool_error
                names, validation_error = _validate_batch_ops(request_operations, name or None, tool_error)
                if validation_error is not None:
                    raise _PrismPreviewError("Batch validation failed; no complete safe preview was built.")
                normalized = []
                for op, target_name in zip(request_operations, names, strict=True):
                    if op.get("action") not in {"create", "patch", "write_file", "remove_file"}:
                        raise _PrismPreviewError("The batch contains an unsupported operation.")
                    normalized.append({"action": op["action"], "name": target_name, "args": dict(op)})

        operation_previews = []
        target_paths = []
        for index, operation in enumerate(normalized, 1):
            rendered, targets = _prism_plan_one(
                operation["action"], operation["name"], operation["args"], index=index,
                records=records, state_by_name=state_by_name, path_owners=path_owners,
                byte_budget=byte_budget)
            operation_previews.append(rendered)
            target_paths.extend(targets)
        raw_description = (
            "Prism skill approval preview. Sensitive values are redacted. "
            "No skill files are changed unless you approve once.\n\n" + "\n\n".join(operation_previews))
        if len(raw_description) > _PRISM_PREVIEW_MAX_CHARS:
            raise _PrismPreviewError("The complete skill preview is too large to review safely.")
        plan = {
            "description": raw_description,
            "target_paths": tuple(target_paths),
            "snapshot": (tuple(sorted(state_by_name.items())), tuple(target_paths)),
            "names": tuple(dict.fromkeys(item["name"] for item in normalized)),
            "operations": normalized,
            "request_action": action,
            "request_name": name,
            "request_args": dict(args),
            "request_operations": request_operations,
        }
        return plan, None
    except _PrismPreviewError as exc:
        return None, str(exc)
    except Exception as exc:
        # A swallowed traceback made "preview unavailable" undebuggable; the
        # caller still gets a safe sentence, the operator gets the cause.
        logger.warning("Prism skill preview failed: %s: %s", type(exc).__name__, exc, exc_info=True)
        return None, (
            f"The exact skill effect could not be computed safely ({type(exc).__name__}); "
            "nothing was changed."
        )


def _prism_approval_plan_matches(plan: dict) -> bool:
    current, error = _build_prism_skill_plan(
        plan["request_action"], plan["request_name"], plan["request_args"],
        operations=plan["request_operations"])
    if error is not None or current is None:
        return False
    return current["snapshot"] == plan["snapshot"]


def _request_prism_skill_approval(
        action: str, name: str, plan: dict, session_id: str | None) -> Optional[str]:
    """Show the exact, redacted plan; raw internal snapshots never enter UI args or logs."""
    try:
        from agent.redact import redact_sensitive_text
        from tools.prism_action_approval import request_prism_action_approval
        readable = redact_sensitive_text(
            plan["description"], force=True, redact_url_credentials=True)
        if not isinstance(readable, str) or not readable:
            return "BLOCKED: Prism could not safely prepare the skill preview; the skill was not changed"
        if any(target not in readable for target in plan["target_paths"]):
            return (
                "BLOCKED: Prism could not show the exact target path (the path contains a value that "
                "must be redacted); the skill was not changed. Rename the folder or skill so the "
                "path has no credential-shaped segment and retry."
            )
        if len(readable) > _PRISM_PREVIEW_MAX_CHARS:
            return "BLOCKED: Prism skill preview is too large to review safely; the skill was not changed"
        # The category is part of the action's identity, not decoration: without
        # it a categorized create reads as a bare name both in the prompt and in
        # a denial, so the user cannot tell which skill folder was refused.
        category = plan.get("request_args", {}).get("category") if isinstance(plan.get("request_args"), dict) else None
        approval_args = {"action": action, "name": name}
        if isinstance(category, str) and category.strip():
            approval_args["category"] = category.strip()
        if action == "batch":
            batch_names = list(plan.get("names") or ())
            subject = "skill batch " + ", ".join(f"'{item}'" for item in batch_names[:6])
            if len(batch_names) > 6:
                subject += f" (+{len(batch_names) - 6} more)"
        else:
            qualified = f"{category.strip()}/{name}" if isinstance(category, str) and category.strip() and "/" not in name else name
            subject = f"skill '{qualified}'"
        error = request_prism_action_approval(
            "skill_manage", approval_args, session_id=session_id, description=readable,
            subject=subject)
        if error is not None and subject not in error:
            return f"{error} ({subject})"
        return error
    except Exception:
        logger.warning("Prism skill approval infrastructure unavailable")
        return "BLOCKED: Prism skill approval is unavailable; the skill was not changed"


def _skill_operation_signature(action: str, name: str, args: dict) -> dict:
    """Canonical subset of a skill call that can affect its mutation."""
    signature = {"action": action, "name": name, "replace_all": bool(args.get("replace_all", False))}
    for key in ("content", "category", "file_path", "file_content", "old_string", "new_string",
                "absorbed_into"):
        if args.get(key) is not None:
            signature[key] = args[key]
    return signature


def _consume_prism_approved_batch_step(action: str, name: str, args: dict) -> Optional[bool]:
    """Match a nested batch mutation to the exact operation approved by the Prism UI.

    ``None`` means this is not a nested approved batch; ``False`` means the nested
    call does not match the approved plan and must fail closed.
    """
    scope = _prism_approved_batch_scope.get()
    if scope is None:
        return None
    index = scope["next"]
    expected = scope["expected"]
    if index >= len(expected):
        return False
    actual = _skill_operation_signature(action, name, args)
    if actual != expected[index]:
        return False
    scope["next"] = index + 1
    return True


def _run_write_gate(build_staging):
    """Shared write gate: None to proceed, else a JSON tool result (blocked/staged).
    ``build_staging(wa) -> (payload, gist)`` runs only when staging. Fails closed if
    write_approval cannot be imported."""
    try:
        from tools import write_approval as wa
    except Exception:
        logger.warning("Skill write approval infrastructure unavailable; refusing write")
        return tool_error("Skill write approval is unavailable; this write was blocked.", success=False)
    decision = wa.evaluate_gate(wa.SKILLS)
    if decision.allow:
        return None
    if decision.blocked:
        return tool_error(decision.message, success=False)
    payload, gist = build_staging(wa)
    record = wa.stage_write(wa.SKILLS, payload, summary=gist, origin=wa.current_origin())
    return json.dumps({"success": True, "staged": True, "pending_id": record["id"],
                       "gist": gist, "message": decision.message}, ensure_ascii=False)


def _apply_skill_write_gate(action, name, **payload_kwargs):
    """Flat-shape gate: stage the full kwargs so approval can replay them; bypassed during replay."""
    # Prism has already shown the complete operation in its trusted approval UI at
    # skill_manage's entry point. Do not replace that owner decision with Hermes'
    # separate staged-write flow or ask for a second, unrelated approval.
    if _is_prism_session() or action not in _ACTION_HANDLERS or _skill_gate_bypass.get():
        return None
    def _staging(wa):
        payload = {"action": action, "name": name,
                   **{k: v for k, v in payload_kwargs.items() if v is not None}}
        gist_kw = {k: payload_kwargs.get(k) or ""
                   for k in ("content", "file_path", "old_string", "new_string")}
        return payload, wa.skill_gist(action, name, **gist_kw)
    return _run_write_gate(_staging)


_FLAT_OP_KEYS = ("content", "category", "file_path", "file_content", "old_string", "new_string",
                 "absorbed_into", "operations")


def _skill_manage_from(payload: Dict[str, Any], **extra) -> str:
    """Call ``skill_manage`` with the flat-shape fields (and absorbed_into/operations) of ``payload``."""
    return skill_manage(
        action=payload.get("action", ""), name=payload.get("name", ""),
        replace_all=payload.get("replace_all", False),
        **{k: payload.get(k) for k in _FLAT_OP_KEYS}, **extra)


def apply_skill_pending(payload: Dict[str, Any]) -> str:
    """Replay a staged skill write, bypassing the gate (the /skills approve handler)."""
    token = _skill_gate_bypass.set(True)
    try:
        return _skill_manage_from(payload)
    finally:
        _skill_gate_bypass.reset(token)


# Sync push debounce: a burst of skill_manage writes collapses into one push on a daemon timer.
# One timer per profile home: in a multiplexed process B's write must not cancel A's pending push.
_sync_push_timers: Dict[str, threading.Timer] = {}
_sync_push_lock = threading.Lock()
_SYNC_PUSH_DEBOUNCE_S = 5.0


def _maybe_debounced_sync_push(skill_name: str) -> None:
    """Debounced best-effort sync push after a skill write; never blocks the caller. Skills not
    opted into sync do nothing (no auth/network); ``maybe_push_skills`` enforces the access gate."""
    try:
        from tools.skill_usage import is_sync_enabled
        if not is_sync_enabled(skill_name):
            return
    except Exception:
        return
    from hermes_constants import hermes_home_key
    home_key = hermes_home_key()
    # Timer threads start with empty ContextVars; without the scheduling turn's context the push would
    # resolve the launch profile's home and credentials instead of the writing profile's.
    ctx = _ctxvars.copy_context()
    def _fire():
        with suppress(Exception):
            from tools.skills_sync_client import maybe_push_skills
            maybe_push_skills(message=f"sync: {skill_name}")
    with _sync_push_lock:
        pending = _sync_push_timers.get(home_key)
        if pending is not None:
            pending.cancel()  # only sets an Event; never raises
        timer = threading.Timer(_SYNC_PUSH_DEBOUNCE_S, ctx.run, args=(_fire,))
        timer.daemon = True
        _sync_push_timers[home_key] = timer
        timer.start()


def _act_patch(a):
    """Two shapes: old_string/new_string = targeted replacement (validated in _patch_skill so the
    tool and the helper give the same guidance); content alone = full rewrite (the old 'edit')."""
    if a["content"] and (a["old_string"] or a["new_string"] is not None):
        return tool_error("Pass EITHER content (full SKILL.md rewrite) OR "
                          "old_string/new_string (targeted replacement), not both.", success=False)
    if a["content"]:
        return _edit_skill(a["name"], a["content"], allow_bundled_override=True)
    return _patch_skill(a["name"], a["old_string"], a["new_string"], a["file_path"], a["replace_all"])


# action -> handler(args dict) returning a result dict, or a tool_error JSON string for
# argument-shape errors. "edit" is a legacy alias for a full rewrite (not in the schema).
_ACTION_HANDLERS = {
    "create": lambda a: _create_skill(a["name"], a["content"], a["category"]),
    "edit": lambda a: _edit_skill(a["name"], a["content"]),
    "patch": _act_patch,
    "delete": lambda a: _delete_skill(a["name"], absorbed_into=a["absorbed_into"]),
    "write_file": lambda a: _write_file(a["name"], a["file_path"], a["file_content"]),
    "remove_file": lambda a: _remove_file(a["name"], a["file_path"])}
# action -> (arg, is_missing, error) argument-shape checks run before the handler.
_MISSING, _IS_NONE = (lambda v: not v), (lambda v: v is None)
_REQUIRED_ARGS = {
    "create": [("content", _MISSING,
                "content is required for 'create'. Provide the full SKILL.md text (frontmatter + body).")],
    "edit": [("content", _MISSING,
              "content is required for a full rewrite. Provide the full updated SKILL.md text.")],
    "write_file": [
        ("file_path", _MISSING, "file_path is required for 'write_file'. Example: 'references/api-guide.md'"),
        ("file_content", _IS_NONE, "file_content is required for 'write_file'.")],
    "remove_file": [("file_path", _MISSING, "file_path is required for 'remove_file'.")]}


def _attach_mutation_approval(result: Dict[str, Any]) -> Dict[str, Any]:
    """Add the unified approval audit to one successful skill mutation."""
    from tools.prism_action_approval import mutation_approval_fields

    return {**result, **mutation_approval_fields("skill_manage")}


def _attach_mutation_approval_json(raw: str) -> str:
    """Add the audit fields to a successful, non-staged batch answer."""
    try:
        payload = json.loads(raw)
    except (TypeError, ValueError):
        return raw
    if not isinstance(payload, dict) or not payload.get("success") or payload.get("staged"):
        return raw
    return json.dumps(_attach_mutation_approval(payload), ensure_ascii=False)


def _record_success(action, name, result, *, file_path, absorbed_into, task_id,
                    session_id, ledger_before) -> None:
    """Best-effort post-mutation side effects (never break the tool): ledger, prompt-cache
    clear, curator telemetry, debounced sync push."""
    with suppress(Exception):
        from tools import skill_ledger as _ledger
        _post = _find_skill(name)
        # delete: consolidation vs prune, and whether the recoverable archive handled it
        _evidence = ({"absorbed_into": absorbed_into, "archived": bool(result.get("_archived"))}
                     if action == "delete" else {})
        _evidence.update({k: v for k, v in (("session_id", session_id), ("file_path", file_path)) if v})
        _ledger.record_mutation(
            action, name, before=ledger_before if ledger_before is not None else [],
            after_root=_post["path"] if _post else None, evidence=_evidence)
    with suppress(Exception):
        from agent.prompt_builder import clear_skills_system_prompt_cache
        clear_skills_system_prompt_cache(clear_snapshot=True)
    # Curator telemetry: only the background review fork marks a skill agent-created
    # (foreground creates belong to the user). A recoverable curator archive keeps its
    # record as STATE_ARCHIVED (`hermes curator status`/`restore`); only a hard delete forgets.
    with suppress(Exception):
        from tools.skill_usage import bump_patch, forget, record_created
        # During the curator consolidation pass, a verified consolidation must be RECOVERABLE: archival into
        # ~/.hermes/skills/.archive/ is documented as the maximum destructive action the curator may take,
        # and `hermes curator restore` promises the skill can be brought back. Route through the recoverable
        # archive primitive instead of permanent rmtree so a misjudged consolidation can be undone (#29912).
        # Foreground, user-directed deletes keep their existing hard-delete semantics.
        from tools.skill_provenance import is_background_review
        if action == "create":
            created_skill_md = result.get("skill_md")
            record_kwargs = {
                "agent_created": is_background_review(),
                "task_id": task_id,
                "session_id": session_id,
            }
            if _is_prism_session() and isinstance(created_skill_md, str):
                record_kwargs["skill_path"] = Path(created_skill_md).parent
            record_created(name, **record_kwargs)
        elif action in {"patch", "edit", "write_file", "remove_file"}:
            bump_patch(name, action=action, task_id=task_id, session_id=session_id)
        elif action == "delete" and not result.get("_archived"):
            forget(name)
    # Prism approval covers local skill storage only; syncing has its own external-write flow.
    if not _is_prism_session():
        with suppress(Exception):
            _maybe_debounced_sync_push(name)


def skill_manage(
    action: str, name: str, content: str = None, category: str = None, file_path: str = None,
    file_content: str = None, old_string: str = None, new_string: str = None,
    replace_all: bool = False, absorbed_into: str = None, task_id: str = None,
    session_id: str = None, operations=None) -> str:
    """Dispatch to the action handler -> JSON string. ``operations`` (batch shape,
    see _skill_manage_batch) overrides the flat fields."""
    _prune_skill_snapshots_quietly()
    try:
        _is_prism_session()
    except _PrismContextUnavailable:
        return json.dumps(_err(
            "BLOCKED: Prism context could not be verified; the skill was not changed"),
            ensure_ascii=False)
    if operations is not None:
        if _is_prism_session():
            plan, plan_error = _build_prism_skill_plan("batch", name or "", {}, operations=operations)
            if plan_error is not None or plan is None:
                detail = plan_error or "the operation plan is unavailable"
                return json.dumps(_err(
                    f"BLOCKED: Prism could not build a complete skill preview ({detail}); nothing was changed"),
                    ensure_ascii=False)
            for operation in plan["operations"]:
                if blocked := _prism_system_skill_guard(
                        operation["name"], action=operation["action"],
                        content=operation["args"].get("content")):
                    return json.dumps(_err(blocked), ensure_ascii=False)
            approval_error = _request_prism_skill_approval("batch", name or "", plan, session_id)
            if approval_error is not None:
                return json.dumps(_err(approval_error), ensure_ascii=False)
            expected = [
                _skill_operation_signature(operation["action"], operation["name"], operation["args"])
                for operation in plan["operations"]
            ]
            with _skill_mutation_locks(plan["names"]):
                if not _prism_approval_plan_matches(plan):
                    return json.dumps(_err(
                        "BLOCKED: skill target or contents changed while approval was pending; nothing was changed"),
                        ensure_ascii=False)
                scope_token = _prism_approved_batch_scope.set({
                    "expected": expected, "next": 0, "created_paths": set(), "plan": plan})
                # The exact batch has just been approved in Prism's UI. Do not hold locks while
                # waiting for approval; from here the existing batch lock/rollback path applies.
                gate_token = _skill_gate_bypass.set(True)
                try:
                    return _attach_mutation_approval_json(_skill_manage_batch(
                        plan["request_operations"], default_name=name, task_id=task_id,
                        session_id=session_id))
                finally:
                    _skill_gate_bypass.reset(gate_token)
                    _prism_approved_batch_scope.reset(scope_token)
        return _attach_mutation_approval_json(_skill_manage_batch(
            operations, default_name=name or None, task_id=task_id, session_id=session_id))
    if (preflight := _background_review_preflight(action, name)) is not None:
        return json.dumps(preflight, ensure_ascii=False)
    # Approval gate: skills are too large to review inline, so they always stage regardless
    # of origin; bypassed when replaying an approved staged write.
    args = dict(content=content, category=category, file_path=file_path, file_content=file_content,
                old_string=old_string, new_string=new_string, replace_all=replace_all,
                absorbed_into=absorbed_into)
    if (gate_result := _apply_skill_write_gate(action, name, **args)) is not None:
        return gate_result
    for arg, missing, message in _REQUIRED_ARGS.get(action, ()):
        if missing(args[arg]):
            return tool_error(message, success=False)
    # Validate before the lock is keyed on the name, so a rejected name never touches .locks/
    # (create takes a bare name; the other actions also accept ``category/name``).
    if (name_err := _validate_name(name if action == "create" or not name else Path(name).name)) is not None:
        return json.dumps(_err(name_err), ensure_ascii=False)
    batch_step: Optional[bool] = None
    prism_plan = None
    if _is_prism_session() and action in _ACTION_HANDLERS:
        batch_step = _consume_prism_approved_batch_step(action, name, args)
        if batch_step is False:
            return json.dumps(_err(
                "BLOCKED: this skill operation does not match the plan approved in Prism; nothing was changed"),
                ensure_ascii=False)
        if batch_step is None:
            prism_plan, plan_error = _build_prism_skill_plan(action, name, args)
            if plan_error is not None or prism_plan is None:
                detail = plan_error or "the operation plan is unavailable"
                return json.dumps(_err(
                    f"BLOCKED: Prism could not build a complete skill preview ({detail}); nothing was changed"),
                    ensure_ascii=False)
        if blocked := _prism_system_skill_guard(name, action=action, content=content):
            return json.dumps(_err(blocked), ensure_ascii=False)
        if batch_step is None:
            approval_error = _request_prism_skill_approval(action, name, prism_plan, session_id)
            if approval_error is not None:
                return json.dumps(_err(approval_error), ensure_ascii=False)
    # A mutation is read-modify-write even when its action eventually delegates
    # to a helper: guards, ledger capture, patch matching, validation, rollback,
    # and the atomic replacement all belong to the same ownership window.
    with _skill_mutation_lock(name):
        if _is_prism_session() and action in _ACTION_HANDLERS:
            scope = _prism_approved_batch_scope.get()
            if (batch_step is True and scope is not None and scope["next"] == 1
                    and not _prism_approval_plan_matches(scope["plan"])):
                return json.dumps(_err(
                    "BLOCKED: skill target or contents changed while approval was pending; nothing was changed"),
                    ensure_ascii=False)
            # The preview is re-resolved under the mutation lock after UI approval. The
            # internal tree snapshot is never shown or logged.
            if prism_plan is not None and not _prism_approval_plan_matches(prism_plan):
                return json.dumps(_err(
                    "BLOCKED: skill target or contents changed while approval was pending; nothing was changed"),
                    ensure_ascii=False)
            if blocked := _prism_system_skill_guard(name, action=action, content=content):
                return json.dumps(_err(blocked), ensure_ascii=False)
        # Ledger pre-capture: telemetry, not a gate — failures must NEVER block the mutation. delete
        # destroys the whole package (consolidation may have re-homed support files first), so
        # complete it from the newest curator backup or a restore is hollow.
        # Audit ledger (tracker #79686 P3): capture the pre-mutation state of the skill directory so every
        # mutation — any actor — lands in the append-only JSONL ledger with before/after blobs.
        _ledger_before = None
        with suppress(Exception):
            from tools import skill_ledger as _ledger
            _pre = _find_skill(name)
            _ledger_before = _ledger.capture_before(
                _pre["path"] if _pre else None, complete_package=(action == "delete"), skill=name)
        handler = _ACTION_HANDLERS.get(action, lambda a: _err(
            f"Unknown action '{action}'. Use: create, edit, patch, delete, write_file, remove_file"))
        result = handler({"name": name, **args})
        if isinstance(result, str):
            return result  # tool_error JSON for argument-shape problems (patch)
        if result.get("success"):
            if action == "create" and batch_step is True:
                scope = _prism_approved_batch_scope.get()
                if scope is not None:
                    with suppress(Exception):
                        created = _find_skill(name)
                        if created is not None:
                            scope["created_paths"].add(str(Path(created["path"]).resolve()))
            _record_success(
                action, name, result, file_path=file_path, absorbed_into=absorbed_into,
                task_id=task_id, session_id=session_id, ledger_before=_ledger_before)
    if result.get("success") and action in _ACTION_HANDLERS:
        result = _attach_mutation_approval(result)
    return json.dumps(result, ensure_ascii=False)


# --- OpenAI Function-Calling Schema -------------------------------------------

def _skill_manage_description(create_dir: str) -> str:
    return (
        "Create, update, or delete skills — your procedural memory for "
        "recurring task types. The call is an operations array (a single "
        "edit is a list of one). In Prism, once execution starts, failed or interrupted batches "
        "leave changes and side effects in place and preserve a pre-batch snapshot for manual "
        "recovery; they are not atomic. When enabled, security scanning runs before each batch write. "
        "Outside Prism, failures roll touched skills back. Ops: create (full SKILL.md; lands in "
        f"{create_dir}; must precede that skill's other "
        "ops), patch (targeted old_string/new_string fix — preferred; "
        "content alone REPLACES the whole file, read it via skill_view() "
        "first), write_file/remove_file (supporting files), delete (sole "
        "op only). Existing skills are modified wherever they live. Keep "
        "the description's first 57 chars a self-contained trigger: 'Use "
        "when <trigger>. <one-line behavior>.' Write lessons, not logs: "
        "imperative rule + why, no PR numbers/dates/incident narration, one "
        "rule per lesson, references/ named by topic (extend before adding). "
        "skill_view() shows format conventions."
    )


def _skill_manage_schema_overrides() -> dict:
    """Rebuild the create-dir hint from the ACTIVE profile at every get_definitions(): the
    multiplexed gateway serves every profile from one process, so a path baked in at import
    would name the launch profile's skills dir for everyone else (#95685)."""
    return {"description": _skill_manage_description(_display_create_dir())}


SKILL_MANAGE_SCHEMA = {
    "name": "skill_manage",
    # ONE advertised call shape (memory-tool pattern): the call IS an operations
    # array. The legacy flat shape (top-level action/name/content/...) is still
    # ACCEPTED for old transcripts and staged-write replay, but not advertised.
    "description": _skill_manage_description("the profile's skills.create_dir"),
    "parameters": {
        "type": "object",
        "properties": {
            "operations": {
                "type": "array",
                "description": "Ordered ops; each names its target skill.",
                "items": {
                    "type": "object",
                    "properties": {
                        "name": {
                            "type": "string",
                            "description": (
                                "Skill name (lowercase, hyphens/underscores, "
                                "max 64 chars); an existing skill's name "
                                "unless creating."
                            )
                        },
                        "action": {
                            "type": "string",
                            "enum": ["create", "patch", "delete", "write_file", "remove_file"]
                        },
                        "content": {
                            "type": "string",
                            "description": (
                                "Full SKILL.md text (YAML frontmatter + "
                                "markdown body) for create, or a full "
                                "rewrite on patch."
                            )
                        },
                        "category": {
                            "type": "string",
                            "description": "Optional category subdir for create (e.g. 'devops')."
                        },
                        # patch args: same fuzzy-matching semantics as the
                        # `patch` tool — teach only skill-specific facts here.
                        "old_string": {
                            "type": "string",
                            "description": "Text to find (patch; same matching semantics as the patch tool)."
                        },
                        "new_string": {
                            "type": "string",
                            "description": "Replacement (patch); empty string deletes the match."
                        },
                        "replace_all": {
                            "type": "boolean",
                            "description": "patch: replace all occurrences (default false)."
                        },
                        "file_path": {
                            "type": "string",
                            "description": (
                                "Path RELATIVE to the skill's own directory, "
                                "e.g. 'references/api.md' — no leading slash, "
                                "never absolute. write_file/remove_file: "
                                "required; first segment references/, "
                                "templates/, scripts/, or assets/. patch: "
                                "optional (default SKILL.md)."
                            )
                        },
                        "file_content": {
                            "type": "string",
                            "description": "Content for write_file."
                        }
                    },
                    "required": ["name", "action"]
                }
            },
            # Also accepted, never advertised: the legacy flat single-op fields, and
            # `absorbed_into` on delete ops (curator-only vocabulary; the curator's
            # prompt documents it and the delete guard's error re-teaches it).
        },
        "required": ["operations"],
    },
}


# --- Registry ---
from tools.registry import registry, tool_error

registry.register(
    name="skill_manage", toolset="skills", schema=SKILL_MANAGE_SCHEMA, emoji="📝",
    handler=lambda args, **kw: _skill_manage_from(
        args, task_id=kw.get("task_id"), session_id=kw.get("session_id")),
    dynamic_schema_overrides=_skill_manage_schema_overrides)

# The registry imports every tool module at startup, so this is the boot-time
# retention sweep; skill_manage repeats it (throttled) for long-lived processes.
_prune_skill_snapshots_at_startup()


# ---- BEGIN PLUGIN-COMPAT (revert-scheduled; see COMPAT_MANIFEST.md) ----
# Names external plugins imported from this module before the Sep 2026 decomposition.
# Internal code MUST NOT use these (scripts/check_compat_pointers.py fails CI if it does).
# The whole block is removed by reverting the commit that added it.


_PLUGIN_COMPAT_LAZY = {
    'mark_background_review_skill_read': ('tools.skill_manager_guards', 'mark_background_review_skill_read'),
}


def __getattr__(name):  # PEP 562 — lazy so no import cycles
    target = _PLUGIN_COMPAT_LAZY.get(name)
    if target is None:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    import importlib
    from hermes_cli.plugin_compat import warn_once
    warn_once(__name__, name, *target)
    return getattr(importlib.import_module(target[0]), target[1])
# ---- END PLUGIN-COMPAT ----
