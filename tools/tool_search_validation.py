"""Local argument validation for ``tool_call`` against a deferred tool's schema."""

from __future__ import annotations

import copy
import json
import logging
import re
from typing import Any, Dict, List, Optional, Tuple

from tools.registry import tool_error
from tools.tool_search_catalog import BRIDGE_TOOL_NAMES

logger = logging.getLogger("tools.tool_search")

_SCHEMA_LITERAL_KEYS = frozenset({"const", "default", "enum", "example", "examples"})

# A rejected batch is logged with the payload the validator saw.  Bound it so a
# pathological argument string cannot flood the log; the head is enough to see
# whether ``calls`` was a string, an empty array, or a malformed object.
_MAX_LOGGED_PAYLOAD = 4000


def _payload_excerpt(payload: Any) -> str:
    """Compact, bounded JSON-ish rendering of a rejected payload for the log."""
    try:
        text = json.dumps(payload, ensure_ascii=False, default=repr, sort_keys=True)
    except (TypeError, ValueError):
        text = repr(payload)
    text = re.sub(r"\s+", " ", text).strip()
    if len(text) > _MAX_LOGGED_PAYLOAD:
        text = text[: _MAX_LOGGED_PAYLOAD - 3] + "..."
    return text


def _reject(reason: str, payload: Any) -> str:
    """Log a validation rejection together with the raw payload; return *reason*.

    Field reports showed a valid-looking batch rejected once and accepted on an
    identical retry.  Without the payload there was no way to tell a
    JSON-encoded ``calls`` string from an actually empty array.  Every rejection
    path now records both, so the next report is diagnosable from the log.
    """
    logger.warning(
        "tool_call rejected: %s | payload type=%s | raw payload: %s",
        reason,
        type(payload).__name__,
        _payload_excerpt(payload),
    )
    return reason


def _coerce_calls_payload(raw_calls: Any) -> Tuple[Any, Optional[str]]:
    """Normalize the ``calls`` value to a non-empty list.

    Accepts the advertised array, a single ``{name, arguments}`` object, and a
    JSON-encoded array/object string.  The last shape is the important one:
    models routinely serialise arrays as strings, and ``coerce_tool_args``
    cannot repair it for ``tool_call`` because the bridge tool has no registry
    schema (``registry.get_schema('tool_call')`` is ``None``).  Whether the
    provider encoded the batch natively or as a string must not change the
    outcome.
    """
    if isinstance(raw_calls, str):
        stripped = raw_calls.strip()
        if not stripped:
            return None, "tool_call 'calls' must be a non-empty array of {name, arguments}"
        try:
            parsed = json.loads(stripped)
        except json.JSONDecodeError as exc:
            # Keep the historical "non-empty array" fragment: callers and
            # tests match on it, while the suffix names the real parse failure.
            return None, (
                "tool_call 'calls' must be a non-empty array of {name, arguments} "
                f"(string is not valid JSON: {exc})"
            )
        if isinstance(parsed, str):
            return None, "tool_call 'calls' must be an array, not a JSON string of a string"
        return _coerce_calls_payload(parsed)
    if isinstance(raw_calls, dict):
        # A single call is a batch of one.
        return [raw_calls], None
    if isinstance(raw_calls, tuple):
        raw_calls = list(raw_calls)
    if not isinstance(raw_calls, list) or not raw_calls:
        return None, "tool_call 'calls' must be a non-empty array of {name, arguments}"
    return raw_calls, None


