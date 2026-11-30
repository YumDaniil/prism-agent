#!/usr/bin/env python3
"""Сгенерировать requirements-runtime.txt — точные версии из uv.lock.

Берём только то, что нужно работающему Prism: `uv.lock` → каждый пакет
закреплён `name==version`. Исключения перечислены в EXCLUDE с причиной.

Запуск (из корня репозитория):
    .venv/bin/python scripts/gen_runtime_requirements.py
"""
from __future__ import annotations

import pathlib
import sys
import tomllib

ROOT = pathlib.Path(__file__).resolve().parent.parent

# Только инструменты сборки: без них исходники из архива запускаются,
# а 8 МБ лишних колёс не нужны.
EXCLUDE = {
    "setuptools": "нужен только для сборки пакета из исходников",
    "wheel": "нужен только для сборки пакета из исходников",
}


def build_graph(lock: dict) -> tuple[dict, list[str]]:
    """Кто от кого зависит: имя → пакеты. Обход только по графу зависимостей
    самого Prism: extras (discord, matrix, dev и прочие) в архив не нужны, а их
    транзитивные пакеты часто требуют другой Python. Маркеры пакета применяет
    pip при установке."""
    graph = {}
    for pkg in lock["package"]:
        if pkg["name"] == "hermes-agent":
            # Только наши собственные зависимости, а не extras из pyproject.
            graph["hermes-agent"] = {
                dep["name"]: dep.get("marker") for dep in pkg.get("dependencies", []) or []
            }
            continue
        if "editable" in pkg.get("source", {}) or "virtual" in pkg.get("source", {}):
            continue
        deps = graph.setdefault(pkg["name"], {})
        for dep in pkg.get("dependencies", []) or []:
            # Маркер ребра нужен, чтобы pywin32 не ставился на Linux, а
            # ptyprocess — на Windows: pip проверяет маркер под свой Python.
            deps.setdefault(dep["name"], dep.get("marker"))
    return graph


def reachable(graph: dict, roots: list[str]) -> dict[str, str | None]:
    """Пакеты, до которых можно дойти от Prism, и маркеры по пути.

    Один пакет может прийти по нескольким рёбрам («win32» и «darwin»): такие
    маркеры объединяются через `or` — это и собирает pip, и не теряет пакет
    на одной из платформ.
    """
    seen: dict[str, str | None] = {}

    def walk(name: str, marker: str | None) -> None:
        if name in seen and (seen[name] == marker or marker is None):
            return
        if name in seen and marker is not None:
            if seen[name] is not None and marker not in seen[name].split(" or "):
                seen[name] = f"({seen[name]}) or ({marker})"
        else:
            seen[name] = marker
        for child, child_marker in graph.get(name, {}).items():
            walk(child, combine(marker, child_marker))

    def combine(a: str | None, b: str | None) -> str | None:
        if a and b:
            return f"({a}) and ({b})"
        return a or b

    for root in roots:
        walk(root, None)
    return seen


def constraints_of(pyproject: dict) -> dict[str, str]:
    """Точные пины из pyproject: та же рамка, что и точная версия из uv.lock."""
    pins: dict[str, str] = {}
    for spec in pyproject["project"]["dependencies"]:
        name, _, rest = spec.partition("==")
        version = rest.split(";")[0].strip()
        if name.strip() and version and version[0].isdigit():
            pins[name.strip().lower()] = version
    return pins


def main() -> int:
    lock_path = ROOT / "uv.lock"
    out_path = ROOT / "requirements-runtime.txt"
    pyproject = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    expected = pyproject["project"]["version"]
    lock = tomllib.loads(lock_path.read_text(encoding="utf-8"))
    graph = build_graph(lock)
    versions: dict[str, set[str]] = {}
    for pkg in lock["package"]:
        versions.setdefault(pkg["name"], set()).add(pkg["version"])
    reach = reachable(graph, ["hermes-agent"])
    lines = [
        "# Точные версии зависимостей Prism Agent (из uv.lock).",
        "# Сгенерировано scripts/gen_runtime_requirements.py — вручную не править.",
        "# Установка: python -m pip install -r requirements-runtime.txt",
    ]
    count = 0
    for name in sorted(set(reach) | {"hermes-agent"}):
        if name == "hermes-agent":
            if versions.get(name) != {expected}:
                print(
                    f"uv.lock описывает hermes-agent {versions.get(name)}, а pyproject.toml — {expected}",
                    file=sys.stderr,
                )
                return 1
            continue
        if name in EXCLUDE:
            continue
        if len(versions[name]) != 1:
            print(f"{name}: в uv.lock {sorted(versions[name])} версий — пина нет", file=sys.stderr)
            return 1
        version = versions[name].pop()
        pin = constraints_of(pyproject).get(name.lower())
        if pin and pin != version:
            print(f"{name}: uv.lock {version}, pyproject {pin}", file=sys.stderr)
            return 1
        marker = reach.get(name)
        lines.append(f"{name}=={version}" + (f"; {marker}" if marker else ""))
        count += 1
    lines.append("")
    out_path.write_text("\n".join(lines), encoding="utf-8")
    print(f"{out_path.relative_to(ROOT)}: {count} пакетов")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())