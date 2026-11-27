import json
import pytest

from prism_cli.private_beta_providers import (
    merge_private_beta_custom_providers,
    validate_private_beta_runtime_home,
)

# 0.1.10.61: one route gate, one refusal — the provider has no saved key.
NO_SAVED_KEY = "не имеет сохранённого ключа"


def test_private_beta_overlay_keeps_only_enabled_routes_without_model_or_secret_literals():
    existing = [
        {
            "name": "Local service",
            "base_url": "http://127.0.0.1:11434/v1",
            "api_mode": "chat_completions",
            "key_env": "LOCAL_SERVICE_API_KEY",
        },
        {
            "name": "Alpha AI",
            "base_url": "https://old.example.invalid/v1",
            "api_mode": "chat_completions",
            "key_env": "PRISM_PRIVATE_BETA_ALPHA_AI_API_KEY",
        },
    ]
    settings = {
        "alpha-ai": {
            "base_url": "https://alpha.example.invalid/v1",
            "api_mode": "chat_completions",
        },
    }

    merged = merge_private_beta_custom_providers(
        existing,
        settings,
        enabled_provider_ids={"alpha-ai"},
    )

    assert merged == [
        existing[0],
        {
            "name": "Alpha AI",
            "base_url": "https://alpha.example.invalid/v1",
            "api_mode": "chat_completions",
            "key_env": "PRISM_PRIVATE_BETA_ALPHA_AI_API_KEY",
        },
    ]
    assert all("api_key" not in entry for entry in merged)
    assert all("models" not in entry for entry in merged)


def test_overlay_ignores_unregistered_settings_and_preserves_user_custom_provider():
    user_row = {
        "name": "My local provider",
        "base_url": "http://127.0.0.1:1234/v1",
        "api_mode": "chat_completions",
        "key_env": "MY_LOCAL_PROVIDER_API_KEY",
    }
    saved_settings = {
        "unlisted-provider": {
            "base_url": "https://legacy.example.invalid/v1",
            "api_mode": "chat_completions",
        }
    }

    merged = merge_private_beta_custom_providers(
        [user_row],
        saved_settings,
        enabled_provider_ids={"opencode-go"},
    )

    assert merged == [user_row]
    assert saved_settings["unlisted-provider"]["base_url"] == "https://legacy.example.invalid/v1"


def test_runtime_overlay_requires_the_app_owned_home_for_both_runtime_namespaces(tmp_path, monkeypatch):
    user_home = tmp_path / "user"
    private_home = user_home / "Library" / "Application Support" / "Prism Agent" / "Private Beta" / "Runtime"
    private_home.mkdir(parents=True)
    monkeypatch.setenv("HOME", str(user_home))

    assert validate_private_beta_runtime_home(private_home, private_home, private_home) == private_home.resolve()

    with pytest.raises(ValueError):
        validate_private_beta_runtime_home(private_home, user_home / ".hermes", private_home)

    with pytest.raises(ValueError):
        validate_private_beta_runtime_home(user_home / ".hermes", user_home / ".hermes", user_home / ".hermes")


def test_private_beta_overlay_accepts_isolated_core_preview_home(tmp_path, monkeypatch):
    from prism_cli import private_beta_providers

    runtime_home = tmp_path / "core-preview" / "home"
    runtime_home.mkdir(parents=True)
    # The production guard only accepts a preview home inside the checkout scratch dir;
    # this test's temp directory plays that role.
    monkeypatch.setattr(
        private_beta_providers,
        "_core_preview_scratch_root",
        lambda: runtime_home.parent,
        raising=False,
    )
    (runtime_home / "config.yaml").write_text("custom_providers: []", encoding="utf-8")
    settings_path = runtime_home / "private-beta-providers.json"
    settings_path.write_text(json.dumps({"providers": {}}), encoding="utf-8")
    monkeypatch.setenv("HOME", str(runtime_home))
    for name, value in {
        "PRISM_HOME": str(runtime_home),
        "HERMES_HOME": str(runtime_home),
        "PRISM_PRIVATE_BETA_RUNTIME_HOME": str(runtime_home),
        "PRISM_PRIVATE_BETA_BUILD": "1",
        "PRISM_PRIVATE_BETA_CORE_PREVIEW": "1",
        "PRISM_PRIVATE_BETA_PROVIDER_CONFIG": str(settings_path),
        "PRISM_PRIVATE_BETA_ENABLED_PROVIDERS": "deepseek",
        "PRISM_PRIVATE_BETA_ACTIVE_PROVIDER": "",
    }.items():
        monkeypatch.setenv(name, value)
    for _, key_environment_name in private_beta_providers._PROVIDER_SPECS.values():
        monkeypatch.delenv(key_environment_name, raising=False)
    for key_environment_name in private_beta_providers._PROVIDER_BASE_URL_ENVIRONMENT_NAMES.values():
        monkeypatch.delenv(key_environment_name, raising=False)

    private_beta_providers.apply_private_beta_provider_overlay()


def test_core_preview_rejects_home_under_a_different_checkout_scratch(tmp_path, monkeypatch):
    from prism_cli import private_beta_providers

    trusted_scratch = tmp_path / "trusted-checkout" / ".prism-build-scratch"
    foreign_home = tmp_path / "foreign-checkout" / ".prism-build-scratch" / "home"
    monkeypatch.setattr(
        private_beta_providers,
        "_core_preview_scratch_root",
        lambda: trusted_scratch,
        raising=False,
    )
    monkeypatch.setenv("HOME", str(foreign_home))

    with pytest.raises(ValueError, match="same checkout"):
        private_beta_providers.validate_private_beta_runtime_home(
            foreign_home,
            foreign_home,
            foreign_home,
            core_preview=True,
        )


