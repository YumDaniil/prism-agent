"""Multi-op batch path for ``skill_manage``. Origin state
(``skill_manage``/``_find_skill``/``_skill_gate_bypass``) is reached lazily
through ``tools.skill_manager_tool`` so that module owns it."""

import hashlib
import json
import logging
import os
import posixpath
import shutil
import stat
import tempfile
from pathlib import Path
from urllib.parse import quote

logger = logging.getLogger("tools.skill_manager_tool")

_BATCH_OP_ACTIONS = {"create", "patch", "write_file", "remove_file"}
_BATCH_MAX_OPS = 20


def _validate_batch_ops(operations, default_name, tool_error):
    """Shape checks with no side effects. Returns (names, None) or (None, error_json)."""
    from tools.skill_manager_guards import _background_review_preflight
    def fail(i, msg):
        return None, tool_error(f"operations[{i}]{msg}", success=False)
    names = []
    for i, op in enumerate(operations):
        if not isinstance(op, dict) or not op.get("action"):
            return fail(i, " needs an 'action'.")
        act = op["action"]
        if act not in _BATCH_OP_ACTIONS:
            return fail(i, f": unknown action '{act}'. Batchable: "
                           f"{', '.join(sorted(_BATCH_OP_ACTIONS))}; delete must be sole.")
        nm = op.get("name") or default_name
        if not nm:
            return fail(i, " needs a 'name' (the skill it targets).")
        names.append(nm)
        if act == "create" and nm in names[:-1]:
            return fail(i, f": create for '{nm}' must precede that skill's other ops.")
        if (preflight := _background_review_preflight(act, nm)) is not None:
            return None, json.dumps(preflight, ensure_ascii=False)
    # Clobber guard: a DESTRUCTIVE op (create/write_file/remove_file/full rewrite) on
    # a file an earlier op touched would SILENTLY discard its work — reject it.
    # Additive patches are always legal. Paths are normalized against spelling variants.
    touched_files = set()
    for i, op in enumerate(operations):
        act, nm = op["action"], names[i]
        # create and full-rewrite patch (content) always hit SKILL.md.
        full_rewrite = act == "patch" and bool(op.get("content"))
        fp = (op.get("file_path") or "").strip()
        target = ("SKILL.md" if (act == "create" or full_rewrite or not fp)
                  else posixpath.normpath(fp.lstrip("/")))
        key = (nm, target)
        if (act in ("create", "write_file", "remove_file") or full_rewrite) and key in touched_files:
            return fail(i, f": {act} on '{target}' of skill '{nm}' — an earlier op in this "
                           f"batch already touched that file, and this op would silently discard its work. "
                           f"One destructive op (write_file/remove_file/full rewrite) per file per batch; put "
                           f"it first, or fold the change in. Patch chains are fine.")
        touched_files.add(key)
    return names, None


def _snapshot_stat_fields(st):
    """Filesystem fields used to detect snapshot replacement or mutation."""
    return {
        "dev": st.st_dev,
        "ino": st.st_ino,
        "mode": st.st_mode,
        "uid": st.st_uid,
        "gid": st.st_gid,
        "size": st.st_size,
        "mtime_ns": st.st_mtime_ns,
        "ctime_ns": st.st_ctime_ns,
        "birthtime_ns": getattr(st, "st_birthtime_ns", None),
        "flags": getattr(st, "st_flags", 0),
    }


