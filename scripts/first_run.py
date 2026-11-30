#!/usr/bin/env python3
"""Первая настройка Prism Agent на новом компьютере.

Запускается один раз после распаковки архива. Внутри архива уже лежит Python,
его не надо устанавливать: скрипт берёт его из папки `python/` рядом с собой,
создаёт виртуальное окружение `.venv` и ставит туда зависимости Prism.

    Windows:         python\\python.exe scripts\\first_run.py
    macOS / Linux:   ./python/bin/python3 scripts/first_run.py

Что делает по шагам:
  1. находит вложенный Python и проверяет, что он запускается;
  2. создаёт `.venv` рядом с ядром (рядом с `prism_cli/`);
  3. ставит точные версии пакетов из `requirements-runtime.txt` — нужен
     интернет, архитектурные колёса качаются для вашей системы;
  4. проверяет, что `prism_cli.main` импортируется;
  5. показывает следующее окно «Настроить» — там вставляется API-ключ.

Флаги:
  --check             ничего не создавая, проверить вложенный Python и список
                      зависимостей (этот режим гоняет проверка на Windows);
  --python PATH       взять другой Python (например, уже установленный);
  --offline DIR       ставить колёса из локальной папки с .whl вместо сети;
  --recreate          пересоздать `.venv` с нуля, если прошлая настройка сломалась.

Только стандартная библиотека: скрипт должен работать на голом Python.
"""

from __future__ import annotations

import argparse
import os
import platform
import shutil
import subprocess
import sys
from pathlib import Path

MIN_MINOR = 11
MAX_MINOR = 13  # как в pyproject.toml: requires-python = ">=3.11,<3.14"
PIP_HELP_HOST = "pypi.org"
REQUIREMENTS = "requirements-runtime.txt"
# Проверяем не только «модуль импортируется», но и те внутренние модули,
# чей импорт ломается от одного забытого файла: gateway собирает серверы
# через tui_gateway.server, старт окна идёт через prism_cli.main.
CHECK_MODULES = (
    "prism_cli.main",
    "tui_gateway",
    "tui_gateway.server",
    "prism_core",
    "agent",
    "openai",
    "httpx",
    "fastapi",
    "uvicorn",
    "pydantic",
    "psutil",
    "websockets",
    "yaml",
    "PIL",
)


def out(text: str = "") -> None:
    print(text, flush=True)


def fail(text: str) -> int:
    out("")
    out("  ОШИБКА: " + text)
    out("")
    return 1


def is_windows() -> bool:
    return os.name == "nt"


def core_root() -> Path:
    """Папка ядра: скрипт лежит в `<ядро>/scripts/first_run.py`."""
    return Path(__file__).resolve().parent.parent


def embedded_python(root: Path) -> Path | None:
    """Вложенный Python из архива, если он на месте и запускается.

    В архиве — один Python под систему, но на этапе сборки рядом могут лежать
    и другие (Windows рядом с macOS), поэтому берём только тот, что подходит
    этой системе: по имени файла (python.exe только для Windows) и по
    реальной проверке запуска. В самой папке ядра всегда `python/`.
    """
    if is_windows():
        candidates = [root / "python" / "python.exe"]
    else:
        candidates = [
            root / "python" / "bin" / "python3",
            root / "python" / "bin" / "python3.11",
            root / "python" / "bin" / "python",
        ]
    # Совместимость со старыми сборками: там мир лежал в python/<os>/python.
    candidates += [
        path
        for os_dir in sorted((root / "python").glob("*"))
        if os_dir.is_dir() and (os_dir / "bin").is_dir()
        for path in (os_dir / "bin" / "python3",)
    ]
    for path in candidates:
        if path.is_file() and _runs(path):
            return path
    return None


def _runs(exe: Path) -> bool:
    try:
        result = subprocess.run(
            [str(exe), "-c", "print(1)"],
            capture_output=True,
            text=True,
            timeout=60,
        )
    except (OSError, subprocess.SubprocessError):
        return False
    return result.returncode == 0 and result.stdout.strip() == "1"


def version_ok(major: int, minor: int) -> bool:
    return major == 3 and MIN_MINOR <= minor <= MAX_MINOR


def venv_python(root: Path) -> Path:
    return (
        root / ".venv" / "Scripts" / "python.exe"
        if is_windows()
        else root / ".venv" / "bin" / "python"
    )


def describe_platform() -> str:
    system = platform.system()
    machine = platform.machine() or "?"
    if system == "Windows":
        return f"Windows {platform.release()} ({machine})"
    if system == "Darwin":
        return f"macOS {platform.mac_ver()[0]} ({machine})"
    return f"{system} ({machine})"


