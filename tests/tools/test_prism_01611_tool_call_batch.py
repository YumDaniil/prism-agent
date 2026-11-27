"""0.1.6.11: a valid ``tool_call`` batch must validate deterministically.

Field report: one batch of four calls was rejected once with
"tool_call 'calls' must be a non-empty array of {name, arguments}" and the same
payload succeeded on retry.

Two causes were found and closed here:

* ``tool_call`` is a bridge tool with no registry schema, so
  ``coerce_tool_args`` cannot repair a ``calls`` value that a model serialized
  as a JSON string.  The validator rejected it depending on the exact wire
  encoding the provider produced for that attempt.  ``_coerce_calls_payload``
  now accepts the native array, a single object, and a JSON-encoded array.
* Validation shared the caller's nested argument dicts, which dispatch coerces
  in place; a retry of the same payload could therefore see a rewritten shape.
  Entries are deep-copied and the batch is snapshotted before dispatch.

Every rejection now logs its reason with the bounded raw payload, so the next
field report is diagnosable instead of guesswork.
"""

from __future__ import annotations

import copy
import json
import logging
from concurrent.futures import ThreadPoolExecutor

import pytest

from tools.tool_search import (
    LOCAL_BATCH_SENTINEL,
    dispatch_local_batch,
    resolve_underlying_call,
)
from tools.tool_search_validation import normalize_tool_call_entries


def _batch(count: int = 4):
    return [
        {"name": "prism_terminal", "arguments": {"command": f"echo {index}"}}
        for index in range(count)
    ]


def _payload(count: int = 4):
    return {"calls": _batch(count)}


def test_native_batch_is_valid_twenty_times():
    payload = _payload()
    for attempt in range(20):
        entries, error = normalize_tool_call_entries(payload)
        assert error is None, (attempt, error)
        assert [entry["name"] for entry in entries] == ["prism_terminal"] * 4


def test_json_encoded_calls_string_is_valid_twenty_times():
    """The exact shape that used to be rejected: the array arrived as a string."""
    payload = {"calls": json.dumps(_batch())}
    for attempt in range(20):
        entries, error = normalize_tool_call_entries(payload)
        assert error is None, (attempt, error)
        assert len(entries) == 4
        assert entries[0]["arguments"] == {"command": "echo 0"}


def test_json_encoded_single_object_is_a_batch_of_one():
    payload = {"calls": json.dumps(_batch(1)[0])}
    entries, error = normalize_tool_call_entries(payload)

    assert error is None
    assert len(entries) == 1


def test_resolve_underlying_call_is_stable_across_twenty_runs():
    payload = _payload()
    seen = set()
    for _ in range(20):
        name, args, error = resolve_underlying_call(payload)
        assert error is None
        assert name == LOCAL_BATCH_SENTINEL
        seen.add(json.dumps(args, sort_keys=True))
    assert len(seen) == 1, "the same payload resolved to different batches"


def test_validation_does_not_mutate_the_caller_payload():
    payload = _payload()
    before = copy.deepcopy(payload)

    entries, error = normalize_tool_call_entries(payload)
    assert error is None
    entries[0]["arguments"]["command"] = "rewritten by dispatch"

    assert payload == before


def test_dispatch_of_four_calls_succeeds_twenty_times(monkeypatch):
    """A full local batch, executed twenty times, never loses an entry."""
    import model_tools

    calls_seen: list[str] = []

    def fake_handle(name, args, **kwargs):
        calls_seen.append(name)
        return json.dumps({"response": {"name": name, "command": args.get("command")}})

    monkeypatch.setattr(model_tools, "handle_function_call", fake_handle)

    for attempt in range(20):
        payload = _payload()
        entries, error = normalize_tool_call_entries(payload)
        assert error is None
        result = json.loads(
            dispatch_local_batch(
                entries,
                {"task_id": "batch-repeat", "session_id": "s", "tool_call_id": "tc"},
                user_task=None,
                enabled_tools=None,
                middleware_trace=[],
                enabled_toolsets=None,
                disabled_toolsets=None,
            )
        )
        assert result["total_count"] == 4, (attempt, result)
        assert result["success_count"] == 4, (attempt, result)
        assert [entry["response"]["command"] for entry in result["results"]] == [
            "echo 0", "echo 1", "echo 2", "echo 3",
        ]

    assert len(calls_seen) == 80


def test_parallel_normalization_has_no_shared_state_race():
    """Eight threads validating the same four-call payload must all agree."""
    payload = {"calls": json.dumps(_batch())}

    def validate(_index):
        entries, error = normalize_tool_call_entries(payload)
        return error, len(entries)

    with ThreadPoolExecutor(max_workers=8) as pool:
        outcomes = list(pool.map(validate, range(64)))

    assert outcomes == [(None, 4)] * 64


def test_dispatch_accepts_a_json_string_batch_defensively(monkeypatch):
    import model_tools

    monkeypatch.setattr(
        model_tools, "handle_function_call",
        lambda name, args, **kwargs: json.dumps({"response": args.get("command")}),
    )
    result = json.loads(
        dispatch_local_batch(
            json.dumps(_batch()), {"task_id": "batch-string"},
            user_task=None, enabled_tools=None, middleware_trace=[],
            enabled_toolsets=None, disabled_toolsets=None,
        )
    )

    assert result["total_count"] == 4
    assert result["success_count"] == 4


def test_rejection_logs_the_reason_and_the_raw_payload(caplog):
    with caplog.at_level(logging.WARNING, logger="tools.tool_search"):
        entries, error = normalize_tool_call_entries({"calls": []})

    assert entries == []
    assert "must be a non-empty array" in error
    assert "tool_call rejected" in caplog.text
    assert "raw payload" in caplog.text
    assert '"calls": []' in caplog.text


def test_a_malformed_calls_string_logs_the_parse_error(caplog):
    with caplog.at_level(logging.WARNING, logger="tools.tool_search"):
        entries, error = normalize_tool_call_entries({"calls": "[{not json"})

    assert entries == []
    assert "not valid JSON" in error
    assert "[{not json" in caplog.text


@pytest.mark.parametrize("bad", [None, 0, 4.5, {"calls": "null"}, {"calls": 7}])
def test_non_array_calls_are_rejected_with_a_payload_log(bad, caplog):
    with caplog.at_level(logging.WARNING, logger="tools.tool_search"):
        entries, error = normalize_tool_call_entries({"calls": bad})
    assert entries == []
    assert error
    assert "raw payload" in caplog.text


def test_deferred_schema_failure_logs_the_arguments(caplog):
    """Schema rejections (not just batch-shape ones) carry the payload too."""
    import tools.prism_terminal_tool  # noqa: F401 — registers prism_terminal
    from tools.tool_search_validation import validate_deferred_call_args

    with caplog.at_level(logging.WARNING, logger="tools.tool_search"):
        error = validate_deferred_call_args("prism_terminal", {"workdir": "/tmp"})

    assert error is not None
    assert "missing required" in error
    assert "argument validation failed" in caplog.text
    assert "workdir" in caplog.text
