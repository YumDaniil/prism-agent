from __future__ import annotations

import re
from typing import Any

import pytest

from prism_core.actions import (
    ACTIONS_BY_MODE,
    UnknownActionError,
    action_catalog_payload,
    actions_for_mode,
    resolve_action,
)
from prism_core.adapters.hermes_compat import (
    ACTION_DISPLAY_KIND,
    HermesCompatibilityAdapter,
    HermesExecutionRequest,
    HermesExecutionResponse,
    HermesModelGateway,
    HermesRuntimeExecutionBackend,
)
from prism_core.contracts import GenerationSettings, ModeId, ModeRequest, UnknownModeError
from prism_core.registry import ModeRegistry
from tests.prism_core.test_contracts import make_definition

EXPECTED_ACTIONS = {
    ModeId.UNIVERSAL: ["plan", "review"],
    ModeId.CODER: ["plan", "test", "debug", "fix", "explain-code"],
    ModeId.RESEARCH: ["sources", "compare", "summarize", "fact-check"],
    ModeId.AUTOMATION: ["scenario", "check-steps", "run", "rollback"],
    ModeId.DOCUMENTS: ["compose", "shorten", "translate", "review"],
}


class RecordingRunner:
    def __init__(self) -> None:
        self.calls: list[HermesExecutionRequest] = []

    def execute(self, request: HermesExecutionRequest, *, on_delta=None, on_agent=None, is_cancelled=None):
        self.calls.append(request)
        return HermesExecutionResponse(answer="offline result")

    def stream(self, request):
        return iter(("offline result",))


@pytest.mark.parametrize("mode_id", list(ModeId))
def test_every_mode_exposes_exactly_the_agreed_action_set(mode_id: ModeId) -> None:
    actions = actions_for_mode(mode_id)

    assert [action.id for action in actions] == EXPECTED_ACTIONS[mode_id]
    assert len({action.id for action in actions}) == len(actions)


@pytest.mark.parametrize("mode_id", list(ModeId))
def test_every_action_is_latin_kebab_case_with_russian_client_text(mode_id: ModeId) -> None:
    for action in actions_for_mode(mode_id):
        assert re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", action.id)
        assert action.title.strip() and action.hint.strip() and action.instruction.strip()
        for value in (action.title, action.hint, action.instruction):
            assert re.search(r"[А-Яа-яЁё]", value)
        # The instruction addresses the model directly, never a "system".
        assert "систем" not in action.instruction.lower()
        assert action.instruction.endswith(".")
        assert len(action.instruction) >= 40


def test_catalog_payload_is_the_exact_wire_shape() -> None:
    payload = action_catalog_payload("coder")

    assert set(payload) == {"mode", "actions"}
    assert payload["mode"] == "coder"
    assert [set(entry) for entry in payload["actions"]] == [{"id", "title", "hint", "instruction"}] * len(payload["actions"])
    assert {entry["id"] for entry in payload["actions"]} == set(EXPECTED_ACTIONS[ModeId.CODER])


def test_catalog_rejects_an_unknown_mode() -> None:
    with pytest.raises(UnknownModeError):
        actions_for_mode("nonexistent")
    with pytest.raises(UnknownModeError):
        action_catalog_payload("nonexistent")


def test_resolve_action_rejects_blank_and_foreign_ids() -> None:
    assert resolve_action("universal", "plan").id == "plan"
    with pytest.raises(UnknownActionError):
        resolve_action("coder", "sources")
    with pytest.raises(UnknownActionError):
        resolve_action("documents", "explain-code")
    with pytest.raises(UnknownActionError):
        resolve_action("universal", "   ")


def test_mode_request_rejects_a_foreign_action_for_its_mode() -> None:
    definition = make_definition(ModeId.CODER)
    request = ModeRequest("hello", ModeId.CODER, {}, "session-1", action_id="sources")

    with pytest.raises(UnknownActionError):
        request.validate_against(definition)