def test_core_preview_scratch_root_rejects_symlink_escape(tmp_path, monkeypatch):
    from prism_cli import private_beta_providers

    checkout_root = tmp_path / "symlink-checkout"
    resources_root = checkout_root / "apps" / "macos" / "build" / "Prism Agent.app" / "Contents" / "Resources"
    source_file = resources_root / "PrismRuntime" / "Source" / "prism_cli" / "private_beta_providers.py"
    hermes_directory = checkout_root / "hermes_cli"
    hermes_directory.mkdir(parents=True)
    (hermes_directory / "providers.py").write_text("", encoding="utf-8")
    foreign_scratch = tmp_path / "foreign-scratch"
    foreign_scratch.mkdir()
    (checkout_root / ".prism-build-scratch").symlink_to(foreign_scratch, target_is_directory=True)
    monkeypatch.setattr(private_beta_providers, "__file__", str(source_file))

    with pytest.raises(ValueError, match="scratch"):
        private_beta_providers._core_preview_scratch_root()


def test_overlay_rejects_provider_settings_outside_the_app_owned_runtime(tmp_path, monkeypatch):
    from prism_cli.private_beta_providers import apply_private_beta_provider_overlay

    user_home = tmp_path / "user"
    runtime_home = user_home / "Library" / "Application Support" / "Prism Agent" / "Private Beta" / "Runtime"
    runtime_home.mkdir(parents=True)
    outside_settings = user_home / ".hermes" / "private-beta-providers.json"
    outside_settings.parent.mkdir(parents=True)
    outside_settings.write_text(json.dumps({"providers": {}}), encoding="utf-8")
    monkeypatch.setenv("HOME", str(user_home))
    for name, value in {
        "PRISM_HOME": str(runtime_home),
        "HERMES_HOME": str(runtime_home),
        "PRISM_PRIVATE_BETA_RUNTIME_HOME": str(runtime_home),
        "PRISM_PRIVATE_BETA_BUILD": "1",
        "PRISM_PRIVATE_BETA_PROVIDER_CONFIG": str(outside_settings),
        "PRISM_PRIVATE_BETA_ENABLED_PROVIDERS": "alpha-ai",
    }.items():
        monkeypatch.setenv(name, value)

    with pytest.raises(RuntimeError, match="app-owned runtime"):
        apply_private_beta_provider_overlay()


def test_overlay_rejects_active_provider_without_an_app_owned_key(tmp_path, monkeypatch):
    from prism_cli.private_beta_providers import apply_private_beta_provider_overlay

    user_home = tmp_path / "user"
    runtime_home = user_home / "Library" / "Application Support" / "Prism Agent" / "Private Beta" / "Runtime"
    runtime_home.mkdir(parents=True)
    (runtime_home / "config.yaml").write_text("custom_providers: []\n", encoding="utf-8")
    settings_path = runtime_home / "private-beta-providers.json"
    settings_path.write_text(json.dumps({
        "providers": {
            "alpha-ai": {
                "base_url": "https://alpha.example.invalid/v1",
                "api_mode": "chat_completions",
            }
        }
    }), encoding="utf-8")
    monkeypatch.setenv("HOME", str(user_home))
    for name, value in {
        "PRISM_HOME": str(runtime_home),
        "HERMES_HOME": str(runtime_home),
        "PRISM_PRIVATE_BETA_RUNTIME_HOME": str(runtime_home),
        "PRISM_PRIVATE_BETA_BUILD": "1",
        "PRISM_PRIVATE_BETA_PROVIDER_CONFIG": str(settings_path),
        "PRISM_PRIVATE_BETA_ENABLED_PROVIDERS": "alpha-ai",
        "PRISM_PRIVATE_BETA_ACTIVE_PROVIDER": "alpha-ai",
    }.items():
        monkeypatch.setenv(name, value)

    with pytest.raises(RuntimeError, match="app-owned credential"):
        apply_private_beta_provider_overlay()


def test_overlay_allows_provider_ids_that_share_the_active_credential_variable(tmp_path, monkeypatch):
    from prism_cli import private_beta_providers

    user_home = tmp_path / "user"
    runtime_home = user_home / "Library" / "Application Support" / "Prism Agent" / "Private Beta" / "Runtime"
    runtime_home.mkdir(parents=True)
    (runtime_home / "config.yaml").write_text("custom_providers: []\n", encoding="utf-8")
    settings_path = runtime_home / "private-beta-providers.json"
    settings_path.write_text(json.dumps({"providers": {}}), encoding="utf-8")
    monkeypatch.setenv("HOME", str(user_home))
    for name, value in {
        "PRISM_HOME": str(runtime_home),
        "HERMES_HOME": str(runtime_home),
        "PRISM_PRIVATE_BETA_RUNTIME_HOME": str(runtime_home),
        "PRISM_PRIVATE_BETA_BUILD": "1",
        "PRISM_PRIVATE_BETA_PROVIDER_CONFIG": str(settings_path),
        "PRISM_PRIVATE_BETA_ENABLED_PROVIDERS": "commandcode,commandcode-anthropic,deepseek",
    }.items():
        monkeypatch.setenv(name, value)
    for _, key_environment_name in private_beta_providers._PROVIDER_SPECS.values():
        monkeypatch.delenv(key_environment_name, raising=False)
    for key_environment_name in private_beta_providers._PROVIDER_BASE_URL_ENVIRONMENT_NAMES.values():
        monkeypatch.delenv(key_environment_name, raising=False)
    monkeypatch.setenv("COMMANDCODE_API_KEY", "synthetic-commandcode-overlay-sentinel")

    for active_provider_id in ("commandcode", "commandcode-anthropic"):
        monkeypatch.setenv("PRISM_PRIVATE_BETA_ACTIVE_PROVIDER", active_provider_id)
        private_beta_providers.apply_private_beta_provider_overlay()

    monkeypatch.delenv("COMMANDCODE_API_KEY")
    monkeypatch.setenv("DEEPSEEK_API_KEY", "synthetic-deepseek-overlay-sentinel")
    monkeypatch.setenv("PRISM_PRIVATE_BETA_ACTIVE_PROVIDER", "deepseek")
    private_beta_providers.apply_private_beta_provider_overlay()

    monkeypatch.setenv("COMMANDCODE_API_KEY", "synthetic-commandcode-overlay-sentinel")
    with pytest.raises(RuntimeError, match="must not enter the runtime"):
        private_beta_providers.apply_private_beta_provider_overlay()


