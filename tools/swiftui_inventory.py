#!/usr/bin/env python3
"""Read-only inventory of the SwiftUI design values used by Prism for macOS.

The Flutter client must not guess sizes, radii or colours: every number it
reuses has to be traceable to a `file:line` in `apps/macos/Sources/PrismMacOS`.
This script walks those Swift files and records:

  * `prismFont(size:weight:design:)`
  * `prismFrame(...)` and plain `.frame(...)`
  * `prismPadding(...)` and plain `.padding(...)`
  * `RoundedRectangle(cornerRadius:)`
  * `Color(hex: "#...")` and `PrismColors.*`
  * `Spacer()` / `HStack` / `VStack` with their spacing and alignment

It writes two artifacts and never touches the Swift sources:

  docs/design/swiftui-inventory.md    grouped by type and by file
  docs/design/swiftui-inventory.json  the same data, machine-readable

Usage:
    python3 tools/swiftui_inventory.py
    python3 tools/swiftui_inventory.py --check   # fail if files are stale
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

SOURCE_DIR = Path("apps/macos/Sources/PrismMacOS")
DEFAULT_OUT_DIR = Path("docs/design")

TYPE_ORDER = [
    "prismFont",
    "prismFrame",
    "frame",
    "prismPadding",
    "padding",
    "RoundedRectangle",
    "Color(hex:)",
    "PrismColors",
    "Spacer",
    "HStack",
    "VStack",
]

TYPE_TITLES = {
    "prismFont": "Шрифты — `prismFont(size:weight:design:)`",
    "prismFrame": "Размеры — `prismFrame(...)`",
    "frame": "Размеры — обычный `.frame(...)`",
    "prismPadding": "Отступы — `prismPadding(...)`",
    "padding": "Отступы — обычный `.padding(...)`",
    "RoundedRectangle": "Скругления — `RoundedRectangle(cornerRadius:)`",
    "Color(hex:)": "Цвета — `Color(hex:)`",
    "PrismColors": "Цвета — `PrismColors.*`",
    "Spacer": "Распорки — `Spacer(...)`",
    "HStack": "Горизонтальные стеки — `HStack(...)`",
    "VStack": "Вертикальные стеки — `VStack(...)`",
}

CALL_RE = re.compile(
    r"(?<![A-Za-z0-9_])("
    r"prismFont|prismFrame|prismPadding|"
    r"RoundedRectangle|"
    r"(?:PrismScaled)?(?:HStack|VStack|Spacer)|"
    r"Color"
    r")\s*\("
)
BARE_FRAME_RE = re.compile(r"(?<![A-Za-z0-9_.])\.frame\s*\(")
BARE_PADDING_RE = re.compile(r"(?<![A-Za-z0-9_.])\.padding\s*\(")
PALETTE_RE = re.compile(r"PrismColors\.([A-Za-z_][A-Za-z0-9_]*)")
HEX_RE = re.compile(r'Color\s*\(\s*(?:hex|prismHex)\s*:\s*"([^"]*)"')
NUMBER_RE = re.compile(r"^-?\d+(?:\.\d+)?$")


@dataclass
class Entry:
    kind: str
    file: str
    line: int
    raw: str
    args: dict[str, str] = field(default_factory=dict)
    numbers: dict[str, float] = field(default_factory=dict)
    text: str = ""

    def to_json(self) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "kind": self.kind,
            "file": self.file,
            "line": self.line,
            "raw": self.raw,
        }
        if self.args:
            payload["args"] = self.args
        if self.numbers:
            payload["numbers"] = self.numbers
        if self.text:
            payload["text"] = self.text
        return payload


def blank_comments(text: str) -> str:
    """Replace // and /* */ comments with spaces, preserving offsets/newlines."""
    out = list(text)
    i = 0
    n = len(text)
    while i < n:
        ch = text[i]
        if ch == '"':
            # Skip the whole string literal so // inside it is not a comment.
            i += 1
            while i < n:
                if text[i] == "\\":
                    i += 2
                    continue
                if text[i] == '"':
                    i += 1
                    break
                i += 1
            continue
        if ch == "/" and i + 1 < n and text[i + 1] == "/":
            while i < n and text[i] != "\n":
                out[i] = " "
                i += 1
            continue
        if ch == "/" and i + 1 < n and text[i + 1] == "*":
            out[i] = out[i + 1] = " "
            i += 2
            while i + 1 < n and not (text[i] == "*" and text[i + 1] == "/"):
                if text[i] != "\n":
                    out[i] = " "
                i += 1
            if i + 1 < n:
                out[i] = out[i + 1] = " "
                i += 2
            continue
        i += 1
    return "".join(out)


