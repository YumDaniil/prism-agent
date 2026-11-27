from __future__ import annotations

from types import SimpleNamespace

import pytest

from prism_cli.main import register_prism_gateway_handlers
from prism_core.actions import action_catalog_payload, resolve_action
from prism_core.adapters import hermes_compat
from prism_modes.registry import PRODUCTION_MODE_REGISTRY
from tui_gateway import server

register_prism_gateway_handlers(server)

MODE_IDS = ("universal", "coder", "research", "automation", "documents")
ACTION_UNAVAILABLE_CODE = 4034


class CatalogBackend:
    """Records the request Core hands the provider boundary."""

    def __init__(self, *, reasoning_status: str = "applied") -> None:
        self.requests = []
        self.reasoning_status = reasoning_status

    def execute(self, request, *, on_delta=None, on_agent=None, is_cancelled=None):
        self.requests.append(request)
        return hermes_compat.HermesExecutionResponse(
            answer="offline answer",
            reasoning_level=request.reasoning_level,
            reasoning_level_status=self.reasoning_status if request.reasoning_level else "not_requested",
        )

    def stream(self, request):
        raise AssertionError("prism.execute must not run a second provider request")


def _use_backend(monkeypatch, backend):
    monkeypatch.setattr(
        hermes_compat,
        "create_hermes_execution_backend",
        lambda runtime: backend if runtime == "live" else None,
    )


@pytest.mark.parametrize("mode", MODE_IDS)
def test_actions_catalog_returns_the_mode_set_with_unique_ids(mode: str) -> None:
    from tui_gateway.contracts.registry import METHODS

    response = server._methods["prism.actions.catalog"]("rpc-actions", {"mode": mode})

    payload = response["result"]
    METHODS["prism.actions.catalog"].result.model_validate(payload)
    assert payload == action_catalog_payload(mode)
    ids = [entry["id"] for entry in payload["actions"]]
    assert len(ids) == len(set(ids))
    assert all(set(entry) == {"id", "title", "hint", "instruction"} for entry in payload["actions"])


def test_actions_catalog_requires_a_known_mode() -> None:
    missing = server._methods["prism.actions.catalog"]("rpc-actions-missing", {})
    unknown = server._methods["prism.actions.catalog"]("rpc-actions-unknown", {"mode": "nonexistent"})

    assert missing["error"]["code"] == 4002
    assert unknown["error"]["code"] == 4002
    assert "nonexistent" in unknown["error"]["message"]


def test_execute_rejects_an_action_from_another_mode_without_calling_the_backend(monkeypatch) -> None:
    backend = CatalogBackend()
    _use_backend(monkeypatch, backend)

    response = server._methods["prism.execute"]("rpc-foreign-action", {
        "mode_id": "documents",
        "input": "Сожми отчёт.",
        "session_id": "stored-foreign-action",
        "action_id": "explain-code",
        "workspace": {},
    })

    assert response["error"]["code"] == ACTION_UNAVAILABLE_CODE
    assert "explain-code" in response["error"]["message"]
    assert "documents" in response["error"]["message"]
    assert backend.requests == []


def test_execute_rejects_an_unknown_action_id(monkeypatch) -> None:
    backend = CatalogBackend()
    _use_backend(monkeypatch, backend)

    response = server._methods["prism.execute"]("rpc-unknown-action", {
        "mode_id": "universal",
        "input": "hello",
        "session_id": "stored-unknown-action",
        "action_id": "does-not-exist",
        "workspace": {},
    })

    assert response["error"]["code"] == ACTION_UNAVAILABLE_CODE
    assert backend.requests == []


def test_execute_accepts_the_camel_case_action_and_reasoning_contract(monkeypatch) -> None:
    from tui_gateway.contracts.registry import METHODS

    backend = CatalogBackend()
    _use_backend(monkeypatch, backend)
    params = {
        "mode_id": "coder",
        "input": "Починить тест.",
        "session_id": "stored-camel-action",
        "actionId": "explain-code",
        "reasoningLevel": "medium",
        "workspace": {},
    }
    METHODS["prism.execute"].params.model_validate(params)

    response = server.handle_request({"id": "rpc-camel-action", "method": "prism.execute", "params": params})

    assert response is not None
    assert response["result"]["status"] == "success"
    sent = backend.requests[0]
    assert sent.user_input == "Починить тест."
    assert sent.action_id == "explain-code"
    assert sent.action_instruction == resolve_action("coder", "explain-code").instruction
    assert sent.generation_settings.reasoning_effort == "medium"
    assert sent.reasoning_level == "medium"


