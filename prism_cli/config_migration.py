"""Bring a stale private-beta ``config.yaml`` onto the route the bundle actually uses.

The private-beta seed used to be the public default (``openai-codex`` / ``gpt-6-luna``),
but that provider is not enabled in the beta bundle. Core booted on the stale route, the
app saw an empty model catalog for the saved provider and restarted once. Existing runtime
homes keep the old file because seeding only happens when the file is missing.

The migration is deliberately narrow: it rewrites exactly the retired default route and
leaves every other key, comment, and user-customised route untouched.
"""

from __future__ import annotations

import os
import re
from pathlib import Path
from typing import Mapping, Optional

TARGET_PROVIDER = "commandcode"
TARGET_MODEL = "deepseek/deepseek-v4.1-flash"
TARGET_API_MODE = "chat_completions"

RETIRED_PROVIDER = "openai-codex"
RETIRED_MODELS = frozenset({"gpt-6-luna", "gpt-5.6-luna"})

_MODEL_HEADER_RE = re.compile(r"^model:\s*(?:#.*)?$")
_MODEL_KEY_RE = re.compile(r"^(?P<indent>[ \t]+)(?P<key>provider|default|api_mode):(?P<rest>.*)$")

PRISM_CHAT_MEMORY_PROVIDER = "prism-chat-memory"

_MEMORY_HEADER_RE = re.compile(r"^memory:\s*(?:#.*)?$")
_MEMORY_ANY_RE = re.compile(r"^memory\s*:")
_MEMORY_KEY_RE = re.compile(r"^(?P<indent>[ \t]+)(?P<key>provider):(?P<value>.*)$")


def _replace_route(text: str) -> str:
    """Line-oriented rewrite of the ``model:`` block; preserves comments and key order."""
    lines = text.splitlines()
    in_model = False
    api_mode_seen = False
    default_index: Optional[int] = None
    for index, line in enumerate(lines):
        if not in_model:
            if _MODEL_HEADER_RE.match(line):
                in_model = True
            continue
        if line and not line.startswith((" ", "\t")):
            break  # next top-level key
        match = _MODEL_KEY_RE.match(line)
        if not match:
            continue
        indent, key = match.group("indent"), match.group("key")
        if key == "provider":
            lines[index] = f"{indent}provider: {TARGET_PROVIDER}"
        elif key == "default":
            lines[index] = f"{indent}default: {TARGET_MODEL}"
            default_index = index
        elif key == "api_mode":
            lines[index] = f"{indent}api_mode: {TARGET_API_MODE}"
            api_mode_seen = True
    if in_model and not api_mode_seen and default_index is not None:
        indent = _MODEL_KEY_RE.match(lines[default_index]).group("indent")  # type: ignore[union-attr]
        lines.insert(default_index + 1, f"{indent}api_mode: {TARGET_API_MODE}")
    return "\n".join(lines) + ("\n" if text.endswith("\n") or text else "")


def migrate_legacy_model_route(
    config_path: str | os.PathLike[str],
    *,
    environ: Optional[Mapping[str, str]] = None,
) -> bool:
    """Rewrite the retired beta route in *config_path*; return True when the file changed.

    No-op outside a private-beta runtime (``PRISM_PRIVATE_BETA_BUILD=1``), when the file is
    absent/unreadable, when the route is not exactly the retired default, or when a user has
    picked a different provider/model.
    """
    source = os.environ if environ is None else environ
    if (source.get("PRISM_PRIVATE_BETA_BUILD") or "").strip() != "1":
        return False
    path = Path(config_path).expanduser()
    try:
        text = path.read_text(encoding="utf-8")
    except OSError:
        return False

    import yaml

    try:
        payload = yaml.safe_load(text)
    except yaml.YAMLError:
        return False
    model = payload.get("model") if isinstance(payload, dict) else None
    if not isinstance(model, dict):
        return False
    provider = str(model.get("provider") or "").strip()
    selected = str(model.get("default") or "").strip()
    if provider != RETIRED_PROVIDER or selected not in RETIRED_MODELS:
        return False

    updated = _replace_route(text)
    if updated == text:
        return False
    temporary = path.with_name(f".{path.name}.migrate-{os.getpid()}")
    temporary.write_text(updated, encoding="utf-8")
    os.replace(temporary, path)
    return True


