from types import SimpleNamespace

import pytest

from prism_core.adapters.hermes_compat import (
    HermesExecutionRequest,
    HermesRuntimeExecutionBackend,
    _resolve_prism_model_route,
)


def test_private_beta_opencode_go_route_uses_the_active_keyed_provider_id():
    environment = {
        "PRISM_PRIVATE_BETA_BUILD": "1",
        "PRISM_PRIVATE_BETA_ENABLED_PROVIDERS": "opencode-go,opencode-zen,minimax,deepseek,ollama-cloud",
        "PRISM_PRIVATE_BETA_ACTIVE_PROVIDER": "opencode-go",
        "OPENCODE_GO_API_KEY": "synthetic-opencode-go-selection-sentinel",
    }

    assert _resolve_prism_model_route(environment, {
        "provider": "opencode-go",
        "model": "fixture-go-model",
    }) == ("opencode-go", "fixture-go-model")


@pytest.mark.parametrize(("provider_id", "key_env"), [
    ("opencode-go", "OPENCODE_GO_API_KEY"),
    ("opencode-zen", "OPENCODE_ZEN_API_KEY"),
    ("minimax", "MINIMAX_API_KEY"),
    ("deepseek", "DEEPSEEK_API_KEY"),
    ("ollama-cloud", "OLLAMA_API_KEY"),
])
def test_private_beta_direct_provider_routes_reach_their_registered_profile(provider_id, key_env):
    environment = {
        "PRISM_PRIVATE_BETA_BUILD": "1",
        "PRISM_PRIVATE_BETA_ENABLED_PROVIDERS": "opencode-go,opencode-zen,minimax,deepseek,ollama-cloud",
        "PRISM_PRIVATE_BETA_ACTIVE_PROVIDER": provider_id,
        key_env: f"synthetic-{provider_id}-selection-sentinel",
        "PRISM_MODEL_PROVIDER": provider_id,
        "PRISM_MODEL_NAME": "fixture-account-model",
    }
    selection = {"provider": provider_id, "model": "fixture-account-model"}

    assert _resolve_prism_model_route(environment, selection) == (provider_id, "fixture-account-model")
    assert _resolve_prism_model_route(environment) == (provider_id, "fixture-account-model")



@pytest.mark.parametrize(("provider", "model"), [
    ("openai-codex", "gpt-6-luna"),
    ("custom:unlisted-provider", "gpt-6-luna"),
])
def test_private_beta_rejects_routes_outside_the_provider_allowlist(provider, model):
    environment = {
        "PRISM_PRIVATE_BETA_BUILD": "1",
        "PRISM_PRIVATE_BETA_ENABLED_PROVIDERS": "opencode-go,opencode-zen,minimax,deepseek,ollama-cloud",
    }

    with pytest.raises(ValueError):
        _resolve_prism_model_route(environment, {"provider": provider, "model": model})


def test_private_beta_backend_rejects_retired_codex_route_before_provider_resolution(monkeypatch):
    import hermes_cli.config as config_module
    import hermes_cli.oneshot as oneshot_module
    import hermes_cli.runtime_provider as runtime_provider_module
    import run_agent

    config = {"model": {"provider": "openai-codex", "default": "gpt-6-luna"}}
    observed = {}
    monkeypatch.setenv("PRISM_PRIVATE_BETA_BUILD", "1")
    monkeypatch.setenv("PRISM_PRIVATE_BETA_ENABLED_PROVIDERS", "alpha-ai")
    monkeypatch.setattr(config_module, "load_config", lambda: config)

    def resolve_choice(config_arg, model, provider):
        observed["choice"] = (provider, model)
        return SimpleNamespace(provider=provider, model=model)

    def resolve_runtime(*, requested, target_model):
        observed["runtime"] = (requested, target_model)
        return {"provider": requested, "requested_provider": requested}

    class FakeAgent:
        def __init__(self, **kwargs):
            observed["agent"] = (kwargs["requested_provider"], kwargs["model"])

        def run_conversation(self, prompt, *, stream_callback=None, task_id=None):
            return {"final_response": "selected route used", "api_calls": 1}

        def close(self):
            observed["closed"] = True

    monkeypatch.setattr(oneshot_module, "_resolve_model_and_provider", resolve_choice)
    monkeypatch.setattr(runtime_provider_module, "resolve_runtime_provider", resolve_runtime)
    monkeypatch.setattr(run_agent, "AIAgent", FakeAgent)

    request = HermesExecutionRequest(
        user_input="hello",
        session_id="stored-session",
        workspace_context={"model_selection": {"provider": "openai-codex", "model": "gpt-6-luna"}},
        mode_id="universal",
        mode_version="1.0.0",
        system_prompt_fragment="safe test mode",
    )
    # 0.1.10.60: the message now names the rejected route instead of saying
    # "not supported" without saying what.
    with pytest.raises(ValueError, match="Unsupported Prism model provider: openai-codex"):
        HermesRuntimeExecutionBackend().execute(request)
    assert observed == {}


def test_private_beta_default_codex_route_is_rejected():
    environment = {
        "PRISM_PRIVATE_BETA_BUILD": "1",
        "PRISM_PRIVATE_BETA_ENABLED_PROVIDERS": "alpha-ai",
        "PRISM_MODEL_PROVIDER": "openai-codex",
        "PRISM_MODEL_NAME": "gpt-6-luna",
    }

    with pytest.raises(ValueError, match="Unsupported Prism model provider"):
        _resolve_prism_model_route(environment)


def test_private_beta_saved_key_grants_the_route_independently_of_the_bundle_list():
    """0.1.10.60: the enabled list no longer vetoes a provider that has a key."""
    environment = {
        "PRISM_PRIVATE_BETA_BUILD": "1",
        "PRISM_PRIVATE_BETA_ENABLED_PROVIDERS": "opencode-go,opencode-zen,minimax,deepseek,ollama-cloud",
        "OPENCODE_GO_API_KEY": "synthetic-saved-key-sentinel",
    }

    selection = {"provider": "opencode-go", "model": "gpt-5.6-luna"}
    assert _resolve_prism_model_route(environment, selection) == ("opencode-go", "gpt-5.6-luna")

    # The keyless free tier is still not a Prism route.
    with pytest.raises(ValueError, match="Unsupported Prism model provider"):
        _resolve_prism_model_route(
            environment, {"provider": "opencode-free", "model": "fixture-free-model"}
        )