def blank_string_contents(text: str) -> str:
    """Blank string literal bodies so parentheses inside them do not count."""
    out = list(text)
    i = 0
    n = len(text)
    while i < n:
        if text[i] == '"':
            i += 1
            while i < n:
                if text[i] == "\\":
                    if i < n:
                        out[i] = " "
                    if i + 1 < n and text[i + 1] != "\n":
                        out[i + 1] = " "
                    i += 2
                    continue
                if text[i] == '"':
                    break
                if text[i] != "\n":
                    out[i] = " "
                i += 1
        i += 1
    return "".join(out)


def match_paren(text: str, open_index: int) -> int:
    depth = 0
    i = open_index
    n = len(text)
    while i < n:
        ch = text[i]
        if ch == "(":
            depth += 1
        elif ch == ")":
            depth -= 1
            if depth == 0:
                return i
        i += 1
    return -1


def split_args(raw: str) -> list[str]:
    parts: list[str] = []
    depth = 0
    current: list[str] = []
    for ch in raw:
        if ch in "([{":
            depth += 1
        elif ch in ")]}":
            depth -= 1
        if ch == "," and depth == 0:
            parts.append("".join(current).strip())
            current = []
            continue
        current.append(ch)
    tail = "".join(current).strip()
    if tail:
        parts.append(tail)
    return parts


def parse_args(raw: str) -> tuple[dict[str, str], dict[str, float]]:
    named: dict[str, str] = {}
    numbers: dict[str, float] = {}
    for index, part in enumerate(split_args(raw)):
        if not part:
            continue
        key_match = re.match(r"^([A-Za-z_][A-Za-z0-9_]*)\s*:\s*(.*)$", part, re.S)
        if key_match:
            key, value = key_match.group(1), key_match.group(2).strip()
        else:
            key, value = f"_{index}", part
        named[key] = value
        literal = value.strip()
        if NUMBER_RE.match(literal):
            numbers[key] = float(literal)
        elif literal == ".infinity":
            numbers[key] = float("inf")
    return named, numbers


def normalize_args(kind: str, args: dict[str, str]) -> dict[str, str]:
    """Give positional args readable names so the JSON is self-describing."""
    if kind in {"HStack", "VStack"}:
        renamed: dict[str, str] = {}
        for key, value in args.items():
            if key == "_0":
                renamed["spacing"] = value
            elif key == "_1":
                renamed["alignment"] = value
            else:
                renamed[key] = value
        return renamed
    if kind in {"prismPadding", "padding"}:
        renamed = {}
        for key, value in args.items():
            if key == "_0":
                renamed["edges"] = value
            elif key == "_1":
                renamed["length"] = value
            else:
                renamed[key] = value
        return renamed
    if kind == "Spacer":
        return {
            ("minLength" if key == "_0" else key): value
            for key, value in args.items()
        }
    return args