def test_mode_request_accepts_its_own_action() -> None:
    definition = make_definition(ModeId.CODER)
    request = ModeRequest("hello", ModeId.CODER, {}, "session-1", action_id="explain-code")

    request.validate_against(definition)

    assert request.action_id == "explain-code"


def test_adapter_passes_the_instruction_separately_from_the_user_text() -> None:
    runner = RecordingRunner()
    adapter = HermesCompatibilityAdapter(ModeRegistry((make_definition(),)), runner)
    request = ModeRequest("hello", ModeId.UNIVERSAL, {}, "session-1", action_id="plan")

    adapter.execute(request)

    sent = runner.calls[0]
    instruction = resolve_action("universal", "plan").instruction
    assert sent.user_input == "hello"
    assert sent.system_prompt_fragment == make_definition().system_prompt_fragment
    assert sent.action_id == "plan"
    assert sent.action_title == resolve_action("universal", "plan").title
    assert sent.action_instruction == instruction
    assert instruction not in sent.user_input
    assert sent.task_id == "session-1"


def test_adapter_rejects_a_foreign_action_before_the_backend_runs() -> None:
    runner = RecordingRunner()
    adapter = HermesCompatibilityAdapter(ModeRegistry((make_definition(ModeId.CODER),)), runner)
    request = ModeRequest("hello", ModeId.CODER, {}, "session-1", action_id="review")

    with pytest.raises(UnknownActionError):
        adapter.execute(request)

    assert runner.calls == []


def test_gateway_reports_an_unknown_mode_as_a_request_error() -> None:
    runner = RecordingRunner()
    gateway = HermesModelGateway(HermesCompatibilityAdapter(ModeRegistry((make_definition(),)), runner))

    result = gateway.complete({"mode": "Chat", "input": "hello", "session_id": "session-1"})

    assert result.status.value == "error"
    assert result.error == "unknown_mode"
    assert result.error != "provider_error"
    assert runner.calls == []


def test_gateway_reports_the_selected_action_and_reasoning_status() -> None:
    class ReasoningRunner(RecordingRunner):
        def execute(self, request, *, on_delta=None, on_agent=None, is_cancelled=None):
            self.calls.append(request)
            return HermesExecutionResponse(
                answer="done",
                reasoning_level=request.reasoning_level,
                reasoning_level_status="applied",
            )

    runner = ReasoningRunner()
    gateway = HermesModelGateway(HermesCompatibilityAdapter(ModeRegistry((make_definition(),)), runner))

    result = gateway.complete({
        "mode": "universal",
        "input": "hello",
        "session_id": "session-1",
        "action_id": "review",
        "generation_settings": {"reasoning_effort": "medium"},
    })

    assert result.metadata["action_id"] == "review"
    assert result.metadata["reasoning_level"] == "medium"
    assert result.metadata["reasoning_level_status"] == "applied"


class _FakeAgent:
    """Minimal AIAgent stand-in: records what the backend sends to the model."""

    def __init__(self, *, supports_reasoning: bool, **kwargs) -> None:
        self.init_kwargs = kwargs
        self.reasoning_config = kwargs.get("reasoning_config")
        self.api_mode = "chat_completions"
        self._supports = supports_reasoning
        self.prompt = None
        self.closed = False
        self.task_id = None
        self.run_kwargs: dict[str, Any] = {}

    def _supports_reasoning_extra_body(self) -> bool:
        return self._supports

    def run_conversation(
        self,
        prompt,
        *,
        stream_callback=None,
        task_id=None,
        persist_user_display_kind=None,
        persist_user_display_metadata=None,
    ):
        self.prompt = prompt
        self.task_id = task_id
        self.run_kwargs: dict[str, Any] = {
            key: value
            for key, value in {
                "persist_user_display_kind": persist_user_display_kind,
                "persist_user_display_metadata": persist_user_display_metadata,
            }.items()
            if value is not None
        }
        return {"final_response": "live answer"}

    def close(self) -> None:
        self.closed = True


