"""Installed Prism launcher smoke coverage."""

from __future__ import annotations

import os
import subprocess
import tempfile
from pathlib import Path

import pytest


ROOT = Path(__file__).resolve().parents[1]


def test_installed_prism_entrypoint_imports_prism_cli(tmp_path, monkeypatch) -> None:
    """The installed console script must not depend on source PYTHONPATH."""
    monkeypatch.setenv("OPENAI_API_KEY", "synthetic-smoke-secret")
    monkeypatch.setenv("HERMES_HOME", str(tmp_path / "inherited-runtime"))
    monkeypatch.setenv("PYTHONPATH", str(tmp_path / "inherited-pythonpath"))
    home = tmp_path / "home"
    prism_home = tmp_path / "prism-home"
    temporary = tmp_path / "tmp"
    for directory in (home, prism_home, temporary):
        directory.mkdir()
    env = {
        "HOME": str(home),
        "PATH": os.defpath,
        "PRISM_HOME": str(prism_home),
        "TMPDIR": str(temporary),
        "TEMP": str(temporary),
        "TMP": str(temporary),
        "LANG": "C.UTF-8",
        "LC_ALL": "C.UTF-8",
        "PYTHONNOUSERSITE": "1",
        "PYTHONDONTWRITEBYTECODE": "1",
    }

    assert set(env) == {
        "HOME", "PATH", "PRISM_HOME", "TMPDIR", "TEMP", "TMP", "LANG", "LC_ALL",
        "PYTHONNOUSERSITE", "PYTHONDONTWRITEBYTECODE",
    }
    assert "OPENAI_API_KEY" not in env
    assert "HERMES_HOME" not in env
    assert "PYTHONPATH" not in env

    result = subprocess.run(
        [str(ROOT / ".venv" / "bin" / "prism"), "--version"],
        cwd=tmp_path,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout.startswith("Prism Agent v")


def _load_bundle_builder():
    import importlib.util

    path = ROOT / "apps" / "macos" / "build_bundle.py"
    spec = importlib.util.spec_from_file_location("prism_build_bundle_test", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_external_files_directory_is_excluded_by_path_only():
    builder = _load_bundle_builder()

    assert builder._prism_source_entry_is_excluded(
        Path("Файлы из вне"), is_directory=True
    )
    assert builder._prism_source_entry_is_excluded(
        Path("plugins/Файлы из вне/provider.py"), is_directory=False
    )
    assert not builder._prism_source_entry_is_excluded(
        Path("plugins/Файлы из внепапка/provider.py"), is_directory=False
    )


def test_copy_python_source_excludes_external_files_directory_by_relative_path(tmp_path, monkeypatch):
    builder = _load_bundle_builder()
    repository = tmp_path / "synthetic-checkout"
    plugins = repository / "plugins"
    external_fixture = plugins / "Файлы из вне"
    external_fixture.mkdir(parents=True)
    (external_fixture / "fixture.py").write_text("FIXTURE_ONLY = True\n", encoding="utf-8")
    (repository / "LICENSE").write_text("fixture license\n", encoding="utf-8")
    staging_root = repository / "staging"
    staging_root.mkdir()
    monkeypatch.setattr(builder, "REPO", repository)
    monkeypatch.setattr(builder, "PYTHON_PACKAGES", ("plugins",))
    monkeypatch.setattr(builder, "PRISM_RUNTIME_REQUIRED_SOURCE_FILES", ())
    monkeypatch.setattr(builder, "PRISM_ALWAYS_EXCLUDED_PROVIDER_SOURCE_PATHS", frozenset())
    monkeypatch.setattr(builder, "PRISM_PUBLIC_EXCLUDED_PROVIDER_SOURCE_PATHS", frozenset())

    source = staging_root / "source"
    builder.copy_python_source(
        repository,
        source,
        distribution_channel="public",
        allowed_staging_root=staging_root,
    )

    assert not (source / "plugins/Файлы из вне").exists()


def test_copy_python_source_excludes_only_the_exact_synthetic_backup_file(tmp_path, monkeypatch):
    builder = _load_bundle_builder()
    repository = tmp_path / "synthetic-checkout"
    package = repository / "prism_core"
    package.mkdir(parents=True)
    module_contents = {
        "__init__.py": b"CANONICAL = True\n",
        "__init__ 2.py": b"SYNTHETIC_BACKUP = True\n",
        "__init__2.py": b"NEIGHBOR_MODULE = True\n",
        "__init___2.py": b"ANOTHER_NEIGHBOR_MODULE = True\n",
    }
    for name, contents in module_contents.items():
        (package / name).write_bytes(contents)
    (repository / "LICENSE").write_text("fixture license\n", encoding="utf-8")
    staging_root = repository / "staging"
    staging_root.mkdir()
    monkeypatch.setattr(builder, "REPO", repository)
    monkeypatch.setattr(builder, "PYTHON_PACKAGES", ("prism_core",))
    monkeypatch.setattr(
        builder,
        "PRISM_RUNTIME_REQUIRED_SOURCE_FILES",
        (Path("prism_core/__init__.py"),),
    )

    source = staging_root / "source"
    builder.copy_python_source(
        repository,
        source,
        distribution_channel="public",
        allowed_staging_root=staging_root,
    )

    packaged_module_names = {path.name for path in (source / "prism_core").iterdir()}
    assert packaged_module_names == set(module_contents) - {"__init__ 2.py"}
    for name in ("__init__.py", "__init__2.py", "__init___2.py"):
        assert (source / "prism_core" / name).read_bytes() == module_contents[name]
    assert (package / "__init__ 2.py").read_bytes() == module_contents["__init__ 2.py"]


def test_runtime_entrypoint_manifest_covers_launch_and_addon_loader_anchors():
    builder = _load_bundle_builder()
    expected = (
        Path("prism_cli/main.py"),
        Path("prism_core/adapters/hermes_compat.py"),
        Path("prism_modes/registry.py"),
        Path("tui_gateway/server.py"),
        Path("tui_gateway/methods_prism.py"),
        Path("tui_gateway/contracts/prism.py"),
        Path("hermes_cli/main.py"),
        Path("hermes_cli/web_server.py"),
        Path("hermes_cli/plugins.py"),
        Path("hermes_cli/plugins_discovery.py"),
        Path("hermes_cli/plugins_loader.py"),
        Path("providers/__init__.py"),
        Path("providers/base.py"),
        Path("plugins/plugin_loader.py"),
    )

    assert builder.PRISM_RUNTIME_REQUIRED_SOURCE_FILES == expected
    assert {path.parts[0] for path in expected}.issubset(builder.PYTHON_PACKAGES)
    assert all((ROOT / path).is_file() for path in expected)


def test_copy_python_source_rejects_missing_required_runtime_file_before_staging(tmp_path, monkeypatch):
    builder = _load_bundle_builder()
    repository = tmp_path / "synthetic-checkout"
    package = repository / "prism_core"
    package.mkdir(parents=True)
    (package / "__init__.py").write_text("CANONICAL = True\n", encoding="utf-8")
    (repository / "LICENSE").write_text("fixture license\n", encoding="utf-8")
    staging_root = repository / "staging"
    staging_root.mkdir()
    monkeypatch.setattr(builder, "REPO", repository)
    monkeypatch.setattr(builder, "PYTHON_PACKAGES", ("prism_core",))
    monkeypatch.setattr(
        builder,
        "PRISM_RUNTIME_REQUIRED_SOURCE_FILES",
        (Path("prism_core/__init__.py"), Path("prism_core/missing.py")),
        raising=False,
    )
    source = staging_root / "source"

    with pytest.raises(FileNotFoundError, match="runtime source files"):
        builder.copy_python_source(
            repository,
            source,
            distribution_channel="public",
            allowed_staging_root=staging_root,
        )

    assert not source.exists()


def test_cli_release_version_is_aligned_without_changing_upstream_version():
    import prism_cli

    assert prism_cli.__version__ == "0.1.9.3"
    assert prism_cli.__upstream_version__ == "0.21.3"


def test_cli_explicit_build_parameters_are_forwarded_and_confined(tmp_path, monkeypatch):
    import sys

    builder = _load_bundle_builder()
    synthetic_checkout = tmp_path / "synthetic-checkout"
    synthetic_checkout.mkdir()
    synthetic_macos_package = synthetic_checkout / "apps" / "macos"
    output = synthetic_macos_package / "build" / f"explicit-release-{tmp_path.name}"
    swift_build_path = synthetic_checkout / "swift" / "build"
    calls = []

    def record_build(candidate, **kwargs):
        calls.append((candidate, kwargs))
        assert builder.validate_bundle_output_path(candidate) == candidate.resolve()
        assert builder.validate_swift_build_path(kwargs["swift_build_path"]) == swift_build_path.resolve()
        info = builder.bundle_info_plist(
            version=kwargs["version"],
            build_number=kwargs["build_number"],
            distribution_channel=kwargs["distribution_channel"],
            private_beta_providers=kwargs["private_beta_providers"],
        )
        assert info["CFBundleShortVersionString"] == "0.1.2.15"
        assert info["CFBundleVersion"] == "156"
        assert not candidate.exists()
        assert not swift_build_path.parent.exists()

    monkeypatch.setattr(builder, "build", record_build)
    monkeypatch.setattr(builder, "REPO", synthetic_checkout)
    monkeypatch.setattr(builder, "CHECKOUT_ROOT", synthetic_checkout, raising=False)
    monkeypatch.setattr(builder, "MACOS_PACKAGE", synthetic_macos_package)
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "build_bundle.py",
            "--distribution-channel", "private-beta",
            "--version", "0.1.2.15",
            "--build-number", "156",
            "--output", str(output),
            "--swift-build-path", str(swift_build_path),
        ],
    )

    builder.main()

    assert len(calls) == 1
    assert calls[0][0] == output
    assert calls[0][1]["version"] == "0.1.2.15"
    assert calls[0][1]["build_number"] == 156


