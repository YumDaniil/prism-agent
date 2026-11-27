"""Prism patches bundled skills through a user-owned override, never in place."""

import json

import pytest

import hermes_constants
from tools import skill_manager_tool as manager
from tools import skill_usage
from tools import skills_tool


BUNDLED_NAME = "bundled-skill"
BUNDLED_REL = "software-development/bundled-skill"
ORIGINAL = "Original instruction."
PATCHED = "Patched instruction."
PATCHED_TWICE = "Patched twice instruction."


def _content(name: str, body: str = ORIGINAL) -> str:
    return f"---\nname: {name}\ndescription: Use when testing overrides.\n---\n\n{body}\n"


def _write_skill(root, relative: str, name: str, body: str = ORIGINAL):
    skill_dir = root / relative
    skill_dir.mkdir(parents=True)
    (skill_dir / "SKILL.md").write_text(_content(name, body), encoding="utf-8")
    return skill_dir


@pytest.fixture
def prism_home(tmp_path, monkeypatch):
    """Isolated skills root/runtime home with Prism's approval prompt stubbed."""
    skills = tmp_path / "skills"
    skills.mkdir()
    runtime_home = tmp_path / "runtime-home"
    runtime_home.mkdir()

    monkeypatch.setattr(hermes_constants, "get_hermes_home", lambda: runtime_home)
    monkeypatch.setattr(manager, "get_hermes_home", lambda: runtime_home)
    monkeypatch.setattr(manager, "SKILLS_DIR", skills)
    monkeypatch.setattr(manager, "_skills_dir", lambda: skills)
    monkeypatch.setattr(manager, "_is_prism_session", lambda: True)
    monkeypatch.setattr(manager, "_request_prism_skill_approval", lambda *a, **k: None)
    monkeypatch.setattr(manager, "_security_scan_skill", lambda *a, **k: None)
    monkeypatch.setattr(skill_usage, "_skills_dir", lambda: skills)
    monkeypatch.setattr("agent.skill_utils.get_all_skills_dirs", lambda: [skills])
    monkeypatch.setattr("agent.skill_utils.get_skill_create_dir", lambda: skills)
    monkeypatch.setattr("agent.skill_utils.get_project_skills_dirs", lambda: [])
    monkeypatch.setattr("agent.skill_utils.get_external_skills_dirs", lambda: [])

    monkeypatch.setattr(skills_tool, "SKILLS_DIR", skills)
    monkeypatch.setattr(skills_tool, "get_hermes_home", lambda: runtime_home)
    return skills, runtime_home


def _call(**kwargs):
    return json.loads(manager.skill_manage(**kwargs))


def _manifest(skills, *names):
    (skills / ".bundled_manifest").write_text(
        "".join(f"{name}:trusted-origin-hash\n" for name in names), encoding="utf-8")


def test_patch_bundled_creates_override_and_keeps_original(prism_home):
    skills, _ = prism_home
    original_dir = _write_skill(skills, BUNDLED_REL, BUNDLED_NAME)
    original_text = (original_dir / "SKILL.md").read_text(encoding="utf-8")
    _manifest(skills, BUNDLED_NAME)

    result = _call(action="patch", name=BUNDLED_NAME, old_string=ORIGINAL, new_string=PATCHED)

    assert result["success"] is True, result
    assert result["override"]["created"] is True
    assert result["override"]["origin"] == "user"
    assert result["override"]["override_of"] == BUNDLED_REL
    assert "new user override" in result["message"].lower()
    assert "bundled original" in result["message"].lower()

    # The shipped directory is byte-for-byte unchanged.
    assert (original_dir / "SKILL.md").read_text(encoding="utf-8") == original_text

    override_dir = skills / "_overrides" / BUNDLED_REL
    override_text = (override_dir / "SKILL.md").read_text(encoding="utf-8")
    assert PATCHED in override_text and ORIGINAL not in override_text
    marker = json.loads((override_dir / ".prism-override.json").read_text(encoding="utf-8"))
    assert marker["origin"] == "user"
    assert marker["override_of"] == BUNDLED_REL
    assert marker["original_path"] == str(original_dir.resolve())

    # skill_view resolves the override, not the shipped copy.
    viewed = json.loads(skills_tool.skill_view(BUNDLED_NAME, preprocess=False))
    assert viewed["success"] is True, viewed
    assert PATCHED in viewed["content"]
    assert viewed["skill_origin"] == "user"
    assert viewed["override_of"] == BUNDLED_REL