def _install_fake_agent(monkeypatch, *, supports_reasoning: bool):
    import hermes_cli.config as config_module
    import hermes_cli.oneshot as oneshot_module
    import hermes_cli.runtime_provider as runtime_provider_module
    import run_agent

    from types import SimpleNamespace

    agents: list[_FakeAgent] = []

    def factory(**kwargs):
        agent = _FakeAgent(supports_reasoning=supports_reasoning, **kwargs)
        agents.append(agent)
        return agent

    monkeypatch.setattr(config_module, "load_config", lambda: {})
    monkeypatch.setattr(
        oneshot_module, "_resolve_model_and_provider",
        lambda *_: SimpleNamespace(provider="openai", model="gpt-fixture"),
    )
    monkeypatch.setattr(runtime_provider_module, "resolve_runtime_provider", lambda **_: {})
    monkeypatch.setattr(run_agent, "AIAgent", factory)
    monkeypatch.delenv("PRISM_MODEL_PROVIDER", raising=False)
    monkeypatch.delenv("PRISM_MODEL_NAME", raising=False)
    return agents


def test_live_backend_sends_the_instruction_as_an_ephemeral_system_prompt(monkeypatch) -> None:
    agents = _install_fake_agent(monkeypatch, supports_reasoning=False)
    instruction = resolve_action("research", "fact-check").instruction
    request = HermesExecutionRequest(
        user_input="проверь отчёт",
        session_id="stored-session",
        workspace_context={},
        mode_id="research",
        mode_version="1.0.0",
        system_prompt_fragment="safe test mode",
        action_id="fact-check",
        action_instruction=instruction,
    )

    result = HermesRuntimeExecutionBackend().execute(request)

    agent = agents[0]
    assert result.answer == "live answer"
    # Both controls reach the model: the mode instruction first, then the action's own.
    prompt = agent.init_kwargs["ephemeral_system_prompt"]
    assert prompt == f"safe test mode\n\n{instruction}"
    assert "safe test mode" in prompt
    assert instruction in prompt
    assert agent.prompt == "проверь отчёт"
    assert instruction not in agent.prompt
    assert "safe test mode" not in agent.prompt


def test_live_backend_sends_the_mode_instruction_without_an_action(monkeypatch) -> None:
    agents = _install_fake_agent(monkeypatch, supports_reasoning=False)
    request = HermesExecutionRequest(
        user_input="hello",
        session_id="stored-session",
        workspace_context={},
        mode_id="universal",
        mode_version="1.0.0",
        system_prompt_fragment="safe test mode",
    )

    HermesRuntimeExecutionBackend().execute(request)

    assert agents[0].init_kwargs["ephemeral_system_prompt"] == "safe test mode"
    assert agents[0].prompt == "hello"


def test_live_backend_keeps_the_old_shape_when_the_mode_instruction_is_empty(monkeypatch) -> None:
    agents = _install_fake_agent(monkeypatch, supports_reasoning=False)
    instruction = resolve_action("universal", "review").instruction
    request = HermesExecutionRequest(
        user_input="hello",
        session_id="stored-session",
        workspace_context={},
        mode_id="universal",
        mode_version="1.0.0",
        system_prompt_fragment="   ",
        action_id="review",
        action_instruction=instruction,
    )

    HermesRuntimeExecutionBackend().execute(request)

    assert agents[0].init_kwargs["ephemeral_system_prompt"] == instruction
    assert agents[0].prompt == "hello"


def test_live_backend_sends_no_system_prompt_when_nothing_is_declared(monkeypatch) -> None:
    agents = _install_fake_agent(monkeypatch, supports_reasoning=False)
    request = HermesExecutionRequest(
        user_input="hello",
        session_id="stored-session",
        workspace_context={},
        mode_id="universal",
        mode_version="1.0.0",
        system_prompt_fragment="",
    )

    HermesRuntimeExecutionBackend().execute(request)

    assert "ephemeral_system_prompt" not in agents[0].init_kwargs
    assert agents[0].prompt == "hello"


