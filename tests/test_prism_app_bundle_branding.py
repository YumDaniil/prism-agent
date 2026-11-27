from __future__ import annotations

import importlib.util
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BUILDER_PATH = ROOT / "apps" / "macos" / "build_bundle.py"
SPEC = importlib.util.spec_from_file_location("prism_bundle_builder", BUILDER_PATH)
assert SPEC is not None and SPEC.loader is not None
BUILDER = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(BUILDER)


def test_bundle_info_uses_prism_agent_identity_and_app_icon():
    info = BUILDER.bundle_info_plist()

    assert info["CFBundleDisplayName"] == "Prism Agent"
    assert info["CFBundleName"] == "Prism Agent"
    assert info["CFBundleIdentifier"] == "dev.prism.agent"
    assert info["CFBundleIconFile"] == "PrismAgentIcon"


def test_default_bundle_filename_uses_product_brand_not_stage_name():
    output = BUILDER.default_output_path("20261004T130000")

    assert output.name == "Prism Agent-20261004T130000.app"


def test_fixed_tool_bundle_advances_the_build_number():
    info = BUILDER.bundle_info_plist()

    assert info["CFBundleVersion"] == "127"
    assert info["CFBundleShortVersionString"] == "0.1.2.2"


def test_private_beta_bundle_is_versioned_and_limits_enabled_provider_list():
    info = BUILDER.bundle_info_plist(
        version="0.1.2.3",
        build_number=127,
        distribution_channel="private-beta",
        private_beta_providers=["opencode-go"],
    )

    assert info["CFBundleShortVersionString"] == "0.1.2.3"
    assert info["CFBundleVersion"] == "127"
    assert info["PrismDistributionChannel"] == "private-beta"
    assert info["PrismEnabledPrivateBetaProviders"] == ["opencode-go"]


def test_public_bundle_does_not_advertise_private_beta_providers():
    info = BUILDER.bundle_info_plist(distribution_channel="public")

    assert info["PrismDistributionChannel"] == "public"
    assert info["PrismEnabledPrivateBetaProviders"] == []


def test_private_beta_compilation_flag_is_excluded_from_public_build():
    assert BUILDER.swift_compilation_flags("public") == []
    assert BUILDER.swift_compilation_flags("private-beta") == ["-Xswiftc", "-DPRISM_PRIVATE_BETA"]


def test_clean_environment_strips_credentials_before_build_tools(monkeypatch, tmp_path):
    secret_names = (
        "OPENAI_API_KEY",
        "OPENCODE_GO_API_KEY",
        "PRISM_PRIVATE_BETA_ALPHA_AI_API_KEY",
        "AWS_SECRET_ACCESS_KEY",
        "GITHUB_TOKEN",
        "SERVICE_PASSWORD",
        "HERMES_DASHBOARD_SESSION_TOKEN",
    )
    for name in secret_names:
        monkeypatch.setenv(name, f"test-only-{name.lower()}-sentinel")
    monkeypatch.setenv("LANG", "C.UTF-8")

    environment = BUILDER.clean_environment(
        home=tmp_path / "build-home",
        runtime_home=tmp_path / "runtime-home",
        python_bin=tmp_path / "python" / "bin" / "python3.11",
        import_paths=[],
    )

    assert all(name not in environment for name in secret_names)
    assert environment["HOME"] == str(tmp_path / "build-home")
    assert environment["LANG"] == "C.UTF-8"


def test_bundle_build_scratch_is_prism_owned_not_hermes_cache():
    scratch = BUILDER.SCRATCH.resolve()
    hermes_home = (Path.home() / ".hermes").resolve()

    assert scratch == (BUILDER.REPO / ".prism-build-scratch").resolve()
    assert scratch.is_relative_to(BUILDER.REPO.resolve())
    assert not scratch.is_relative_to(hermes_home)