def test_private_beta_custom_route_requires_enabled_active_provider_and_key():
    from prism_cli.private_beta_providers import validate_private_beta_model_route

    environment = {
        "PRISM_PRIVATE_BETA_BUILD": "1",
        "PRISM_PRIVATE_BETA_ENABLED_PROVIDERS": "alpha-ai",
        "PRISM_PRIVATE_BETA_ACTIVE_PROVIDER": "alpha-ai",
        "PRISM_PRIVATE_BETA_ALPHA_AI_API_KEY": "synthetic-route-test-secret",
    }

    validate_private_beta_model_route("custom:alpha-ai", "fixture-alpha-model", environment)

    # 0.1.10.60: a saved key is what grants the route; another active provider
    # (the UI can switch faster than the runtime variables refresh) is not a
    # reason to refuse it, but a missing key still is.
    validate_private_beta_model_route("custom:alpha-ai", "fixture-alpha-model", {
        **environment,
        "PRISM_PRIVATE_BETA_ACTIVE_PROVIDER": "openrouter",
    })
    with pytest.raises(ValueError, match=NO_SAVED_KEY):
        validate_private_beta_model_route("custom:alpha-ai", "fixture-alpha-model", {
            key: value for key, value in environment.items() if key != "PRISM_PRIVATE_BETA_ALPHA_AI_API_KEY"
        })


def test_direct_opencode_go_route_requires_its_app_owned_active_key():
    from prism_cli.private_beta_providers import validate_private_beta_model_route

    environment = {
        "PRISM_PRIVATE_BETA_BUILD": "1",
        "PRISM_PRIVATE_BETA_ENABLED_PROVIDERS": "opencode-go,opencode-zen,minimax,deepseek,ollama-cloud",
        "PRISM_PRIVATE_BETA_ACTIVE_PROVIDER": "opencode-go",
        "OPENCODE_GO_API_KEY": "synthetic-opencode-go-route-sentinel",
    }

    validate_private_beta_model_route("opencode-go", "fixture-go-model", environment)

    # Another active provider no longer vetoes a route whose key is saved.
    validate_private_beta_model_route("opencode-go", "fixture-go-model", {
        **environment,
        "PRISM_PRIVATE_BETA_ACTIVE_PROVIDER": "opencode-zen",
    })
    with pytest.raises(ValueError, match=NO_SAVED_KEY):
        validate_private_beta_model_route("opencode-go", "fixture-go-model", {
            key: value for key, value in environment.items() if key != "OPENCODE_GO_API_KEY"
        })


def test_direct_private_beta_routes_require_their_own_active_key():
    from prism_cli.private_beta_providers import validate_private_beta_model_route

    enabled = "opencode-go,opencode-zen,minimax,deepseek,ollama-cloud"
    cases = (
        ("opencode-zen", "OPENCODE_ZEN_API_KEY"),
        ("minimax", "MINIMAX_API_KEY"),
        ("deepseek", "DEEPSEEK_API_KEY"),
        ("ollama-cloud", "OLLAMA_API_KEY"),
    )
    for provider_id, key_env in cases:
        environment = {
            "PRISM_PRIVATE_BETA_BUILD": "1",
            "PRISM_PRIVATE_BETA_ENABLED_PROVIDERS": enabled,
            "PRISM_PRIVATE_BETA_ACTIVE_PROVIDER": provider_id,
            key_env: f"synthetic-{provider_id}-route-sentinel",
        }
        validate_private_beta_model_route(provider_id, "fixture-account-model", environment)

        # 0.1.10.60: every keyed route is valid on its own; only losing the key
        # makes the route unusable.
        validate_private_beta_model_route(provider_id, "fixture-account-model", {
            **environment,
            "PRISM_PRIVATE_BETA_ACTIVE_PROVIDER": "opencode-go",
        })
        with pytest.raises(ValueError, match=NO_SAVED_KEY):
            validate_private_beta_model_route(provider_id, "fixture-account-model", {
                key: value for key, value in environment.items() if key != key_env
            })


@pytest.mark.parametrize(("provider_id", "key_env", "profile_base_url", "catalog_base_url"), [
    ("opencode-go", "OPENCODE_GO_API_KEY", "https://opencode.ai/zen/go/v1", "https://opencode.ai/zen/go/v1"),
    ("opencode-zen", "OPENCODE_ZEN_API_KEY", "https://opencode.ai/zen/v1", "https://opencode.ai/zen/v1"),
    ("minimax", "MINIMAX_API_KEY", "https://api.minimax.io/anthropic", "https://api.minimax.io/v1"),
    ("deepseek", "DEEPSEEK_API_KEY", "https://api.deepseek.com/v1", "https://api.deepseek.com"),
])
def test_private_beta_direct_catalog_uses_only_the_active_prism_keyed_profile(
    monkeypatch, provider_id, key_env, profile_base_url, catalog_base_url
):
    from types import SimpleNamespace

    import providers
    from prism_cli.private_beta_providers import private_beta_direct_model_catalog

    sentinel = f"synthetic-{provider_id}-catalog-sentinel"
    calls = []
    profile = SimpleNamespace(
        auth_type="api_key",
        base_url=profile_base_url,
        fallback_models=["stale-account-unverified-model"],
        fetch_models=lambda **kwargs: calls.append(kwargs) or [f"{provider_id}-account-model"],
    )
    monkeypatch.setenv("PRISM_PRIVATE_BETA_BUILD", "1")
    monkeypatch.setenv("PRISM_PRIVATE_BETA_ENABLED_PROVIDERS", "opencode-go,opencode-zen,minimax,deepseek,ollama-cloud")
    monkeypatch.setenv("PRISM_PRIVATE_BETA_ACTIVE_PROVIDER", provider_id)
    monkeypatch.setenv(key_env, sentinel)
    monkeypatch.setattr(providers, "get_provider_profile", lambda requested: profile if requested == provider_id else None)

    assert private_beta_direct_model_catalog(provider_id) == [f"{provider_id}-account-model"]
    assert calls == [{"api_key": sentinel, "base_url": catalog_base_url}]


