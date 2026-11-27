"""Tests for the Prism-only safe date/time tool."""

import json
from datetime import datetime, timezone

from tools.prism_datetime_tool import current_datetime_tool


def test_current_datetime_reports_the_same_local_and_utc_instant():
    before = datetime.now(timezone.utc)
    result = json.loads(current_datetime_tool())
    after = datetime.now(timezone.utc)

    local_time = datetime.fromisoformat(result["local_time"])
    utc_time = datetime.fromisoformat(result["utc_time"])

    assert local_time.tzinfo is not None
    assert utc_time.utcoffset().total_seconds() == 0
    assert local_time.astimezone(timezone.utc) == utc_time
    assert before.timestamp() <= utc_time.timestamp() <= after.timestamp()
    assert result["timezone"]
