"""``skills.manage`` catalog/read: the read-only surface a desktop client lists skills with.

The client must be able to show every installed skill (including one disabled by the profile,
marked as such) and open its instruction text without going through the agent's tools.
"""

from __future__ import annotations

from unittest.mock import patch

# ``server`` lives in test_protocol.py, not in a conftest; importing it keeps one fixture definition.
from .test_protocol import server  # noqa: F401


def _write_skill(root, relative: str, name: str, description: str, body: str) -> None:
    skill_dir = root / relative
    skill_dir.mkdir(parents=True)
    (skill_dir / "SKILL.md").write_text(
        f"---\nname: {name}\ndescription: {description}\n---\n\n{body}\n",
        encoding="utf-8",
    )


def _scoped(root, disabled=()):
    """Patch the skill scan to this temp dir only: no profile, external or project skills."""
    return (
        patch("tools.skills_tool.SKILLS_DIR", root),
        patch("tools.skills_tool._SKILLS_CACHE", {}),
        patch("tools.skills_tool._get_disabled_skill_names", return_value=set(disabled)),
        patch("agent.skill_utils.get_external_skills_dirs", return_value=[]),
        patch("agent.skill_utils.get_project_skills_dirs", return_value=[]),
    )


def test_skills_catalog_lists_every_skill_with_enabled_flag(server, tmp_path):
    root = tmp_path / "skills"
    _write_skill(root, "writing/style", "style", "Short, direct prose.", "# Style\n\nWrite plainly.")
    _write_skill(root, "ops/deploy", "deploy", "Ship the build.", "# Deploy\n\nRun the release.")

    patches = _scoped(root, disabled={"deploy"})
    with patches[0], patches[1], patches[2], patches[3], patches[4]:
        resp = server.handle_request({
            "id": "skills-catalog",
            "method": "skills.manage",
            "params": {"action": "catalog"},
        })

    assert "error" not in resp, resp
    result = resp["result"]
    assert result["count"] == 2
    # Read-only: the core states there is no toggle RPC, so the client must not draw a switch.
    assert result["can_toggle"] is False
    assert result["catalog"] == [
        {"name": "deploy", "description": "Ship the build.", "category": "ops", "enabled": False},
        {"name": "style", "description": "Short, direct prose.", "category": "writing", "enabled": True},
    ]


def test_skills_catalog_is_honestly_empty_without_skills(server, tmp_path):
    root = tmp_path / "skills"
    root.mkdir()

    patches = _scoped(root)
    with patches[0], patches[1], patches[2], patches[3], patches[4]:
        resp = server.handle_request({
            "id": "skills-empty",
            "method": "skills.manage",
            "params": {"action": "catalog"},
        })

    assert "error" not in resp, resp
    assert resp["result"]["catalog"] == []
    assert resp["result"]["count"] == 0


def test_skills_read_returns_instruction_without_frontmatter(server, tmp_path):
    root = tmp_path / "skills"
    _write_skill(root, "writing/style", "style", "Short, direct prose.", "# Style\n\nWrite plainly.")

    patches = _scoped(root)
    with patches[0], patches[1], patches[2], patches[3], patches[4]:
        resp = server.handle_request({
            "id": "skills-read",
            "method": "skills.manage",
            "params": {"action": "read", "name": "style"},
        })

    assert "error" not in resp, resp
    result = resp["result"]
    assert result["name"] == "style"
    assert result["category"] == "writing"
    assert result["enabled"] is True
    assert result["path"].endswith("writing/style/SKILL.md")
    assert "Write plainly." in result["content"]
    assert "description:" not in result["content"]


def test_skills_read_of_a_disabled_skill_still_works(server, tmp_path):
    root = tmp_path / "skills"
    _write_skill(root, "ops/deploy", "deploy", "Ship the build.", "# Deploy\n\nRun the release.")

    patches = _scoped(root, disabled={"deploy"})
    with patches[0], patches[1], patches[2], patches[3], patches[4]:
        resp = server.handle_request({
            "id": "skills-read-disabled",
            "method": "skills.manage",
            "params": {"action": "read", "name": "deploy"},
        })

    assert "error" not in resp, resp
    assert resp["result"]["enabled"] is False
    assert "Run the release." in resp["result"]["content"]


def test_skills_read_rejects_an_unknown_name(server, tmp_path):
    root = tmp_path / "skills"
    root.mkdir()

    patches = _scoped(root)
    with patches[0], patches[1], patches[2], patches[3], patches[4]:
        resp = server.handle_request({
            "id": "skills-read-missing",
            "method": "skills.manage",
            "params": {"action": "read", "name": "no-such-skill"},
        })

    assert resp["error"]["code"] == 4044
    assert "unknown skill" in resp["error"]["message"]
