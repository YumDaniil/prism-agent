"""Prism-owned session/state adapter over the existing SessionDB contract."""
from __future__ import annotations

import json
import re
from dataclasses import dataclass
from typing import Any, Protocol


class SessionDBLike(Protocol):
    def create_session(self, session_id: str, source: str, **kwargs) -> str: ...
    def get_session(self, session_id: str) -> dict[str, Any] | None: ...
    def update_session_meta(self, session_id: str, model_config_json: str, model: str | None = None) -> None: ...


@dataclass(frozen=True)
class PrismSessionMetadata:
    mode_id: str
    mode_version: str
    turn_id: str


_SECRET_KEY_PARTS = (
    "token",
    "secret",
    "password",
    "credential",
    "apikey",
    "accesskey",
    "clientkey",
    "sessionkey",
    "refreshkey",
    "privatekey",
    "signingkey",
    "encryptionkey",
    "authorization",
)
_REDACTED_VALUE = "[REDACTED]"
_AUTHORIZATION_VALUE_RE = re.compile(
    r"(?i)(\b(?:[a-z0-9_.-]*-)?authorization\s*[:=]\s*)([^,\r\n;]*)"
)
_MASKED_AUTHORIZATION_VALUE_RE = re.compile(
    r"(?i)^(?:[a-z][a-z0-9_-]*\s+)?(\*{3}|\[REDACTED\])$"
)
_BEARER_VALUE_RE = re.compile(
    r"(?i)(\b(?:bearer|basic)\s+)[a-z0-9._~+/-]+=*"
)
_CREDENTIAL_ASSIGNMENT_RE = re.compile(
    r'''(?=(?P<key>"[^"]+"|'[^']+'|[A-Za-z][A-Za-z0-9_.-]*)\s*[:=]\s*(?P<value>"[^"]*"|'[^']*'|[^,\s;&}]+))'''
)


def _is_secret_key(value: object) -> bool:
    raw = str(value)
    normalized = re.sub(r"[^a-z0-9]", "", raw.lower())
    camel_split = re.sub(r"(?<=[a-z0-9])(?=[A-Z])", " ", raw)
    tokens = {token.lower() for token in re.findall(r"[A-Za-z0-9]+", camel_split)}
    return "auth" in tokens or any(part in normalized for part in _SECRET_KEY_PARTS)


def _redact_authorization(match: re.Match[str]) -> str:
    value = match.group(2).strip()
    masked = _MASKED_AUTHORIZATION_VALUE_RE.fullmatch(value)
    if masked:
        return match.group(1) + masked.group(1)
    return match.group(1) + _REDACTED_VALUE


def _public_string(value: str) -> str:
    """Redact credentials in text and JSON-encoded text without changing benign strings."""
    try:
        decoded = json.loads(value)
    except (TypeError, ValueError):
        decoded = None
        is_json = False
    else:
        is_json = True

    if is_json and isinstance(decoded, (dict, list)):
        sanitized = _public(decoded)
        if sanitized != decoded:
            return json.dumps(sanitized, ensure_ascii=False, separators=(",", ":"))
        return value
    if is_json and isinstance(decoded, str):
        sanitized = _public_string(decoded)
        if sanitized != decoded:
            return json.dumps(sanitized, ensure_ascii=False)
        return value

    value = _AUTHORIZATION_VALUE_RE.sub(_redact_authorization, value)
    value = _BEARER_VALUE_RE.sub(r"\1" + _REDACTED_VALUE, value)

    replacements: list[tuple[int, int, str]] = []
    for match in _CREDENTIAL_ASSIGNMENT_RE.finditer(value):
        key = match.group("key").strip("\"'")
        if not _is_secret_key(key):
            continue
        raw_value = match.group("value")
        if raw_value.strip().strip("\"'").strip() in {"***", _REDACTED_VALUE}:
            continue
        replacement = _REDACTED_VALUE
        if raw_value[:1] in {"\"", "'"}:
            replacement = f"{raw_value[0]}{_REDACTED_VALUE}{raw_value[-1]}"
        replacements.append((*match.span("value"), replacement))

    if not replacements:
        return value
    redacted: list[str] = []
    position = 0
    for start, end, replacement in replacements:
        if start < position:
            continue
        redacted.extend((value[position:start], replacement))
        position = end
    redacted.append(value[position:])
    return "".join(redacted)


def _public(value: Any) -> Any:
    if isinstance(value, dict):
        return {str(k): _public(v) for k, v in value.items() if not _is_secret_key(k)}
    if isinstance(value, (list, tuple)):
        return [_public(v) for v in value]
    if isinstance(value, str):
        return _public_string(value)
    return value


def _decode_config(raw: Any) -> dict[str, Any]:
    """Normalize SessionDB's JSON column, including twice-encoded adapters."""
    config = raw
    for _ in range(2):
        if not isinstance(config, str):
            break
        try:
            config = json.loads(config)
        except (TypeError, ValueError):
            return {}
    return dict(config) if isinstance(config, dict) else {}


class PrismSessionAdapter:
    """Persist only Prism namespace data through SessionDB; credentials stay upstream-owned."""

    def __init__(self, session_db: SessionDBLike, *, prism_home: str) -> None:
        if not prism_home.strip():
            raise ValueError("prism_home is required for state isolation")
        self._db = session_db
        self._home = prism_home

    def ensure_session(self, session_id: str, metadata: PrismSessionMetadata) -> None:
        self._db.create_session(session_id, source="prism", model_config=json.dumps({
            "prism": {"home": self._home, "session": metadata.__dict__}
        }, sort_keys=True))

    def _read(self, session_id: str) -> dict[str, Any]:
        row = self._db.get_session(session_id) or {}
        config = _decode_config(row.get("model_config", "{}"))
        namespaces = config.get("prism_namespaces", {})
        if isinstance(namespaces, dict) and isinstance(namespaces.get(self._home), dict):
            return _public(namespaces[self._home])
        prism = config.get("prism", {})
        return _public(prism) if isinstance(prism, dict) and prism.get("home") == self._home else {}

    def _write(self, session_id: str, prism: dict[str, Any]) -> None:
        if not self._db.get_session(session_id):
            self._db.create_session(session_id, source="prism")
        row = self._db.get_session(session_id) or {}
        config = _decode_config(row.get("model_config", "{}"))
        scoped = _public({"home": self._home, **prism})
        namespaces = config.get("prism_namespaces", {})
        if not isinstance(namespaces, dict):
            namespaces = {}
        namespaces[self._home] = scoped
        config["prism_namespaces"] = namespaces
        config["prism"] = scoped
        self._db.update_session_meta(session_id, json.dumps(config, sort_keys=True))

    def save_mode_state(self, session_id: str, state: dict[str, Any]) -> None:
        current = self._read(session_id)
        current["mode_state"] = _public(state)
        self._write(session_id, current)

    def load_mode_state(self, session_id: str) -> dict[str, Any] | None:
        prism = self._read(session_id)
        value = prism.get("mode_state")
        if not isinstance(value, dict):
            return None
        state = _public(value)
        if not isinstance(state, dict):
            return None
        if prism.get("mode_switches"):
            state["mode_switches"] = _public(prism["mode_switches"])
        return state

    def record_mode_switch(self, session_id: str, *, from_mode: str, to_mode: str, turn_id: str) -> None:
        current = self._read(session_id)
        switches = list(current.get("mode_switches", []))
        switches.append({"from": from_mode, "to": to_mode, "turn_id": turn_id})
        current["mode_switches"] = switches
        self._write(session_id, current)


__all__ = ["PrismSessionAdapter", "PrismSessionMetadata", "SessionDBLike"]
