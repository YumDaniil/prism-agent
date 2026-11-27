"""Prism-only, read-only local time tool."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Any

from tools.registry import registry


def current_datetime_tool() -> str:
    """Return one timezone-aware local instant and its matching UTC instant."""
    local_now = datetime.now().astimezone()
    utc_now = local_now.astimezone(timezone.utc)
    return json.dumps(
        {
            "local_time": local_now.isoformat(),
            "utc_time": utc_now.isoformat(),
            "timezone": local_now.tzname() or "UTC",
            "utc_offset": local_now.strftime("%z"),
        },
        ensure_ascii=False,
    )


def _handle_current_datetime(args: dict[str, Any] | None = None, **_: Any) -> str:
    return current_datetime_tool()


registry.register(
    name="current_datetime",
    toolset="prism_system",
    schema={
        "name": "current_datetime",
        "description": "Get the current local date/time, timezone, UTC offset, and the same instant in UTC.",
        "parameters": {"type": "object", "properties": {}, "required": []},
    },
    handler=_handle_current_datetime,
    emoji="🕒",
)