def collect(path: Path, root: Path) -> list[Entry]:
    text = path.read_text(encoding="utf-8")
    scan = blank_string_contents(blank_comments(text))
    rel = str(path.relative_to(root))
    entries: list[Entry] = []

    def line_of(position: int) -> int:
        return scan.count("\n", 0, position) + 1

    def add(kind: str, start: int, open_index: int, raw: str) -> None:
        close = match_paren(scan, open_index)
        if close < 0:
            return
        inner = text[open_index + 1 : close]
        args, numbers = parse_args(inner)
        args = normalize_args(kind, args)
        entries.append(
            Entry(
                kind=kind,
                file=rel,
                line=line_of(start),
                raw=" ".join(text[start : close + 1].split())[:220],
                args=args,
                numbers=numbers,
            )
        )

    for match in CALL_RE.finditer(scan):
        name = match.group(1)
        if name.startswith("PrismScaled"):
            # The scaled HStack/VStack/Spacer are thin wrappers around the
            # SwiftUI originals; their spacing/minLength is the same value.
            name = name[len("PrismScaled") :]
        open_index = match.end() - 1
        if name == "Color":
            # Only `Color(hex:)` / `Color(prismHex:)` belong in the inventory.
            head = text[open_index + 1 : open_index + 40]
            if not re.match(r"\s*(hex|prismHex)\s*:", head):
                continue
            close = match_paren(scan, open_index)
            if close < 0:
                continue
            hex_match = HEX_RE.match(text, match.start())
            hex_value = hex_match.group(1) if hex_match else ""
            entries.append(
                Entry(
                    kind="Color(hex:)",
                    file=rel,
                    line=line_of(match.start()),
                    raw=" ".join(text[match.start() : close + 1].split())[:220],
                    text=hex_value,
                )
            )
            continue
        add(name, match.start(), open_index, text[match.start() : match.end()])

    for regex, kind in ((BARE_FRAME_RE, "frame"), (BARE_PADDING_RE, "padding")):
        for match in regex.finditer(scan):
            open_index = match.end() - 1
            add(kind, match.start(), open_index, text[match.start() : match.end()])

    for match in PALETTE_RE.finditer(scan):
        entries.append(
            Entry(
                kind="PrismColors",
                file=rel,
                line=line_of(match.start()),
                raw=match.group(0),
                text=match.group(1),
            )
        )

    entries.sort(key=lambda item: (item.line, item.kind))
    return entries


def literal_values(entries: list[Entry]) -> list[tuple[str, Counter[float]]]:
    """Per entry kind: counters of every literal number under its argument name."""
    result: list[tuple[str, Counter[float]]] = []
    for kind in TYPE_ORDER:
        counter: Counter[float] = Counter()
        for entry in entries:
            if entry.kind != kind:
                continue
            for key, value in entry.numbers.items():
                counter[float(value)] += 1
        if counter:
            result.append((kind, counter))
    return result


def fmt_number(value: float) -> str:
    if value == float("inf"):
        return "∞"
    if value.is_integer():
        return str(int(value))
    return f"{value:g}"


def examples(entries: list[Entry], kind: str, key: str, value: float, limit: int = 3) -> str:
    hits = [
        f"`{entry.file}:{entry.line}`"
        for entry in entries
        if entry.kind == kind and entry.numbers.get(key) == value
    ]
    text = ", ".join(hits[:limit])
    if len(hits) > limit:
        text += f" +{len(hits) - limit}"
    return text