def test_cli_rejects_an_explicit_empty_version_instead_of_using_the_default(tmp_path, monkeypatch):
    import sys

    builder = _load_bundle_builder()

    def validate_build_identity(_candidate, **kwargs):
        builder.bundle_info_plist(
            version=kwargs["version"],
            build_number=kwargs["build_number"],
            distribution_channel=kwargs["distribution_channel"],
            private_beta_providers=kwargs["private_beta_providers"],
        )

    monkeypatch.setattr(builder, "build", validate_build_identity)
    monkeypatch.setattr(
        sys,
        "argv",
        ["build_bundle.py", "--version", "", "--output", str(tmp_path / "candidate.app")],
    )

    with pytest.raises(ValueError, match="Version must be non-empty"):
        builder.main()


def test_private_beta_cli_uses_default_release_identity_without_build(tmp_path, monkeypatch):
    import sys

    builder = _load_bundle_builder()
    synthetic_checkout = tmp_path / "synthetic-checkout"
    synthetic_checkout.mkdir()
    output = synthetic_checkout / "build" / "private-beta-defaults"
    calls = []

    def record_build(candidate, **kwargs):
        calls.append((candidate, kwargs))

    monkeypatch.setattr(builder, "build", record_build)
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "build_bundle.py",
            "--distribution-channel", "private-beta",
            "--output", str(output),
        ],
    )

    builder.main()

    assert len(calls) == 1
    assert calls[0][0] == output
    assert calls[0][1]["version"] == "0.1.9.3"
    assert calls[0][1]["build_number"] == 238
    assert calls[0][1]["distribution_channel"] == "private-beta"
    assert "--version" not in sys.argv
    assert "--build-number" not in sys.argv