def _snapshot_tree_state(root):
    """Read a non-following inventory of a tree, including file-content digests."""
    root = Path(root)
    state = {}

    def visit(path, relative):
        before = path.lstat()
        fields = _snapshot_stat_fields(before)
        if stat.S_ISLNK(before.st_mode):
            payload = os.readlink(path)
            if _snapshot_stat_fields(path.lstat()) != fields:
                raise OSError("snapshot symlink changed while checking")
            kind = "symlink"
        elif stat.S_ISDIR(before.st_mode):
            kind = "directory"
            payload = None
        elif stat.S_ISREG(before.st_mode):
            kind = "file"
            fd = os.open(path, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0))
            try:
                if _snapshot_stat_fields(os.fstat(fd)) != fields:
                    raise OSError("snapshot file changed while opening")
                digest = hashlib.sha256()
                while True:
                    block = os.read(fd, 1024 * 1024)
                    if not block:
                        break
                    digest.update(block)
                if (_snapshot_stat_fields(os.fstat(fd)) != fields
                        or _snapshot_stat_fields(path.lstat()) != fields):
                    raise OSError("snapshot file changed while checking")
                payload = digest.hexdigest()
            finally:
                os.close(fd)
        else:
            raise OSError("snapshot contains an unsupported filesystem entry")

        state[relative] = {"kind": kind, **fields, "payload": payload}
        if kind == "directory":
            for child in sorted(path.iterdir(), key=lambda item: item.name):
                visit(child, relative / child.name)
            if _snapshot_stat_fields(path.lstat()) != fields:
                raise OSError("snapshot directory changed while checking")

    visit(root, Path("."))
    return state


def _snapshot_copy_signature(state):
    """Compare source and copy contents while ignoring expected inode/time changes."""
    return {
        relative: (
            node["kind"], stat.S_IFMT(node["mode"]), stat.S_IMODE(node["mode"]),
            node["size"] if node["kind"] == "file" else None, node["payload"],
        )
        for relative, node in state.items()
    }


def _snapshot_skills(names, snap_root, find_skill, create_targets=None):
    """Copy every touched skill aside. Returns (snapshots, None) or (None, error_text)."""
    snapshots = {}  # name -> (pre_dir, snapshot_dir, original directory identity, exact copied-tree state)
    for nm in dict.fromkeys(names):  # ordered unique
        pre = find_skill(nm)
        pre_dir = Path(pre["path"]) if pre else None
        # A create target can already contain unrelated files without SKILL.md,
        # so lookup alone is not evidence that the directory did not exist.
        if pre_dir is None and create_targets and nm in create_targets:
            candidate = Path(create_targets[nm])
            if candidate.exists() or candidate.is_symlink():
                pre_dir = candidate
        if pre_dir is not None and (pre_dir.is_symlink() or not pre_dir.is_dir()):
            return None, f"Could not snapshot '{nm}' for atomic batch: invalid skill directory"
        snap = snap_root / quote(nm, safe="") if pre_dir is not None and pre_dir.is_dir() else None
        identity = None
        copied_state = None
        if snap is not None and pre_dir is not None:
            try:
                if pre_dir.is_symlink():
                    raise ValueError("skill directory is a symlink")
                source_before = _snapshot_tree_state(pre_dir)
                before_stat = pre_dir.stat()
                identity = (before_stat.st_dev, before_stat.st_ino)
                shutil.copytree(pre_dir, snap, symlinks=True)
                source_after = _snapshot_tree_state(pre_dir)
                copied_state = _snapshot_tree_state(snap)
                after_stat = pre_dir.stat()
                if (pre_dir.is_symlink()
                        or (after_stat.st_dev, after_stat.st_ino) != identity
                        or source_before != source_after
                        or _snapshot_copy_signature(source_before)
                        != _snapshot_copy_signature(copied_state)):
                    raise ValueError("skill directory changed or copy was incomplete")
            except Exception as exc:  # noqa: BLE001 — no snapshot, no atomicity
                return None, f"Could not snapshot '{nm}' for atomic batch ({type(exc).__name__})"
        snapshots[nm] = (pre_dir, snap, identity, copied_state)
    return snapshots, None