def pick_python(root: Path, override: str | None) -> tuple[Path | None, str]:
    """Вложенный → переопределённый → системный. Возвращает путь и как найден."""
    embedded = embedded_python(root)
    if override:
        path = Path(override).expanduser()
        if not path.is_file():
            return None, f"файл {path} не найден"
        return path, "из --python"
    if embedded is not None:
        return embedded, "вложенный в архив"
    # Системный Python — запасной вариант: у него нет гарантий версии и
    # зависимостей, зато первая настройка не падает на одном отсутствующем файле.
    search = (("python", "python3") if is_windows() else ("python3", "python3.11", "python3.12", "python3.13"))
    for name in search:
        found = shutil.which(name)
        if found and python_version(Path(found)) is not None:
            return Path(found), "найден в системе"
    return None, "не найден"


def python_version(exe: Path) -> tuple[int, int] | None:
    code = "import sys;print('%d.%d' % sys.version_info[:2])"
    try:
        result = subprocess.run(
            [str(exe), "-c", code], capture_output=True, text=True, timeout=120
        )
    except (OSError, subprocess.SubprocessError):
        return None
    if result.returncode != 0:
        return None
    try:
        major, minor = result.stdout.strip().split(".")
        return int(major), int(minor)
    except ValueError:
        return None


def has_network() -> bool:
    import socket

    for host in (PIP_HELP_HOST, "files.pythonhosted.org"):
        try:
            with socket.create_connection((host, 443), timeout=8):
                return True
        except OSError:
            continue
    return False


def offline_pip_args(offline_dir: str | None) -> list[str]:
    if not offline_dir:
        return []
    path = Path(offline_dir).expanduser().resolve()
    return [
        "--no-index",
        "--find-links",
        str(path),
    ]


def read_requirements(root: Path) -> list[str]:
    path = root / REQUIREMENTS
    if not path.is_file():
        return []
    lines = []
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if line and not line.startswith("#"):
            lines.append(line)
    return lines


def check(root: Path, override: str | None) -> int:
    out(f"Папка ядра: {root}")
    ok = True

    if not (root / "prism_cli" / "main.py").is_file():
        out("  [нет] prism_cli/main.py — это не папка ядра Prism")
        ok = False
    else:
        out("  [есть] prism_cli/main.py")
    if not (root / "tui_gateway").is_dir():
        out("  [нет] tui_gateway/")
        ok = False
    else:
        out("  [есть] tui_gateway/")

    exe, how = pick_python(root, override)
    if exe is None:
        out(f"  [нет] Python: {how}")
        return 1
    ver = python_version(exe)
    if ver is None:
        out(f"  [нет] Python {exe} не запускается")
        return 1
    out(f"  [есть] Python {exe} — {ver[0]}.{ver[1]} ({how})")
    if not version_ok(*ver):
        out(f"  [нет] нужен Python 3.{MIN_MINOR}–3.{MAX_MINOR}")
        ok = False

    requirements = read_requirements(root)
    if not requirements:
        out(f"  [нет] {REQUIREMENTS}")
        return 1
    exact = sum(1 for line in requirements if "==" in line)
    out(f"  [есть] {REQUIREMENTS}: {len(requirements)} строк, {exact} с точной версией")

    venv = venv_python(root)
    venv_label = ".venv\\Scripts\\python.exe" if is_windows() else ".venv/bin/python"
    out(f"  [{'есть' if venv.is_file() else 'нет'}] {venv_label}")
    for module in ("prism_cli", "tui_gateway"):
        if (root / module).exists():
            continue
        out(f"  [нет] {module}")
        ok = False
    out("")
    out("Проверка пройдена: " + ("всё на месте" if ok else "есть замечания выше"))
    return 0 if ok else 1


def ensure_venv(root: Path, python: Path, recreate: bool) -> Path | None:
    venv_dir = root / ".venv"
    target = venv_python(root)
    if venv_dir.exists() and recreate:
        out("Пересоздаю .venv (--recreate)…")
        shutil.rmtree(venv_dir, ignore_errors=True)
    if target.is_file():
        out(f"  [есть] .venv уже создан: {target}")
        return target
    if venv_dir.exists():
        out("  [нет] .venv неполный — удаляю и создаю заново")
        shutil.rmtree(venv_dir, ignore_errors=True)
    out("Создаю окружение .venv вложенным Python…")
    result = subprocess.run(
        [str(python), "-m", "venv", str(venv_dir)],
        text=True,
    )
    if result.returncode != 0 or not target.is_file():
        out("")
        out("  Не удалось создать .venv.")
        if not is_windows():
            out(
                "  На Linux причина обычно в том, что рядом с Python нет заголовков\n"
                "  для создания окружения. Установите их одной командой:\n"
                "    Debian/Ubuntu: sudo apt-get install -y python3-venv\n"
                "    Fedora:        sudo dnf install -y python3-devel\n"
                "  Затем запустите этот скрипт снова."
            )
        return None
    out(f"  [готово] .venv: {target}")
    return target


