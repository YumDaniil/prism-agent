import json

from tools import prism_schedule_tool


def test_schedule_read_lists_jobs_without_mutation_approval(monkeypatch):
    calls = []
    monkeypatch.setattr(prism_schedule_tool, "_is_prism_session", lambda: True)
    monkeypatch.setattr(prism_schedule_tool, "_dispatch_cronjob", lambda args, **kw: calls.append((args, kw)) or '{"jobs": []}')
    monkeypatch.setattr(
        prism_schedule_tool,
        "request_prism_action_approval",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(AssertionError("list is read-only")),
    )

    result = prism_schedule_tool._handle_prism_schedule({"action": "list"}, session_id="runtime")

    assert json.loads(result) == {"jobs": []}
    assert calls == [({"action": "list"}, {"task_id": None, "session_id": "runtime"})]


def test_schedule_mutation_is_approved_before_dispatch(monkeypatch):
    events = []
    dispatched = []
    monkeypatch.setattr(prism_schedule_tool, "_is_prism_session", lambda: True)

    def approve(tool_name, args, **kwargs):
        events.append("approval")
        assert tool_name == "prism_cronjob_manage"
        assert args["action"] == "create"
        return None

    def dispatch(args, **kwargs):
        events.append("dispatch")
        dispatched.append((args, kwargs))
        return '{"success": true}'

    monkeypatch.setattr(prism_schedule_tool, "request_prism_action_approval", approve)
    monkeypatch.setattr(prism_schedule_tool, "_dispatch_cronjob", dispatch)

    result = prism_schedule_tool._handle_prism_schedule(
        {"action": "create", "schedule": "in 30m", "prompt": "Check the project"},
        task_id="task-1",
        session_id="runtime-1",
    )

    assert json.loads(result)["success"] is True
    assert events == ["approval", "dispatch"]
    assert dispatched == [(
        {"action": "create", "schedule": "in 30m", "prompt": "Check the project"},
        {"task_id": "task-1", "session_id": "runtime-1"},
    )]


def test_denied_schedule_mutation_never_reaches_cron_backend(monkeypatch):
    dispatched = []
    monkeypatch.setattr(prism_schedule_tool, "_is_prism_session", lambda: True)
    monkeypatch.setattr(
        prism_schedule_tool,
        "request_prism_action_approval",
        lambda *_args, **_kwargs: "BLOCKED: denied",
    )
    monkeypatch.setattr(
        prism_schedule_tool,
        "_dispatch_cronjob",
        lambda *args, **kwargs: dispatched.append((args, kwargs)) or "unexpected",
    )

    result = json.loads(prism_schedule_tool._handle_prism_schedule(
        {"action": "remove", "job_id": "job-1"}, session_id="runtime-1"
    ))

    assert result["success"] is False
    assert "BLOCKED" in result["error"]
    assert dispatched == []


def test_schedule_tool_rejects_direct_calls_outside_prism(monkeypatch):
    dispatched = []
    monkeypatch.setattr(prism_schedule_tool, "_is_prism_session", lambda: False)
    monkeypatch.setattr(
        prism_schedule_tool,
        "_dispatch_cronjob",
        lambda *args, **kwargs: dispatched.append((args, kwargs)) or "unexpected",
    )

    result = json.loads(prism_schedule_tool._handle_prism_schedule({"action": "list"}))

    assert result["success"] is False
    assert "Prism session" in result["error"]
    assert dispatched == []