def _schema_for_local_validation(node: Any) -> Any:
    """JSON-Schema-compatible copy honoring OpenAPI ``nullable: true`` (the normal coercion
    path accepts that shape, so local validation must too)."""
    if isinstance(node, list):
        return [_schema_for_local_validation(item) for item in node]
    if not isinstance(node, dict):
        return node
    # Literal keywords hold instance data, not schemas: copy byte-for-byte.
    normalized = {key: (copy.deepcopy(value) if key in _SCHEMA_LITERAL_KEYS
                        else _schema_for_local_validation(value))
                  for key, value in node.items() if key != "nullable"}
    if node.get("nullable") is not True:
        return normalized
    schema_type = normalized.get("type")
    if isinstance(schema_type, str):
        schema_type = [schema_type]
    if isinstance(schema_type, list):
        if "null" not in schema_type:
            normalized["type"] = [*schema_type, "null"]
        return normalized
    # No ``type`` to extend ($ref/combinator): wrap so local refs still resolve from the
    # root while null stays an explicit alternative.
    return {"anyOf": [normalized, {"type": "null"}]}


def _schema_has_external_ref(node: Any) -> bool:
    """True when *node* contains a non-local ``$ref`` — local validation must never turn a
    tool call into an implicit network/file fetch (fail open)."""
    if isinstance(node, list):
        return any(_schema_has_external_ref(item) for item in node)
    if not isinstance(node, dict):
        return False
    ref = node.get("$ref")
    return (isinstance(ref, str) and not ref.startswith("#")) or any(
        _schema_has_external_ref(value) for key, value in node.items()
        if key not in _SCHEMA_LITERAL_KEYS)


def _validation_path(error: Any) -> str:
    """Format a jsonschema error path as a compact argument path."""
    path = "arguments"
    for part in getattr(error, "absolute_path", ()):
        if isinstance(part, str) and re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", part):
            path += f".{part}"
        else:
            path += f"[{part if isinstance(part, int) else json.dumps(part, ensure_ascii=False)}]"
    return path


def _validation_error(message: str, *, path: str, constraint: str, parameters: Any) -> str:
    return tool_error(
        message, path=path, constraint=constraint, parameters=parameters,
        hint="Retry tool_call with 'arguments' matching the parameters schema above.")


def _log_validation_failure(name: str, reason: str, args: Any) -> None:
    """Log a deferred-call schema rejection with the exact arguments it saw."""
    logger.warning(
        "tool_call argument validation failed for %s: %s | payload type=%s | raw payload: %s",
        name, reason, type(args).__name__, _payload_excerpt(args),
    )


def validate_deferred_call_args(name: str, args: Dict[str, Any]) -> Optional[str]:
    """Validate ``tool_call`` arguments against the deferred tool's schema. Models invoke
    deferred tools "blind" (schema unseen) and omit required args; without this, the opaque
    downstream failure makes cheap models loop. Required-field probe first, then the same
    schema-guided coercion normal dispatch applies, then jsonschema on the repaired copy.
    Missing/malformed schemas, no validator, and external refs all fail OPEN. Returns a JSON
    error string when invalid, ``None`` when the call should dispatch.

    This restores the concrete-schema checks that the provider cannot perform through the generic
    ``arguments: object`` bridge. See #5149.
    """
    try:
        from tools.registry import registry as _registry
        schema = _registry.get_schema(name)
        if not isinstance(schema, dict):
            return None
        fn = schema.get("function") if schema.get("type") == "function" else schema
        params = fn.get("parameters") if isinstance(fn, dict) else None
        if not isinstance(params, dict):
            return None
        required = params.get("required")
        missing = ([r for r in required if isinstance(r, str) and r not in args]
                   if isinstance(required, list) else [])
        if missing:
            reason = (
                f"tool_call to '{name}' is missing required argument(s): "
                f"{', '.join(missing)}. The tool was NOT invoked."
            )
            _log_validation_failure(name, reason, args)
            return _validation_error(
                reason,
                path="arguments", constraint="required", parameters=params)
        validation_schema = _schema_for_local_validation(params)
        if _schema_has_external_ref(validation_schema):
            logger.debug("Skipping local deferred-argument validation for %s: external $ref", name)
            return None
        # Validate the repaired shape dispatch will see; copy because coerce_tool_args may
        # normalize in place (dispatch re-coerces canonically).
        try:
            from model_tools import coerce_tool_args
            candidate_args = coerce_tool_args(name, dict(args))
        except Exception:
            logger.debug("Deferred-argument coercion failed for %s", name, exc_info=True)
            candidate_args = dict(args)
        try:
            from jsonschema.exceptions import best_match
            from jsonschema.validators import validator_for
        except ImportError:
            logger.debug("jsonschema unavailable; keeping required-only validation for %s", name)
            return None
        validator_cls = validator_for(validation_schema)
        validator_cls.check_schema(validation_schema)
        validation_error = best_match(validator_cls(validation_schema).iter_errors(candidate_args))
        if validation_error is None:
            return None
        path = _validation_path(validation_error)
        constraint = str(getattr(validation_error, "validator", None) or "schema")
        detail = re.sub(r"\s+", " ", str(validation_error.message)).strip()
        if len(detail) > 600:
            detail = detail[:597] + "..."
        reason = (
            f"tool_call to '{name}' failed argument validation at {path} "
            f"({constraint}): {detail}. The tool was NOT invoked."
        )
        _log_validation_failure(name, reason, args)
        return _validation_error(
            reason, path=path, constraint=constraint, parameters=params)
    except Exception:  # pragma: no cover — never block dispatch on validator bugs
        logger.debug("validate_deferred_call_args failed for %s", name, exc_info=True)
        return None