def _rewrite_memory_provider(text: str) -> Optional[str]:
    """Line-oriented insert of ``memory.provider``; keeps comments and other keys.

    Returns ``None`` when the ``memory:`` block is written in a form this editor does
    not understand (inline mapping, unusual indentation), so the caller can fall back
    to a YAML round-trip.
    """
    lines = text.splitlines()
    header_index: Optional[int] = None
    for index, line in enumerate(lines):
        if _MEMORY_HEADER_RE.match(line):
            header_index = index
            break
    if header_index is None:
        if any(_MEMORY_ANY_RE.match(line) for line in lines):
            return None
        prefix = text if not text or text.endswith("\n") else text + "\n"
        return f"{prefix}memory:\n  provider: {PRISM_CHAT_MEMORY_PROVIDER}\n"

    child_indent: Optional[str] = None
    provider_index: Optional[int] = None
    for index in range(header_index + 1, len(lines)):
        line = lines[index]
        if not line.strip():
            continue
        indent = line[: len(line) - len(line.lstrip(" \t"))]
        if not indent:
            break  # next top-level key
        if child_indent is None:
            child_indent = indent
        if indent != child_indent or line.lstrip().startswith("#"):
            continue
        match = _MEMORY_KEY_RE.match(line)
        if match:
            provider_index = index
            break

    if provider_index is not None:
        line = lines[provider_index]
        match = _MEMORY_KEY_RE.match(line)
        value = match.group("value") if match else ""
        indent = match.group("indent") if match else (child_indent or "  ")
        comment = ""
        hash_index = value.find("#")
        if hash_index >= 0:
            comment = "  " + value[hash_index:].strip()
        lines[provider_index] = f"{indent}provider: {PRISM_CHAT_MEMORY_PROVIDER}{comment}"
    else:
        lines.insert(header_index + 1, f"{child_indent or '  '}provider: {PRISM_CHAT_MEMORY_PROVIDER}")
    return "\n".join(lines) + ("\n" if text.endswith("\n") or not text else "")


def enable_prism_chat_memory(config_path: str | os.PathLike[str]) -> bool:
    """Fill an empty ``memory.provider`` with ``prism-chat-memory``.

    Returns True only when the file was rewritten. A provider the user already chose
    (``honcho``, ``mem0``, ...) is never replaced, and a missing or malformed config is
    left untouched instead of raising: this runs on every Core start.
    """
    path = Path(config_path).expanduser()
    try:
        text = path.read_text(encoding="utf-8")
    except OSError:
        return False

    import yaml

    try:
        payload = yaml.safe_load(text)
    except yaml.YAMLError:
        return False
    if payload is None:
        payload = {}
    if not isinstance(payload, dict):
        return False
    memory = payload.get("memory")
    if memory is None:
        memory = {}
    if not isinstance(memory, dict):
        return False
    if str(memory.get("provider") or "").strip():
        return False
    memory["provider"] = PRISM_CHAT_MEMORY_PROVIDER
    payload["memory"] = memory

    updated = _rewrite_memory_provider(text)
    if updated is not None:
        try:
            check = yaml.safe_load(updated)
        except yaml.YAMLError:
            check = None
        if not (
            isinstance(check, dict)
            and isinstance(check.get("memory"), dict)
            and check["memory"].get("provider") == PRISM_CHAT_MEMORY_PROVIDER
        ):
            updated = None
    if updated is None:
        updated = yaml.safe_dump(
            payload, sort_keys=False, allow_unicode=True, default_flow_style=False
        )
    if updated == text:
        return False

    temporary = path.with_name(f".{path.name}.memory-{os.getpid()}")
    try:
        temporary.write_text(updated, encoding="utf-8")
        os.replace(temporary, path)
    except OSError:
        try:
            temporary.unlink()
        except OSError:
            pass
        return False
    return True


__all__ = [
    "PRISM_CHAT_MEMORY_PROVIDER",
    "RETIRED_MODELS",
    "RETIRED_PROVIDER",
    "TARGET_API_MODE",
    "TARGET_MODEL",
    "TARGET_PROVIDER",
    "enable_prism_chat_memory",
    "migrate_legacy_model_route",
]