def render_markdown(entries: list[Entry], source_files: list[str]) -> str:
    counts = Counter(entry.kind for entry in entries)
    total_numbers = sum(len(entry.numbers) for entry in entries)
    numeric_entries = sum(1 for entry in entries if entry.numbers)
    color_entries = sum(
        1 for entry in entries if entry.kind in {"Color(hex:)", "PrismColors"}
    )
    unique_values = {
        (entry.kind, key, value)
        for entry in entries
        for key, value in entry.numbers.items()
    }

    lines: list[str] = []
    lines.append("# Инвентарь SwiftUI-констант")
    lines.append("")
    lines.append(
        "Сгенерировано `tools/swiftui_inventory.py` из "
        f"`{SOURCE_DIR.as_posix()}/*.swift`. Руками не править: "
        "перегенерируйте скриптом."
    )
    lines.append("")
    lines.append("## Сводка")
    lines.append("")
    lines.append(f"- Файлов прочитано: **{len(source_files)}**")
    lines.append(f"- Всего вхождений: **{len(entries)}**")
    lines.append(f"- Вхождений с числовыми аргументами: **{numeric_entries}**")
    lines.append(f"- Вхождений цветов (`Color(hex:)` + `PrismColors.*`): **{color_entries}**")
    lines.append(f"- Числовых аргументов (с повторами): **{total_numbers}**")
    lines.append(f"- Уникальных пар «тип + аргумент + значение»: **{len(unique_values)}**")
    lines.append("")
    lines.append("| Тип | Вхождений | Уникальных чисел |")
    lines.append("|---|---:|---:|")
    for kind in TYPE_ORDER:
        unique_for_kind = len({(key, value) for (k, key, value) in unique_values if k == kind})
        lines.append(f"| `{kind}` | {counts.get(kind, 0)} | {unique_for_kind} |")
    lines.append("")

    lines.append("## По типам")
    lines.append("")
    for kind in TYPE_ORDER:
        if not counts.get(kind):
            continue
        lines.append(f"### {TYPE_TITLES[kind]}")
        lines.append("")
        kind_entries = [entry for entry in entries if entry.kind == kind]
        if kind in {"Color(hex:)", "PrismColors"}:
            values = Counter(
                entry.text for entry in kind_entries if entry.text
            )
            lines.append("| Значение | Вхождений | Где (первые) |")
            lines.append("|---|---:|---|")
            for value, count in values.most_common():
                where = ", ".join(
                    f"`{entry.file}:{entry.line}`"
                    for entry in kind_entries
                    if entry.text == value
                )
                where_parts = where.split(", ")
                if len(where_parts) > 3:
                    where = ", ".join(where_parts[:3]) + f" +{len(where_parts) - 3}"
                label = f"`{value}`" if kind == "PrismColors" else f"`#{value.lstrip('#')}`"
                lines.append(f"| {label} | {count} | {where} |")
            lines.append("")
            continue

        by_key: dict[str, Counter[float]] = defaultdict(Counter)
        for entry in kind_entries:
            for key, value in entry.numbers.items():
                by_key[key][float(value)] += 1
        if not by_key:
            lines.append("_Числовых литералов нет: только выражения._")
            lines.append("")
            continue
        lines.append("| Аргумент | Значение | Вхождений | Где (первые) |")
        lines.append("|---|---:|---:|---|")
        for key in sorted(by_key):
            for value, count in sorted(by_key[key].items(), key=lambda item: (-item[1], item[0])):
                lines.append(
                    f"| `{key}` | {fmt_number(value)} | {count} | "
                    f"{examples(kind_entries, kind, key, value)} |"
                )
        lines.append("")

    lines.append("## По файлам")
    lines.append("")
    for source in source_files:
        file_entries = [entry for entry in entries if entry.file == source]
        if not file_entries:
            continue
        per_kind = Counter(entry.kind for entry in file_entries)
        summary = ", ".join(
            f"{kind} {per_kind[kind]}" for kind in TYPE_ORDER if per_kind.get(kind)
        )
        lines.append(f"### `{source}`")
        lines.append("")
        lines.append(f"Вхождений: {len(file_entries)}. {summary}.")
        lines.append("")
        lines.append("| Строка | Тип | Код |")
        lines.append("|---:|---|---|")
        for entry in file_entries:
            code = entry.raw.replace("|", "\\|")
            lines.append(f"| {entry.line} | `{entry.kind}` | `{code}` |")
        lines.append("")

    lines.append("## Замечания")
    lines.append("")
    lines.append(
        "- Значения с `PrismInterfaceScale.metric(...)` масштабируются в рантайме; "
        "в таблице указано исходное число внутри вызова."
    )
    lines.append(
        "- `∞` — это `.infinity` (растяжение по доступному месту), а не число."
    )
    lines.append(
        "- Скрипт не вычисляет выражения (`min(88, ...)`, `geometry.size.width * 0.058`): "
        "они попадают в JSON как строка аргумента и требуют ручного разбора."
    )
    lines.append("")
    return "\n".join(lines)


