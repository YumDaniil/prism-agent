"""Prism batch-snapshot retention: age and per-skill caps.

Every Prism batch leaves ``.skill_batch_*`` next to the runtime home. The sweep
must bound that growth without ever touching live skill packages.
"""

from __future__ import annotations

import os
import time

from tools import skill_manager_tool as manager


def _snapshot(home, name: str, skills=("demo",), *, age_seconds: float = 0.0):
    snapshot = home / name
    for skill in skills:
        target = snapshot / skill
        target.mkdir(parents=True, exist_ok=True)
        (target / "SKILL.md").write_text("---\nname: demo\n---\n", encoding="utf-8")
    if age_seconds:
        stamp = time.time() - age_seconds
        os.utime(snapshot, (stamp, stamp))
    return snapshot


def test_removes_snapshots_older_than_a_week(tmp_path):
    old = _snapshot(tmp_path, ".skill_batch_old", age_seconds=8 * 86400)
    edge = _snapshot(tmp_path, ".skill_batch_edge", age_seconds=6 * 86400)
    fresh = _snapshot(tmp_path, ".skill_batch_fresh")

    report = manager.prune_skill_snapshots(tmp_path)

    assert not old.exists()
    assert edge.is_dir()
    assert fresh.is_dir()
    assert report["scanned"] == 3
    assert report["removed"] == 1
    assert report["removed_names"] == [".skill_batch_old"]


def test_keeps_only_the_twenty_newest_snapshots_per_skill(tmp_path):
    created = [
        _snapshot(tmp_path, f".skill_batch_{index:02d}", age_seconds=index * 60)
        for index in range(25)
    ]

    report = manager.prune_skill_snapshots(tmp_path)

    remaining = {path.name for path in tmp_path.glob(".skill_batch_*")}
    # index 0 is the newest; 20..24 are the five oldest and must be gone.
    assert remaining == {f".skill_batch_{index:02d}" for index in range(20)}
    assert report["removed"] == 5
    assert all(not path.exists() for path in created[20:])


def test_per_skill_budget_does_not_let_a_shared_snapshot_linger(tmp_path):
    """A snapshot is dropped when ANY skill inside it exceeds its own budget."""
    for index in range(21):
        _snapshot(tmp_path, f".skill_batch_shared_{index:02d}", skills=("alpha", "beta"),
                  age_seconds=index * 60)
    oldest = tmp_path / ".skill_batch_shared_20"
    (oldest / "gamma").mkdir()
    (oldest / "gamma" / "SKILL.md").write_text("---\nname: gamma\n---\n", encoding="utf-8")
    stamp = time.time() - 20 * 60
    os.utime(oldest, (stamp, stamp))

    report = manager.prune_skill_snapshots(tmp_path)

    # alpha/beta each have 21 candidates: the globally oldest goes, even though
    # it is gamma's only snapshot.
    assert len(list(tmp_path.glob(".skill_batch_shared_*"))) == 20
    assert not oldest.exists()
    assert report["removed"] == 1


def test_never_touches_live_skills_or_unrelated_entries(tmp_path):
    live = tmp_path / "skills" / "demo"
    live.mkdir(parents=True)
    (live / "SKILL.md").write_text("---\nname: demo\n---\n", encoding="utf-8")
    unrelated = tmp_path / "backups"
    unrelated.mkdir()
    (unrelated / "keep.txt").write_text("keep", encoding="utf-8")
    # A non-directory that merely shares the prefix must survive too.
    lookalike = tmp_path / ".skill_batch_not_a_dir"
    lookalike.write_text("keep", encoding="utf-8")
    stale = _snapshot(tmp_path, ".skill_batch_stale", age_seconds=30 * 86400)

    manager.prune_skill_snapshots(tmp_path)

    assert (live / "SKILL.md").is_file()
    assert (unrelated / "keep.txt").read_text(encoding="utf-8") == "keep"
    assert lookalike.read_text(encoding="utf-8") == "keep"
    assert not stale.exists()


def test_symlinked_snapshot_is_not_followed(tmp_path):
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "precious.txt").write_text("keep", encoding="utf-8")
    link = tmp_path / ".skill_batch_link"
    link.symlink_to(outside, target_is_directory=True)

    manager.prune_skill_snapshots(tmp_path)

    assert link.is_symlink()
    assert (outside / "precious.txt").read_text(encoding="utf-8") == "keep"


def test_skill_manage_prunes_before_dispatch(monkeypatch):
    """The tool path (not only the startup import) runs the maintenance sweep."""
    calls = []
    monkeypatch.setattr(manager, "_prune_skill_snapshots_quietly", lambda: calls.append(True))

    result = manager.skill_manage(action="not-an-action", name="demo")

    assert calls == [True]
    assert '"success": false' in result


def test_prune_failures_never_break_a_skill_call(monkeypatch):
    monkeypatch.setattr(manager, "_SKILL_SNAPSHOT_PRUNE_LAST", float("-inf"))
    monkeypatch.setattr(
        manager, "prune_skill_snapshots",
        lambda *a, **k: (_ for _ in ()).throw(OSError("disk unavailable")),
    )

    manager._prune_skill_snapshots_quietly()  # must not raise


def test_startup_hook_prunes_the_active_runtime_home(tmp_path, monkeypatch):
    old = _snapshot(tmp_path, ".skill_batch_startup_old", age_seconds=9 * 86400)
    fresh = _snapshot(tmp_path, ".skill_batch_startup_fresh")
    monkeypatch.delenv("PRISM_SKIP_SNAPSHOT_PRUNE", raising=False)
    monkeypatch.setattr(manager, "get_hermes_home", lambda: tmp_path)
    monkeypatch.setattr(manager, "_SKILL_SNAPSHOT_PRUNE_LAST", float("-inf"))

    manager._prune_skill_snapshots_at_startup()

    assert not old.exists()
    assert fresh.is_dir()


def test_startup_hook_can_be_disabled(tmp_path, monkeypatch):
    old = _snapshot(tmp_path, ".skill_batch_keep", age_seconds=30 * 86400)
    monkeypatch.setenv("PRISM_SKIP_SNAPSHOT_PRUNE", "1")
    monkeypatch.setattr(manager, "get_hermes_home", lambda: tmp_path)
    monkeypatch.setattr(manager, "_SKILL_SNAPSHOT_PRUNE_LAST", float("-inf"))

    manager._prune_skill_snapshots_at_startup()

    assert old.is_dir()