def test_repeat_patch_updates_the_existing_override(prism_home):
    skills, _ = prism_home
    original_dir = _write_skill(skills, BUNDLED_REL, BUNDLED_NAME)
    original_text = (original_dir / "SKILL.md").read_text(encoding="utf-8")
    _manifest(skills, BUNDLED_NAME)

    first = _call(action="patch", name=BUNDLED_NAME, old_string=ORIGINAL, new_string=PATCHED)
    second = _call(action="patch", name=BUNDLED_NAME, old_string=PATCHED, new_string=PATCHED_TWICE)

    assert first["success"] is True and second["success"] is True, second
    assert second["override"]["created"] is False
    assert "user override" in second["message"].lower()
    assert (original_dir / "SKILL.md").read_text(encoding="utf-8") == original_text
    override_text = (skills / "_overrides" / BUNDLED_REL / "SKILL.md").read_text(encoding="utf-8")
    assert PATCHED_TWICE in override_text and PATCHED not in override_text
    assert len([p for p in (skills / "_overrides").rglob("SKILL.md")]) == 1


def test_failed_patch_does_not_leave_an_override(prism_home):
    skills, _ = prism_home
    original_dir = _write_skill(skills, BUNDLED_REL, BUNDLED_NAME)
    original_text = (original_dir / "SKILL.md").read_text(encoding="utf-8")
    _manifest(skills, BUNDLED_NAME)

    result = _call(action="patch", name=BUNDLED_NAME, old_string="not present", new_string=PATCHED)

    assert result["success"] is False
    assert "did not produce" in result["error"].lower() or "match" in result["error"].lower()
    assert (original_dir / "SKILL.md").read_text(encoding="utf-8") == original_text
    assert not (skills / "_overrides").exists()


def test_batch_patch_chain_reuses_one_override(prism_home):
    skills, _ = prism_home
    original_dir = _write_skill(skills, BUNDLED_REL, BUNDLED_NAME)
    original_text = (original_dir / "SKILL.md").read_text(encoding="utf-8")
    _manifest(skills, BUNDLED_NAME)
    operations = [
        {"action": "patch", "name": BUNDLED_NAME, "old_string": ORIGINAL, "new_string": PATCHED},
        {"action": "patch", "name": BUNDLED_NAME, "old_string": PATCHED, "new_string": PATCHED_TWICE},
    ]

    result = _call(action="", name="", operations=operations)

    assert result["success"] is True, result
    assert result["operations_applied"] == 2
    assert (original_dir / "SKILL.md").read_text(encoding="utf-8") == original_text
    override_text = (skills / "_overrides" / BUNDLED_REL / "SKILL.md").read_text(encoding="utf-8")
    assert PATCHED_TWICE in override_text
    assert len([p for p in (skills / "_overrides").rglob("SKILL.md")]) == 1


def test_full_rewrite_patch_on_bundled_also_uses_override(prism_home):
    skills, _ = prism_home
    original_dir = _write_skill(skills, BUNDLED_REL, BUNDLED_NAME)
    original_text = (original_dir / "SKILL.md").read_text(encoding="utf-8")
    _manifest(skills, BUNDLED_NAME)
    replacement = _content(BUNDLED_NAME, PATCHED)

    result = _call(action="patch", name=BUNDLED_NAME, content=replacement)

    assert result["success"] is True, result
    assert result["override"]["created"] is True
    assert (original_dir / "SKILL.md").read_text(encoding="utf-8") == original_text
    assert (skills / "_overrides" / BUNDLED_REL / "SKILL.md").read_text(encoding="utf-8") == replacement


