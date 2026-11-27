from __future__ import annotations

import pytest

from prism_cli.private_beta_providers import (
    _PRIVATE_BETA_DIRECT_PROVIDER_IDS as _DIRECT_PROVIDER_IDS,
    private_beta_api_key_environment_name,
    private_beta_direct_provider_ids,
)
from prism_core.adapters.hermes_compat import _resolve_prism_model_route


# The routes Prism's own overlay owns a credential variable for. The runtime
# also runs shared-registry API-key routes (zai, gemini, …) whose credential
# comes from `providers`; those are covered separately below because their
# model ids must be resolved by the shared catalog, not by a Prism sentinel.
_PRIVATE_BETA_DIRECT_PROVIDER_IDS = sorted(_DIRECT_PROVIDER_IDS)
# Every route the runtime may execute (overlay IDs plus shared-registry ones).
_SERVICE_PROVIDER_IDS = sorted(private_beta_direct_provider_ids())

# 0.1.10.61: a route is granted by its saved key, never by the
# `PRISM_PRIVATE_BETA_BUILD` flag. The Flutter client starts the core without
# the parent environment, so the flag is absent and must not refuse a keyed
# route. This is the exact text the one decision point emits.
_MISSING_KEY = "не имеет сохранённого ключа"


@pytest.mark.parametrize(("provider", "message"), [
    ("opencode-go", _MISSING_KEY),
    ("opencode-free", "Unsupported Prism model provider"),
])
def test_non_public_provider_is_rejected_as_a_default_without_a_saved_key(provider, message):
    environment = {
        "PRISM_MODEL_PROVIDER": provider,
        "PRISM_MODEL_NAME": "fixture-model",
    }

    with pytest.raises(ValueError, match=message):
        _resolve_prism_model_route(environment)


@pytest.mark.parametrize(("provider", "message"), [
    ("opencode-go", _MISSING_KEY),
    ("opencode-free", "Unsupported Prism model provider"),
])
def test_private_beta_provider_route_requires_its_own_credential(provider, message):
    """0.1.10.60: a saved key grants the route; without one the answer names it."""
    environment = {
        "PRISM_PRIVATE_BETA_BUILD": "1",
        "PRISM_PRIVATE_BETA_ENABLED_PROVIDERS": "opencode-go,opencode-zen,minimax,deepseek,ollama-cloud",
    }

    with pytest.raises(ValueError, match=message):
        _resolve_prism_model_route(
            environment,
            {"provider": provider, "model": "fixture-model"},
        )


@pytest.mark.parametrize("provider", ["zai", "gemini", "kimi-coding", "openrouter", "deepseek", "commandcode"])
def test_saved_key_grants_a_route_even_when_the_bundle_list_names_another(provider):
    """A provider with a saved key is allowed, exactly like alpha-ai (0.1.10.60)."""
    key_environment_name = private_beta_api_key_environment_name(provider)
    assert key_environment_name
    environment = {
        "PRISM_PRIVATE_BETA_BUILD": "1",
        "PRISM_PRIVATE_BETA_ENABLED_PROVIDERS": "alpha-ai",
        "PRISM_PRIVATE_BETA_ACTIVE_PROVIDER": "alpha-ai",
        key_environment_name: f"synthetic-{provider}-saved-key",
    }

    assert _resolve_prism_model_route(
        environment,
        {"provider": provider, "model": "fixture-model"},
    ) == (provider, "fixture-model")


@pytest.mark.parametrize("provider", ["texno-codex", "custom:texno-codex"])
def test_removed_texno_alias_is_rejected_from_explicit_selection(provider):
    with pytest.raises(ValueError, match="Unsupported Prism model provider"):
        _resolve_prism_model_route(
            {},
            {"provider": provider, "model": "gpt-6-luna"},
        )


@pytest.mark.parametrize("provider", _SERVICE_PROVIDER_IDS)
def test_direct_private_beta_selection_without_a_key_names_the_missing_credential(provider):
    """0.1.10.61: no flag, no key — a refusal that says which key is missing.

    The old behaviour raised "Private-beta provider routes are unavailable in
    this build" before the credential check, so a person who had saved a key
    saw a build complaint instead of their route running.
    """
    with pytest.raises(ValueError, match=f"{provider} {_MISSING_KEY}") as caught:
        _resolve_prism_model_route(
            {},
            {"provider": provider, "model": "fixture-model"},
        )
    assert provider in str(caught.value)


@pytest.mark.parametrize("provider", _SERVICE_PROVIDER_IDS)
def test_direct_private_beta_selection_with_a_key_resolves_without_the_build_flag(provider):
    """0.1.10.61: a saved key alone grants the route — no `PRISM_PRIVATE_BETA_BUILD`."""
    key_environment_name = private_beta_api_key_environment_name(provider)
    assert key_environment_name is not None
    environment = {
        key_environment_name: f"synthetic-{provider}-saved-key",
    }
    if provider == "azure-foundry":
        environment["AZURE_FOUNDRY_BASE_URL"] = "https://resource.example.invalid/openai/v1"

    assert _resolve_prism_model_route(
        environment,
        {"provider": provider, "model": "fixture-model"},
    ) == (provider, "fixture-model")


@pytest.mark.parametrize("provider", _SERVICE_PROVIDER_IDS)
def test_direct_private_beta_default_route_resolves_when_enabled(provider):
    key_environment_name = private_beta_api_key_environment_name(provider)
    assert key_environment_name is not None
    environment = {
        "PRISM_PRIVATE_BETA_BUILD": "1",
        "PRISM_PRIVATE_BETA_ENABLED_PROVIDERS": ",".join(_SERVICE_PROVIDER_IDS),
        "PRISM_PRIVATE_BETA_ACTIVE_PROVIDER": provider,
        "PRISM_MODEL_PROVIDER": provider,
        "PRISM_MODEL_NAME": "fixture-model",
        key_environment_name: f"synthetic-{provider}-route-sentinel",
    }
    if provider == "azure-foundry":
        environment["AZURE_FOUNDRY_BASE_URL"] = "https://resource.example.invalid/openai/v1"

    assert _resolve_prism_model_route(environment) == (provider, "fixture-model")


def test_default_env_route_with_a_key_resolves_without_the_build_flag():
    """The env route (`PRISM_MODEL_PROVIDER`/`PRISM_MODEL_NAME`) follows the same rule."""
    provider = "deepseek"
    key_environment_name = private_beta_api_key_environment_name(provider)
    assert key_environment_name == "DEEPSEEK_API_KEY"
    environment = {
        "PRISM_MODEL_PROVIDER": provider,
        "PRISM_MODEL_NAME": "fixture-model",
        key_environment_name: "synthetic-deepseek-saved-key",
    }

    assert _resolve_prism_model_route(environment) == (provider, "fixture-model")


def test_the_gate_covers_every_route_the_runtime_may_execute():
    """Guard: the overlay IDs are a subset of the routes the gate accepts."""
    direct = private_beta_direct_provider_ids()
    assert set(_PRIVATE_BETA_DIRECT_PROVIDER_IDS) <= set(direct)
    assert {"commandcode", "deepseek", "openrouter", "anthropic"} <= set(direct)
    assert "opencode-free" not in direct
