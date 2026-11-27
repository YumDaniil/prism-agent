"""0.1.6.2: user-facing tool descriptions speak about Prism, not upstream Hermes.

Hermes stays in license/attribution texts and in internal compatibility module
names; model- and user-visible tool descriptions must name the product they are
part of.
"""

from __future__ import annotations

import ast
from pathlib import Path

from tools.session_search_tool import SESSION_SEARCH_SCHEMA

_TOOLS_DIR = Path(__file__).resolve().parents[2] / "tools"


def _constant_text(node: ast.AST) -> str | None:
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
        left, right = _constant_text(node.left), _constant_text(node.right)
        return left + right if left is not None and right is not None else None
    return None


def _description_strings(tree: ast.AST):
    for node in ast.walk(tree):
        if isinstance(node, ast.Dict):
            for key, value in zip(node.keys, node.values):
                if isinstance(key, ast.Constant) and key.value in ("description", "title"):
                    text = _constant_text(value)
                    if text is not None:
                        yield node.lineno, text
        elif isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
            if node.func.attr != "register":
                continue
            for keyword in node.keywords:
                if keyword.arg in ("description", "title"):
                    text = _constant_text(keyword.value)
                    if text is not None:
                        yield keyword.lineno, text
        elif isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
            # Kanban-style helper: _schema(name, description, properties, required)
            if node.func.id in ("_schema", "schema") and len(node.args) >= 2:
                text = _constant_text(node.args[1])
                if text is not None:
                    yield node.lineno, text
        elif isinstance(node, (ast.Assign, ast.AnnAssign)):
            targets = node.targets if isinstance(node, ast.Assign) else [node.target]
            if any(isinstance(target, ast.Name) and "description" in target.id.lower() for target in targets):
                text = _constant_text(node.value) if node.value is not None else None
                if text is not None:
                    yield node.lineno, text


def test_no_tool_schema_description_mentions_hermes():
    offenders: list[str] = []
    for path in sorted(_TOOLS_DIR.rglob("*.py")):
        try:
            tree = ast.parse(path.read_text(encoding="utf-8"))
        except (OSError, SyntaxError):
            continue
        for lineno, text in _description_strings(tree):
            if "Hermes" in text:
                offenders.append(f"{path.relative_to(_TOOLS_DIR.parent)}:{lineno}")
    assert offenders == [], "tool descriptions leaking the upstream brand: " + ", ".join(offenders)


def test_session_search_description_is_prism_branded():
    text = str(SESSION_SEARCH_SCHEMA)
    assert "Hermes" not in text
    assert "old Prism sessions" in SESSION_SEARCH_SCHEMA["description"]
    assert "another Prism profile" in SESSION_SEARCH_SCHEMA["parameters"]["properties"]["profile"]["description"]