def test_private_beta_builder_enables_all_twenty_two_direct_providers():
    builder = _load_bundle_builder()
    expected = [
        "opencode-go", "opencode-zen", "minimax", "deepseek", "ollama-cloud",
        "openrouter", "anthropic", "xai", "nvidia", "xiaomi", "arcee", "gmi", "azure-foundry",
        "alibaba-coding-plan-cn", "alibaba-coding-plan", "alibaba-token-plan-cn", "alibaba-token-plan",
        "alibaba-cn", "commandcode", "commandcode-anthropic", "deepinfra", "copilot",
    ]

    assert set(expected).issubset(builder.PRISM_PRIVATE_BETA_PROVIDER_SOURCE_IDS)
    assert {
        "alibaba", "alibaba-coding-plan", "commandcode", "deepinfra", "copilot"
    }.issubset(builder.PRISM_PRIVATE_BETA_PROVIDER_SOURCE_IDS)
    assert builder.PRIVATE_BETA_PROVIDER_IDS == tuple(expected)
    plist = builder.bundle_info_plist(
        version="0.1.2.4.2", build_number=132, distribution_channel="private-beta"
    )
    assert plist["PrismEnabledPrivateBetaProviders"] == expected
    assert "alpha-ai" not in plist["PrismEnabledPrivateBetaProviders"]


