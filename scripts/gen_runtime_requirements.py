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


def main() -> int:
    lock_path = ROOT / "uv.lock"
    out_path = ROOT / "requirements-runtime.txt"
    pyproject = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    expected = pyproject["project"]["version"]
    lock = tomllib.loads(lock_path.read_text(encoding="utf-8"))
    lines = [
        "# Точные версии зависимостей Prism Agent (из uv.lock).",
        "# Сгенерировано scripts/gen_runtime_requirements.py — вручную не править.",
        "# Установка: python -m pip install -r requirements-runtime.txt",
    ]
    count = 0
    seen: dict[str, str] = {}
    markers: list[str] = []
    for pkg in lock["package"]:
        name = pkg["name"]
        version = pkg["version"]
        source = pkg.get("source", {})
        if "editable" in source or "virtual" in source:
            if name == "hermes-agent" and version != expected:
                print(
                    f"uv.lock описывает hermes-agent {version}, а pyproject.toml — {expected}",
                    file=sys.stderr,
                )
                return 1
            continue  # сам Prism лежит рядом исходниками, ставить его не надо
        if name in EXCLUDE:
            continue
        if name in seen:
            if seen[name] == version:
                continue
            # Один пакет, две версии под разные Python (например scipy для
            # <3.12 и >=3.12). Точного пина быть не может, а перекрытия у
            # маркеров в uv.lock нет — пусть резолвер выберет под свой Python.
            if f"{name} (две версии стека)" not in markers:
                markers.append(f"{name} (две версии стека)")
            count -= 1  # первый вариант уже посчитан, без пина сюда не попадёт
            continue
        seen[name] = version
        lines.append(f"{name}=={version}")
        count += 1
    if markers:
        lines.append("# Без точного пина: в uv.lock две версии под разные Python <3.12 и >=3.12.")
        lines.append("# Пакет не входит ни в один список зависимостей работающего Prism (только extras).")
        lines.extend(markers)
        count += len(markers)
    lines.append("")
    out_path.write_text("\n".join(lines), encoding="utf-8")
    print(f"{out_path.relative_to(ROOT)}: {count} пакетов")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
