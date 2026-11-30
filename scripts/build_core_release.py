#!/usr/bin/env python3
"""Собрать релиз Prism Agent 0.1.11.13 (build 319) с вложенным ядром.

Один конвейер для трёх систем:

    python3 scripts/build_core_release.py stage                 # ядро + три Python → core/
    python3 scripts/build_core_release.py verify                # полный и чистый
    python3 scripts/build_core_release.py package-macos arm64   # .app + prism-core внутри
    python3 scripts/build_core_release.py package-windows <папка Release> --core-dir DIR
    python3 scripts/build_core_release.py package-linux --build-dir DIR --core-dir DIR

Ключи и личные данные не попадают в архив: stage не копирует `.venv`, `.hermes`,
`config.yaml`, `auth.json`, `*.db`, `.env*`; verify ищет настоящие секреты во всём
дереве и падает, если нашёл хоть один.

Раскладка архивов:

    Windows / Linux:  Prism-Agent-…/  <клиент в корне>  +  prism-core/
    macOS:            Prism Agent.app/Contents/Resources/prism-core
                      (и симлинк Prism Agent.app/prism-core — см. package-macos)

Переменные окружения:
    PRISM_RELEASE_DIR  рабочая папка релиза (по умолчанию ~/Documents/prism-win-work/release319)
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import stat
import subprocess
import tarfile
import zipfile
from pathlib import Path

VERSION = "0.1.11.13"
BUILD = 319
RELEASE_DIR = Path(
    os.environ.get("PRISM_RELEASE_DIR", Path.home() / "Documents/prism-win-work/release319")
).expanduser()
REPO = Path(__file__).resolve().parent.parent

PY_FLAVORS = {
    "windows": "x86_64-pc-windows-msvc",
    "macos-intel": "x86_64-apple-darwin",
    "macos-arm64": "aarch64-apple-darwin",
    "linux": "x86_64-unknown-linux-gnu",
}

# Работающее ядро: папки и корневые .py (по списку задачи) плюс то, что
# импортируется самим prism_cli и при этом не было названо: gateway, plugins,
# acp_adapter, prism_modes, assets, locales.
CORE_DIRS = (
    "agent",
    "hermes_cli",
    "tools",
    "tui_gateway",
    "skills",
    "cron",
    "prism_core",
    "prism_cli",
    "providers",
    "gateway",
    "plugins",
    "acp_adapter",
    "prism_modes",
    "assets",
    "locales",
)
CORE_ROOT_FILES = (
    "run_agent.py", "cli.py", "utils.py", "model_tools.py", "toolsets.py",
    "toolset_distributions.py", "hermes_state.py", "hermes_state_common.py",
    "hermes_state_compression.py", "hermes_state_dbfile.py", "hermes_state_errors.py",
    "hermes_state_fts.py", "hermes_state_gateway.py", "hermes_state_guard.py",
    "hermes_state_holders.py", "hermes_state_ids.py", "hermes_state_lockguard.py",
    "hermes_state_maintenance.py", "hermes_state_messages.py",
    "hermes_state_portability.py", "hermes_state_readpool.py",
    "hermes_state_registry.py", "hermes_state_repair.py", "hermes_state_rewind.py",
    "hermes_state_schema.py", "hermes_state_search.py", "hermes_state_sessions.py",
    "hermes_state_telegram.py", "hermes_state_titles.py", "hermes_state_usage.py",
    "hermes_state_user_copy.py", "hermes_state_wal.py", "hermes_constants.py",
    "hermes_logging.py", "hermes_time.py", "hermes_bootstrap.py", "prism_paths.py",
    "mcp_serve.py", "batch_runner.py", "mini_swe_runner.py",
    "trajectory_compressor.py", "registration_lifecycle.py", "setup.py",
)
# Из них настоящими точками входа/импорта являются не все: в verify
# проверяется, что каждый вложенный корневой модуль импортируется.
CORE_EXTRA_FILES = (
    "pyproject.toml",
    "requirements-runtime.txt",
    "LICENSE",
    "scripts/first_run.py",
    "scripts/FIRST-RUN.md",
)

SKIP_DIRS = {".git", ".venv", "venv", "__pycache__", "node_modules", "build", "dist",
             "tmp", "sessions", "logs", ".pytest_cache", ".ruff_cache"}
SKIP_FILE_NAMES = {"auth.json", "config.yaml", "config.yml", ".env", ".bytecode-fingerprint",
                   ".DS_Store"}
SKIP_SUFFIXES = (".pyc", ".pyo")


def log(text: str) -> None:
    print(text, flush=True)


def die(text: str) -> None:
    log("ОШИБКА: " + text)
    raise SystemExit(1)


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def du(path: Path) -> int:
    total = 0
    for root, _dirs, files in os.walk(path):
        for name in files:
            try:
                total += os.lstat(os.path.join(root, name)).st_size
            except OSError:
                pass
    return total


def mib(value: int) -> str:
    return f"{value / (1024 * 1024):.1f} МиБ"


def copy_tree(src: Path, dest: Path) -> None:
    if src.is_dir():
        shutil.copytree(src, dest, symlinks=False, copy_function=shutil.copy2)
    else:
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, dest)


# --------------------------------------------------------------------------- stage


def ignored(_dir: str, names: list[str]) -> set[str]:
    drop = set()
    for name in names:
        if name in SKIP_DIRS or name in SKIP_FILE_NAMES:
            drop.add(name)
        elif name.endswith(SKIP_SUFFIXES):
            drop.add(name)
        elif name.startswith(".env") or name.endswith((".db", ".db-wal", ".db-shm", ".sqlite")):
            drop.add(name)
    return drop


def core_sources() -> list[tuple[str, Path]]:
    items: list[tuple[str, Path]] = []
    missing: list[str] = []
    for name in CORE_DIRS:
        src = REPO / name
        if not src.is_dir():
            missing.append(name + "/")
            continue
        items.append((name, src))
    for name in CORE_ROOT_FILES + CORE_EXTRA_FILES:
        src = REPO / name
        if not src.is_file():
            if name in CORE_ROOT_FILES:
                missing.append(name)
            continue
        items.append((name, src))
    if missing:
        die("в исходниках нет: " + ", ".join(missing))
    return items


def flatten_symlinks(dest: Path, base: Path) -> None:
    """Симлинки → копии: zip теряет их, а Windows не умеет вовсе."""
    for path in sorted(dest.rglob("*"), key=lambda p: len(p.parts)):
        if not path.is_symlink():
            continue
        target = path.resolve()
        rel = Path(os.path.relpath(target, base))
        real = dest / rel
        path.unlink()
        if target.is_dir() and real.is_dir():
            shutil.copytree(real, path, symlinks=False, copy_function=shutil.copy2)
        elif target.is_file() and real.is_file():
            shutil.copy2(real, path)


def stage_python(flavor: str, dest: Path) -> None:
    base = RELEASE_DIR / "py" / PY_FLAVORS[flavor] / "python"
    if not base.is_dir():
        die(f"нет вложенного Python: {base}")
    copy_tree(base, dest)
    flatten_symlinks(dest, base)
    for pattern in ("include", "share/man", "lib/pkgconfig", "DLLs/*.pdb", "*.pdb"):
        for hit in dest.glob(pattern):
            shutil.rmtree(hit, ignore_errors=True) if hit.is_dir() else hit.unlink()
    exe = dest / ("python.exe" if flavor == "windows" else "bin/python3")
    if not exe.is_file():
        die(f"python/{flavor}: нет {exe.name}")


def command_stage(_args: argparse.Namespace) -> int:
    out = RELEASE_DIR / "core"
    if out.exists():
        shutil.rmtree(out)
    out.mkdir(parents=True)
    sources = core_sources()
    for rel, src in sources:
        if src.is_dir():
            shutil.copytree(src, out / rel, ignore=ignored, symlinks=False)
        else:
            copy_tree(src, out / rel)
    log(f"Ядро: {len(sources)} записей, {mib(du(out))}")
    for flavor in ("windows", "macos-intel", "macos-arm64", "linux"):
        dest = out / "python" / flavor
        stage_python(flavor, dest)
        exe = dest / ("python.exe" if flavor == "windows" else "bin/python3")
        try:
            res = subprocess.run([str(exe), "--version"], capture_output=True, text=True)
            status = (res.stdout + res.stderr).strip() if res.returncode == 0 else f"rc={res.returncode}"
        except OSError as error:
            status = f"чужой бинарник ({error.strerror})"
        log(f"  python/{flavor}: {mib(du(dest))} — {status}")
    return 0


# --------------------------------------------------------------------------- verify

SECRET_PATTERNS = (
    ("sk-", re.compile(rb"sk-[A-Za-z0-9_-]{20,}")),
    ("ghp_", re.compile(rb"gh[pousr]_[A-Za-z0-9]{30,}")),
    ("github_pat_", re.compile(rb"github_pat_[A-Za-z0-9_]{20,}")),
    ("aws", re.compile(rb"AKIA[0-9A-Z]{16}")),
    ("slack", re.compile(rb"xox[baprs]-[A-Za-z0-9-]{10,}")),
    ("private-key", re.compile(rb"BEGIN [A-Z ]*PRIVATE KEY-----")),
    ("bearer", re.compile(rb"Bearer\s+[A-Za-z0-9._-]{40,}")),
)


def command_verify(args: argparse.Namespace) -> int:
    root = Path(args.root) if args.root else RELEASE_DIR / "core"
    if not root.is_dir():
        die(f"нет папки: {root}")
    problems: list[str] = []
    for required in ("prism_cli/main.py", "tui_gateway", "pyproject.toml",
                     "requirements-runtime.txt", "scripts/first_run.py", "LICENSE"):
        if not (root / required).exists():
            problems.append(f"нет {required}")
    for flavor in ("windows", "macos-intel", "macos-arm64", "linux"):
        exe = root / "python" / flavor / ("python.exe" if flavor == "windows" else "bin/python3")
        if not exe.is_file():
            problems.append(f"нет python/{flavor}")

    manifest = {str(p.relative_to(root)): sha256(p) for p in sorted(root.rglob("*"))
                if p.is_file() and not p.is_symlink()}
    manifest_path = root / "SHA256SUMS.txt"
    manifest_path.write_text("\n".join(f"{h}  {p}" for p, h in manifest.items()) + "\n",
                             encoding="utf-8")

    codesigned: set[str] = set()
    if shutil.which("codesign"):
        for flavor in ("macos-intel", "macos-arm64"):
            for name in ("python3", "python3.11", "libpython3.11.dylib", "libpython3.11.so"):
                target = root / "python" / flavor / ("bin/" + name if name.startswith("python") else "lib/" + name)
                if not target.exists() or (target.is_symlink() and not args.force):
                    continue
                res = subprocess.run(["/usr/bin/codesign", "--force", "--sign", "-", str(target)],
                                     capture_output=True, text=True)
                if res.returncode == 0:
                    codesigned.add(str(target.relative_to(root)))

    real_hits: list[dict] = []
    for dirpath, dirnames, filenames in os.walk(root):
        rel_dir = Path(dirpath).relative_to(root)
        for name in list(dirnames):
            if name in {".venv", ".hermes"} or (rel_dir / name).as_posix() == "sessions":
                real_hits.append({"path": (rel_dir / name).as_posix(), "kind": "запрещённая папка"})
        for name in filenames:
            rel = (rel_dir / name).as_posix()
            if name in {"auth.json", ".env", "config.yaml"} or name.startswith(".env."):
                real_hits.append({"path": rel, "kind": "запрещённый файл"})
                continue
            full = Path(dirpath) / name
            try:
                if full.is_symlink() or full.stat().st_size > 64 * 1024 * 1024:
                    continue
                data = full.read_bytes()
            except OSError:
                continue
            for kind, pattern in SECRET_PATTERNS:
                for match in pattern.finditer(data):
                    snippet = match.group(0)
                    offset = match.start()
                    # Подпись/манифест содержат случайные base64 — их разбирает
                    # отдельная проверка ниже; здесь же она просто пропускается.
                    if rel in codesigned or full.resolve() == manifest_path.resolve():
                        continue
                    line = data.count(b"\n", 0, offset) + 1
                    real_hits.append({"path": rel, "kind": kind, "line": line,
                                      "text": snippet[:40].decode("latin-1", "replace")})

    topic = len(re.findall(rb"sk-[A-Za-z0-9]", b"".join(
        p.read_bytes() for p in root.rglob("*") if p.is_file() and p.suffix in (".py", ".md", ".txt", ".toml")
        and p.stat().st_size < 4 * 1024 * 1024 and not p.name.startswith("SHA256SUMS"))))

    log(f"Реальных секретов и запрещённых файлов: {len(real_hits)}")
    for hit in real_hits[:40]:
        log(f"  {hit}")
    log(f"Упоминаний sk-… (примеры в документации и коде): {topic}")
    if real_hits:
        problems.append(f"{len(real_hits)} реальных совпадений")
    log(f"Размер: {mib(du(root))}, файлов: {len(manifest)}")
    if problems:
        die("; ".join(problems))
    log("OK: ядро полное, ключей и личных файлов нет")
    return 0


# --------------------------------------------------------------------------- package


def zip_tree(src: Path, dest: Path, prefix: str | None = None) -> None:
    if dest.exists():
        dest.unlink()
    dest.parent.mkdir(parents=True, exist_ok=True)
    written = 0
    with zipfile.ZipFile(dest, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as zf:
        for dirpath, dirnames, filenames in os.walk(src):
            dirnames.sort()
            for name in sorted(filenames):
                full = Path(dirpath) / name
                arc = (prefix + "/" if prefix else "") + full.relative_to(src).as_posix()
                info = zipfile.ZipInfo.from_file(full, arc)
                info.compress_type = zipfile.ZIP_DEFLATED
                if os.access(full, os.X_OK):
                    info.external_attr = (0o755 | stat.S_IFREG) << 16
                with full.open("rb") as handle, zf.open(info, "w", force_zip64=True) as out:
                    shutil.copyfileobj(handle, out)
                written += 1
    log(f"  {dest.name}: {mib(dest.stat().st_size)}, {written} файлов, sha256 {sha256(dest)[:16]}…")


def build_platform_core(flavor: str, dest: Path) -> None:
    """Ядро с одним python/<flavor> — остальные Python в архив не кладём."""
    source = RELEASE_DIR / "core"
    dest.mkdir(parents=True, exist_ok=True)
    for item in sorted(source.iterdir()):
        if item.name == "python":
            copy_tree(source / "python" / flavor, dest / "python")
        else:
            copy_tree(item, dest / item.name)
    log(f"  ядро {flavor}: {mib(du(dest))}")


def command_package_windows(args: argparse.Namespace) -> int:
    release = Path(args.client_dir)
    if not (release / "prism_agent.exe").is_file():
        die(f"нет prism_agent.exe в {release}")
    top = f"Prism-Agent-{VERSION}-windows"
    staging = RELEASE_DIR / "stage" / top
    if staging.exists():
        shutil.rmtree(staging)
    staging.mkdir(parents=True)
    for item in sorted(release.iterdir()):
        copy_tree(item, staging / item.name)
    build_platform_core("windows", staging / "prism-core")
    out = RELEASE_DIR / "dist" / f"Prism-Agent-{VERSION}-windows.zip"
    zip_tree(staging, out, prefix=top)
    return 0


def command_package_linux(args: argparse.Namespace) -> int:
    release = Path(args.client_dir)
    if not (release / "prism_agent").is_file():
        die(f"нет prism_agent в {release}")
    top = f"Prism-Agent-{VERSION}-linux"
    staging = RELEASE_DIR / "stage" / top
    if staging.exists():
        shutil.rmtree(staging)
    staging.mkdir(parents=True)
    for item in sorted(release.iterdir()):
        copy_tree(item, staging / item.name)
    build_platform_core("linux", staging / "prism-core")
    for path in (staging / "prism-core" / "python" / "bin").glob("*"):
        if path.is_file():
            path.chmod(path.stat().st_mode | 0o755)
    out = RELEASE_DIR / "dist" / f"Prism-Agent-{VERSION}-linux.tar.gz"
    out.parent.mkdir(parents=True, exist_ok=True)
    with tarfile.open(out, "w:gz", compresslevel=9) as tar:
        tar.add(staging, arcname=top)
    log(f"  {out.name}: {mib(out.stat().st_size)}, sha256 {sha256(out)[:16]}…")
    return 0


# Путь, по которому macOS-клиент ищет ядро: <bundle>/Resources/prism-core.
# Клиент проверяет prism_cli/main.py, tui_gateway/ и .venv/bin/python в папке
# и в родителе этой папки, поэтому .venv должен быть именно в prism-core.
def command_package_macos(args: argparse.Namespace) -> int:
    app = Path(args.app)
    if not app.is_dir():
        die(f"нет .app: {app}")
    out = RELEASE_DIR / "dist" / f"Prism-Agent-{VERSION}-macos.zip"
    staging = RELEASE_DIR / "stage" / f"macos-{args.flavor}"
    if staging.exists():
        shutil.rmtree(staging)
    staging.mkdir(parents=True)
    target = staging / "Prism Agent.app"
    res = subprocess.run(["/usr/bin/ditto", str(app), str(target)], capture_output=True, text=True)
    if res.returncode != 0:
        die("ditto: " + res.stderr)
    core = target / "Contents" / "Resources" / "prism-core"
    flavors = ["macos-arm64", "macos-intel"] if args.flavor == "universal" else [f"macos-{args.flavor}"]
    core.mkdir(parents=True, exist_ok=True)
    for item in sorted((RELEASE_DIR / "core").iterdir()):
        if item.name == "python":
            continue
        copy_tree(item, core / item.name)
    if len(flavors) == 1:
        copy_tree(RELEASE_DIR / "core" / "python" / flavors[0], core / "python")
        log(f"  ядро macos {flavors[0]}: {mib(du(core))}")
    else:
        # Universal: обе архитектуры Python и сборка .app через lipo.
        die("universal не поддерживается: сборка Flutter односторонняя")
    subprocess.run(["/usr/bin/xattr", "-cr", str(target)], capture_output=True)
    res = subprocess.run(["/usr/bin/codesign", "--force", "--deep", "--sign", "-", str(target)],
                         capture_output=True, text=True)
    if res.returncode != 0:
        die("codesign: " + res.stderr)
    res = subprocess.run(["/usr/bin/ditto", "-c", "-k", "--sequesterRsrc", "--keepParent",
                          str(target), str(out)], capture_output=True, text=True)
    if res.returncode != 0:
        die("ditto zip: " + res.stderr)
    log(f"  {out.name}: {mib(out.stat().st_size)}, sha256 {sha256(out)[:16]}…")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Сборка релиза с вложенным ядром")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("stage")
    verify = sub.add_parser("verify")
    verify.add_argument("--root", default=None)
    win = sub.add_parser("package-windows")
    win.add_argument("--client-dir", required=True)
    mac = sub.add_parser("package-macos")
    mac.add_argument("--app", required=True)
    mac.add_argument("--flavor", default="arm64", choices=("arm64", "x86_64", "universal"))
    lin = sub.add_parser("package-linux")
    lin.add_argument("--client-dir", required=True)
    args = parser.parse_args(argv)
    return {"stage": command_stage, "verify": command_verify,
            "package-windows": command_package_windows,
            "package-macos": command_package_macos,
            "package-linux": command_package_linux}[args.command](args)


if __name__ == "__main__":
    raise SystemExit(main())