def test_private_beta_builder_rejects_the_unlisted_provider():
    builder = _load_bundle_builder()

    with pytest.raises(ValueError, match="unsupported provider"):
        builder.bundle_info_plist(
            distribution_channel="private-beta",
            private_beta_providers=["unlisted-provider"],
        )


def test_private_beta_builder_keeps_beta_provider_profiles_and_excludes_them_from_public():
    from pathlib import Path

    builder = _load_bundle_builder()
    beta_only_profiles = (
        "plugins/model-providers/opencode-zen",
        "plugins/model-providers/minimax",
        "plugins/model-providers/deepseek",
        "plugins/model-providers/ollama-cloud",
        "plugins/model-providers/openrouter",
        "plugins/model-providers/anthropic",
        "plugins/model-providers/xai",
        "plugins/model-providers/nvidia",
        "plugins/model-providers/xiaomi",
        "plugins/model-providers/arcee",
        "plugins/model-providers/gmi",
        "plugins/model-providers/azure-foundry",
        "plugins/model-providers/alibaba",
        "plugins/model-providers/alibaba-coding-plan",
        "plugins/model-providers/commandcode",
        "plugins/model-providers/deepinfra",
        "plugins/model-providers/copilot",
    )

    assert not builder._prism_source_entry_is_excluded(
        Path("plugins/model-providers/opencode-zen"), is_directory=True,
        distribution_channel="private-beta",
    )
    assert builder._prism_source_entry_is_excluded(
        Path("plugins/model-providers/opencode-free"), is_directory=True,
        distribution_channel="private-beta",
    )
    for relative in beta_only_profiles:
        path = Path(relative)
        assert not builder._prism_source_entry_is_excluded(
            path, is_directory=True, distribution_channel="private-beta"
        )
        assert builder._prism_source_entry_is_excluded(
            path, is_directory=True, distribution_channel="public"
        )
    required = {str(path) for path in builder.PRISM_PRIVATE_BETA_REQUIRED_SOURCE_FILES}
    for relative in beta_only_profiles:
        assert f"{relative}/__init__.py" in required


def test_bundle_builder_uses_scratch_inside_the_prism_checkout():
    builder = _load_bundle_builder()

    assert builder.SCRATCH.resolve().is_relative_to(builder.REPO.resolve())


def test_build_rejects_out_of_checkout_scratch_symlink_before_any_write(tmp_path, monkeypatch):
    builder = _load_bundle_builder()
    repository = tmp_path / "synthetic-checkout"
    macos_package = repository / "apps" / "macos"
    build_root = macos_package / "build"
    build_root.mkdir(parents=True)
    outside_scratch = tmp_path / "outside-scratch"
    outside_scratch.mkdir()
    sentinel = outside_scratch / "keep.txt"
    sentinel.write_text("pre-existing data", encoding="utf-8")
    scratch_link = repository / ".prism-build-scratch"
    repository.mkdir(exist_ok=True)
    scratch_link.symlink_to(outside_scratch, target_is_directory=True)

    monkeypatch.setattr(builder, "REPO", repository)
    monkeypatch.setattr(builder, "MACOS_PACKAGE", macos_package)
    monkeypatch.setattr(builder, "SCRATCH", scratch_link)
    monkeypatch.setattr(builder.platform, "machine", lambda: "arm64")
    monkeypatch.setattr(builder, "UV", "stub-uv")
    mkdir_attempts = []
    temporary_directory_attempts = []

    def refuse_mkdir(path, *_args, **_kwargs):
        mkdir_attempts.append(path)
        raise AssertionError(f"mkdir attempted before scratch validation: {path}")

    def refuse_temporary_directory(*args, **kwargs):
        temporary_directory_attempts.append((args, kwargs))
        raise AssertionError("TemporaryDirectory attempted before scratch validation")

    monkeypatch.setattr(Path, "mkdir", refuse_mkdir)
    monkeypatch.setattr(builder.tempfile, "TemporaryDirectory", refuse_temporary_directory)

    with pytest.raises(RuntimeError, match="scratch.*symlink"):
        builder.build(build_root / "candidate.app")

    assert not mkdir_attempts
    assert not temporary_directory_attempts
    assert scratch_link.is_symlink()
    assert sentinel.read_text(encoding="utf-8") == "pre-existing data"
    assert not (build_root / "candidate.app").exists()