def normalize_tool_call_entries(args: Dict[str, Any]) -> Tuple[List[Dict[str, Any]], Optional[str]]:
    """Normalize ``tool_call`` arguments into a ``calls[]`` list of entries.

    Accepts the advertised batch shape ``{"calls": [{"name", "arguments"}, ...]}``
    and, tolerantly, the legacy single shape ``{"name": ..., "arguments": ...}``
    (a single call is a batch of one), a single-entry object, and a
    JSON-encoded ``calls`` string. Each entry's ``arguments`` is coerced to
    a dict (JSON strings parsed, ``None`` → ``{}``) and deep-copied, so
    validating or dispatching one attempt cannot mutate the caller's payload
    and change the outcome of a retry. Returns ``(entries, None)``
    or ``([], error_message)``; every rejection logs the payload and reason.
    """
    if not isinstance(args, dict):
        return [], _reject(
            f"tool_call arguments must be an object, got {type(args).__name__}", args
        )
    raw_calls = args.get("calls")
    if raw_calls is None:
        # Legacy single shape.
        if not str(args.get("name") or "").strip():
            return [], _reject(
                "tool_call requires 'calls' (an array of {name, arguments})", args
            )
        raw_calls = [{"name": args.get("name"), "arguments": args.get("arguments")}]
    raw_calls, calls_error = _coerce_calls_payload(raw_calls)
    if calls_error is not None:
        return [], _reject(calls_error, args)

    entries: List[Dict[str, Any]] = []
    for position, raw in enumerate(raw_calls):
        if not isinstance(raw, dict):
            return [], _reject(
                f"tool_call calls[{position}] must be an object with 'name' and 'arguments'", args
            )
        name = str(raw.get("name") or "").strip()
        if not name:
            return [], _reject(f"tool_call calls[{position}] requires a 'name'", args)
        if name in BRIDGE_TOOL_NAMES:
            return [], _reject(
                f"tool_call cannot invoke '{name}' (it is itself a bridge tool)", args
            )
        raw_args = raw.get("arguments")
        if raw_args is None:
            raw_args = {}
        if isinstance(raw_args, str):
            try:
                raw_args = json.loads(raw_args)
            except json.JSONDecodeError as e:
                return [], _reject(
                    f"tool_call calls[{position}].arguments is not valid JSON: {e}", args
                )
        if not isinstance(raw_args, dict):
            return [], _reject(
                f"tool_call calls[{position}].arguments must be an object", args
            )
        # Copy: dispatch coerces arguments in place, and a retry of the same
        # payload must start from the exact bytes the model produced.
        entries.append({"name": name, "arguments": copy.deepcopy(raw_args)})
    return entries, None