def test_execute_keeps_the_instruction_out_of_the_user_message(monkeypatch) -> None:
    backend = CatalogBackend()
    _use_backend(monkeypatch, backend)
    user_text = "Сравни два подхода к кешированию."
    instruction = resolve_action("research", "compare").instruction

    response = server._methods["prism.execute"]("rpc-instruction", {
        "mode_id": "research",
        "input": user_text,
        "session_id": "stored-instruction",
        "action_id": "compare",
        "workspace": {},
    })

    sent = backend.requests[0]
    assert response["result"]["action_id"] == "compare"
    assert sent.user_input == user_text
    assert sent.action_instruction == instruction
    assert instruction not in sent.user_input
    assert instruction not in response["result"]["final_answer"]


def test_execute_forwards_the_reasoning_level_to_the_provider_request(monkeypatch) -> None:
    backend = CatalogBackend()
    _use_backend(monkeypatch, backend)

    response = server._methods["prism.execute"]("rpc-reasoning", {
        "mode_id": "automation",
        "input": "Проверь шаги.",
        "session_id": "stored-reasoning",
        "action_id": "check-steps",
        "reasoning_level": "high",
        "workspace": {},
    })

    sent = backend.requests[0]
    assert sent.reasoning_level == "high"
    assert sent.generation_settings.reasoning_effort == "high"
    assert response["result"]["reasoning_level"] == "high"
    assert response["result"]["reasoning_level_status"] == "applied"


def test_execute_merges_the_reasoning_level_into_generation_settings(monkeypatch) -> None:
    backend = CatalogBackend()
    _use_backend(monkeypatch, backend)

    response = server._methods["prism.execute"]("rpc-reasoning-merge", {
        "mode_id": "coder",
        "input": "hello",
        "session_id": "stored-reasoning-merge",
        "reasoningLevel": "medium",
        "generation_settings": {"reasoning_effort": "auto", "max_response_tokens": 512},
        "workspace": {},
    })

    assert response["result"]["status"] == "success"
    sent = backend.requests[0]
    # One control on both sides: the level becomes the effort, it is not carried twice.
    assert sent.generation_settings.reasoning_effort == "medium"
    assert sent.generation_settings.max_response_tokens == 512
    assert sent.reasoning_level == "medium"


def test_execute_rejects_a_conflicting_reasoning_setting(monkeypatch) -> None:
    backend = CatalogBackend()
    _use_backend(monkeypatch, backend)

    response = server._methods["prism.execute"]("rpc-reasoning-conflict", {
        "mode_id": "coder",
        "input": "hello",
        "session_id": "stored-reasoning-conflict",
        "reasoningLevel": "high",
        "generation_settings": {"reasoning_effort": "off"},
        "workspace": {},
    })

    assert response["error"]["code"] == 4002
    assert backend.requests == []


def test_execute_rejects_an_invalid_reasoning_level(monkeypatch) -> None:
    backend = CatalogBackend()
    _use_backend(monkeypatch, backend)

    response = server._methods["prism.execute"]("rpc-bad-reasoning", {
        "mode_id": "universal",
        "input": "hello",
        "session_id": "stored-bad-reasoning",
        "reasoning_level": "extreme",
        "workspace": {},
    })

    assert response["error"]["code"] == 4002
    assert backend.requests == []


def test_execute_rejects_an_unknown_mode_with_a_named_4002(monkeypatch) -> None:
    backend = CatalogBackend()
    _use_backend(monkeypatch, backend)

    response = server.handle_request({
        "id": "rpc-unknown-mode",
        "method": "prism.execute",
        "params": {
            "mode_id": "Chat",
            "input": "hello",
            "session_id": "stored-unknown-mode",
            "workspace": {},
        },
    })

    assert response is not None
    assert response["error"]["code"] == 4002
    assert "Chat" in response["error"]["message"]
    assert "unknown Prism mode" in response["error"]["message"]
    assert backend.requests == []