def test_private_beta_build_defaults_to_the_requested_release_identity():
    builder = _load_bundle_builder()

    assert builder.default_bundle_identity("private-beta") == ("0.1.9.3", 238)


def test_bundle_info_plist_defaults_to_the_public_release_identity():
    builder = _load_bundle_builder()

    info = builder.bundle_info_plist()

    assert info["PrismDistributionChannel"] == "public"
    assert info["CFBundleShortVersionString"] == "0.1.2.2"
    assert info["CFBundleVersion"] == "127"


def test_bundle_info_plist_defaults_to_the_private_beta_release_identity():
    builder = _load_bundle_builder()

    info = builder.bundle_info_plist(distribution_channel="private-beta")

    assert info["CFBundleShortVersionString"] == "0.1.9.3"
    assert info["CFBundleVersion"] == "238"


def test_bundle_info_plist_preserves_an_explicit_release_identity():
    builder = _load_bundle_builder()

    info = builder.bundle_info_plist(
        version="0.1.2.4.2", build_number=132, distribution_channel="private-beta"
    )

    assert info["CFBundleShortVersionString"] == "0.1.2.4.2"
    assert info["CFBundleVersion"] == "132"


@pytest.mark.parametrize(("version", "build_number"), [("", 1), ("0.1.2.15", 0)])
def test_bundle_info_plist_rejects_an_invalid_explicit_release_identity(version, build_number):
    builder = _load_bundle_builder()

    with pytest.raises(ValueError, match="Version must be non-empty"):
        builder.bundle_info_plist(
            version=version, build_number=build_number, distribution_channel="private-beta"
        )


def test_private_beta_default_output_path_uses_the_channel_release_identity():
    builder = _load_bundle_builder()

    output = builder.default_output_path("fixed-stamp", distribution_channel="private-beta")

    assert output.name == "Prism Agent 0.1.9.3 private beta build 238-fixed-stamp.app"


def test_private_beta_default_output_path_preserves_an_explicit_release_identity():
    builder = _load_bundle_builder()

    output = builder.default_output_path(
        "fixed-stamp", distribution_channel="private-beta", version="0.9.8", build_number=42
    )

    assert output.name == "Prism Agent 0.9.8 private beta build 42-fixed-stamp.app"


@pytest.mark.parametrize(
    ("explicit_identity", "expected_identity"),
    [(None, ("0.1.9.3", 238)), (("0.9.8", 42), ("0.9.8", 42))],
)
def test_private_beta_build_resolves_identity_before_platform_check(
    tmp_path, monkeypatch, explicit_identity, expected_identity
):
    builder = _load_bundle_builder()
    repository = tmp_path / "synthetic-checkout"
    macos_package = repository / "apps" / "macos"
    output = macos_package / "build" / "candidate.app"
    original_bundle_info_plist = builder.bundle_info_plist
    captured = []

    def record_bundle_info_plist(**kwargs):
        info = original_bundle_info_plist(**kwargs)
        captured.append((kwargs, info))
        return info

    monkeypatch.setattr(builder, "REPO", repository)
    monkeypatch.setattr(builder, "MACOS_PACKAGE", macos_package)
    monkeypatch.setattr(builder, "bundle_info_plist", record_bundle_info_plist)
    monkeypatch.setattr(builder.platform, "machine", lambda: "x86_64")
    build_kwargs = {"distribution_channel": "private-beta"}
    if explicit_identity is not None:
        build_kwargs.update(version=explicit_identity[0], build_number=explicit_identity[1])

    with pytest.raises(RuntimeError, match="expects Apple Silicon"):
        builder.build(output, **build_kwargs)

    assert len(captured) == 1
    assert captured[0][0]["version"] == expected_identity[0]
    assert captured[0][0]["build_number"] == expected_identity[1]
    assert captured[0][1]["CFBundleShortVersionString"] == expected_identity[0]
    assert captured[0][1]["CFBundleVersion"] == str(expected_identity[1])
    assert not output.exists()


def test_bundle_output_must_be_inside_the_macos_build_directory():
    builder = _load_bundle_builder()
    candidate = builder.MACOS_PACKAGE / "build" / "Prism Agent candidate.app"

    assert builder.validate_bundle_output_path(candidate) == candidate.resolve()
    with pytest.raises(ValueError, match="apps/macos/build"):
        builder.validate_bundle_output_path(builder.REPO / "outside-candidate.app")