def install_deps(venv_python_path: Path, root: Path, offline_dir: str | None) -> bool:
    if not read_requirements(root):
        out(f"  [нет] {REQUIREMENTS} — установка невозможна")
        return False
    args = [str(venv_python_path), "-m", "pip", "install", "--upgrade", "pip"]
    if subprocess.run(args, text=True).returncode != 0:
        out("  [внимание] pip не обновился, продолжаю со встроенным")
    cmd = [
        str(venv_python_path),
        "-m",
        "pip",
        "install",
        "--disable-pip-version-check",
        "-r",
        str(root / REQUIREMENTS),
        *offline_pip_args(offline_dir),
    ]
    out("Ставлю зависимости (первый раз это может занять 3–10 минут)…")
    out("  " + " ".join(cmd))
    return subprocess.run(cmd, text=True).returncode == 0


def verify_imports(venv_python_path: Path, root: Path) -> tuple[bool, str]:
    code = (
        "import importlib,sys\n"
        "bad=[]\n"
        "for name in sys.argv[1:]:\n"
        "    try: importlib.import_module(name)\n"
        "    except Exception as e: bad.append('%s: %s' % (name, e))\n"
        "print('OK' if not bad else '\\n'.join(bad))\n"
    )
    env = dict(os.environ)
    env["PYTHONPATH"] = str(root)
    env.setdefault("PYTHONDONTWRITEBYTECODE", "1")
    result = subprocess.run(
        [str(venv_python_path), "-c", code, *CHECK_MODULES],
        capture_output=True,
        text=True,
        cwd=str(root),
        env=env,
        timeout=300,
    )
    text = (result.stdout or "").strip()
    return result.returncode == 0 and text == "OK", (text or result.stderr.strip())


def next_steps(root: Path, venv: Path) -> None:
    out("")
    out("=" * 64)
    out("  Готово: ядро Prism настроено.")
    out("=" * 64)
    out("")
    out("  1. Откройте приложение Prism Agent.")
    out("  2. В окне «Настроить» вставьте API-ключ вашего провайдера")
    out("     (например, ключ OpenRouter или OpenAI) и нажмите «Проверить».")
    out("")
    out("  Те же шаги из терминала, если окна настройки нет:")
    if is_windows():
        out(f'    "{venv}" -m prism_cli.main setup')
    else:
        out(f"    {venv} -m prism_cli.main setup")
    out("")
    out(f"  Ядро: {root}")
    out(f"  Python ядра: {venv}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Первая настройка Prism Agent")
    parser.add_argument("--check", action="store_true", help="только проверить, ничего не создавая")
    parser.add_argument("--python", default=None, help="взять указанный Python вместо вложенного")
    parser.add_argument("--offline", default=None, metavar="DIR", help="ставить колёса из папки DIR")
    parser.add_argument("--recreate", action="store_true", help="пересоздать .venv с нуля")
    args = parser.parse_args(argv)

    root = core_root()
    out("Prism Agent — первая настройка")
    out(f"Система: {describe_platform()}")
    out(f"Папка ядра: {root}")
    out("")

    if args.check:
        return check(root, args.python)

    exe, how = pick_python(root, args.python)
    if exe is None:
        return fail(
            f"Python не найден ({how}).\n"
            "  В архиве должна быть папка python/ — проверьте, что архив распакован\n"
            "  полностью. Либо укажите свой Python: --python /путь/к/python"
        )
    ver = python_version(exe)
    if ver is None:
        return fail(f"{exe} не запускается. Распакуйте архив заново.")
    out(f"Python: {exe} — {ver[0]}.{ver[1]} ({how})")
    if not version_ok(*ver):
        return fail(
            f"нужен Python 3.{MIN_MINOR}–3.{MAX_MINOR}, найден {ver[0]}.{ver[1]}. "
            "Укажите подходящий через --python."
        )

    if not args.offline and not has_network():
        return fail(
            "нет доступа к интернету, а зависимости ещё не скачаны.\n"
            f"  Первый запуск качает пакеты с {PIP_HELP_HOST}.\n"
            "  Подключите интернет и запустите скрипт снова.\n"
            "  Либо заранее скачайте колёса и укажите: --offline /путь/к/папке"
        )

    if not (root / "prism_cli" / "main.py").is_file():
        return fail(f"в папке {root} нет prism_cli/main.py — архив распакован не полностью")

    venv = ensure_venv(root, exe, args.recreate)
    if venv is None:
        return 1

    ok, detail = verify_imports(venv, root)
    if ok:
        out("  [готово] зависимости уже стоят, повторная установка не нужна")
    else:
        if not install_deps(venv, root, args.offline):
            return fail(
                "зависимости не установились. Проверьте интернет и свободное место,\n"
                "  затем запустите: --recreate"
            )
        ok, detail = verify_imports(venv, root)
        if not ok:
            return fail("после установки модули Prism не импортируются:\n  " + detail)
        out("  [готово] все модули Prism импортируются")

    next_steps(root, venv)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())