def test_public_bundle_excludes_private_beta_bootstrap_modules(tmp_path, monkeypatch):
    repository = tmp_path / "source"
    prism_cli = repository / "prism_cli"
    prism_cli.mkdir(parents=True)
    (repository / "LICENSE").write_text("MIT License\n", encoding="utf-8")
    (prism_cli / "main.py").write_text("# synthetic Prism CLI entrypoint\n", encoding="utf-8")
    for module in ("private_beta_boot.py", "private_beta_providers.py"):
        (prism_cli / module).write_text("# synthetic packaging fixture\n", encoding="utf-8")
    monkeypatch.setattr(BUILDER, "PYTHON_PACKAGES", ("prism_cli",))
    monkeypatch.setattr(BUILDER, "PRISM_RUNTIME_REQUIRED_SOURCE_FILES", (Path("prism_cli/main.py"),))
    staging_root = repository / ".test-staging"
    staging_root.mkdir()
    target = staging_root / "public-source"

    BUILDER.copy_python_source(
        repository,
        target,
        distribution_channel="public",
        allowed_staging_root=staging_root.resolve(),
    )

    assert not (target / "prism_cli" / "private_beta_boot.py").exists()
    assert not (target / "prism_cli" / "private_beta_providers.py").exists()


def test_private_beta_bundle_includes_its_bootstrap_modules(tmp_path, monkeypatch):
    repository = tmp_path / "source"
    prism_cli = repository / "prism_cli"
    prism_cli.mkdir(parents=True)
    (repository / "LICENSE").write_text("MIT License\n", encoding="utf-8")
    (prism_cli / "main.py").write_text("# synthetic Prism CLI entrypoint\n", encoding="utf-8")
    for module in ("private_beta_boot.py", "private_beta_providers.py"):
        (prism_cli / module).write_text("# synthetic packaging fixture\n", encoding="utf-8")
    monkeypatch.setattr(BUILDER, "PYTHON_PACKAGES", ("prism_cli",))
    monkeypatch.setattr(BUILDER, "PRISM_RUNTIME_REQUIRED_SOURCE_FILES", (Path("prism_cli/main.py"),))
    staging_root = repository / ".test-staging"
    staging_root.mkdir()
    target = staging_root / "private-beta-source"

    BUILDER.copy_python_source(
        repository,
        target,
        distribution_channel="private-beta",
        allowed_staging_root=staging_root.resolve(),
    )

    assert (target / "prism_cli" / "private_beta_boot.py").is_file()
    assert (target / "prism_cli" / "private_beta_providers.py").is_file()