def test_clean_environment_accepts_a_specific_temporary_directory(tmp_path):
    builder = _load_bundle_builder()
    temporary_directory = tmp_path / "swift-temp"

    environment = builder.clean_environment(
        home=tmp_path,
        runtime_home=tmp_path / "runtime",
        python_bin=Path("/usr/bin/python3"),
        import_paths=[],
        tmpdir=temporary_directory,
    )

    assert environment["TMPDIR"] == str(temporary_directory.resolve())


def test_builder_swift_runtime_environment_runs_toolchain_with_isolated_tmpdir(tmp_path):
    builder = _load_bundle_builder()
    with tempfile.TemporaryDirectory(prefix="test-swift-runtime-env-", dir=tmp_path) as scratch:
        scratch_root = Path(scratch)
        temporary_directory = scratch_root / "swift-temp"
        home = scratch_root / "home"
        runtime_home = scratch_root / "runtime"
        for directory in (temporary_directory, home, runtime_home):
            directory.mkdir()

        environment = builder.clean_swift_environment(
            home=home,
            runtime_home=runtime_home,
            python_bin=Path("/usr/bin/python3"),
            import_paths=[],
            tmpdir=temporary_directory,
            working_directory=builder.MACOS_PACKAGE,
        )
        result = subprocess.run(
            ["swift", "--version"],
            cwd=builder.MACOS_PACKAGE,
            env=environment,
            capture_output=True,
            text=True,
            check=False,
        )

        assert not Path(environment["TMPDIR"]).is_absolute()
        assert (builder.MACOS_PACKAGE / environment["TMPDIR"]).resolve() == temporary_directory.resolve()
        assert result.returncode == 0, result.stderr
        assert "Swift version" in result.stdout


def test_builder_compiles_and_stages_the_vision_helper():
    """pdf_ocr / image_remove_background depend on a second executable the
    builder must compile with swiftc and copy to Contents/Resources."""
    builder = _load_bundle_builder()

    assert builder.VISION_HELPER_NAME == "PrismVision"
    assert builder.VISION_HELPER_SOURCE.is_file()
    source = builder.VISION_HELPER_SOURCE.read_text(encoding="utf-8")
    assert "VNRecognizeTextRequest" in source
    assert "VNGenerateForegroundInstanceMaskRequest" in source

    build_source = Path(builder.__file__).read_text(encoding="utf-8")
    assert '"swiftc", "-O"' in build_source
    assert "resources / VISION_HELPER_NAME" in build_source
    assert '"/usr/bin/codesign"' in build_source


def test_builder_compiles_and_stages_the_translate_helper():
    """translate_text depends on the PrismTranslate executable in Resources.

    The helper is compiled separately because a second executable cannot share
    the SwiftPM app's @main, and it must be signed before the app seal.
    """
    builder = _load_bundle_builder()

    assert builder.TRANSLATE_HELPER_NAME == "PrismTranslate"
    assert builder.TRANSLATE_HELPER_SOURCE.is_file()
    source = builder.TRANSLATE_HELPER_SOURCE.read_text(encoding="utf-8")
    assert "TranslationSession(installedSource:" in source
    assert "language_pack_missing" in source

    build_source = Path(builder.__file__).read_text(encoding="utf-8")
    assert "TRANSLATE_HELPER_NAME" in build_source
    assert "TRANSLATE_HELPER_SOURCE" in build_source
    assert "resources / TRANSLATE_HELPER_NAME" in build_source
    assert '"-weak_framework"' in build_source


def test_clean_environment_redirects_package_tool_caches_and_drops_inherited_indexes(
    tmp_path, monkeypatch
):
    builder = _load_bundle_builder()
    temporary_directory = tmp_path / "private-beta-build-tmp"
    monkeypatch.setenv("UV_CACHE_DIR", str(tmp_path / "external-uv-cache"))
    monkeypatch.setenv("UV_INDEX_URL", "https://synthetic-user:synthetic-token@example.invalid/simple")
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "external-xdg-cache"))

    environment = builder.clean_environment(
        home=tmp_path,
        runtime_home=tmp_path / "runtime",
        python_bin=Path("/usr/bin/python3"),
        import_paths=[],
        tmpdir=temporary_directory,
    )

    assert environment["UV_CACHE_DIR"] == str((temporary_directory / "uv-cache").resolve())
    assert environment["XDG_CACHE_HOME"] == str((temporary_directory / "xdg-cache").resolve())
    assert "UV_INDEX_URL" not in environment