def test_execute_runs_a_folder_mode_without_a_workspace_and_uses_the_whole_disk(monkeypatch) -> None:
    """A missing folder no longer disables files or asks the user to pick one."""
    backend = CatalogBackend()
    _use_backend(monkeypatch, backend)

    response = server.handle_request({
        "id": "rpc-no-workspace",
        "method": "prism.execute",
        "params": {
            "mode_id": "coder",
            "input": "Explain this snippet.",
            "session_id": "stored-no-workspace",
            "workspace": {},
        },
    })

    assert response is not None
    payload = response["result"]
    # Chat and ordinary tasks keep working; the provider request still runs.
    assert payload["status"] == "success"
    assert backend.requests[0].user_input == "Explain this snippet."
    # The turn gets the device-wide root and no folder-picker banner.
    assert backend.requests[0].workspace_context["workspace_root"] == "/"
    assert "workspace_required" not in payload
    assert "workspace_error" not in payload
    from prism_core.adapters.hermes_compat import _capabilities_to_toolsets
    from prism_modes.registry import PRODUCTION_MODE_REGISTRY

    enabled = _capabilities_to_toolsets(
        PRODUCTION_MODE_REGISTRY.get("coder").allowed_capabilities, True, True
    )
    assert {
        "prism_file_read", "prism_file_write", "prism_file_delete",
    } <= set(enabled)


def test_execute_forwards_an_explicit_home_workspace(monkeypatch) -> None:
    """An explicit existing folder is still honoured (home is inside the scope)."""
    from pathlib import Path

    backend = CatalogBackend()
    _use_backend(monkeypatch, backend)

    response = server._methods["prism.execute"]("rpc-home-workspace", {
        "mode_id": "universal",
        "input": "hello",
        "session_id": "stored-home-workspace",
        "workspace": {"workspace_root": str(Path.home())},
    })

    assert response["result"]["status"] == "success"
    assert backend.requests[0].workspace_context["workspace_root"] == str(Path.home().resolve())


def test_execute_tolerates_surrounding_whitespace_in_the_mode_id(monkeypatch) -> None:
    backend = CatalogBackend()
    _use_backend(monkeypatch, backend)

    response = server._methods["prism.execute"]("rpc-unregistered-mode", {
        "mode_id": "  coder  ",
        "input": "hello",
        "session_id": "stored-unregistered-mode",
        "workspace": {},
    })

    # Surrounding whitespace is tolerated, and the known mode still runs.
    assert "result" in response
    assert backend.requests[0].user_input == "hello"


@pytest.mark.parametrize("level", ["off", "low", "medium", "high", "xhigh", "max", "ultra"])
def test_execute_accepts_every_reasoning_level(monkeypatch, level: str) -> None:
    from tui_gateway.contracts.registry import METHODS

    backend = CatalogBackend()
    _use_backend(monkeypatch, backend)
    params = {
        "mode_id": "universal",
        "input": "hello",
        "session_id": f"stored-level-{level}",
        "reasoning_level": level,
        "workspace": {},
    }
    METHODS["prism.execute"].params.model_validate(params)

    response = server._methods["prism.execute"](f"rpc-level-{level}", params)

    expected = "max" if level == "ultra" else level
    sent = backend.requests[0]
    assert sent.reasoning_level == expected
    assert sent.generation_settings.reasoning_effort == expected
    assert response["result"]["reasoning_level"] == expected
    assert response["result"]["reasoning_level_status"] == "applied"
    METHODS["prism.execute"].result.model_validate(response["result"])


def test_execute_normalizes_ultra_inside_generation_settings(monkeypatch) -> None:
    backend = CatalogBackend()
    _use_backend(monkeypatch, backend)

    response = server._methods["prism.execute"]("rpc-settings-ultra", {
        "mode_id": "universal",
        "input": "hello",
        "session_id": "stored-settings-ultra",
        "generation_settings": {"reasoning_effort": "ultra"},
        "workspace": {},
    })

    sent = backend.requests[0]
    assert sent.generation_settings.reasoning_effort == "max"
    assert sent.reasoning_level == "max"
    assert response["result"]["reasoning_level"] == "max"


def test_execute_rejects_an_unknown_reasoning_level_in_generation_settings(monkeypatch) -> None:
    backend = CatalogBackend()
    _use_backend(monkeypatch, backend)

    response = server._methods["prism.execute"]("rpc-settings-bad", {
        "mode_id": "universal",
        "input": "hello",
        "session_id": "stored-settings-bad",
        "generation_settings": {"reasoning_effort": "extreme"},
        "workspace": {},
    })

    assert response["error"]["code"] == 4002
    assert backend.requests == []


