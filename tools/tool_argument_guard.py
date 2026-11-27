"""Surface unknown tool arguments instead of silently applying defaults.

A model that writes ``snipet_chars`` for ``snippet_chars`` used to get a
successful call with the default value: the handler read ``args.get(...)``,
found nothing and every field looked normal.  The typo was invisible both to
the model and to the user, and for a write tool it could replace the intended
value with an empty/default one.

The registry dispatch boundary therefore compares the call's keys with the
tool's declared parameters:

* read/analysis tools keep running — the result gains ``ignored_arguments``
  (the unknown keys) and a ``warning`` naming the nearest declared parameter
  (``difflib``), so the typo is visible in the transcript;
* :data:`CRITICAL_WRITE_TOOLS` refuse the call instead: ``ok=false``,
  ``code="unknown_argument"``, the same suggestion, and the handler never
  runs.  A write must not guess what the user meant.

The check fails open whenever the schema cannot answer (no ``properties``,
external ``$ref``, an explicit ``additionalProperties: true``), so free-form
MCP tools are never second-guessed.
"""

from __future__ import annotations

import difflib
import json
import logging
from typing import Any, Iterable, Mapping

logger = logging.getLogger("tools.argument_guard")

#: Tools that mutate files.  A typo in ``content``/``old_string``/``path``
#: silently falls back to a default and can destroy data, so these refuse an
#: unknown argument instead of warning.
CRITICAL_WRITE_TOOLS = frozenset({
    "write_file",
    "patch",
    "write_workspace_file",
    "edit_file",
    "multi_edit",
    "delete_file",
    "move_file",
    "copy_file",
    "create_directory",
})

#: Arguments a handler accepts without advertising them in its schema (legacy
#: or internal escape hatches).  They are not typos and must not be refused.
_UNDECLARED_ACCEPTED: dict[str, frozenset[str]] = {
    # write_file still accepts this hidden sandbox-mirror bypass; the schema
    # deliberately does not advertise it (see tools/file_tools.py).
    "write_file": frozenset({"cross_profile"}),
}

#: A warning should not dump a 60-parameter MCP schema into the result.
_MAX_LISTED_PARAMETERS = 12
_MAX_LISTED_UNKNOWN = 8
#: difflib ratio below which the "maybe you meant" hint is noise rather than a
#: plausible typo ("snipet_chars" vs "snippet_chars" scores 0.96).
_SUGGESTION_CUTOFF = 0.6


def _merge_overrides(schema: Any, overrides: Any) -> Any:
    """Apply a tool's runtime schema overrides (``patch`` adds V4A params this way)."""
    if not isinstance(schema, dict) or overrides is None:
        return schema
    try:
        applied = overrides() if callable(overrides) else overrides
    except Exception:  # noqa: BLE001 — a broken override must not block dispatch
        logger.debug("dynamic schema overrides failed during argument check", exc_info=True)
        return schema
    if not isinstance(applied, dict):
        return schema
    merged = dict(schema)
    merged.update(applied)
    return merged


def _resolve_ref(ref: Any, root: Any, depth: int) -> Any:
    """Resolve a local ``#/...`` JSON pointer; ``None`` for anything else."""
    if not isinstance(ref, str) or not ref.startswith("#/") or depth > 8:
        return None
    node = root
    for part in ref[2:].split("/"):
        part = part.replace("~1", "/").replace("~0", "~")
        if isinstance(node, list):
            try:
                node = node[int(part)]
            except (ValueError, IndexError):
                return None
        elif isinstance(node, dict):
            node = node.get(part)
        else:
            return None
        if node is None:
            return None
    return node


def _property_names(node: Any, root: Any, depth: int = 0) -> set[str] | None:
    """Declared property names of one object schema; ``None`` when unknowable."""
    if depth > 8 or not isinstance(node, dict):
        return None
    if node.get("additionalProperties") is True:
        return None
    if isinstance(node.get("$ref"), str):
        resolved = _resolve_ref(node["$ref"], root, depth + 1)
        if resolved is None:
            return None
        return _property_names(resolved, root, depth + 1)

    names: set[str] = set()
    properties = node.get("properties")
    if isinstance(properties, dict):
        names.update(str(key) for key in properties)
    for union_key in ("allOf", "anyOf", "oneOf"):
        branches = node.get(union_key)
        if not isinstance(branches, list):
            continue
        for branch in branches:
            branch_names = _property_names(branch, root, depth + 1)
            if branch_names is None:
                # One undecidable branch makes the whole union undecidable.
                return None
            names.update(branch_names)
    return names


def parameter_names(schema: Any, overrides: Any = None) -> frozenset[str] | None:
    """Every parameter the tool's schema declares; ``None`` means free-form/unknown.

    An empty ``properties`` object is a free-form tool (many MCP servers ship
    ``{"type": "object"}`` and accept arbitrary keys), so it is treated the
    same as a schema we cannot read: fail open, never warn.
    """
    merged = _merge_overrides(schema, overrides)
    if not isinstance(merged, dict):
        return None
    fn = merged.get("function") if merged.get("type") == "function" else merged
    params = fn.get("parameters") if isinstance(fn, dict) else None
    if not isinstance(params, dict):
        return None
    names = _property_names(params, params)
    if not names:
        return None
    return frozenset(names)


