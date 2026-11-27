"""Prism-scoped memory writes with exact, one-time user approval."""

from __future__ import annotations

import copy
import json
from typing import Any

from tools.memory_tool import (
    MEMORY_SCHEMA,
    _memory_target_error,
    _scan_memory_content,
    check_memory_requirements,
    load_on_disk_store,
)
from tools.memory_tool_store import MemoryStore, _find_unique_match
from tools.prism_action_approval import request_prism_action_approval
from tools.registry import registry


_ACTIONS = {"add", "replace", "remove"}
# A batch is a consolidation aid, not a bulk-wipe surface. Removing more than
# this many entries in one call must be split into smaller, reviewable batches.
_MAX_BATCH_REMOVALS = 5


def _error(message: str) -> str:
    return json.dumps({"success": False, "error": message}, ensure_ascii=False)


def _validate_single(store: MemoryStore, action: str, target: str, content: str, old_text: str) -> str | None:
    if action not in _ACTIONS:
        return "action must be add, replace, or remove"
    entries = store._entries_for(target)
    limit = store._char_limit(target)
    if action == "add":
        if not content.strip():
            return "content is required for add"
        if threat := _scan_memory_content(content):
            return threat
        if len("\n§\n".join(entries + [content.strip()])) > limit:
            return "memory limit would be exceeded"
        return None
    if not old_text.strip():
        return f"old_text is required for {action}"
    index, ambiguous = _find_unique_match(entries, old_text.strip())
    if ambiguous:
        return "old_text matches multiple distinct entries; use a more specific match"
    if index is None:
        return "old_text did not match an existing memory entry"
    if action == "replace":
        if not content.strip():
            return "content is required for replace"
        if threat := _scan_memory_content(content):
            return threat
        updated = entries[:index] + [content.strip()] + entries[index + 1:]
        if len("\n§\n".join(updated)) > limit:
            return "replacement would exceed the memory limit"
    return None


def _validate_batch(store: MemoryStore, target: str, operations: list[dict[str, Any]]) -> tuple[str | None, list[dict[str, str]]]:
    if not operations:
        return "operations list is empty", []
    normalized: list[dict[str, str]] = []
    working = list(store._entries_for(target))
    removals = 0
    for index, op in enumerate(operations, 1):
        if not isinstance(op, dict):
            return f"operation {index} must be an object", []
        action = op.get("action")
        content = op.get("content") or op.get("new_text") or ""
        old_text = op.get("old_text") or ""
        if action not in _ACTIONS:
            return f"operation {index} has an invalid action", []
        if not isinstance(content, str) or not isinstance(old_text, str):
            return f"operation {index} content and old_text must be strings", []
        content, old_text = content.strip(), old_text.strip()
        if action == "remove":
            removals += 1
            if removals > _MAX_BATCH_REMOVALS:
                return (
                    f"batch may remove at most {_MAX_BATCH_REMOVALS} entries at once; "
                    "split it into smaller batches. Every remove needs an old_text that "
                    "matches exactly one existing entry.",
                    [],
                )
        if action in {"add", "replace"}:
            if not content:
                return f"operation {index} requires content", []
            if threat := _scan_memory_content(content):
                return f"operation {index}: {threat}", []
        error = MemoryStore._apply_batch_op(
            working, action, content, old_text, f"operation {index} ({action})"
        )
        if error:
            return error, []
        normalized.append({"action": action, "content": content, "old_text": old_text})
    if store._entries_for(target) and not working:
        # A single remove is the documented deliberate-delete path, so a one-op batch
        # must behave exactly like it. Larger batches still cannot empty the store.
        if not (len(operations) == 1 and normalized[0]["action"] == "remove"):
            return (
                "batch would delete every entry in the memory store. Refusing to empty memory "
                "in one call: a batch that ends with zero entries is accepted only when it is "
                "exactly one remove operation whose old_text matches one entry. Remove the last "
                "entry with a single remove, or keep at least one entry.",
                [],
            )
    if len("\n§\n".join(working)) > store._char_limit(target):
        return "batch would exceed the memory character limit", []
    return None, normalized