def test_execute_result_contract_carries_only_applied_levels() -> None:
    from pydantic import ValidationError as PydanticValidationError

    from tui_gateway.contracts.prism import PrismExecuteResult

    payload = {"status": "success", "final_answer": "ok", "reasoning_level": "max"}
    PrismExecuteResult.model_validate(payload)

    with pytest.raises(PydanticValidationError):
        PrismExecuteResult.model_validate({**payload, "reasoning_level": "ultra"})


def test_capabilities_list_no_longer_advertises_terminal_readonly() -> None:
    response = server._methods["prism.capabilities.list"]("rpc-capabilities", {})

    modes = response["result"]["modes"]
    assert modes
    for mode in modes:
        assert "terminal_readonly" not in mode["capabilities"]


def test_execute_reports_unsupported_reasoning_end_to_end(monkeypatch) -> None:
    import hermes_cli.config as config_module
    import hermes_cli.oneshot as oneshot_module
    import hermes_cli.runtime_provider as runtime_provider_module
    import run_agent

    seen = {}

    class UnsupportedReasoningAgent:
        def __init__(self, **kwargs):
            self.init_kwargs = kwargs
            self.reasoning_config = kwargs.get("reasoning_config")
            self.api_mode = "chat_completions"
            seen["init"] = kwargs

        def _supports_reasoning_extra_body(self):
            return False

        def run_conversation(
            self,
            prompt,
            *,
            stream_callback=None,
            task_id=None,
            persist_user_display_kind=None,
            persist_user_display_metadata=None,
        ):
            seen["prompt"] = prompt
            seen["run_kwargs"] = {
                key: value
                for key, value in {
                    "persist_user_display_kind": persist_user_display_kind,
                    "persist_user_display_metadata": persist_user_display_metadata,
                }.items()
                if value is not None
            }
            return {"final_response": "live answer"}

        def close(self):
            seen["closed"] = True

    monkeypatch.setattr(config_module, "load_config", lambda: {})
    monkeypatch.setattr(
        oneshot_module, "_resolve_model_and_provider",
        lambda *_: SimpleNamespace(provider="openai", model="gpt-fixture"),
    )
    monkeypatch.setattr(runtime_provider_module, "resolve_runtime_provider", lambda **_: {})
    monkeypatch.setattr(run_agent, "AIAgent", UnsupportedReasoningAgent)
    monkeypatch.delenv("PRISM_MODEL_PROVIDER", raising=False)
    monkeypatch.delenv("PRISM_MODEL_NAME", raising=False)

    response = server._methods["prism.execute"]("rpc-unsupported-reasoning", {
        "mode_id": "universal",
        "input": "Разбери результат.",
        "session_id": "stored-unsupported-reasoning",
        "actionId": "review",
        "reasoningLevel": "high",
        "workspace": {},
    })

    payload = response["result"]
    instruction = resolve_action("universal", "review").instruction
    mode_fragment = PRODUCTION_MODE_REGISTRY.get("universal").system_prompt_fragment
    assert payload["status"] == "success"
    assert payload["action_id"] == "review"
    assert payload["reasoning_level"] == "high"
    assert payload["reasoning_level_status"] == "unsupported"
    assert seen["prompt"] == "Разбери результат."
    # Both the mode instruction and the action instruction reach the model, as one
    # system-level control; the user's message is untouched.  The default workspace
    # is the whole disk, so no "select a folder" note is injected.
    prefix = f"{mode_fragment}\n\n{instruction}"
    assert seen["init"]["ephemeral_system_prompt"].startswith(prefix)
    assert "не выбрана рабочая папка" not in seen["init"]["ephemeral_system_prompt"]
    assert mode_fragment in seen["init"]["ephemeral_system_prompt"]
    assert instruction in seen["init"]["ephemeral_system_prompt"]
    assert instruction not in seen["prompt"]
    assert mode_fragment not in seen["prompt"]
    # The action is marked on the persisted turn, but the instruction is not replayed.
    assert seen["run_kwargs"]["persist_user_display_kind"] == hermes_compat.ACTION_DISPLAY_KIND
    assert seen["run_kwargs"]["persist_user_display_metadata"] == {
        "mode_id": "universal",
        "action_id": "review",
        "action_title": resolve_action("universal", "review").title,
    }
    assert instruction not in str(seen["run_kwargs"]["persist_user_display_metadata"])
    assert seen["closed"] is True