def test_patch_agent_created_skill_also_uses_override(prism_home):
    """App/agent-managed skills are never edited in place; the agent gets a user copy."""
    skills, _ = prism_home
    skill_dir = _write_skill(skills, "software-development/agent-skill", "agent-skill")
    original_text = (skill_dir / "SKILL.md").read_text(encoding="utf-8")
    skill_usage.record_created("agent-skill", agent_created=True)

    result = _call(action="patch", name="agent-skill", old_string=ORIGINAL, new_string=PATCHED)

    assert result["success"] is True, result
    assert result["override"]["created"] is True
    assert result["override"]["source_kind"] == "agent"
    assert (skill_dir / "SKILL.md").read_text(encoding="utf-8") == original_text
    assert PATCHED in (skills / "_overrides" / "software-development/agent-skill" / "SKILL.md").read_text(
        encoding="utf-8")


def test_patch_user_created_skill_still_edits_in_place(prism_home):
    skills, _ = prism_home

    created = _call(action="create", name="user-skill", content=_content("user-skill"))
    patched = _call(action="patch", name="user-skill", old_string=ORIGINAL, new_string=PATCHED)

    assert created["success"] is True, created
    assert patched["success"] is True, patched
    assert "override" not in patched
    assert PATCHED in (skills / "user-skill" / "SKILL.md").read_text(encoding="utf-8")
    assert not (skills / "_overrides").exists()


def test_patch_bundled_without_manifest_uses_shipped_pack(prism_home, monkeypatch):
    """The seeded starter pack never wrote .bundled_manifest in 0.1.6.4 — it is still bundled."""
    skills, _ = prism_home
    original_dir = _write_skill(skills, BUNDLED_REL, BUNDLED_NAME)
    original_text = (original_dir / "SKILL.md").read_text(encoding="utf-8")
    assert not (skills / ".bundled_manifest").exists()
    monkeypatch.setattr(manager, "_builtin_pack_relative_paths", lambda: frozenset({BUNDLED_REL}))

    result = _call(action="patch", name=BUNDLED_NAME, old_string=ORIGINAL, new_string=PATCHED)

    assert result["success"] is True, result
    assert result["override"]["created"] is True
    assert (original_dir / "SKILL.md").read_text(encoding="utf-8") == original_text
    assert PATCHED in (skills / "_overrides" / BUNDLED_REL / "SKILL.md").read_text(encoding="utf-8")


def test_patch_unknown_local_skill_stays_blocked(prism_home):
    skills, _ = prism_home
    unknown_dir = _write_skill(skills, "unknown-skill", "unknown-skill")
    original_text = (unknown_dir / "SKILL.md").read_text(encoding="utf-8")

    result = _call(action="patch", name="unknown-skill", old_string=ORIGINAL, new_string=PATCHED)

    assert result["success"] is False
    assert "could not verify" in result["error"].lower()
    assert (unknown_dir / "SKILL.md").read_text(encoding="utf-8") == original_text
    assert not (skills / "_overrides").exists()


def test_patch_skill_outside_skills_root_is_blocked(prism_home, tmp_path, monkeypatch):
    skills, _ = prism_home
    external_root = tmp_path / "external-skills"
    external_dir = _write_skill(external_root, "outside-skill", "outside-skill")
    original_text = (external_dir / "SKILL.md").read_text(encoding="utf-8")
    monkeypatch.setattr("agent.skill_utils.get_all_skills_dirs", lambda: [skills, external_root])

    result = _call(action="patch", name="outside-skill", old_string=ORIGINAL, new_string=PATCHED)

    assert result["success"] is False
    assert "outside the active skills directory" in result["error"].lower()
    assert (external_dir / "SKILL.md").read_text(encoding="utf-8") == original_text
    assert not (skills / "_overrides").exists()