def test_live_backend_marks_the_action_in_history_without_replaying_the_instruction(monkeypatch) -> None:
    agents = _install_fake_agent(monkeypatch, supports_reasoning=False)
    action = resolve_action("research", "compare")
    request = HermesExecutionRequest(
        user_input="сравни подходы к кешированию",
        session_id="stored-session",
        workspace_context={},
        mode_id="research",
        mode_version="1.0.0",
        system_prompt_fragment="safe test mode",
        action_id="compare",
        action_title=action.title,
        action_instruction=action.instruction,
    )

    HermesRuntimeExecutionBackend().execute(request)

    agent = agents[0]
    assert agent.run_kwargs["persist_user_display_kind"] == ACTION_DISPLAY_KIND
    assert agent.run_kwargs["persist_user_display_metadata"] == {
        "mode_id": "research",
        "action_id": "compare",
        "action_title": action.title,
    }
    # The mark is history-only: the provider receives exactly the user's text.
    assert agent.prompt == "сравни подходы к кешированию"
    assert action.instruction not in agent.prompt
    assert action.instruction not in str(agent.run_kwargs["persist_user_display_metadata"])


def test_live_backend_leaves_history_unmarked_when_no_action_was_chosen(monkeypatch) -> None:
    agents = _install_fake_agent(monkeypatch, supports_reasoning=False)
    request = HermesExecutionRequest(
        user_input="hello",
        session_id="stored-session",
        workspace_context={},
        mode_id="universal",
        mode_version="1.0.0",
        system_prompt_fragment="safe test mode",
    )

    HermesRuntimeExecutionBackend().execute(request)

    assert "persist_user_display_kind" not in agents[0].run_kwargs
    assert "persist_user_display_metadata" not in agents[0].run_kwargs


def test_live_backend_applies_a_supported_reasoning_level(monkeypatch) -> None:
    agents = _install_fake_agent(monkeypatch, supports_reasoning=True)
    request = HermesExecutionRequest(
        user_input="hello",
        session_id="stored-session",
        workspace_context={},
        mode_id="universal",
        mode_version="1.0.0",
        system_prompt_fragment="safe test mode",
        reasoning_level="high",
        generation_settings=GenerationSettings(reasoning_effort="high"),
    )

    result = HermesRuntimeExecutionBackend().execute(request)

    assert agents[0].init_kwargs["reasoning_config"] == {"enabled": True, "effort": "high"}
    assert agents[0].reasoning_config == {"enabled": True, "effort": "high"}
    assert result.reasoning_level == "high"
    assert result.reasoning_level_status == "applied"


def test_live_backend_reports_unsupported_reasoning_instead_of_sending_it(monkeypatch) -> None:
    agents = _install_fake_agent(monkeypatch, supports_reasoning=False)
    request = HermesExecutionRequest(
        user_input="hello",
        session_id="stored-session",
        workspace_context={},
        mode_id="universal",
        mode_version="1.0.0",
        system_prompt_fragment="safe test mode",
        reasoning_level="low",
        generation_settings=GenerationSettings(reasoning_effort="low"),
    )

    result = HermesRuntimeExecutionBackend().execute(request)

    assert agents[0].reasoning_config == {"enabled": False}
    assert result.reasoning_level == "low"
    assert result.reasoning_level_status == "unsupported"


def test_live_backend_does_not_request_reasoning_when_no_level_was_selected(monkeypatch) -> None:
    agents = _install_fake_agent(monkeypatch, supports_reasoning=True)
    request = HermesExecutionRequest(
        user_input="hello",
        session_id="stored-session",
        workspace_context={},
        mode_id="universal",
        mode_version="1.0.0",
        system_prompt_fragment="safe test mode",
    )

    result = HermesRuntimeExecutionBackend().execute(request)

    assert "reasoning_config" not in agents[0].init_kwargs
    assert result.reasoning_level is None
    assert result.reasoning_level_status == "not_requested"


def test_action_catalog_covers_every_mode() -> None:
    assert set(ACTIONS_BY_MODE) == set(ModeId)
