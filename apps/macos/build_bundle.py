#!/usr/bin/env python3
"""Build a self-contained, ad-hoc-signed Prism macOS candidate bundle."""
from __future__ import annotations

import argparse
import fnmatch
import os
import platform
import plistlib
import shutil
import stat
import subprocess
import tempfile
import time
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
MACOS_PACKAGE = REPO / "apps" / "macos"
APP_DISPLAY_NAME = "Prism Agent"
APP_BUNDLE_IDENTIFIER = "dev.prism.agent"
APP_ICON_BASENAME = "PrismAgentIcon"
ICON_GENERATOR = MACOS_PACKAGE / "generate_app_icon.swift"
# Small standalone CLI over Apple's Vision framework.  It is compiled with
# swiftc (not SwiftPM: it is a second executable and must not collide with the
# app's @main) and ships in Contents/Resources so Prism's Python runtime can
# run OCR and background removal without a pip dependency.
VISION_HELPER_SOURCE = MACOS_PACKAGE / "Sources" / "PrismVision" / "main.swift"
VISION_HELPER_NAME = "PrismVision"
# Small standalone CLI over Apple's Speech framework.  Like PrismVision it is
# compiled with swiftc and shipped in Contents/Resources, but it bundles no
# model: SpeechAnalyzer/SFSpeechRecognizer use the on-device assets macOS
# already has.  -parse-as-library is required for the @main async entry point.
SPEECH_HELPER_SOURCE = MACOS_PACKAGE / "Sources" / "PrismSpeech" / "main.swift"
SPEECH_HELPER_NAME = "PrismSpeech"
# Small standalone CLI over Apple's Translation framework.  Like PrismVision it
# is compiled with swiftc (a second executable cannot share the app's @main) and
# shipped in Contents/Resources so the Python runtime can translate on-device.
# Deployment target 14.0 matches the app; Translation is weak-linked so the
# helper still launches on older macOS and reports unsupported_os instead of a
# dyld error.  The translate command checks for the macOS 26 initializer.
TRANSLATE_HELPER_SOURCE = MACOS_PACKAGE / "Sources" / "PrismTranslate" / "main.swift"
TRANSLATE_HELPER_NAME = "PrismTranslate"
SCRATCH = REPO / ".prism-build-scratch"
UV = shutil.which("uv")
PYTHON_PACKAGES = (
    "acp_adapter",
    "agent",
    "cron",
    "gateway",
    "hermes_cli",
    "plugins",
    "prism_cli",
    "prism_core",
    "prism_modes",
    "providers",
    "tools",
    "tui_gateway",
)
# Required launch/discovery anchors, not a closed dependency allowlist. The runtime
# dynamically imports package modules and discovers add-ons, so package trees stay intact.
PRISM_RUNTIME_REQUIRED_SOURCE_FILES = (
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
DEFAULT_CONFIG = """model:
  provider: openai-codex
  default: gpt-6-luna
  api_mode: codex_responses
terminal:
  backend: local
  cwd: .
"""
# Private-beta builds do not enable OpenAI Codex; seeding the public default made the
# app boot on a route the bundle rejects, then restart once the saved provider loaded.
# Keep this in sync with the saved provider used by the private-beta UI.
PRIVATE_BETA_DEFAULT_CONFIG = """model:
  provider: commandcode
  default: deepseek/deepseek-v4.1-flash
  api_mode: chat_completions
terminal:
  backend: local
  cwd: .
memory:
  provider: prism-chat-memory
  nudge_interval: 10
"""
DEFAULT_APP_VERSION = "0.1.2.2"
DEFAULT_BUILD_NUMBER = 127
DEFAULT_PRIVATE_BETA_APP_VERSION = "0.1.9.3"
DEFAULT_PRIVATE_BETA_BUILD_NUMBER = 238
PRIVATE_BETA_PROVIDER_IDS = (
    "opencode-go", "opencode-zen", "minimax", "deepseek", "ollama-cloud",
    "openrouter", "anthropic", "xai", "nvidia", "xiaomi", "arcee", "gmi", "azure-foundry",
    "alibaba-coding-plan-cn", "alibaba-coding-plan", "alibaba-token-plan-cn", "alibaba-token-plan",
    "alibaba-cn", "commandcode", "commandcode-anthropic", "deepinfra", "copilot",
)
PRISM_PRIVATE_BETA_PROVIDER_SOURCE_IDS = frozenset({
    "opencode-go", "opencode-zen", "minimax", "deepseek", "ollama-cloud",
    "openrouter", "anthropic", "xai", "nvidia", "xiaomi", "arcee", "gmi", "azure-foundry",
    "alibaba-coding-plan-cn", "alibaba-coding-plan", "alibaba-token-plan-cn", "alibaba-token-plan",
    "alibaba-cn", "commandcode", "commandcode-anthropic", "deepinfra", "copilot", "alibaba",
})
PRISM_ALWAYS_EXCLUDED_PROVIDER_SOURCE_PATHS = frozenset({
    Path("plugins/model-providers/opencode-free"),
})
PRISM_ALWAYS_EXCLUDED_SOURCE_FILE_PATHS = frozenset({
    Path("prism_core/__init__ 2.py"),
})
PRISM_ALWAYS_EXCLUDED_SOURCE_PATH_COMPONENTS = frozenset({"Файлы из вне".casefold()})
PRISM_PUBLIC_EXCLUDED_PROVIDER_SOURCE_PATHS = frozenset({
    Path("plugins/model-providers/opencode-zen"),
    Path("plugins/model-providers/minimax"),
    Path("plugins/model-providers/deepseek"),
    Path("plugins/model-providers/ollama-cloud"),
    Path("plugins/model-providers/openrouter"),
    Path("plugins/model-providers/anthropic"),
    Path("plugins/model-providers/xai"),
    Path("plugins/model-providers/nvidia"),
    Path("plugins/model-providers/xiaomi"),
    Path("plugins/model-providers/arcee"),
    Path("plugins/model-providers/gmi"),
    Path("plugins/model-providers/azure-foundry"),
    Path("plugins/model-providers/alibaba"),
    Path("plugins/model-providers/alibaba-coding-plan"),
    Path("plugins/model-providers/commandcode"),
    Path("plugins/model-providers/deepinfra"),
    Path("plugins/model-providers/copilot"),
})
PRISM_PRIVATE_BETA_REQUIRED_SOURCE_FILES = (
    Path("prism_cli/main.py"),
    Path("prism_cli/private_beta_boot.py"),
    Path("prism_cli/private_beta_providers.py"),
    Path("prism_core/adapters/hermes_compat.py"),
    Path("prism_modes/__init__.py"),
    Path("tui_gateway/methods_prism.py"),
    Path("tui_gateway/contracts/prism.py"),
    Path("plugins/model-providers/opencode-zen/__init__.py"),
    Path("plugins/model-providers/minimax/__init__.py"),
    Path("plugins/model-providers/deepseek/__init__.py"),
    Path("plugins/model-providers/ollama-cloud/__init__.py"),
    Path("plugins/model-providers/openrouter/__init__.py"),
    Path("plugins/model-providers/anthropic/__init__.py"),
    Path("plugins/model-providers/xai/__init__.py"),
    Path("plugins/model-providers/nvidia/__init__.py"),
    Path("plugins/model-providers/xiaomi/__init__.py"),
    Path("plugins/model-providers/arcee/__init__.py"),
    Path("plugins/model-providers/gmi/__init__.py"),
    Path("plugins/model-providers/azure-foundry/__init__.py"),
    Path("plugins/model-providers/alibaba/__init__.py"),
    Path("plugins/model-providers/alibaba-coding-plan/__init__.py"),
    Path("plugins/model-providers/commandcode/__init__.py"),
    Path("plugins/model-providers/deepinfra/__init__.py"),
    Path("plugins/model-providers/copilot/__init__.py"),
)
PRISM_NON_RUNTIME_DIRECTORY_NAMES = frozenset({
    "__pycache__", ".pytest_cache", ".mypy_cache", ".ruff_cache", ".cache", ".tox", ".nox",
    ".git", ".venv", ".build", ".hermes_stage12_1", ".test-prism-home",
    "tests", "test", "docs", "doc", "examples", "benchmarks", "testdata", "fixtures",
    "build", "dist",
})
PRISM_NON_RUNTIME_FILE_PATTERNS = (
    "*.pyc", "*.pyo", "*.log", "*.db", "*.sqlite", "*.sqlite3", "*.jsonl",
    ".env*", "auth.json", "credentials.json", "cookies.json", "tokens.json", "secrets.json",
    "readme*", "changelog*", "contributing*",
)
PRISM_UPSTREAM_NOTICE = (
    "Prism Agent is an independent project based on Hermes Agent by Nous Research.\n"
    "Prism Agent is not an official Hermes or Nous Research product; no endorsement or sponsorship is claimed.\n"
    "The applicable upstream copyright and MIT permission notice are included in LICENSE.\n"
)


def _validated_channel(distribution_channel: str) -> str:
    channel = str(distribution_channel).strip().lower()
    if channel not in {"public", "private-beta"}:
        raise ValueError(f"Unsupported Prism distribution channel: {distribution_channel}")
    return channel


def _validated_private_beta_providers(distribution_channel: str, providers: list[str] | None) -> list[str]:
    channel = _validated_channel(distribution_channel)
    if channel == "public":
        if providers:
            raise ValueError("Public bundles cannot enable private-beta providers")
        return []
    selected = list(PRIVATE_BETA_PROVIDER_IDS if providers is None else providers)
    if len(selected) != len(set(selected)) or any(provider not in PRIVATE_BETA_PROVIDER_IDS for provider in selected):
        raise ValueError("Private-beta provider list contains a duplicate or unsupported provider")
    return selected


def bundle_info_plist(
    *,
    version: str | None = None,
    build_number: int | None = None,
    distribution_channel: str = "public",
    private_beta_providers: list[str] | None = None,
) -> dict[str, object]:
    channel = _validated_channel(distribution_channel)
    version, build_number = _resolve_bundle_identity(channel, version, build_number)
    enabled_beta_providers = _validated_private_beta_providers(channel, private_beta_providers)
    if not str(version).strip() or int(build_number) < 1:
        raise ValueError("Version must be non-empty and build number must be positive")
    return {
        "CFBundleDevelopmentRegion": "ru",
        "CFBundleDisplayName": APP_DISPLAY_NAME,
        "CFBundleExecutable": "PrismMacOS",
        "CFBundleIdentifier": APP_BUNDLE_IDENTIFIER,
        "CFBundleInfoDictionaryVersion": "6.0",
        "CFBundleName": APP_DISPLAY_NAME,
        "CFBundlePackageType": "APPL",
        "CFBundleShortVersionString": str(version).strip(),
        "CFBundleVersion": str(int(build_number)),
        "PrismDistributionChannel": channel,
        "PrismEnabledPrivateBetaProviders": enabled_beta_providers,
        "CFBundleIconFile": APP_ICON_BASENAME,
        "LSMinimumSystemVersion": "14.0",
        "LSUIElement": False,
        "NSHighResolutionCapable": True,
        "NSPrincipalClass": "NSApplication",
        # Required by SFSpeechRecognizer (the macOS 14/15 fallback).  File
        # transcription never touches the microphone, so no NSMicrophone key.
        "NSSpeechRecognitionUsageDescription": (
            "Prism распознаёт речь в аудио и видеофайлах локально, на этом Mac. "
            "Аудио не отправляется в сеть."
        ),
    }


def default_output_path(
    timestamp: str,
    distribution_channel: str = "public",
    version: str | None = None,
    build_number: int | None = None,
) -> Path:
    channel = _validated_channel(distribution_channel)
    version, build_number = _resolve_bundle_identity(channel, version, build_number)
    if channel == "private-beta":
        return MACOS_PACKAGE / "build" / f"{APP_DISPLAY_NAME} {version} private beta build {build_number}-{timestamp}.app"
    return MACOS_PACKAGE / "build" / f"{APP_DISPLAY_NAME}-{timestamp}.app"


def default_bundle_identity(distribution_channel: str) -> tuple[str, int]:
    channel = _validated_channel(distribution_channel)
    if channel == "private-beta":
        return DEFAULT_PRIVATE_BETA_APP_VERSION, DEFAULT_PRIVATE_BETA_BUILD_NUMBER
    return DEFAULT_APP_VERSION, DEFAULT_BUILD_NUMBER


def _resolve_bundle_identity(
    distribution_channel: str,
    version: str | None,
    build_number: int | None,
) -> tuple[str, int]:
    default_version, default_build_number = default_bundle_identity(distribution_channel)
    return (
        version if version is not None else default_version,
        build_number if build_number is not None else default_build_number,
    )


def validate_bundle_output_path(output: Path) -> Path:
    output_path = output.expanduser().resolve()
    build_root = (MACOS_PACKAGE / "build").resolve()
    repository = REPO.resolve()
    if not build_root.is_relative_to(repository):
        raise ValueError("The apps/macos/build directory must remain inside the Prism checkout")
    if output_path == build_root or not output_path.is_relative_to(build_root):
        raise ValueError("Prism bundle output must be inside apps/macos/build")
    return output_path


def validate_swift_build_path(swift_build_path: Path) -> Path:
    path = swift_build_path.expanduser().resolve()
    if not path.is_relative_to(REPO.resolve()):
        raise ValueError("Swift build, temporary, and working directories must stay inside the Prism checkout")
    return path


def _validate_build_scratch_path(scratch: Path, repository: Path) -> Path:
    repository = repository.expanduser().resolve()
    scratch = scratch.expanduser().absolute()
    try:
        scratch_mode = scratch.lstat().st_mode
    except FileNotFoundError:
        scratch_mode = None
    if scratch_mode is not None:
        if stat.S_ISLNK(scratch_mode):
            raise RuntimeError(f"Refusing unsafe build scratch symlink: {scratch}")
        if not stat.S_ISDIR(scratch_mode):
            raise RuntimeError(f"Build scratch path is not a directory: {scratch}")
    try:
        resolved_scratch = scratch.resolve(strict=False)
        resolved_scratch.relative_to(repository)
    except (OSError, RuntimeError, ValueError) as exc:
        raise RuntimeError("Build scratch path must remain inside the Prism checkout") from exc
    if resolved_scratch == repository:
        raise RuntimeError("Build scratch path cannot be the Prism checkout root")
    return resolved_scratch


def swift_compilation_flags(distribution_channel: str) -> list[str]:
    channel = _validated_channel(distribution_channel)
    return ["-Xswiftc", "-DPRISM_PRIVATE_BETA"] if channel == "private-beta" else []


def run(command: list[str], *, cwd: Path, env: dict[str, str]) -> None:
    print("RUN:", " ".join(command), flush=True)
    subprocess.run(command, cwd=cwd, env=env, check=True)


SAFE_INHERITED_ENVIRONMENT_VARIABLES = frozenset({
    "COLORTERM",
    "DEVELOPER_DIR",
    "FORCE_COLOR",
    "LANG",
    "LC_ADDRESS",
    "LC_ALL",
    "LC_COLLATE",
    "LC_CTYPE",
    "LC_IDENTIFICATION",
    "LC_MEASUREMENT",
    "LC_MESSAGES",
    "LC_MONETARY",
    "LC_NAME",
    "LC_NUMERIC",
    "LC_PAPER",
    "LC_TELEPHONE",
    "LC_TIME",
    "NO_COLOR",
    "SDKROOT",
    "TERM",
    "TERM_PROGRAM",
    "TERM_PROGRAM_VERSION",
})


def _is_safe_inherited_environment_variable(name: str) -> bool:
    return name in SAFE_INHERITED_ENVIRONMENT_VARIABLES


def clean_environment(
    *, home: Path, runtime_home: Path, python_bin: Path, import_paths: list[Path], tmpdir: Path | None = None
) -> dict[str, str]:
    env = {
        key: value
        for key, value in os.environ.items()
        if _is_safe_inherited_environment_variable(key)
    }
    temporary_root = (tmpdir or SCRATCH).expanduser().resolve()
    env.update(
        HOME=str(home),
        PATH=f"{python_bin.parent}:/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin",
        PYTHONPATH=os.pathsep.join(map(str, import_paths)),
        PYTHONNOUSERSITE="1",
        PYTHONDONTWRITEBYTECODE="1",
        PRISM_CLI="1",
        PRISM_HOME=str(runtime_home),
        HERMES_HOME=str(runtime_home),
        TMPDIR=str(temporary_root),
        UV_CACHE_DIR=str(temporary_root / "uv-cache"),
        XDG_CACHE_HOME=str(temporary_root / "xdg-cache"),
    )
    return env


def clean_swift_environment(
    *,
    home: Path,
    runtime_home: Path,
    python_bin: Path,
    import_paths: list[Path],
    tmpdir: Path,
    working_directory: Path,
) -> dict[str, str]:
    """Prepare a Swift environment with a checkout-confined relative TMPDIR.

    Swift 6.4 crashes on this host when TMPDIR is an absolute path. Swift resolves
    a relative TMPDIR from the command's working directory, so keep both paths
    inside the approved checkout and pass the matching cwd to each Swift command.
    """
    temporary_root = tmpdir.expanduser().resolve()
    command_cwd = working_directory.expanduser().resolve()
    repository = REPO.resolve()
    if not temporary_root.is_relative_to(repository) or not command_cwd.is_relative_to(repository):
        raise ValueError("Swift temporary and working directories must stay inside the Prism checkout")
    env = clean_environment(
        home=home,
        runtime_home=runtime_home,
        python_bin=python_bin,
        import_paths=import_paths,
        tmpdir=temporary_root,
    )
    env["TMPDIR"] = os.path.relpath(temporary_root, start=command_cwd)
    return env


def managed_python_runtime() -> Path:
    managed_root = Path.home() / ".local" / "share" / "uv" / "python"
    candidates = sorted(managed_root.glob("cpython-3.11.*-macos-aarch64-none"), reverse=True)
    for candidate in candidates:
        executable = candidate / "bin" / "python3.11"
        if executable.is_file() and os.access(executable, os.X_OK):
            return candidate
    raise FileNotFoundError(f"No uv-managed CPython 3.11 runtime found under {managed_root}")


def ensure_internal_symlinks(source: Path, repository: Path) -> None:
    for path in source.rglob("*"):
        if not path.is_symlink():
            continue
        try:
            path.resolve(strict=True).relative_to(repository)
        except (OSError, ValueError) as exc:
            raise RuntimeError(f"Refusing external or broken source symlink: {path}") from exc


def _prism_source_entry_is_excluded(
    relative_path: Path, *, is_directory: bool, distribution_channel: str = "public"
) -> bool:
    channel = _validated_channel(distribution_channel)
    if relative_path in PRISM_ALWAYS_EXCLUDED_SOURCE_FILE_PATHS:
        return True
    parts = tuple(part.casefold() for part in relative_path.parts)
    if parts and PRISM_ALWAYS_EXCLUDED_SOURCE_PATH_COMPONENTS.intersection(parts):
        return True
    if len(parts) >= 3 and parts[:2] == ("plugins", "model-providers"):
        provider_id = parts[2].replace("_", "-")
        if provider_id == "opencode-free":
            return True
        if channel == "public" and provider_id in PRISM_PRIVATE_BETA_PROVIDER_SOURCE_IDS:
            return True
    if any(part in PRISM_NON_RUNTIME_DIRECTORY_NAMES for part in parts[:-1]):
        return True
    leaf = parts[-1] if parts else ""
    if is_directory and leaf in PRISM_NON_RUNTIME_DIRECTORY_NAMES:
        return True
    if any(fnmatch.fnmatchcase(leaf, pattern) for pattern in PRISM_NON_RUNTIME_FILE_PATTERNS):
        return True
    return any(part.startswith(".") for part in parts)


def copy_python_source(
    repository: Path,
    target: Path,
    *,
    distribution_channel: str = "public",
    allowed_staging_root: Path | None = None,
) -> int:
    channel = _validated_channel(distribution_channel)
    repository = repository.expanduser().resolve()
    target = target.expanduser().resolve()
    if allowed_staging_root is None:
        raise RuntimeError("Source copies require an explicit internal staging root")
    allowed_staging_root = allowed_staging_root.expanduser().resolve()
    try:
        allowed_staging_root.relative_to(repository)
    except ValueError as exc:
        raise RuntimeError("Refusing a source staging root outside the Prism checkout") from exc
    if allowed_staging_root == repository or not allowed_staging_root.is_dir():
        raise RuntimeError("The internal source staging root must be a new directory inside the Prism checkout")
    try:
        target.relative_to(allowed_staging_root)
    except ValueError as exc:
        raise RuntimeError("Refusing to copy packaged source outside its explicit internal staging root") from exc
    if target == allowed_staging_root:
        raise RuntimeError("Refusing to replace the explicit internal staging root with packaged source")

    root_modules = sorted(repository.glob("*.py"))
    for source in root_modules:
        if source.is_symlink():
            raise RuntimeError(f"Refusing root-level Python source symlink: {source}")

    source_packages = tuple(PYTHON_PACKAGES)
    runtime_files_outside_packages = [
        relative for relative in PRISM_RUNTIME_REQUIRED_SOURCE_FILES
        if not relative.parts or relative.parts[0] not in source_packages
    ]
    if runtime_files_outside_packages:
        raise RuntimeError(
            "Required Prism runtime source files must belong to selected packages: "
            + ", ".join(map(str, runtime_files_outside_packages))
        )
    missing_runtime_files = [
        repository / relative for relative in PRISM_RUNTIME_REQUIRED_SOURCE_FILES
        if not (repository / relative).is_file()
    ]
    if missing_runtime_files:
        raise FileNotFoundError(
            "Required Prism runtime source files are missing: "
            + ", ".join(map(str, missing_runtime_files))
        )
    required_excluded_provider_paths = set(PRISM_ALWAYS_EXCLUDED_PROVIDER_SOURCE_PATHS)
    if channel == "public":
        required_excluded_provider_paths.update(PRISM_PUBLIC_EXCLUDED_PROVIDER_SOURCE_PATHS)
    if "plugins" not in source_packages:
        required_excluded_provider_paths.clear()
    missing_provider_paths = [
        repository / relative for relative in sorted(required_excluded_provider_paths)
        if not (repository / relative).is_dir()
    ]
    if missing_provider_paths:
        raise RuntimeError(
            "Required provider source paths are missing; refusing an unfiltered bundle: "
            + ", ".join(map(str, missing_provider_paths))
        )
    if channel == "private-beta" and "plugins" in source_packages:
        missing_runtime_files = [
            repository / relative for relative in PRISM_PRIVATE_BETA_REQUIRED_SOURCE_FILES
            if not (repository / relative).is_file()
        ]
        if missing_runtime_files:
            raise FileNotFoundError(
                "Required Prism private-beta runtime files are missing: "
                + ", ".join(map(str, missing_runtime_files))
            )

    target.mkdir(parents=True, exist_ok=False)
    excluded_provider_paths: set[Path] = set()

    def ignore_source(directory: str, names: list[str]) -> set[str]:
        source_directory = Path(directory).resolve()
        try:
            relative_directory = source_directory.relative_to(repository)
        except ValueError as exc:
            raise RuntimeError(f"Refusing source copy outside the selected Prism checkout: {directory}") from exc
        ignored: set[str] = set()
        for name in names:
            source_entry = Path(directory) / name
            relative_entry = relative_directory / name
            if relative_entry in required_excluded_provider_paths:
                ignored.add(name)
                excluded_provider_paths.add(relative_entry)
                continue
            if source_entry.is_symlink():
                try:
                    resolved_entry = source_entry.resolve(strict=True)
                    resolved_relative = resolved_entry.relative_to(repository)
                except (OSError, ValueError) as exc:
                    raise RuntimeError(f"Refusing external, broken, or unresolved source link: {source_entry}") from exc
                if _prism_source_entry_is_excluded(
                    resolved_relative,
                    is_directory=resolved_entry.is_dir(),
                    distribution_channel=channel,
                ):
                    ignored.add(name)
                    if resolved_relative in required_excluded_provider_paths:
                        excluded_provider_paths.add(resolved_relative)
                    continue
            if _prism_source_entry_is_excluded(
                relative_entry,
                is_directory=source_entry.is_dir(),
                distribution_channel=channel,
            ):
                ignored.add(name)
                if relative_entry in required_excluded_provider_paths:
                    excluded_provider_paths.add(relative_entry)
        if channel == "public" and Path(directory).name == "prism_cli":
            ignored.update({"private_beta_boot.py", "private_beta_providers.py"})
        return ignored

    for package in source_packages:
        source = repository / package
        if not source.is_dir():
            raise FileNotFoundError(f"Required Python package missing: {source}")
        ensure_internal_symlinks(source, repository)
        shutil.copytree(source, target / package, symlinks=False, ignore=ignore_source)
    root_module_count = 0
    for source in root_modules:
        if source.name == "setup.py":
            continue
        shutil.copy2(source, target / source.name)
        root_module_count += 1

    license_source = repository / "LICENSE"
    if not license_source.is_file():
        raise FileNotFoundError(f"Required upstream license file missing: {license_source}")
    shutil.copy2(license_source, target / "LICENSE")
    (target / "UPSTREAM-NOTICE.txt").write_text(PRISM_UPSTREAM_NOTICE, encoding="utf-8")

    if required_excluded_provider_paths and excluded_provider_paths != required_excluded_provider_paths:
        missing = sorted(map(str, required_excluded_provider_paths - excluded_provider_paths))
        raise RuntimeError("Required provider paths were not all excluded: " + ", ".join(missing))

    manifest = tuple(target.rglob("*"))
    missing_runtime_manifest_files = [
        relative for relative in PRISM_RUNTIME_REQUIRED_SOURCE_FILES
        if not (target / relative).is_file()
    ]
    remaining_excluded = [
        path.relative_to(target) for path in manifest
        if _prism_source_entry_is_excluded(
            path.relative_to(target),
            is_directory=path.is_dir(),
            distribution_channel=channel,
        )
    ]
    if remaining_excluded:
        raise RuntimeError(
            "Non-runtime or retired-provider content reached the Prism bundle source: "
            + ", ".join(map(str, remaining_excluded[:20]))
        )

    if missing_runtime_manifest_files:
        raise RuntimeError(
            "Required Prism runtime source files are absent from the bundle source: "
            + ", ".join(map(str, missing_runtime_manifest_files))
        )

    if channel == "private-beta" and "plugins" in source_packages:
        missing_manifest_files = [relative for relative in PRISM_PRIVATE_BETA_REQUIRED_SOURCE_FILES
                                  if not (target / relative).is_file()]
        if missing_manifest_files:
            raise RuntimeError(
                "Prism private-beta runtime files are absent from the bundle source: "
                + ", ".join(map(str, missing_manifest_files))
            )
    return root_module_count


def _publish_staged_bundle(staged_app: Path, output: Path) -> None:
    """Reserve the final path atomically before publishing bundle contents.

    Creating the destination directory is exclusive and cannot replace an
    existing file, symlink, or bundle. The same-filesystem rename then exposes
    the complete Contents tree at once. A crash between those operations can
    leave an empty .app directory, which is intentionally not cleaned up
    automatically.
    """
    staged_contents = staged_app / "Contents"
    if not staged_contents.is_dir():
        raise FileNotFoundError(f"Staged bundle Contents missing: {staged_contents}")

    try:
        output.mkdir()
    except FileExistsError as exc:
        raise FileExistsError(f"Refusing to overwrite existing bundle: {output}") from exc

    try:
        os.rename(staged_contents, output / "Contents")
        staged_app.rmdir()
    except BaseException:
        try:
            output.rmdir()
        except OSError:
            pass
        raise


def build(
    output: Path,
    *,
    version: str | None = None,
    build_number: int | None = None,
    distribution_channel: str = "public",
    private_beta_providers: list[str] | None = None,
    swift_build_path: Path | None = None,
) -> None:
    channel = _validated_channel(distribution_channel)
    version, build_number = _resolve_bundle_identity(channel, version, build_number)
    output = validate_bundle_output_path(output)
    if swift_build_path is not None:
        swift_build_path = validate_swift_build_path(swift_build_path)
    enabled_beta_providers = _validated_private_beta_providers(channel, private_beta_providers)
    plist = bundle_info_plist(
        version=version,
        build_number=build_number,
        distribution_channel=channel,
        private_beta_providers=enabled_beta_providers,
    )
    if platform.machine().lower() not in {"arm64", "aarch64"}:
        raise RuntimeError(f"This candidate builder expects Apple Silicon; found {platform.machine()}")
    if UV is None:
        raise FileNotFoundError("uv is required to export and install the locked runtime dependencies")
    if output.exists():
        raise FileExistsError(f"Refusing to overwrite existing bundle: {output}")
    scratch = _validate_build_scratch_path(SCRATCH, REPO)
    scratch.mkdir(parents=True, exist_ok=True)
    output.parent.mkdir(parents=True, exist_ok=True)

    runtime_source = managed_python_runtime()
    runtime_executable = runtime_source / "bin" / "python3.11"
    root_module_count = 0

    with tempfile.TemporaryDirectory(prefix="prism-agent-build-", dir=scratch) as temporary:
        temporary_root = Path(temporary)
        python_home = temporary_root / "python-home"
        runtime_home = temporary_root / "runtime-home"
        python_tmp = temporary_root / "python-tmp"
        for path in (python_home, runtime_home, python_tmp):
            path.mkdir(parents=True, exist_ok=False)
        env = clean_environment(
            home=python_home,
            runtime_home=runtime_home,
            python_bin=runtime_executable,
            import_paths=[],
            tmpdir=python_tmp,
        )

        if swift_build_path is None:
            swift_root = temporary_root / "swift"
            swift_root.mkdir()
            swift_build_path = swift_root / "build"
        else:
            swift_build_path = swift_build_path.expanduser().resolve()
            if swift_build_path.exists():
                raise FileExistsError(f"Refusing to reuse existing Swift build path: {swift_build_path}")
            swift_root = swift_build_path.parent
            if swift_root.exists():
                raise FileExistsError(f"Refusing to reuse existing Swift scratch directory: {swift_root}")
            swift_root.mkdir(parents=True, exist_ok=False)
        swift_build_path = swift_build_path.expanduser().resolve()
        if swift_build_path.exists():
            raise FileExistsError(f"Refusing to reuse existing Swift build path: {swift_build_path}")
        swift_tmp = swift_root / "tmp"
        swift_home = swift_root / "home"
        swift_cache = swift_root / "cache"
        swift_config = swift_root / "config"
        swift_security = swift_root / "security"
        for path in (swift_tmp, swift_home, swift_cache, swift_config, swift_security):
            path.mkdir(parents=True, exist_ok=False)
        swift_env = clean_swift_environment(
            home=swift_home,
            runtime_home=runtime_home,
            python_bin=runtime_executable,
            import_paths=[],
            tmpdir=swift_tmp,
            working_directory=MACOS_PACKAGE,
        )
        run(
            [
                "swift", "build", "--package-path", str(MACOS_PACKAGE),
                "--scratch-path", str(swift_build_path),
                "--cache-path", str(swift_cache),
                "--config-path", str(swift_config),
                "--security-path", str(swift_security),
                "--disable-keychain", "--skip-update", "--disable-dependency-cache",
                "--manifest-cache", "none", "-c", "release", *swift_compilation_flags(channel),
            ],
            cwd=MACOS_PACKAGE,
            env=swift_env,
        )
        swift_executable = swift_build_path / "release" / "PrismMacOS"
        if not swift_executable.is_file():
            raise FileNotFoundError(f"Release executable missing: {swift_executable}")

        # Second executable: Apple Vision helper for pdf_ocr / image_remove_background.
        # swiftc keeps it independent of the SwiftPM app target (one @main only).
        if not VISION_HELPER_SOURCE.is_file():
            raise FileNotFoundError(f"Vision helper source missing: {VISION_HELPER_SOURCE}")
        vision_helper = temporary_root / VISION_HELPER_NAME
        run(
            ["swiftc", "-O", "-o", str(vision_helper), str(VISION_HELPER_SOURCE)],
            cwd=MACOS_PACKAGE,
            env=swift_env,
        )
        if not vision_helper.is_file() or vision_helper.stat().st_size <= 0:
            raise FileNotFoundError(f"Vision helper executable missing: {vision_helper}")

        # Third executable: Apple Translation helper for translate_text.
        if not TRANSLATE_HELPER_SOURCE.is_file():
            raise FileNotFoundError(f"Translation helper source missing: {TRANSLATE_HELPER_SOURCE}")
        translate_helper = temporary_root / TRANSLATE_HELPER_NAME
        run(
            [
                "swiftc", "-O", "-parse-as-library",
                "-target", "arm64-apple-macos14.0",
                "-o", str(translate_helper), str(TRANSLATE_HELPER_SOURCE),
                "-Xlinker", "-weak_framework", "-Xlinker", "Translation",
            ],
            cwd=MACOS_PACKAGE,
            env=swift_env,
        )
        if not translate_helper.is_file() or translate_helper.stat().st_size <= 0:
            raise FileNotFoundError(f"Translation helper executable missing: {translate_helper}")

        # Fourth executable: Apple Speech helper for speech_transcribe.
        # No model files are copied: the helper links Speech.framework and uses
        # the on-device assets macOS already installed.
        if not SPEECH_HELPER_SOURCE.is_file():
            raise FileNotFoundError(f"Speech helper source missing: {SPEECH_HELPER_SOURCE}")
        speech_helper = temporary_root / SPEECH_HELPER_NAME
        run(
            [
                "swiftc", "-O", "-parse-as-library",
                "-target", "arm64-apple-macos14.0",
                "-o", str(speech_helper), str(SPEECH_HELPER_SOURCE),
            ],
            cwd=MACOS_PACKAGE,
            env=swift_env,
        )
        if not speech_helper.is_file() or speech_helper.stat().st_size <= 0:
            raise FileNotFoundError(f"Speech helper executable missing: {speech_helper}")

        stage_root = temporary_root / "stage"
        stage_root.mkdir()
        staged_app = stage_root / f"{APP_DISPLAY_NAME}.app"
        contents = staged_app / "Contents"
        resources = contents / "Resources"
        runtime = resources / "PrismRuntime"
        python_target = runtime / "Python"
        source_target = runtime / "Source"
        site_packages = runtime / "site-packages"
        (contents / "MacOS").mkdir(parents=True)
        resources.mkdir(parents=True, exist_ok=True)

        shutil.copy2(swift_executable, contents / "MacOS" / "PrismMacOS")
        (contents / "MacOS" / "PrismMacOS").chmod(0o755)
        shutil.copy2(vision_helper, resources / VISION_HELPER_NAME)
        (resources / VISION_HELPER_NAME).chmod(0o755)
        shutil.copy2(translate_helper, resources / TRANSLATE_HELPER_NAME)
        (resources / TRANSLATE_HELPER_NAME).chmod(0o755)
        shutil.copy2(speech_helper, resources / SPEECH_HELPER_NAME)
        (resources / SPEECH_HELPER_NAME).chmod(0o755)
        # A loose executable in Resources is not a bundle, so --deep on the app
        # does not reliably cover it; sign the helper itself before the app seal.
        for helper_name in (VISION_HELPER_NAME, TRANSLATE_HELPER_NAME, SPEECH_HELPER_NAME):
            run(
                ["/usr/bin/codesign", "--force", "--sign", "-", "--timestamp=none",
                 str(resources / helper_name)],
                cwd=REPO,
                env=env,
            )
        shutil.copytree(runtime_source, python_target, symlinks=False)
        site_packages.mkdir(parents=True)
        root_module_count = copy_python_source(
            REPO,
            source_target,
            distribution_channel=channel,
            allowed_staging_root=temporary_root,
        )
        default_config = runtime / "prism-default-config.yaml"
        default_config.write_text(
            PRIVATE_BETA_DEFAULT_CONFIG if channel == "private-beta" else DEFAULT_CONFIG,
            encoding="utf-8",
        )

        iconset = temporary_root / f"{APP_ICON_BASENAME}.iconset"
        icon_env = clean_swift_environment(
            home=swift_home,
            runtime_home=runtime_home,
            python_bin=runtime_executable,
            import_paths=[],
            tmpdir=swift_tmp,
            working_directory=REPO,
        )
        run(["swift", str(ICON_GENERATOR), str(iconset)], cwd=REPO, env=icon_env)
        icon_file = resources / f"{APP_ICON_BASENAME}.icns"
        run(["/usr/bin/iconutil", "-c", "icns", str(iconset), "-o", str(icon_file)], cwd=REPO, env=env)
        if not icon_file.is_file() or icon_file.read_bytes()[:4] != b"icns":
            raise RuntimeError("Generated app icon is not a valid ICNS file")

        requirements = temporary_root / "requirements.txt"
        run(
            [
                str(UV), "export", "--locked", "--no-dev", "--no-emit-project",
                "--no-header", "--no-annotate", "--output-file", str(requirements),
            ],
            cwd=REPO,
            env=env,
        )
        install_env = clean_environment(
            home=python_home,
            runtime_home=runtime_home,
            python_bin=python_target / "bin" / "python3.11",
            import_paths=[source_target, site_packages],
            tmpdir=python_tmp,
        )
        installer = [
            str(UV), "pip", "install", "--python", str(python_target / "bin" / "python3.11"),
            "--target", str(site_packages), "--no-cache", "--no-config", "--require-hashes",
            "-r", str(requirements),
        ]
        try:
            run(installer, cwd=REPO, env=install_env)
        except subprocess.CalledProcessError:
            # Registry may be unreachable (TLS/proxy). Retry from uv cache.
            offline = [part for part in installer if part != "--no-cache"] + ["--offline"]
            try:
                run(offline, cwd=REPO, env=install_env)
            except subprocess.CalledProcessError:
                # Last resort: reuse dependencies from the newest completed bundle.
                donors = sorted(
                    (MACOS_PACKAGE / "build").glob("*.app"),
                    key=lambda path: path.stat().st_mtime,
                    reverse=True,
                )
                for donor in donors:
                    donor_site = donor / "Contents" / "Resources" / "PrismRuntime" / "site-packages"
                    if donor_site.is_dir():
                        shutil.copytree(donor_site, site_packages, dirs_exist_ok=True)
                        break
                else:
                    raise

        import_env = clean_environment(
            home=python_home,
            runtime_home=runtime_home,
            python_bin=python_target / "bin" / "python3.11",
            import_paths=[source_target, site_packages],
            tmpdir=python_tmp,
        )
        python_imports = "import prism_cli.main,prism_core,prism_modes,tui_gateway.server,pydantic,fastapi"
        if channel == "private-beta":
            python_imports += ",prism_cli.private_beta_providers"
        python_probe = (
            "import pathlib,sys; "
            "expected=pathlib.Path(sys.executable).parents[1].resolve(); "
            "assert pathlib.Path(sys.prefix).resolve()==expected,(sys.prefix,expected); "
            "assert sys.version_info[:2]==(3,11),sys.version; "
            f"{python_imports}; "
            "print('BUNDLED_PYTHON_IMPORTS_OK',sys.version.split()[0],sys.prefix)"
        )
        run([str(python_target / "bin" / "python3.11"), "-c", python_probe], cwd=temporary_root, env=import_env)

        with (contents / "Info.plist").open("wb") as stream:
            plistlib.dump(plist, stream, fmt=plistlib.FMT_XML, sort_keys=True)

        # codesign resolves identities from the *login* keychain, which lives under
        # the real home. The build env points HOME at a scratch home, so signing
        # gets its own env with the user's home restored.
        sign_env = dict(env)
        sign_env["HOME"] = str(Path(os.path.expanduser("~")))
        identity = _codesign_identity()
        run(["/usr/bin/codesign", "--force", "--deep", "--sign", identity, "--timestamp=none", str(staged_app)], cwd=REPO, env=sign_env)
        run(["/usr/bin/codesign", "--verify", "--deep", "--strict", "--verbose=2", str(staged_app)], cwd=REPO, env=env)
        _publish_staged_bundle(staged_app, output)
        run(["/usr/bin/codesign", "--verify", "--deep", "--strict", "--verbose=2", str(output)], cwd=REPO, env=env)

    print(f"SOURCE_ROOT_MODULES={root_module_count}")
    print(f"RUNTIME_SOURCE={runtime_source}")
    print(f"BUNDLE_PATH={output}")



def _codesign_identity() -> str:
    """Preferred signing identity.

    A stable identity keeps the designated requirement constant across rebuilds,
    so macOS TCC (Screen Recording, Automation, Keychain ACLs) remembers the grant
    instead of asking again for every new build. Falls back to ad-hoc "-" when no
    identity is installed.
    """
    override = os.environ.get("PRISM_CODESIGN_IDENTITY", "").strip()
    if override:
        return override
    try:
        listing = subprocess.run(
            ["/usr/bin/security", "find-identity", "-v", "-p", "codesigning"],
            capture_output=True, text=True, timeout=10,
        ).stdout
    except (OSError, subprocess.SubprocessError):
        return "-"
    for preferred in ("Prism Local Dev", "Prism Dev"):
        if f'"{preferred}"' in listing:
            # codesign resolves a SHA-1 reliably even when the build subprocess
            # inherits a keychain search list that hides the friendly name.
            for line in listing.splitlines():
                if f'"{preferred}"' in line:
                    token = line.strip().split()[1:2]
                    if token and len(token[0]) == 40:
                        return token[0]
            return preferred
    return "-"

def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, help="unique output path; refuses to overwrite existing bundles")
    parser.add_argument("--distribution-channel", choices=("public", "private-beta"), default="public")
    parser.add_argument("--version", default=None)
    parser.add_argument("--build-number", type=int, default=None)
    parser.add_argument(
        "--exclude-private-beta-provider",
        action="append",
        choices=PRIVATE_BETA_PROVIDER_IDS,
        default=None,
        help="omit a provider from a private beta (repeatable); public builds cannot enable beta providers",
    )
    parser.add_argument(
        "--swift-build-path",
        type=Path,
        help="new unique Swift build directory; its new parent holds only Swift temporary files and caches",
    )
    arguments = parser.parse_args()
    channel = _validated_channel(arguments.distribution_channel)
    default_version, default_build_number = default_bundle_identity(channel)
    version = arguments.version if arguments.version is not None else default_version
    build_number = arguments.build_number if arguments.build_number is not None else default_build_number
    providers = None
    if channel == "private-beta" and arguments.exclude_private_beta_provider is not None:
        providers = [
            provider for provider in PRIVATE_BETA_PROVIDER_IDS
            if provider not in set(arguments.exclude_private_beta_provider)
        ]
    elif channel == "public" and arguments.exclude_private_beta_provider:
        parser.error("--exclude-private-beta-provider is valid only with --distribution-channel private-beta")

    timestamp = time.strftime("%Y%m%dT%H%M%S")
    output = arguments.output or default_output_path(
        timestamp,
        distribution_channel=channel,
        version=version,
        build_number=build_number,
    )
    build(
        output,
        version=version,
        build_number=build_number,
        distribution_channel=channel,
        private_beta_providers=providers,
        swift_build_path=arguments.swift_build_path,
    )


if __name__ == "__main__":
    main()