def build_payload(entries: list[Entry], source_files: list[str]) -> dict[str, Any]:
    by_file: dict[str, list[dict[str, Any]]] = {}
    for source in source_files:
        by_file[source] = [
            entry.to_json() for entry in entries if entry.file == source
        ]
    by_type: dict[str, list[dict[str, Any]]] = {}
    for kind in TYPE_ORDER:
        items = [entry.to_json() for entry in entries if entry.kind == kind]
        if items:
            by_type[kind] = items

    numeric_summary: dict[str, dict[str, dict[str, int]]] = {}
    for kind in TYPE_ORDER:
        per_key: dict[str, Counter[float]] = defaultdict(Counter)
        for entry in entries:
            if entry.kind != kind:
                continue
            for key, value in entry.numbers.items():
                per_key[key][float(value)] += 1
        if per_key:
            numeric_summary[kind] = {
                key: {fmt_number(value): count for value, count in sorted(counter.items())}
                for key, counter in per_key.items()
            }

    return {
        "generated_by": "tools/swiftui_inventory.py",
        "source_dir": SOURCE_DIR.as_posix(),
        "source_files": source_files,
        "totals": {
            "files": len(source_files),
            "occurrences": len(entries),
            "numeric_arguments": sum(len(entry.numbers) for entry in entries),
            "entries_with_numeric_arguments": sum(
                1 for entry in entries if entry.numbers
            ),
            "palette_and_hex_occurrences": sum(
                1 for entry in entries if entry.kind in {"Color(hex:)", "PrismColors"}
            ),
        },
        "counts_by_type": dict(Counter(entry.kind for entry in entries)),
        "numeric_summary": numeric_summary,
        "by_type": by_type,
        "by_file": by_file,
        "entries": [entry.to_json() for entry in entries],
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--root",
        type=Path,
        default=Path(__file__).resolve().parent.parent,
        help="Repository root (defaults to the parent of tools/).",
    )
    parser.add_argument(
        "--out-dir",
        type=Path,
        default=None,
        help="Output directory (defaults to <root>/docs/design).",
    )
    parser.add_argument(
        "--check",
        action="store_true",
        help="Do not write; exit 1 if the committed artifacts differ.",
    )
    options = parser.parse_args()

    root: Path = options.root.resolve()
    source_dir = root / SOURCE_DIR
    if not source_dir.is_dir():
        print(f"error: {source_dir} does not exist", file=sys.stderr)
        return 2
    out_dir = options.out_dir or (root / DEFAULT_OUT_DIR)

    source_paths = sorted(source_dir.glob("*.swift"))
    if not source_paths:
        print(f"error: no .swift files in {source_dir}", file=sys.stderr)
        return 2

    entries: list[Entry] = []
    for path in source_paths:
        entries.extend(collect(path, root))
    entries.sort(key=lambda item: (item.file, item.line, item.kind))

    source_files = [str(path.relative_to(root)) for path in source_paths]
    markdown = render_markdown(entries, source_files)
    payload = build_payload(entries, source_files)
    json_text = json.dumps(payload, ensure_ascii=False, indent=2) + "\n"

    md_path = out_dir / "swiftui-inventory.md"
    json_path = out_dir / "swiftui-inventory.json"

    if options.check:
        stale = []
        for path, expected in ((md_path, markdown), (json_path, json_text)):
            if not path.exists() or path.read_text(encoding="utf-8") != expected:
                stale.append(str(path))
        if stale:
            print("stale: " + ", ".join(stale), file=sys.stderr)
            return 1
        print("inventory is up to date")
        return 0

    out_dir.mkdir(parents=True, exist_ok=True)
    md_path.write_text(markdown, encoding="utf-8")
    json_path.write_text(json_text, encoding="utf-8")

    counts = Counter(entry.kind for entry in entries)
    print(f"files: {len(source_files)}")
    print(f"occurrences: {len(entries)}")
    for kind in TYPE_ORDER:
        if counts.get(kind):
            print(f"  {kind}: {counts[kind]}")
    print(f"wrote {md_path.relative_to(root)}")
    print(f"wrote {json_path.relative_to(root)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