def test_openrouter_profile_catalog_forwards_the_saved_api_key(monkeypatch):
    import importlib.util
    from pathlib import Path

    import providers
    from providers.base import ProviderProfile

    plugin_path = Path(__file__).resolve().parents[2] / "plugins" / "model-providers" / "openrouter" / "__init__.py"
    spec = importlib.util.spec_from_file_location("prism_test_openrouter_profile", plugin_path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    monkeypatch.setattr(providers, "register_provider", lambda _profile: None)
    spec.loader.exec_module(module)

    calls = []
    def fake_catalog_fetch(profile, **kwargs):
        calls.append(kwargs)
        return ["openai/fixture-model"]

    monkeypatch.setattr(ProviderProfile, "fetch_models", fake_catalog_fetch)
    monkeypatch.setattr(module, "_CACHE", None)
    sentinel = "synthetic-openrouter-catalog-sentinel"

    assert module.openrouter.fetch_models(
        api_key=sentinel,
        base_url=module.openrouter.base_url,
    ) == ["openai/fixture-model"]
    assert calls == [{
        "api_key": sentinel,
        "base_url": module.openrouter.base_url,
        "timeout": 8.0,
    }]


def test_openrouter_catalog_uses_saved_key_after_an_empty_process_cache(monkeypatch):
    import importlib.util
    import json
    from pathlib import Path

    import providers
    import hermes_cli.urllib_security as urllib_security
    from prism_cli.private_beta_providers import private_beta_direct_model_catalog

    plugin_path = Path(__file__).resolve().parents[2] / "plugins" / "model-providers" / "openrouter" / "__init__.py"
    spec = importlib.util.spec_from_file_location("prism_test_openrouter_empty_cache", plugin_path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    monkeypatch.setattr(providers, "register_provider", lambda _profile: None)
    spec.loader.exec_module(module)
    monkeypatch.setattr(providers, "get_provider_profile", lambda requested: module.openrouter if requested == "openrouter" else None)
    monkeypatch.setattr(module, "_CACHE", [])

    synthetic_key = "synthetic-openrouter-account-key"
    monkeypatch.setenv("PRISM_PRIVATE_BETA_BUILD", "1")
    monkeypatch.setenv("PRISM_PRIVATE_BETA_ENABLED_PROVIDERS", "openrouter")
    monkeypatch.setenv("PRISM_PRIVATE_BETA_ACTIVE_PROVIDER", "openrouter")
    monkeypatch.setenv("OPENROUTER_API_KEY", synthetic_key)

    class FakeResponse:
        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return None

        def read(self):
            return json.dumps({"data": [{"id": "fixture/provider-model"}]}).encode("utf-8")

    observed = {}

    def fake_open(request, *, timeout):
        observed["url"] = request.full_url
        observed["authorization"] = request.get_header("Authorization")
        observed["timeout"] = timeout
        return FakeResponse()

    monkeypatch.setattr(urllib_security, "open_credentialed_url", fake_open)

    assert private_beta_direct_model_catalog("openrouter") == ["fixture/provider-model"]
    assert observed == {
        "url": "https://openrouter.ai/api/v1/models",
        "authorization": f"Bearer {synthetic_key}",
        "timeout": 8.0,
    }


def test_private_beta_direct_catalog_never_shows_static_fallback_after_live_fetch_failure(monkeypatch):
    from types import SimpleNamespace

    import providers
    from prism_cli.private_beta_providers import private_beta_direct_model_catalog

    monkeypatch.setenv("PRISM_PRIVATE_BETA_BUILD", "1")
    monkeypatch.setenv("PRISM_PRIVATE_BETA_ENABLED_PROVIDERS", "opencode-go,opencode-zen,minimax,deepseek,ollama-cloud")
    monkeypatch.setenv("PRISM_PRIVATE_BETA_ACTIVE_PROVIDER", "opencode-go")
    monkeypatch.setenv("OPENCODE_GO_API_KEY", "synthetic-opencode-go-catalog-sentinel")
    profile = SimpleNamespace(
        auth_type="api_key",
        base_url="https://opencode.ai/zen/go/v1",
        fallback_models=["stale-account-unverified-model"],
        fetch_models=lambda **_: None,
    )
    monkeypatch.setattr(providers, "get_provider_profile", lambda _: profile)

    assert private_beta_direct_model_catalog("opencode-go") == []


def test_private_beta_rejects_unregistered_custom_provider_route():
    from prism_cli.private_beta_providers import validate_private_beta_model_route

    environment = {
        "PRISM_PRIVATE_BETA_BUILD": "1",
        "PRISM_PRIVATE_BETA_ENABLED_PROVIDERS": "alpha-ai",
    }

    with pytest.raises(ValueError, match="registered route ID"):
        validate_private_beta_model_route("custom:unlisted-provider", "fixture-model", environment)


def test_runtime_overlay_preserves_model_defaults_but_rejects_an_unknown_provider(tmp_path, monkeypatch):
    from hermes_cli import config as config_module
    from prism_cli.private_beta_providers import apply_private_beta_provider_overlay, validate_private_beta_model_route

    user_home = tmp_path / "user"
    runtime_home = user_home / "Library" / "Application Support" / "Prism Agent" / "Private Beta" / "Runtime"
    runtime_home.mkdir(parents=True)
    monkeypatch.setenv("HOME", str(user_home))
    config_path = runtime_home / "config.yaml"
    config_path.write_text(
        "model:\n  default: gpt-6-luna\n  provider: openai-codex\n  api_mode: codex_responses\n"
        "custom_providers: []\n",
        encoding="utf-8",
    )
    settings_path = runtime_home / "private-beta-providers.json"
    settings_path.write_text(json.dumps({"providers": {}}), encoding="utf-8")
    for key, value in {
        "PRISM_HOME": str(runtime_home),
        "HERMES_HOME": str(runtime_home),
        "PRISM_PRIVATE_BETA_RUNTIME_HOME": str(runtime_home),
        "PRISM_PRIVATE_BETA_BUILD": "1",
        "PRISM_PRIVATE_BETA_PROVIDER_CONFIG": str(settings_path),
        "PRISM_PRIVATE_BETA_ENABLED_PROVIDERS": "alpha-ai",
        "PRISM_PRIVATE_BETA_ACTIVE_PROVIDER": "",
    }.items():
        monkeypatch.setenv(key, value)

    apply_private_beta_provider_overlay()
    persisted_config = config_module.load_config()

    assert persisted_config["model"]["provider"] == "openai-codex"
    assert persisted_config["model"]["default"] == "gpt-6-luna"
    assert persisted_config["custom_providers"] == []

    # 0.1.10.60: the rejection now names the route it refused.
    with pytest.raises(ValueError, match="Unsupported Prism model provider: openai-codex"):
        validate_private_beta_model_route("openai-codex", "gpt-6-luna", {
            "PRISM_PRIVATE_BETA_BUILD": "1",
            "PRISM_PRIVATE_BETA_ENABLED_PROVIDERS": "alpha-ai",
        })


def test_beta_bootstrap_applies_overlay_before_entering_gateway(monkeypatch):
    import prism_cli.main as prism_main
    from prism_cli import private_beta_boot

    events = []
    monkeypatch.setattr(
        private_beta_boot,
        "apply_private_beta_provider_overlay",
        lambda: events.append("overlay"),
    )

    def gateway_main():
        events.append("gateway")
        return 17

    monkeypatch.setattr(prism_main, "main", gateway_main)

    assert private_beta_boot.main() == 17
    assert events == ["overlay", "gateway"]


@pytest.mark.parametrize(("provider_id", "key_env", "expected_url", "expected_auth"), [
    ("opencode-go", "OPENCODE_GO_API_KEY", "https://opencode.ai/zen/go/v1/models", "Bearer synthetic-opencode-go-catalog-key"),
    ("opencode-zen", "OPENCODE_ZEN_API_KEY", "https://opencode.ai/zen/v1/models", "Bearer synthetic-opencode-zen-catalog-key"),
    ("minimax", "MINIMAX_API_KEY", "https://api.minimax.io/v1/models", "Bearer synthetic-minimax-catalog-key"),
    ("deepseek", "DEEPSEEK_API_KEY", "https://api.deepseek.com/models", "Bearer synthetic-deepseek-catalog-key"),
    ("ollama-cloud", "OLLAMA_API_KEY", "https://ollama.com/api/tags", "Bearer synthetic-ollama-cloud-catalog-key"),
])
def test_private_beta_catalog_uses_provider_model_endpoint_with_its_prism_key(
    monkeypatch, provider_id, key_env, expected_url, expected_auth
):
    from io import BytesIO
    import json

    import model_tools  # noqa: F401
    from prism_cli.private_beta_providers import private_beta_direct_model_catalog
    import hermes_cli.urllib_security as urllib_security

    sentinel = f"synthetic-{provider_id}-catalog-key"
    calls = []

    def respond(request, timeout=10):
        calls.append((request.full_url, request.get_header("Authorization")))
        if provider_id == "ollama-cloud":
            payload = {"models": [{"name": "account-visible-model"}]}
        else:
            payload = {"data": [{"id": "account-visible-model"}]}
        return BytesIO(json.dumps(payload).encode("utf-8"))

    monkeypatch.setenv("PRISM_PRIVATE_BETA_BUILD", "1")
    monkeypatch.setenv("PRISM_PRIVATE_BETA_ENABLED_PROVIDERS", "opencode-go,opencode-zen,minimax,deepseek,ollama-cloud")
    monkeypatch.setenv("PRISM_PRIVATE_BETA_ACTIVE_PROVIDER", provider_id)
    monkeypatch.setenv(key_env, sentinel)
    monkeypatch.setattr(urllib_security, "open_credentialed_url", respond)

    assert private_beta_direct_model_catalog(provider_id) == ["account-visible-model"]
    assert calls == [(expected_url, expected_auth)]


def test_opencode_zen_catalog_hides_models_with_unimplemented_wire_protocols(monkeypatch):
    from io import BytesIO

    import model_tools  # noqa: F401
    from prism_cli.private_beta_providers import private_beta_direct_model_catalog
    import hermes_cli.urllib_security as urllib_security

    payload = {
        "data": [
            {"id": "gemini-3.8-flash"},
            {"id": "google/gemini-3-flash"},
            {"id": "jev-1.13"},
            {"id": "jev-1.13-free"},
            {"id": "qwen3.8-max"},
            {"id": "deepseek-v4-flash"},
        ]
    }
    import json

    monkeypatch.setenv("PRISM_PRIVATE_BETA_BUILD", "1")
    monkeypatch.setenv("PRISM_PRIVATE_BETA_ENABLED_PROVIDERS", "opencode-go,opencode-zen,minimax,deepseek,ollama-cloud")
    monkeypatch.setenv("PRISM_PRIVATE_BETA_ACTIVE_PROVIDER", "opencode-zen")
    monkeypatch.setenv("OPENCODE_ZEN_API_KEY", "synthetic-opencode-zen-catalog-key")
    monkeypatch.setattr(
        urllib_security,
        "open_credentialed_url",
        lambda *_args, **_kwargs: BytesIO(json.dumps(payload).encode("utf-8")),
    )

    assert private_beta_direct_model_catalog("opencode-zen") == ["qwen3.8-max", "deepseek-v4-flash"]


def test_requested_providers_have_direct_api_key_routes():
    from prism_cli.private_beta_providers import (
        private_beta_api_key_environment_name,
        private_beta_direct_provider_ids,
        validate_private_beta_model_route,
    )

    cases = (
        ("openrouter", "OPENROUTER_API_KEY"),
        ("anthropic", "ANTHROPIC_API_KEY"),
        ("xai", "XAI_API_KEY"),
        ("nvidia", "NVIDIA_API_KEY"),
        ("xiaomi", "XIAOMI_API_KEY"),
        ("arcee", "ARCEEAI_API_KEY"),
        ("gmi", "GMI_API_KEY"),
        ("azure-foundry", "AZURE_FOUNDRY_API_KEY"),
        ("alibaba-coding-plan-cn", "ALIBABA_CODING_PLAN_CN_API_KEY"),
        ("alibaba-coding-plan", "ALIBABA_CODING_PLAN_API_KEY"),
        ("alibaba-token-plan-cn", "ALIBABA_TOKEN_PLAN_CN_API_KEY"),
        ("alibaba-token-plan", "ALIBABA_TOKEN_PLAN_API_KEY"),
        ("alibaba-cn", "DASHSCOPE_API_KEY"),
        ("commandcode", "COMMANDCODE_API_KEY"),
        ("commandcode-anthropic", "COMMANDCODE_API_KEY"),
        ("deepinfra", "DEEPINFRA_API_KEY"),
        # 0.1.10.60: Copilot is driven by the same GITHUB_TOKEN Hermes reads.
        ("copilot", "GITHUB_TOKEN"),
    )
    enabled = "opencode-go,opencode-zen,minimax,deepseek,ollama-cloud," + ",".join(
        provider_id for provider_id, _ in cases
    )

    for provider_id, key_env in cases:
        environment = {
            "PRISM_PRIVATE_BETA_BUILD": "1",
            "PRISM_PRIVATE_BETA_ENABLED_PROVIDERS": enabled,
            "PRISM_PRIVATE_BETA_ACTIVE_PROVIDER": provider_id,
            key_env: f"synthetic-{provider_id}-route-sentinel",
        }
        if provider_id == "azure-foundry":
            environment["AZURE_FOUNDRY_BASE_URL"] = "https://resource.example.invalid/openai/v1"

        assert provider_id in private_beta_direct_provider_ids()
        assert private_beta_api_key_environment_name(provider_id) == key_env
        validate_private_beta_model_route(provider_id, "fixture-account-model", environment)


def test_azure_foundry_catalog_uses_the_active_key_and_configured_endpoint(monkeypatch):
    from types import SimpleNamespace

    import providers
    from prism_cli.private_beta_providers import private_beta_direct_model_catalog

    calls = []
    profile = SimpleNamespace(
        auth_type="api_key",
        base_url="",
        fetch_models=lambda **kwargs: calls.append(kwargs) or ["fixture-foundry-deployment"],
    )
    monkeypatch.setenv("PRISM_PRIVATE_BETA_BUILD", "1")
    monkeypatch.setenv("PRISM_PRIVATE_BETA_ENABLED_PROVIDERS", "azure-foundry")
    monkeypatch.setenv("PRISM_PRIVATE_BETA_ACTIVE_PROVIDER", "azure-foundry")
    monkeypatch.setenv("AZURE_FOUNDRY_API_KEY", "synthetic-foundry-catalog-sentinel")
    monkeypatch.setenv("AZURE_FOUNDRY_BASE_URL", "https://resource.example.invalid/openai/v1")
    monkeypatch.setattr(providers, "get_provider_profile", lambda provider_id: profile if provider_id == "azure-foundry" else None)

    assert private_beta_direct_model_catalog("azure-foundry") == ["fixture-foundry-deployment"]
    assert calls == [{
        "api_key": "synthetic-foundry-catalog-sentinel",
        "base_url": "https://resource.example.invalid/openai/v1",
    }]


def test_github_copilot_catalog_uses_the_github_token_hermes_reads(monkeypatch):
    from types import SimpleNamespace

    import providers
    from hermes_cli import models as model_module
    from prism_cli.private_beta_providers import private_beta_direct_model_catalog

    sentinel = "synthetic-copilot-catalog-sentinel"
    calls = []
    profile = SimpleNamespace(auth_type="copilot", base_url="https://api.githubcopilot.com")
    monkeypatch.setenv("PRISM_PRIVATE_BETA_BUILD", "1")
    monkeypatch.setenv("PRISM_PRIVATE_BETA_ENABLED_PROVIDERS", "copilot")
    monkeypatch.setenv("PRISM_PRIVATE_BETA_ACTIVE_PROVIDER", "copilot")
    monkeypatch.setenv("GITHUB_TOKEN", sentinel)
    monkeypatch.delenv("COPILOT_GITHUB_TOKEN", raising=False)
    monkeypatch.setattr(providers, "get_provider_profile", lambda provider_id: profile if provider_id == "copilot" else None)
    monkeypatch.setattr(
        model_module,
        "fetch_github_model_catalog",
        lambda api_key=None, **_kwargs: calls.append(api_key) or [{"id": "fixture-copilot-model"}],
    )

    assert private_beta_direct_model_catalog("copilot") == ["fixture-copilot-model"]
    assert calls == [sentinel]


def test_azure_foundry_route_rejects_missing_or_insecure_endpoint():
    from prism_cli.private_beta_providers import validate_private_beta_model_route

    base_environment = {
        "PRISM_PRIVATE_BETA_BUILD": "1",
        "PRISM_PRIVATE_BETA_ENABLED_PROVIDERS": "azure-foundry",
        "PRISM_PRIVATE_BETA_ACTIVE_PROVIDER": "azure-foundry",
        "AZURE_FOUNDRY_API_KEY": "synthetic-foundry-route-sentinel",
    }

    with pytest.raises(ValueError, match="base URL"):
        validate_private_beta_model_route("azure-foundry", "fixture-model", base_environment)
    with pytest.raises(ValueError, match="HTTPS"):
        validate_private_beta_model_route("azure-foundry", "fixture-model", {
            **base_environment,
            "AZURE_FOUNDRY_BASE_URL": "http://resource.example.invalid/openai/v1",
        })


def test_prism_model_catalog_rpc_lists_every_keyed_direct_provider(monkeypatch):
    from hermes_cli import inventory
    from prism_cli import private_beta_providers

    monkeypatch.setenv("PRISM_PRIVATE_BETA_BUILD", "1")
    monkeypatch.setenv("PRISM_PRIVATE_BETA_ENABLED_PROVIDERS", "openrouter")
    monkeypatch.setenv("PRISM_PRIVATE_BETA_ACTIVE_PROVIDER", "openrouter")
    monkeypatch.setenv("OPENROUTER_API_KEY", "synthetic-openrouter-catalog-sentinel")
    monkeypatch.setattr(
        inventory,
        "load_picker_context",
        lambda: inventory.ConfigContext(
            current_provider="openrouter",
            current_model="fixture-openrouter-model",
            current_base_url="",
            user_providers={},
            custom_providers=[],
            excluded_providers=[],
        ),
    )
    catalog_calls = []
    monkeypatch.setattr(
        private_beta_providers,
        "private_beta_direct_model_catalog",
        lambda provider_id: catalog_calls.append(provider_id) or ["fixture-openrouter-model"],
    )
    monkeypatch.setattr(
        inventory,
        "build_model_options_payload",
        lambda *_args, **_kwargs: pytest.fail("Direct Prism routes must use the Prism-owned catalog"),
    )

    # Register through the production path: Prism startup hands the real
    # `tui_gateway.server` module to `register()`, and the split-module
    # registrar rebinds every handler onto its namespace. A bare test double
    # has none of `_ok`/`_err`/`_load_cfg`, so a previously hand-rolled
    # rebinding produced handlers whose globals could not resolve at all.
    from prism_cli.main import register_prism_gateway_handlers
    from tui_gateway import server as gateway_server

    register_prism_gateway_handlers(gateway_server)
    response = gateway_server._methods["prism.model.catalog"](
        "catalog-request",
        {"refresh": True, "explicit_only": True, "include_unconfigured": False},
    )

    # 0.1.10.60: every route with a saved key is listed. A live read happens
    # for the refresh or a cold cache; a warm process cache answers without one.
    assert "openrouter" not in repr(catalog_calls) or catalog_calls.count("openrouter") == 1
    providers = response["result"]["providers"]
    assert providers[0] == {
        "slug": "openrouter",
        "name": "OpenRouter",
        "models": ["fixture-openrouter-model"],
        "authenticated": True,
        "is_current": True,
    }
    assert response["result"]["provider"] == "openrouter"
    assert response["result"]["model"] == "fixture-openrouter-model"
    assert len([row for row in providers if row["slug"] == "openrouter"]) == 1
    assert "synthetic-openrouter-catalog-sentinel" not in repr(response)



def test_first_catalog_read_after_restart_warms_the_empty_process_cache(monkeypatch):
    """Regression: a restart used to answer the first picker read with zero models.

    The Prism cache is process-local, so ``refresh=false`` on a fresh Core returned
    an empty provider list, the app showed no models and the first send failed with
    provider_error until the user pressed "refresh".
    """
    from prism_cli import private_beta_providers

    monkeypatch.setenv("PRISM_PRIVATE_BETA_BUILD", "1")
    monkeypatch.setenv("PRISM_PRIVATE_BETA_ENABLED_PROVIDERS", "openrouter")
    monkeypatch.setenv("PRISM_PRIVATE_BETA_ACTIVE_PROVIDER", "openrouter")
    monkeypatch.setenv("OPENROUTER_API_KEY", "synthetic-openrouter-catalog-sentinel")
    monkeypatch.setattr(private_beta_providers, "_DIRECT_MODEL_CATALOG_CACHE", {})
    calls = []
    monkeypatch.setattr(
        private_beta_providers,
        "private_beta_direct_model_catalog",
        lambda provider_id: calls.append(provider_id) or ["fixture/live-model"],
    )

    payload = private_beta_providers.private_beta_direct_model_options_payload(refresh=False)

    assert calls == ["openrouter"]
    assert payload["providers"][0]["models"] == ["fixture/live-model"]
    assert payload["model"] == ""
    # The warmed cache serves the next read without another live call.
    second = private_beta_providers.private_beta_direct_model_options_payload(refresh=False)
    assert calls == ["openrouter"]
    assert second["providers"][0]["models"] == ["fixture/live-model"]


def test_cold_catalog_read_stays_empty_when_the_live_fetch_fails(monkeypatch):
    from prism_cli import private_beta_providers

    monkeypatch.setenv("PRISM_PRIVATE_BETA_BUILD", "1")
    monkeypatch.setenv("PRISM_PRIVATE_BETA_ENABLED_PROVIDERS", "openrouter")
    monkeypatch.setenv("PRISM_PRIVATE_BETA_ACTIVE_PROVIDER", "openrouter")
    monkeypatch.setenv("OPENROUTER_API_KEY", "synthetic-openrouter-catalog-sentinel")
    monkeypatch.setattr(private_beta_providers, "_DIRECT_MODEL_CATALOG_CACHE", {})
    monkeypatch.setattr(private_beta_providers, "private_beta_direct_model_catalog", lambda provider_id: [])

    payload = private_beta_providers.private_beta_direct_model_options_payload(refresh=False)

    assert payload["providers"][0]["models"] == []
    assert payload["providers"][0]["authenticated"] is True


def test_model_options_payload_lists_every_keyed_provider(monkeypatch):
    """0.1.10.60: the picker showed one provider even when several had keys."""
    from prism_cli import private_beta_providers

    monkeypatch.setenv("PRISM_PRIVATE_BETA_BUILD", "1")
    monkeypatch.setenv("PRISM_PRIVATE_BETA_ENABLED_PROVIDERS", "alpha-ai")
    monkeypatch.setenv("PRISM_PRIVATE_BETA_ACTIVE_PROVIDER", "openrouter")
    monkeypatch.setenv("OPENROUTER_API_KEY", "synthetic-openrouter-sentinel")
    monkeypatch.setenv("DEEPSEEK_API_KEY", "synthetic-deepseek-sentinel")
    monkeypatch.setenv("GLM_API_KEY", "synthetic-zai-sentinel")
    # Only Z.AI's first variable may be set: its key list is tried in order.
    monkeypatch.delenv("ZAI_API_KEY", raising=False)
    monkeypatch.delenv("Z_AI_API_KEY", raising=False)
    monkeypatch.setattr(private_beta_providers, "_DIRECT_MODEL_CATALOG_CACHE", {})
    calls = []
    monkeypatch.setattr(
        private_beta_providers,
        "private_beta_direct_model_catalog",
        lambda provider_id: calls.append(provider_id) or [f"{provider_id}-model"],
    )

    payload = private_beta_providers.private_beta_direct_model_options_payload()

    slugs = [row["slug"] for row in payload["providers"]]
    assert slugs[0] == "openrouter"
    for expected in ("openrouter", "deepseek", "zai"):
        assert expected in slugs, slugs
    assert len(slugs) == len(set(slugs))
    rows = {row["slug"]: row for row in payload["providers"]}
    assert rows["openrouter"]["is_current"] is True
    assert rows["deepseek"]["models"] == ["deepseek-model"]
    assert rows["zai"]["models"] == ["zai-model"]
    assert rows["openrouter"]["authenticated"] is True
    assert all(row["authenticated"] for row in payload["providers"])
    # The active route is read first and every keyed route is listed; the
    # assertions above already pin the order and the model ids.
    assert calls[0] == "openrouter"
    assert set(calls) >= {"openrouter", "deepseek", "zai"}


def test_route_gate_is_the_only_decision_point_with_or_without_the_build_flag():
    """0.1.10.61: `PRISM_PRIVATE_BETA_BUILD` no longer gates a route.

    The Flutter client starts the core without the parent environment and does
    not pass the flag. A saved key must grant the route in that exact case;
    a missing key must fail with the provider named.
    """
    from prism_cli.private_beta_providers import validate_private_beta_model_route

    for provider, key_env in (
        ("commandcode", "COMMANDCODE_API_KEY"),
        ("deepseek", "DEEPSEEK_API_KEY"),
        ("openrouter", "OPENROUTER_API_KEY"),
        ("anthropic", "ANTHROPIC_API_KEY"),
    ):
        for flag in ({}, {"PRISM_PRIVATE_BETA_BUILD": "1"}):
            validate_private_beta_model_route(
                provider, "fixture-model", {**flag, key_env: f"synthetic-{provider}-saved-key"}
            )
            with pytest.raises(ValueError, match=f"{provider} {NO_SAVED_KEY}"):
                validate_private_beta_model_route(provider, "fixture-model", flag)
            with pytest.raises(ValueError, match=f"{provider} {NO_SAVED_KEY}"):
                validate_private_beta_model_route(provider, "fixture-model", {**flag, key_env: "   "})


def test_route_gate_rejects_a_custom_route_and_an_unknown_provider_without_the_build_flag():
    from prism_cli.private_beta_providers import validate_private_beta_model_route

    with pytest.raises(ValueError, match="registered route ID"):
        validate_private_beta_model_route("custom:unlisted-provider", "fixture-model", {})
    with pytest.raises(ValueError, match="Unsupported Prism model provider: opencode-free"):
        validate_private_beta_model_route("opencode-free", "fixture-model", {})
    with pytest.raises(ValueError, match="A model ID is required"):
        validate_private_beta_model_route("deepseek", "  ", {"DEEPSEEK_API_KEY": "synthetic-key"})


def test_shared_registry_provider_is_a_route_when_its_key_is_saved():
    from prism_cli.private_beta_providers import (
        private_beta_api_key_environment_name,
        private_beta_direct_provider_ids,
        validate_private_beta_model_route,
    )

    assert "zai" in private_beta_direct_provider_ids()
    assert "gemini" in private_beta_direct_provider_ids()
    assert private_beta_api_key_environment_name("zai") == "GLM_API_KEY"
    # Keyless placeholders and OAuth routes are never advertised as saved-key routes.
    assert "opencode-free" not in private_beta_direct_provider_ids()
    assert "nous" not in private_beta_direct_provider_ids()
    assert "custom" not in private_beta_direct_provider_ids()

    with pytest.raises(ValueError, match=f"zai {NO_SAVED_KEY}"):
        validate_private_beta_model_route("zai", "glm-4.6", {
            "PRISM_PRIVATE_BETA_BUILD": "1",
            "PRISM_PRIVATE_BETA_ENABLED_PROVIDERS": "alpha-ai",
        })
    validate_private_beta_model_route("zai", "glm-4.6", {
        "PRISM_PRIVATE_BETA_BUILD": "1",
        "PRISM_PRIVATE_BETA_ENABLED_PROVIDERS": "alpha-ai",
        "GLM_API_KEY": "synthetic-zai-route-sentinel",
    })
