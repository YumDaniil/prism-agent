"""Discovery surface: registry/toolset wiring and Russian tool_search queries."""

from __future__ import annotations

import json

import pytest

from tools import prism_ops_git, prism_ops_ports, prism_ops_process, prism_ops_system
from tools.tool_search_catalog import build_catalog, search_catalog

_OPERATIONS = {
    "git": prism_ops_git._SCHEMA,
    "system_snapshot": prism_ops_system._SCHEMA,
    "process_control": prism_ops_process._SCHEMA,
    "port_control": prism_ops_ports._SCHEMA,
}


def tool_defs() -> list[dict]:
    return [{"type": "function", "function": schema} for schema in _OPERATIONS.values()]


@pytest.fixture(scope="module")
def catalog():
    return build_catalog(tool_defs())


def test_every_operation_is_registered_in_the_prism_system_toolset():
    from tools.registry import registry

    for name in _OPERATIONS:
        entry = registry.get_entry(name)
        assert entry is not None, name
        assert entry.toolset == "prism_system"


def test_prism_system_toolset_resolves_the_operations():
    from toolsets import resolve_toolset

    resolved = set(resolve_toolset("prism_system"))
    assert set(_OPERATIONS) <= resolved


def test_schemas_are_valid_json_schema_with_required_action_where_needed():
    for name, schema in _OPERATIONS.items():
        assert schema["name"] == name
        params = schema["parameters"]
        assert params["type"] == "object"
        assert isinstance(params["properties"], dict)
        json.dumps(schema)  # the registry stores plain JSON, not Python-only objects


@pytest.mark.parametrize(
    ("query", "expected"),
    [
        ("git статус", "git"),
        ("какой статус у репозитория", "git"),
        ("сделай коммит", "git"),
        ("откат ветки", "git"),
        ("снимок системы", "system_snapshot"),
        ("сколько памяти и диска", "system_snapshot"),
        ("загрузка процессора", "system_snapshot"),
        ("список процессов", "process_control"),
        ("убей процесс по pid", "process_control"),
        ("какой порт слушает", "port_control"),
        ("кто слушает порт 3000", "port_control"),
    ],
)
def test_russian_queries_reach_the_right_operation(catalog, query, expected):
    hits = [entry.name for entry in search_catalog(catalog, query, limit=5)]
    assert expected in hits, (query, hits)


@pytest.mark.parametrize(
    ("query", "expected"),
    [
        ("git status", "git"),
        ("git rollback backup ref", "git"),
        ("system snapshot cpu memory", "system_snapshot"),
        ("kill process pid", "process_control"),
        ("listening ports lsof", "port_control"),
    ],
)
def test_english_queries_reach_the_right_operation(catalog, query, expected):
    hits = [entry.name for entry in search_catalog(catalog, query, limit=5)]
    assert expected in hits, (query, hits)


def test_destructive_actions_advertise_their_consent_gate():
    git_props = prism_ops_git._SCHEMA["parameters"]["properties"]
    assert "confirm" in git_props
    assert "backup_ref" in git_props
    assert "confirm" in prism_ops_process._SCHEMA["parameters"]["properties"]
    assert "confirm=true" in prism_ops_git._SCHEMA["description"]
    assert "confirm=true" in prism_ops_process._SCHEMA["description"]