def unknown_arguments(
    name: str, args: Any, schema: Any, overrides: Any = None
) -> list[str]:
    """Keys of *args* the tool does not declare, sorted; ``[]`` when unknowable.

    The static schema is checked first: runtime overrides (which may read
    config) are only evaluated when the static check already found a suspect,
    so a normal call never pays for them.
    """
    if not isinstance(args, dict) or not args:
        return []
    names = parameter_names(schema)
    if names is None:
        return []
    accepted = set(names) | set(_UNDECLARED_ACCEPTED.get(name, frozenset()))
    unknown = sorted(str(key) for key in args if key not in accepted)
    if not unknown or overrides is None:
        return unknown
    # ``patch`` layers V4A parameters on only for OpenAI-family mains; without
    # this second look a legitimate ``mode``/``patch`` call would be refused.
    expanded = parameter_names(schema, overrides)
    if expanded is None:
        return unknown
    accepted = set(expanded) | set(_UNDECLARED_ACCEPTED.get(name, frozenset()))
    return [key for key in unknown if key not in accepted]


def suggest_parameters(unknown: Iterable[str], names: Iterable[str]) -> dict[str, str]:
    """Nearest declared parameter for each unknown key (empty when none is close)."""
    pool = sorted(set(names))
    suggestions: dict[str, str] = {}
    for key in unknown:
        match = difflib.get_close_matches(str(key), pool, n=1, cutoff=_SUGGESTION_CUTOFF)
        if match:
            suggestions[str(key)] = match[0]
    return suggestions


def _unknown_phrase(unknown: list[str], suggestions: Mapping[str, str]) -> str:
    parts = []
    for key in unknown[:_MAX_LISTED_UNKNOWN]:
        alternative = suggestions.get(key)
        parts.append(f"«{key}»" + (f" (возможно, «{alternative}»)" if alternative else ""))
    phrase = ", ".join(parts)
    if len(unknown) > _MAX_LISTED_UNKNOWN:
        phrase += f" и ещё {len(unknown) - _MAX_LISTED_UNKNOWN}"
    return phrase


def _allowed_phrase(names: Iterable[str]) -> str:
    ordered = sorted(set(names))
    shown = ordered[:_MAX_LISTED_PARAMETERS]
    suffix = ", …" if len(ordered) > len(shown) else ""
    return ", ".join(shown) + suffix


def build_warning(
    name: str, unknown: list[str], suggestions: Mapping[str, str], names: Iterable[str]
) -> str:
    """One human-readable line naming the typo, the likely parameter and the schema."""
    return (
        f"Неизвестные аргументы вызова {name} проигнорированы: "
        f"{_unknown_phrase(unknown, suggestions)}. "
        f"Допустимые параметры: {_allowed_phrase(names)}."
    )


def is_critical_write_tool(name: str) -> bool:
    """True for file-mutating tools where an ignored argument can destroy data."""
    return name in CRITICAL_WRITE_TOOLS


def critical_write_refusal(
    name: str, unknown: list[str], schema: Any, overrides: Any = None
) -> str:
    """Refusal payload for an unknown argument on a critical write tool.

    The handler is not invoked: it would otherwise read the misspelled key as
    absent and write with a default (an empty ``content``, an empty path, ...).
    """
    names = parameter_names(schema, overrides) or frozenset()
    suggestions = suggest_parameters(unknown, names)
    message = (
        f"Вызов {name} отклонён: неизвестные аргументы "
        f"{_unknown_phrase(unknown, suggestions)}. "
        "Инструмент не выполнялся, чтобы опечатка не подменилась значением по умолчанию. "
        f"Допустимые параметры: {_allowed_phrase(names)}."
    )
    logger.warning(
        "tool_call to %s refused: unknown argument(s) %s (suggestions: %s)",
        name, ", ".join(unknown), suggestions or "none",
    )
    payload: dict[str, Any] = {
        "ok": False,
        "error": message,
        "code": "unknown_argument",
        "unknown_arguments": list(unknown),
        "allowed_arguments": sorted(names),
        "hint": "Повторите вызов с именами параметров из схемы инструмента.",
    }
    if suggestions:
        payload["suggestions"] = dict(suggestions)
    return json.dumps(payload, ensure_ascii=False)


def annotate_unknown_arguments(
    name: str, result: Any, unknown: list[str], schema: Any, overrides: Any = None
) -> Any:
    """Add ``ignored_arguments`` + ``warning`` to a completed tool result.

    JSON-object results are extended in place (copy); plain text gets one
    appended line so the typo is still visible; a multimodal envelope is left
    untouched (its contract has no field for this) but the typo is logged.
    """
    names = parameter_names(schema, overrides) or frozenset()
    suggestions = suggest_parameters(unknown, names)
    warning = build_warning(name, unknown, suggestions, names)
    logger.warning(
        "tool_call to %s ignored unknown argument(s) %s (suggestions: %s)",
        name, ", ".join(unknown), suggestions or "none",
    )
    if isinstance(result, dict):
        logger.warning("cannot annotate multimodal result of %s: %s", name, warning)
        return result
    if isinstance(result, str):
        try:
            payload = json.loads(result)
        except (TypeError, ValueError):
            payload = None
        if isinstance(payload, dict):
            existing = payload.get("ignored_arguments")
            merged = list(existing) if isinstance(existing, list) else []
            merged.extend(key for key in unknown if key not in merged)
            payload["ignored_arguments"] = merged
            previous = payload.get("warning")
            payload["warning"] = (
                f"{previous} {warning}" if isinstance(previous, str) and previous.strip() else warning
            )
            return json.dumps(payload, ensure_ascii=False)
        return f"{result}\n\n⚠️ {warning}"
    return result


__all__ = [
    "CRITICAL_WRITE_TOOLS",
    "annotate_unknown_arguments",
    "build_warning",
    "critical_write_refusal",
    "is_critical_write_tool",
    "parameter_names",
    "suggest_parameters",
    "unknown_arguments",
]