def _restore_snapshot(pre_dir, snap, post_dir, identity) -> None:
    post_exists = post_dir is not None and post_dir.is_dir()
    if snap is None:
        if post_exists:  # Batch created this skill: remove the partial result.
            shutil.rmtree(post_dir)
        return
    # Preserve the directory inode: Prism provenance is bound to it. Never
    # transfer that provenance to a replacement, even one with the same name.
    if pre_dir.is_symlink() or not pre_dir.is_dir():
        raise OSError("original skill directory missing or replaced")
    stat = pre_dir.stat()
    if (stat.st_dev, stat.st_ino) != identity:
        raise OSError("original skill directory replaced")
    if post_dir is not None and post_dir != pre_dir:
        raise OSError("skill now resolves to a different directory")
    # First preserve the partially applied state too; failure to stage it leaves
    # the live directory untouched. Both copies remain on any rollback failure.
    broken = Path(tempfile.mkdtemp(prefix='.rollback-broken-', dir=snap.parent))
    shutil.copytree(pre_dir, broken, dirs_exist_ok=True, symlinks=True)
    stat = pre_dir.stat()
    if pre_dir.is_symlink() or (stat.st_dev, stat.st_ino) != identity:
        raise OSError("original skill directory replaced during rollback")

    # Reconcile rather than wiping the directory: unchanged files are not
    # ours to delete, and retaining them also retains their filesystem identity.
    def reconcile(source, target):
        for child in target.iterdir():
            saved = source / child.name
            if not saved.exists() and not saved.is_symlink():
                if child.is_dir() and not child.is_symlink():
                    shutil.rmtree(child)
                else:
                    child.unlink()
        for saved in source.iterdir():
            child = target / saved.name
            if saved.is_symlink():
                if child.is_symlink() and child.readlink() == saved.readlink():
                    continue
            elif saved.is_dir() and child.is_dir() and not child.is_symlink():
                reconcile(saved, child)
                shutil.copystat(saved, child, follow_symlinks=False)
                continue
            elif saved.is_file() and child.is_file() and not child.is_symlink():
                if saved.read_bytes() == child.read_bytes() and saved.stat().st_mode == child.stat().st_mode:
                    continue
            if child.is_dir() and not child.is_symlink():
                shutil.rmtree(child)
            elif child.exists() or child.is_symlink():
                child.unlink()
            if saved.is_symlink():
                child.symlink_to(saved.readlink())
            elif saved.is_dir():
                shutil.copytree(saved, child, symlinks=True)
            else:
                shutil.copy2(saved, child)

    try:
        reconcile(snap, pre_dir)
        shutil.copystat(snap, pre_dir, follow_symlinks=False)
    except BaseException:
        try:
            reconcile(broken, pre_dir)
        except BaseException:
            logger.warning('Could not restore partially applied state; copy kept at %s', broken)
        raise


def _check_unrelated_unchanged(snapshot, current, allowed):
    """Fail closed when rollback could overwrite changes outside batch targets."""
    def walk(saved, live, relative=Path()):
        names = {p.name for p in saved.iterdir()} | {p.name for p in live.iterdir()}
        for name in names:
            rel = relative / name
            if rel in allowed:
                if ((saved / name).is_dir() and not (saved / name).is_symlink()) or ((live / name).is_dir() and not (live / name).is_symlink()):
                    raise OSError('batch target is a directory')
                continue
            a, b = saved / name, live / name
            a_exists = a.exists() or a.is_symlink()
            b_exists = b.exists() or b.is_symlink()
            is_parent = any(rel in target.parents for target in allowed)
            if not a_exists or not b_exists:
                # A missing ancestor of an explicitly touched file can be created
                # or removed by that operation, but must contain no foreign items.
                existing = a if a_exists else b
                if is_parent and existing.is_dir() and not existing.is_symlink():
                    def check_children(folder, prefix):
                        for child in folder.iterdir():
                            child_rel = prefix / child.name
                            if child_rel in allowed:
                                continue
                            if any(child_rel in target.parents for target in allowed) and child.is_dir() and not child.is_symlink():
                                check_children(child, child_rel)
                            else:
                                raise OSError('unrelated path changed during batch')
                    check_children(existing, rel)
                    continue
                raise OSError('unrelated path changed during batch')
            if a.is_symlink() or b.is_symlink():
                if not (a.is_symlink() and b.is_symlink() and a.readlink() == b.readlink()):
                    raise OSError('unrelated path changed during batch')
            elif a.is_dir() and b.is_dir():
                walk(a, b, rel)
            elif not (a.is_file() and b.is_file() and a.read_bytes() == b.read_bytes()
                      and a.stat().st_mode == b.stat().st_mode):
                raise OSError('unrelated path changed during batch')
    walk(snapshot, current)