def test_private_beta_source_manifest_excludes_retired_providers_and_user_data(tmp_path, monkeypatch):
    repository = tmp_path / "source"
    packages = ("plugins", "prism_cli", "prism_core", "prism_modes", "tui_gateway")
    for package in packages:
        (repository / package).mkdir(parents=True)

    plugin_root = repository / "plugins"
    model_providers = plugin_root / "model-providers"
    for provider in ("opencode-free", "opencode-zen", "minimax", "deepseek", "ollama-cloud"):
        provider_dir = model_providers / provider
        provider_dir.mkdir(parents=True)
        (provider_dir / "__init__.py").write_text("# provider implementation\n", encoding="utf-8")
    for relative in BUILDER.PRISM_PRIVATE_BETA_REQUIRED_SOURCE_FILES:
        if relative.parts[:2] != ("plugins", "model-providers"):
            continue
        provider_source = repository / relative
        provider_source.parent.mkdir(parents=True, exist_ok=True)
        provider_source.write_text("# required private-beta provider fixture\n", encoding="utf-8")
    (model_providers / "README.md").write_text("provider docs\n", encoding="utf-8")
    (plugin_root / "tests").mkdir()
    (plugin_root / "tests" / "test_only.py").write_text("assert True\n", encoding="utf-8")
    (plugin_root / "docs").mkdir()
    (plugin_root / "docs" / "guide.md").write_text("docs\n", encoding="utf-8")
    (plugin_root / "__pycache__").mkdir()
    (plugin_root / "__pycache__" / "cache.pyc").write_bytes(b"cache")

    prism_cli = repository / "prism_cli"
    (prism_cli / "main.py").write_text("# Prism CLI runtime\n", encoding="utf-8")
    (prism_cli / "private_beta_boot.py").write_text("# Prism bootstrap\n", encoding="utf-8")
    route_source = 'PROVIDERS = ("alpha-ai", "opencode-go", "opencode-zen", "minimax", "deepseek", "ollama-cloud")\n'
    (prism_cli / "private_beta_providers.py").write_text(route_source, encoding="utf-8")
    for filename, contents in (
        (".env", "synthetic fixture only"),
        ("auth.json", "synthetic fixture only"),
        ("state.db", "synthetic fixture only"),
    ):
        (prism_cli / filename).write_text(contents, encoding="utf-8")
    private_state = prism_cli / ".hermes_stage12_1"
    private_state.mkdir()
    (private_state / "auth.json").write_text("synthetic fixture only", encoding="utf-8")
    (prism_cli / "tests").mkdir()
    (prism_cli / "tests" / "test_only.py").write_text("assert True\n", encoding="utf-8")
    (prism_cli / "docs").mkdir()
    (prism_cli / "docs" / "guide.md").write_text("docs\n", encoding="utf-8")
    (repository / "prism_core" / "adapters").mkdir()
    (repository / "prism_core" / "adapters" / "hermes_compat.py").write_text("# Prism runtime adapter\n", encoding="utf-8")
    (repository / "prism_modes" / "__init__.py").write_text("# Prism modes\n", encoding="utf-8")
    (repository / "tui_gateway" / "methods_prism.py").write_text("# Prism Gateway\n", encoding="utf-8")
    (repository / "tui_gateway" / "contracts").mkdir()
    (repository / "tui_gateway" / "contracts" / "prism.py").write_text("# Prism contracts\n", encoding="utf-8")
    (repository / "LICENSE").write_text("MIT License\nCopyright (c) 2025 Nous Research\n", encoding="utf-8")

    monkeypatch.setattr(BUILDER, "PYTHON_PACKAGES", packages)
    monkeypatch.setattr(
        BUILDER,
        "PRISM_RUNTIME_REQUIRED_SOURCE_FILES",
        (
            Path("prism_cli/main.py"),
            Path("prism_core/adapters/hermes_compat.py"),
            Path("prism_modes/__init__.py"),
            Path("tui_gateway/methods_prism.py"),
            Path("tui_gateway/contracts/prism.py"),
        ),
    )
    staging_root = repository / ".test-staging"
    staging_root.mkdir()
    target = staging_root / "private-beta-source"
    BUILDER.copy_python_source(
        repository,
        target,
        distribution_channel="private-beta",
        allowed_staging_root=staging_root.resolve(),
    )

    manifest = {path.relative_to(target).as_posix() for path in target.rglob("*")}
    forbidden_parts = {
        "opencode-free", "tests", "docs", "__pycache__",
        ".pytest_cache", ".mypy_cache", ".ruff_cache", ".env", "auth.json", "state.db",
        ".hermes_stage12_1",
    }
    assert not any(forbidden_parts.intersection(Path(item).parts) for item in manifest)
    assert not any(Path(item).name.casefold().startswith(("readme", "changelog", "contributing")) for item in manifest)
    assert "prism_cli/private_beta_boot.py" in manifest
    assert "prism_cli/private_beta_providers.py" in manifest
    for provider in ("opencode-zen", "minimax", "deepseek", "ollama-cloud"):
        assert f"plugins/model-providers/{provider}/__init__.py" in manifest
    assert "plugins/model-providers/opencode-free/__init__.py" not in manifest
    bundled_routes = (target / "prism_cli" / "private_beta_providers.py").read_text(encoding="utf-8")
    assert "alpha-ai" in bundled_routes
    assert "opencode-go" in bundled_routes
    assert "unlisted-provider" not in bundled_routes
    assert "openai-codex" not in bundled_routes
    assert "LICENSE" in manifest
    assert "UPSTREAM-NOTICE.txt" in manifest
    assert "independent project" in (target / "UPSTREAM-NOTICE.txt").read_text(encoding="utf-8")
    assert "not an official" in (target / "UPSTREAM-NOTICE.txt").read_text(encoding="utf-8")

