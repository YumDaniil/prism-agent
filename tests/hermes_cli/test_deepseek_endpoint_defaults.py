from __future__ import annotations

from hermes_cli import doctor_connectivity


def test_deepseek_doctor_probe_uses_current_models_endpoint():
    entry = next(item for item in doctor_connectivity._build_apikey_providers_list() if item[0] == "DeepSeek")

    # Tuple shape: (display name, key env vars, default URL, base-URL env, health-check flag)
    assert entry[2] == "https://api.deepseek.com/models"


def test_deepseek_runtime_resolver_uses_registered_profile_base(monkeypatch, tmp_path):
    from hermes_cli.auth import resolve_api_key_provider_credentials

    isolated_home = tmp_path / "isolated-hermes-home"
    isolated_home.mkdir()
    monkeypatch.setenv("HERMES_HOME", str(isolated_home))
    monkeypatch.setenv("PRISM_HOME", str(isolated_home))
    monkeypatch.setenv("DEEPSEEK_API_KEY", "synthetic-deepseek-test-key")
    monkeypatch.delenv("DEEPSEEK_BASE_URL", raising=False)

    credentials = resolve_api_key_provider_credentials("deepseek")

    assert credentials["base_url"] == "https://api.deepseek.com"