def prism_memory_write_tool(
    action: str | None = None,
    target: str = "memory",
    content: str | None = None,
    old_text: str | None = None,
    new_text: str | None = None,
    operations: list[dict[str, Any]] | None = None,
    *,
    session_id: str | None = None,
    store: MemoryStore | None = None,
) -> str:
    """Apply a validated memory operation only after the Prism UI approves it once."""
    target = "memory" if target is None else target
    if target not in {"memory", "user"}:
        return _error("target must be 'memory' or 'user'")
    current = store if store is not None else load_on_disk_store()
    if (target_error := _memory_target_error(current, target)) is not None:
        return json.dumps(target_error, ensure_ascii=False)
    if content is None and new_text is not None:
        content = new_text
    content = "" if content is None else content
    old_text = "" if old_text is None else old_text

    if operations is not None:
        if not isinstance(operations, list):
            return _error("operations must be a list")
        validation_error, normalized_operations = _validate_batch(current, target, operations)
        if validation_error:
            return _error(validation_error)
        preview_args: dict[str, Any] = {"target": target, "operations": normalized_operations}
    else:
        if not isinstance(action, str):
            return _error("action must be a string")
        if not isinstance(content, str):
            return _error("content must be a string")
        if not isinstance(old_text, str):
            return _error("old_text must be a string")
        validation_error = _validate_single(current, action, target, content, old_text)
        if validation_error:
            return _error(validation_error)
        normalized_operations = []
        preview_args = {"action": action, "target": target}
        if content:
            preview_args["content"] = content
        if old_text:
            preview_args["old_text"] = old_text

    initial_entries = list(current._entries_for(target))
    blocked = request_prism_action_approval(
        "prism_memory_write",
        preview_args,
        session_id=session_id,
        description=(
            "This writes to the active Prism profile's persistent memory. Review the redacted exact change. "
            "If approved once, it is saved immediately; the current session's prompt snapshot updates next session."
        ),
    )
    if blocked:
        return _error(blocked)

    # Consent is bound to the reviewed snapshot. A concurrent edit invalidates it rather than
    # applying a stale replacement/removal to a changed memory file.
    fresh = load_on_disk_store()
    if (target_error := _memory_target_error(fresh, target)) is not None:
        return json.dumps(target_error, ensure_ascii=False)
    if list(fresh._entries_for(target)) != initial_entries:
        return _error("memory changed while approval was pending; nothing from this request was applied")

    if operations is not None:
        validation_error, normalized_operations = _validate_batch(fresh, target, operations)
        if validation_error:
            return _error(f"memory changed or no longer validates after approval: {validation_error}")
        if len(normalized_operations) == 1 and normalized_operations[0]["action"] == "remove":
            # Equivalent to the deliberate single-entry removal path; do not route a
            # one-op remove through apply_batch's empty-store guard.
            result = fresh.remove(target, normalized_operations[0]["old_text"])
        else:
            result = fresh.apply_batch(target, normalized_operations)
    else:
        validation_error = _validate_single(fresh, action, target, content, old_text)
        if validation_error:
            return _error(f"memory changed or no longer validates after approval: {validation_error}")
        if action == "add":
            result = fresh.add(target, content)
        elif action == "replace":
            result = fresh.replace(target, old_text, content)
        else:
            result = fresh.remove(target, old_text)
    return json.dumps(result, ensure_ascii=False)


_SCHEMA = copy.deepcopy(MEMORY_SCHEMA)
_SCHEMA["name"] = "prism_memory_write"
_SCHEMA["description"] = (
    "Prism-scoped persistent memory changes. Every add, replace, remove, or batch write shows an exact "
    "redacted preview and requires one-time approval in Prism before it is applied. A batch may remove at "
    "most 5 entries; a batch that would empty memory is accepted only when it is exactly one remove "
    "operation whose old_text matches one entry (equivalent to a single remove).\n\n"
    + MEMORY_SCHEMA["description"]
)

registry.register(
    name="prism_memory_write",
    toolset="prism_memory_write",
    schema=_SCHEMA,
    handler=lambda args, **kw: prism_memory_write_tool(
        action=args.get("action"),
        target=args.get("target", "memory"),
        content=args.get("content"),
        old_text=args.get("old_text"),
        new_text=args.get("new_text"),
        operations=args.get("operations"),
        session_id=kw.get("session_id"),
    ),
    check_fn=check_memory_requirements,
    emoji="🧠",
)