def test_clean_environment_strips_synthetic_credential_bearing_variables(tmp_path, monkeypatch):
    builder = _load_bundle_builder()
    monkeypatch.setenv("LANG", "C.UTF-8")
    monkeypatch.setenv("LC_SECRET", "synthetic-locale-secret")
    monkeypatch.setenv("SYNTHETIC_AZURE_FEDERATED_TOKEN_FILE", "synthetic-token-file")
    monkeypatch.setenv("SYNTHETIC_AUTHORIZATION_HEADER", "synthetic-auth-header")

    environment = builder.clean_environment(
        home=tmp_path,
        runtime_home=tmp_path / "runtime",
        python_bin=Path("/usr/bin/python3"),
        import_paths=[],
        tmpdir=tmp_path / "temporary",
    )

    assert environment["LANG"] == "C.UTF-8"
    assert "LC_SECRET" not in environment
    assert "SYNTHETIC_AZURE_FEDERATED_TOKEN_FILE" not in environment
    assert "SYNTHETIC_AUTHORIZATION_HEADER" not in environment


def test_external_swift_build_path_is_rejected_before_any_directory_creation(tmp_path, monkeypatch):
    builder = _load_bundle_builder()
    synthetic_checkout = tmp_path / "synthetic-checkout"
    synthetic_checkout.mkdir()
    external_root = (tmp_path / "outside-synthetic-checkout").resolve()
    external_build_path = external_root / "build"
    synthetic_macos_package = synthetic_checkout / "apps" / "macos"
    monkeypatch.setattr(builder, "REPO", synthetic_checkout)
    monkeypatch.setattr(builder, "CHECKOUT_ROOT", synthetic_checkout, raising=False)
    monkeypatch.setattr(builder, "MACOS_PACKAGE", synthetic_macos_package)
    monkeypatch.setattr(builder, "SCRATCH", synthetic_checkout / "builder scratch")
    import sys

    mkdir_attempts = []
    original_mkdir = Path.mkdir

    def refuse_external_mkdir(path, *args, **kwargs):
        resolved = path.expanduser().resolve()
        if resolved == external_root or resolved.is_relative_to(external_root):
            mkdir_attempts.append(resolved)
            raise OSError("test guard blocked an external mkdir")
        return original_mkdir(path, *args, **kwargs)

    monkeypatch.setattr(Path, "mkdir", refuse_external_mkdir)
    output = builder.MACOS_PACKAGE / "build" / f"Never write {tmp_path.name}"
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "build_bundle.py",
            "--distribution-channel", "private-beta",
            "--version", "0.1.2.15",
            "--build-number", "156",
            "--output", str(output),
            "--swift-build-path", str(external_build_path),
        ],
    )

    with pytest.raises(ValueError, match="inside the Prism checkout"):
        builder.main()

    assert not mkdir_attempts
    assert not external_root.exists()
    assert not builder.SCRATCH.exists()
    assert not output.exists()