def _rollback(snapshots, find_skill, allowed_paths=None):
    """Restore every snapshot. Returns (note, failed)."""
    notes = []
    for nm, (pre_dir, snap, identity, _) in snapshots.items():
        try:
            post = find_skill(nm)
            if allowed_paths and nm in allowed_paths and snap is not None:
                if pre_dir.is_symlink() or not pre_dir.is_dir():
                    raise OSError('original skill directory missing or replaced')
                stat = pre_dir.stat()
                if (stat.st_dev, stat.st_ino) != identity:
                    raise OSError('original skill directory replaced')
                _check_unrelated_unchanged(snap, pre_dir, allowed_paths[nm])
            _restore_snapshot(pre_dir, snap, Path(post["path"]) if post else None, identity)
        except Exception as exc:  # noqa: BLE001
            notes.append(f"ROLLBACK FAILED for '{nm}' ({exc})"
                         + (f"; snapshot preserved at '{snap}'" if snap is not None else ""))
    return ("; ".join(notes) if notes else "all touched skills rolled back"), bool(notes)


def _skill_manage_batch(operations, default_name: str = None, task_id: str = None,
                        session_id: str = None) -> str:
    """Snapshot touched skills; Prism retains every snapshot for manual recovery.
    Outside Prism the legacy rollback is retained. ``delete`` is
    only legal as the SOLE op (its recoverable-archive path doesn't compose with
    rollback) and routes to the single-op handler. ``default_name`` is the legacy
    top-level ``name`` fallback (staged replay)."""
    from tools import skill_manager_tool as _smt
    from tools.registry import tool_error
    if not isinstance(operations, list) or not operations:
        return tool_error("operations must be a non-empty array.", success=False)
    if len(operations) > _BATCH_MAX_OPS:
        return tool_error(f"operations is capped at {_BATCH_MAX_OPS} ops per call.", success=False)
    if any(isinstance(op, dict) and op.get("action") == "delete" for op in operations):
        if len(operations) != 1:
            return tool_error("delete must be the SOLE op in its call — it doesn't "
                              "compose with other ops' rollback.", success=False)
        nm = operations[0].get("name") or default_name
        if not nm:
            return tool_error("operations[0] (delete) needs a 'name'.", success=False)
        approved_scope = _smt._prism_approved_batch_scope.get()
        if (approved_scope is not None
                and not _smt._prism_approval_plan_matches(approved_scope["plan"])):
            return tool_error(
                "BLOCKED: skill target or contents changed while approval was pending; nothing was changed",
                success=False)
        return _smt.skill_manage(action="delete", name=nm, task_id=task_id, session_id=session_id,
                                 absorbed_into=operations[0].get("absorbed_into"))
    names, err = _validate_batch_ops(operations, default_name, tool_error)
    if err is not None:
        return err
    if names is None:
        return tool_error("Could not validate batch operation names.", success=False)
    if not _smt._skill_gate_bypass.get():
        # Approval gate for the WHOLE batch as one pending write.
        def _staging(wa):
            acts = ", ".join(op["action"] for op in operations)
            gist = f"batch({len(operations)} ops: {acts}) on {', '.join(sorted(set(names)))}"
            return {"action": "batch", "operations": operations}, gist
        staged = _smt._run_write_gate(_staging)
        if staged is not None:
            return staged
    # Every target's lock is held from the snapshot through commit or rollback; the per-op
    # skill_manage() calls re-enter them. Without the outer fence a concurrent writer landing
    # between the snapshot and a rollback would be silently reverted.
    with _smt._skill_mutation_locks(names):
        prism = _smt._is_prism_session()
        snap_root = None
        if prism:
            try:
                from hermes_constants import get_hermes_home

                runtime_home = Path(get_hermes_home())
                runtime_home.mkdir(parents=True, exist_ok=True)
                snap_root = Path(tempfile.mkdtemp(
                    prefix=".skill_batch_", dir=str(runtime_home)))
            except Exception as exc:  # noqa: BLE001 — Prism must never fall back outside its runtime home
                suffix = f"; snapshot may remain at '{snap_root}'" if snap_root is not None else ""
                return tool_error(
                    f"Could not prepare Prism skill batch snapshot directory under HERMES_HOME: {exc}{suffix}",
                    success=False)
            except BaseException:
                if snap_root is not None:
                    logger.warning("skill batch snapshot setup interrupted; snapshot may be incomplete, preserved at %s; no batch operations started", snap_root)
                raise
        else:
            snap_root = Path(tempfile.mkdtemp(prefix="skill_batch_"))
        create_targets = {}
        try:
            for op, nm in zip(operations, names):
                if op['action'] == 'create':
                    # Validate before resolving an untrusted path into the snapshot.
                    if _smt._validate_name(nm) or _smt._validate_category(op.get('category')):
                        if not prism:
                            shutil.rmtree(snap_root, ignore_errors=True)
                        return tool_error(
                            'Invalid create name or category.'
                            + (f"; snapshot preserved at '{snap_root}'" if prism else ""),
                            success=False)
                    create_targets[nm] = _smt._resolve_skill_dir(nm, op.get('category'))
        except Exception as exc:  # noqa: BLE001 — retain a Prism snapshot after preparation errors
            if not prism:
                shutil.rmtree(snap_root, ignore_errors=True)
            return tool_error(
                f"Could not resolve batch create target ({type(exc).__name__})"
                + (f"; snapshot preserved at '{snap_root}'" if prism else ""),
                success=False)
        except BaseException:
            if prism:
                logger.warning("skill batch target preparation interrupted; snapshot preserved at %s; no batch operations started", snap_root)
            raise
        try:
            snapshots, snap_err = _snapshot_skills(names, snap_root, _smt._find_skill, create_targets)
        except BaseException:
            logger.warning("skill batch snapshot interrupted; partial snapshot may be incomplete, preserved at %s; no batch operations started", snap_root)
            raise
        if snap_err is not None:
            return tool_error(snap_err + f"; partial snapshot may be incomplete, preserved at '{snap_root}'; no batch operations started", success=False)
        allowed_paths = {}
        for nm in create_targets:
            pre_dir, snap, _, _ = snapshots[nm]
            if snap is not None and not (snap / 'SKILL.md').exists():
                allowed_paths[nm] = {Path('SKILL.md')}
        for op, nm in zip(operations, names):
            if nm in allowed_paths and op.get('file_path'):
                fp = op['file_path']
                if isinstance(fp, str) and not _smt._validate_file_path(fp):
                    allowed_paths[nm].add(Path(fp))
        approved_scope = _smt._prism_approved_batch_scope.get()
        if (approved_scope is not None
                and not _smt._prism_approval_plan_matches(approved_scope["plan"])):
            if not prism:
                shutil.rmtree(snap_root, ignore_errors=True)
            return tool_error(
                "BLOCKED: skill target or contents changed while approval was pending; nothing was changed"
                + (f"; snapshot preserved at '{snap_root}'" if prism else ""),
                success=False)
        # Single-op path with the gate bypassed (the batch already cleared/staged it).
        results = []
        # Until the batch commits or rollback finishes, preserve the snapshot
        # even if an unexpected exception interrupts rollback itself.
        rollback_failed = True
        rollback_needed = True
        snapshot_preserved = False
        token = _smt._skill_gate_bypass.set(True)
        scanner_token = _smt._prism_batch_no_scanner_rollback.set(prism)
        def recover():
            if not prism:
                return _rollback(snapshots, _smt._find_skill, allowed_paths)
            notes = []
            for name, (_, snap, _, _) in snapshots.items():
                if snap is None:
                    notes.append(f"'{name}' had no pre-batch directory")
                else:
                    notes.append(f"'{name}' snapshot preserved at '{snap}'")
            return (f"ROLLBACK FAILED: automatic recovery not attempted; live changes and side effects "
                    f"remain; snapshot root '{snap_root}'; " + '; '.join(notes)), True
        try:
            for i, op in enumerate(operations):
                try:
                    raw = _smt._skill_manage_from({**op, "name": names[i], "operations": None},
                                                  task_id=task_id, session_id=session_id)
                    try:
                        parsed = json.loads(raw)
                        if not isinstance(parsed, dict):
                            raise ValueError("op result is not an object")
                    except Exception:  # noqa: BLE001
                        parsed = {"success": False, "error": "unparseable op result"}
                except Exception as exc:  # noqa: BLE001 — an op may already have mutated files
                    parsed = {"success": False, "error": f"operation raised {type(exc).__name__}: {exc}"}
                if not parsed.get("success"):
                    rollback_needed = False
                    note, rollback_failed = recover()
                    fail = {  # key order is wire-visible
                        "success": False,
                        "error": (f"operations[{i}] ({op['action']} on '{names[i]}') failed: "
                                  f"{parsed.get('error', 'unknown error')} — batch aborted, {note}."),
                        "failed_index": i, "completed_before_failure": i}
                    # Carry the failing op's teaching payload (patch's file_preview /
                    # fuzzy-match hints) through — without it the model recovers blind.
                    for k, v in parsed.items():
                        if k not in ("success", "error") and v is not None:
                            fail.setdefault(k, v)
                    return json.dumps(fail, ensure_ascii=False)
                results.append({"name": names[i], "action": op["action"],
                                "file_path": parsed.get("file_path") or op.get("file_path"),
                                "success": True})
            rollback_needed = False
            rollback_failed = False
        except BaseException:
            if rollback_needed:
                rollback_needed = False
                note, rollback_failed = recover()
                if rollback_failed:
                    logger.warning("skill_manage interrupted: %s", note)
            raise
        finally:
            _smt._prism_batch_no_scanner_rollback.reset(scanner_token)
            _smt._skill_gate_bypass.reset(token)
            if rollback_failed:
                # Keep the snapshots so the operator can still recover by hand.
                snapshot_preserved = prism
                logger.warning("skill_manage batch rollback failed, snapshots kept at %s", snap_root)
            elif prism:
                # Prism snapshots are retained after success too. A fresh
                # snapshot path is returned below for manual recovery/audit.
                snapshot_preserved = True
            else:
                try:
                    shutil.rmtree(snap_root, ignore_errors=True)
                except BaseException:
                    snapshot_preserved = True
                    logger.warning("skill batch snapshot cleanup interrupted at %s; snapshot may be incomplete or absent; batch operations already finished or recovery attempted", snap_root)
                    raise
    # utf-8-sig + errors="replace": SKILL.md files are user-authored and sometimes carry a Notepad BOM or
    # stray non-UTF-8 bytes. Pinning UTF-8 with replacement keeps skill_view deterministic across platforms
    # — falling back to the machine locale (cp1252/GBK) would make the same skill render differently per
    # host (see PR #51701).
    return json.dumps(
        {"success": True, "operations_applied": len(results), "results": results,
         **({"snapshot_preserved_at": str(snap_root)} if prism and snapshot_preserved else {})},
        ensure_ascii=False)