def test_private_beta_source_copy_is_confined_to_explicit_internal_staging(tmp_path, monkeypatch):
    builder = _load_bundle_builder()
    repository = tmp_path.expanduser().resolve() / "synthetic-checkout"
    repository.mkdir()
    monkeypatch.setattr(builder, "REPO", repository)
    monkeypatch.setattr(builder, "PYTHON_PACKAGES", ("prism_core", "plugins"))
    monkeypatch.setattr(builder, "PRISM_ALWAYS_EXCLUDED_PROVIDER_SOURCE_PATHS", frozenset())
    monkeypatch.setattr(builder, "PRISM_PUBLIC_EXCLUDED_PROVIDER_SOURCE_PATHS", frozenset())
    beta_files = (
        Path("prism_core/__init__.py"),
        Path("plugins/model-providers/opencode-zen/__init__.py"),
        Path("plugins/model-providers/minimax/__init__.py"),
        Path("plugins/model-providers/deepseek/__init__.py"),
        Path("plugins/model-providers/ollama-cloud/__init__.py"),
    )
    monkeypatch.setattr(builder, "PRISM_RUNTIME_REQUIRED_SOURCE_FILES", beta_files[:1])
    monkeypatch.setattr(builder, "PRISM_PRIVATE_BETA_REQUIRED_SOURCE_FILES", beta_files)
    (repository / "prism_core").mkdir()
    (repository / "prism_core/__init__.py").write_text("CANONICAL = True\n", encoding="utf-8")
    (repository / "prism_core/__init__ 2.py").write_text("DUPLICATE = True\n", encoding="utf-8")
    plugin_root = repository / "plugins"
    plugin_root.mkdir()
    provider_root = plugin_root / "model-providers"
    provider_root.mkdir()
    for relative in beta_files[1:]:
        provider_file = repository / relative
        provider_file.parent.mkdir(parents=True, exist_ok=True)
        provider_file.write_text("BETA_PROFILE = True\n", encoding="utf-8")
    retired_provider = provider_root / "opencode-free"
    retired_provider.mkdir()
    (retired_provider / "__init__.py").write_text("RETIRED = True\n", encoding="utf-8")
    (repository / "LICENSE").write_text("fixture license\n", encoding="utf-8")

    staging_root = repository / "staging"
    staging_root.mkdir()
    source = staging_root / "Resources" / "PrismRuntime" / "Source"
    builder.copy_python_source(
        repository,
        source,
        distribution_channel="private-beta",
        allowed_staging_root=staging_root,
    )

    assert (source / "plugins/model-providers/opencode-zen/__init__.py").is_file()
    assert (source / "plugins/model-providers/minimax/__init__.py").is_file()
    assert (source / "plugins/model-providers/deepseek/__init__.py").is_file()
    assert (source / "plugins/model-providers/ollama-cloud/__init__.py").is_file()
    assert not (source / "plugins/model-providers/opencode-free").exists()
    assert not (source / "prism_core/__init__ 2.py").exists()
    assert (source / "prism_core/__init__.py").is_file()

    with pytest.raises(RuntimeError, match="explicit internal staging root"):
        builder.copy_python_source(
            repository,
            repository / "unapproved-source-copy",
            distribution_channel="private-beta",
        )


def test_root_level_python_symlink_is_rejected_before_source_copy(tmp_path, monkeypatch):
    builder = _load_bundle_builder()
    monkeypatch.setattr(builder, "PYTHON_PACKAGES", ("prism_core",))
    repository = tmp_path / "synthetic-checkout"
    package = repository / "prism_core"
    package.mkdir(parents=True)
    (package / "__init__.py").write_text("CANONICAL = True\n", encoding="utf-8")
    (repository / "LICENSE").write_text("fixture license\n", encoding="utf-8")
    outside_source = tmp_path / "outside.py"
    outside_source.write_text("SHOULD_NOT_BE_COPIED = True\n", encoding="utf-8")
    (repository / "linked.py").symlink_to(outside_source)
    staging_root = repository / "staging"
    staging_root.mkdir()
    target = staging_root / "source"

    with pytest.raises(RuntimeError, match="root-level Python source symlink"):
        builder.copy_python_source(
            repository,
            target,
            distribution_channel="private-beta",
            allowed_staging_root=staging_root,
        )

    assert not target.exists()


def test_bundle_publication_does_not_replace_existing_output(tmp_path):
    builder = _load_bundle_builder()
    staged_app = tmp_path / "staged.app"
    staged_contents = staged_app / "Contents"
    staged_contents.mkdir(parents=True)
    (staged_contents / "Info.plist").write_text("new bundle", encoding="utf-8")
    output = tmp_path / "existing.app"
    output.mkdir()
    sentinel = output / "keep.txt"
    sentinel.write_text("pre-existing bundle data", encoding="utf-8")

    with pytest.raises(FileExistsError):
        builder._publish_staged_bundle(staged_app, output)

    assert sentinel.read_text(encoding="utf-8") == "pre-existing bundle data"
    assert (staged_contents / "Info.plist").read_text(encoding="utf-8") == "new bundle"


def test_bundle_publication_moves_staged_contents_to_a_new_output(tmp_path):
    builder = _load_bundle_builder()
    staged_app = tmp_path / "staged.app"
    staged_contents = staged_app / "Contents"
    staged_contents.mkdir(parents=True)
    (staged_contents / "Info.plist").write_text("new bundle", encoding="utf-8")
    output = tmp_path / "candidate.app"

    builder._publish_staged_bundle(staged_app, output)

    assert (output / "Contents/Info.plist").read_text(encoding="utf-8") == "new bundle"
    assert not staged_app.exists()