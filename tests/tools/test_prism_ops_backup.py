"""backup_control: archive integrity, restore gates and the delete/protected-path guards."""

from __future__ import annotations

import hashlib
import json
import os
import tarfile
import zipfile
from pathlib import Path

import pytest

from tools import prism_ops_backup as backup
from tools.prism_workspace import clear_workspace_scope, register_workspace_scope

MANIFEST = backup.MANIFEST_NAME


def payload(result: str) -> dict:
    value = json.loads(result)
    assert isinstance(value, dict)
    return value


@pytest.fixture
def workspace(tmp_path):
    root = tmp_path / "ws"
    root.mkdir()
    task_id = f"backup-{root.name}-{id(root)}"
    register_workspace_scope(task_id, root)
    try:
        yield root, task_id
    finally:
        clear_workspace_scope(task_id)


@pytest.fixture
def approve(monkeypatch):
    calls: list[dict] = []

    def fake(tool_name, arguments, *, subject=None, description=None):
        calls.append({"tool": tool_name, "arguments": dict(arguments), "subject": subject})
        return None

    monkeypatch.setattr(backup.ops, "request_ops_approval", fake)
    return calls


@pytest.fixture
def deny(monkeypatch):
    def fake(tool_name, arguments, *, subject=None, description=None):
        return "BLOCKED: пользователь запретил действие"

    monkeypatch.setattr(backup.ops, "request_ops_approval", fake)


def make_tree(root: Path) -> Path:
    source = root / "Проект"
    (source / "sub").mkdir(parents=True)
    (source / "empty").mkdir()
    (source / "a.txt").write_text("hello\n", encoding="utf-8")
    (source / "sub" / "b.txt").write_text("world\n", encoding="utf-8")
    (source / "binary.dat").write_bytes(bytes(range(256)))
    return source


def make_backup(root: Path, task_id: str, **kwargs) -> dict:
    source = make_tree(root) if not (root / "Проект").exists() else root / "Проект"
    backups = root / "backups"
    backups.mkdir(exist_ok=True)
    return payload(
        backup.backup_control_tool(
            "create",
            source=str(source),
            destination=str(backups),
            task_id=task_id,
            **kwargs,
        )
    )


def manifest_payload(files: dict[str, bytes], directories: list[str] | None = None) -> dict:
    entries = [
        {
            "path": name,
            "size": len(data),
            "sha256": hashlib.sha256(data).hexdigest(),
            "modified": None,
        }
        for name, data in files.items()
    ]
    return {
        "format": backup.MANIFEST_FORMAT,
        "version": backup.MANIFEST_VERSION,
        "created_at": "2026-01-01T00:00:00+00:00",
        "source": "/tmp/source",
        "source_name": "source",
        "archive_name": "crafted.zip",
        "archive_format": "zip",
        "file_count": len(entries),
        "total_bytes": sum(len(data) for data in files.values()),
        "directories": list(directories or []),
        "entries": entries,
    }


def craft_zip(path: Path, manifest: dict, files: dict[str, bytes]) -> Path:
    with zipfile.ZipFile(path, "w") as handle:
        for name, data in files.items():
            handle.writestr(name, data)
        handle.writestr(MANIFEST, json.dumps(manifest, ensure_ascii=False))
    return path


# ---------------------------------------------------------------------------
# registration
# ---------------------------------------------------------------------------


def test_backup_is_registered_in_the_always_available_system_toolset():
    from tools.registry import registry
    from toolsets import resolve_toolset

    entry = registry.get_entry("backup_control")
    assert entry is not None
    assert entry.toolset == "prism_system"
    assert "backup_control" in set(resolve_toolset("prism_system"))


def test_schema_is_closed_and_advertises_the_restore_gate():
    parameters = backup._SCHEMA["parameters"]
    assert parameters["required"] == ["action"]
    assert parameters["additionalProperties"] is False
    assert parameters["properties"]["action"]["enum"] == ["create", "list", "preview", "restore"]
    assert parameters["properties"]["format"]["enum"] == ["tar.gz", "zip"]
    assert parameters["properties"]["confirm"]["default"] is False
    assert parameters["properties"]["overwrite"]["default"] is False
    description = backup._SCHEMA["description"].lower()
    assert "confirm=true" in description
    assert "would_write" in description
    assert "blocking_reason" in description
    assert "--delete" in description
    assert "sha-256" in description


# ---------------------------------------------------------------------------
# create
# ---------------------------------------------------------------------------


def test_create_tar_gz_writes_a_manifest_with_paths_sizes_and_hashes(workspace):
    root, task_id = workspace
    source = make_tree(root)

    data = make_backup(root, task_id)

    assert data["ok"] is True, data
    assert data["format"] == "tar.gz"
    assert data["file_count"] == 3
    assert data["directory_count"] == 2
    assert data["verified"] is True and data["consistent"] is True
    archive = Path(data["archive"])
    assert archive.exists() and archive.parent == root / "backups"
    with tarfile.open(archive) as handle:
        manifest = json.loads(handle.extractfile(MANIFEST).read())
    assert manifest["format"] == backup.MANIFEST_FORMAT
    assert manifest["source"] == str(source)
    assert manifest["directories"] == ["empty", "sub"]
    by_path = {entry["path"]: entry for entry in manifest["entries"]}
    assert set(by_path) == {"a.txt", "binary.dat", "sub/b.txt"}
    for relative, entry in by_path.items():
        content = (source / relative).read_bytes()
        assert entry["size"] == len(content)
        assert entry["sha256"] == hashlib.sha256(content).hexdigest()
    assert data["manifest_sha256"] == hashlib.sha256(
        json.dumps(manifest, ensure_ascii=False, indent=1).encode("utf-8")
    ).hexdigest()


def test_create_zip_and_restore_round_trip(workspace, approve):
    root, task_id = workspace
    source = make_tree(root)
    created = make_backup(root, task_id, format="zip", name="my-copy")
    assert created["ok"] is True, created
    assert created["archive"].endswith("my-copy.zip")

    destination = root / "restored"
    destination.mkdir()
    data = payload(
        backup.backup_control_tool(
            "restore",
            archive=created["archive"],
            destination=str(destination),
            confirm=True,
            task_id=task_id,
        )
    )

    assert data["ok"] is True, data
    assert data["verified"] is True
    assert data["file_count"] == 3
    assert (destination / "a.txt").read_text(encoding="utf-8") == "hello\n"
    assert (destination / "sub" / "b.txt").read_text(encoding="utf-8") == "world\n"
    assert (destination / "empty").is_dir()
    assert len(approve) == 1
    assert approve[0]["tool"] == "backup_control"
    assert approve[0]["arguments"]["action"] == "restore"


def test_create_never_overwrites_an_existing_archive(workspace):
    root, task_id = workspace
    first = make_backup(root, task_id, name="same")
    second = make_backup(root, task_id, name="same")

    assert first["ok"] is True
    assert second["ok"] is False
    assert second["code"] == "backup_exists"


def test_create_refuses_an_archive_inside_the_source(workspace):
    root, task_id = workspace
    source = make_tree(root)

    data = payload(
        backup.backup_control_tool(
            "create",
            source=str(source),
            destination=str(source),
            name="inside",
            task_id=task_id,
        )
    )

    assert data["code"] == "backup_output_inside_source"
    assert not (source / "inside.tar.gz").exists()


def test_create_refuses_delete_style_flags(workspace):
    root, task_id = workspace
    source = make_tree(root)

    data = payload(
        backup.backup_control_tool(
            "create",
            source=str(source),
            destination=str(root / "backups"),
            name="nightly --delete",
            task_id=task_id,
        )
    )

    assert data["code"] == "backup_delete_forbidden"
    assert "--delete" in data["error"]
    assert not (root / "backups").exists()


def test_size_limit_is_enforced_before_an_archive_is_written(workspace):
    root, task_id = workspace
    source = make_tree(root)
    (source / "big.bin").write_bytes(b"x" * (2 * 1024 * 1024))
    backups = root / "backups"
    backups.mkdir()

    data = payload(
        backup.backup_control_tool(
            "create",
            source=str(source),
            destination=str(backups),
            max_size_mb=1,
            task_id=task_id,
        )
    )

    assert data["code"] == "backup_too_large"
    assert list(backups.iterdir()) == []


def test_entry_limit_is_enforced(workspace, monkeypatch):
    root, task_id = workspace
    source = make_tree(root)
    monkeypatch.setattr(backup, "MAX_ENTRIES", 2)

    data = make_backup(root, task_id)

    assert data["code"] == "backup_too_many_files"


def test_symlinks_are_reported_and_never_followed(workspace):
    root, task_id = workspace
    source = make_tree(root)
    outside = root / "outside"
    outside.mkdir()
    (outside / "secret.txt").write_text("secret\n", encoding="utf-8")
    os.symlink(outside / "secret.txt", source / "link.txt")
    os.symlink(outside, source / "linkdir")

    data = make_backup(root, task_id)

    assert data["ok"] is True, data
    assert data["skipped"]["symlink_count"] == 2
    assert "link.txt" in data["skipped"]["symlinks"]
    assert "linkdir" in data["skipped"]["symlinks"]
    with tarfile.open(data["archive"]) as handle:
        names = handle.getnames()
    assert "link.txt" not in names
    assert "linkdir" not in names
    assert not any("secret" in name for name in names)


def test_system_home_and_runtime_paths_are_protected(tmp_path):
    task_id = f"backup-all-{id(tmp_path)}"
    register_workspace_scope(task_id, "/")
    destination = tmp_path / "backups"
    destination.mkdir()
    try:
        for source in ("/System/Library", str(Path.home())):
            data = payload(
                backup.backup_control_tool(
                    "create",
                    source=source,
                    destination=str(destination),
                    task_id=task_id,
                )
            )
            assert data["ok"] is False
            assert data["code"] in {
                "backup_system_path_protected",
                "backup_home_path_protected",
            }
            assert "защищ" in data["error"]
        runtime = backup._runtime_roots()[0]
        data = payload(
            backup.backup_control_tool(
                "create", source=str(runtime), destination=str(destination), task_id=task_id
            )
        )
        assert data["code"] == "backup_runtime_path_protected"
    finally:
        clear_workspace_scope(task_id)


# ---------------------------------------------------------------------------
# list and preview
# ---------------------------------------------------------------------------


def test_list_reports_readable_and_broken_archives(workspace):
    root, task_id = workspace
    created = make_backup(root, task_id, format="zip")
    broken = root / "backups" / "broken.zip"
    broken.write_bytes(b"not a zip")

    data = payload(
        backup.backup_control_tool("list", destination=str(root / "backups"), task_id=task_id)
    )

    assert data["ok"] is True
    assert data["total"] == 2
    rows = {row["name"]: row for row in data["backups"]}
    good = rows[Path(created["archive"]).name]
    assert good["readable"] is True
    assert good["file_count"] == 3
    assert rows["broken.zip"]["readable"] is False
    assert rows["broken.zip"]["code"] == "backup_archive_invalid"


def test_preview_lists_the_restore_plan_and_writes_nothing(workspace):
    root, task_id = workspace
    created = make_backup(root, task_id)
    destination = root / "planned"
    destination.mkdir()

    data = payload(
        backup.backup_control_tool(
            "preview", archive=created["archive"], destination=str(destination), task_id=task_id
        )
    )

    assert data["ok"] is True, data
    assert data["file_count"] == 3
    assert data["entries_sample"] == ["a.txt", "binary.dat", "sub/b.txt"]
    assert data["destination"]["status"] == "ready"
    assert data["overwrite"] is False
    assert data["would_write"] is True
    assert data["blocking_reason"] is None
    assert data["conflicts"] == []
    assert data["nothing_written"] is True
    assert list(destination.iterdir()) == []


def test_preview_does_not_create_a_missing_destination(workspace):
    root, task_id = workspace
    created = make_backup(root, task_id)
    destination = root / "missing"

    data = payload(
        backup.backup_control_tool(
            "preview", archive=created["archive"], destination=str(destination), task_id=task_id
        )
    )

    assert data["destination"]["status"] == "missing"
    assert not destination.exists()


def test_preview_reports_a_non_empty_destination(workspace):
    root, task_id = workspace
    created = make_backup(root, task_id)
    destination = root / "busy"
    destination.mkdir()
    (destination / "a.txt").write_text("old", encoding="utf-8")

    data = payload(
        backup.backup_control_tool(
            "preview", archive=created["archive"], destination=str(destination), task_id=task_id
        )
    )

    assert data["destination"]["status"] == "not_empty"
    assert data["conflict_count"] == 1
    assert "a.txt" in data["destination"]["conflict_sample"]
    assert data["would_write"] is False
    assert data["blocking_reason"] == "destination_not_empty"
    assert data["overwrite"] is False
    assert data["conflicts"] == ["a.txt"]
    assert data["nothing_written"] is True
    assert (destination / "a.txt").read_text(encoding="utf-8") == "old"


def test_preview_blocking_reason_matches_the_restore_refusal(workspace, approve):
    root, task_id = workspace
    created = make_backup(root, task_id)
    destination = root / "busy"
    destination.mkdir()
    (destination / "a.txt").write_text("old", encoding="utf-8")

    previewed = payload(
        backup.backup_control_tool(
            "preview", archive=created["archive"], destination=str(destination), task_id=task_id
        )
    )
    refused = payload(
        backup.backup_control_tool(
            "restore",
            archive=created["archive"],
            destination=str(destination),
            confirm=True,
            task_id=task_id,
        )
    )

    assert previewed["would_write"] is False
    assert previewed["blocking_reason"] == "destination_not_empty"
    assert refused["ok"] is False
    assert refused["code"] == "backup_destination_not_empty"
    assert approve == []
    assert (destination / "a.txt").read_text(encoding="utf-8") == "old"


def test_preview_allows_a_non_empty_destination_when_overwrite_is_set(workspace):
    root, task_id = workspace
    created = make_backup(root, task_id)
    destination = root / "busy"
    destination.mkdir()
    (destination / "a.txt").write_text("old", encoding="utf-8")
    (destination / "keep.txt").write_text("keep", encoding="utf-8")

    data = payload(
        backup.backup_control_tool(
            "preview",
            archive=created["archive"],
            destination=str(destination),
            overwrite=True,
            task_id=task_id,
        )
    )

    assert data["ok"] is True, data
    assert data["destination"]["status"] == "not_empty"
    assert data["would_write"] is True
    assert data["overwrite"] is True
    assert data["blocking_reason"] is None
    assert data["conflicts"] == ["a.txt"]
    assert data["nothing_written"] is True
    assert (destination / "a.txt").read_text(encoding="utf-8") == "old"
    assert (destination / "keep.txt").read_text(encoding="utf-8") == "keep"


def test_preview_with_overwrite_still_blocks_a_folder_collision(workspace):
    root, task_id = workspace
    created = make_backup(root, task_id)
    destination = root / "busy"
    destination.mkdir()
    (destination / "a.txt").mkdir()

    data = payload(
        backup.backup_control_tool(
            "preview",
            archive=created["archive"],
            destination=str(destination),
            overwrite=True,
            task_id=task_id,
        )
    )

    assert data["would_write"] is False
    assert data["blocking_reason"] == "backup_restore_directory_conflict"
    assert data["blocking_conflicts"] == ["a.txt"]
    assert data["nothing_written"] is True
    assert (destination / "a.txt").is_dir()


def test_preview_verify_detects_changed_content(workspace):
    root, task_id = workspace
    archive = root / "backups" / "crafted.zip"
    archive.parent.mkdir()
    expected = b"good"
    manifest = manifest_payload({"a.txt": expected})
    craft_zip(archive, manifest, {"a.txt": b"evil"})

    data = payload(
        backup.backup_control_tool("preview", archive=str(archive), verify=True, task_id=task_id)
    )

    assert data["ok"] is True
    assert data["verification"]["checked"] == 1
    assert data["verification"]["mismatch_count"] == 1


# ---------------------------------------------------------------------------
# restore gates
# ---------------------------------------------------------------------------


def test_restore_requires_confirm(workspace, approve):
    root, task_id = workspace
    created = make_backup(root, task_id)
    destination = root / "restore"
    destination.mkdir()

    data = payload(
        backup.backup_control_tool(
            "restore", archive=created["archive"], destination=str(destination), task_id=task_id
        )
    )

    assert data["code"] == "confirmation_required"
    assert list(destination.iterdir()) == []
    assert approve == []


def test_restore_stops_when_the_approval_card_is_denied(workspace, deny):
    root, task_id = workspace
    created = make_backup(root, task_id)
    destination = root / "restore"
    destination.mkdir()

    data = payload(
        backup.backup_control_tool(
            "restore",
            archive=created["archive"],
            destination=str(destination),
            confirm=True,
            task_id=task_id,
        )
    )

    assert data["code"] == "approval_denied"
    assert list(destination.iterdir()) == []


def test_restore_refuses_a_non_empty_destination(workspace, approve):
    root, task_id = workspace
    created = make_backup(root, task_id)
    destination = root / "restore"
    destination.mkdir()
    (destination / "keep.txt").write_text("keep", encoding="utf-8")

    data = payload(
        backup.backup_control_tool(
            "restore",
            archive=created["archive"],
            destination=str(destination),
            confirm=True,
            task_id=task_id,
        )
    )

    assert data["code"] == "backup_destination_not_empty"
    assert (destination / "keep.txt").read_text(encoding="utf-8") == "keep"
    assert approve == []


def test_restore_with_overwrite_replaces_only_colliding_files(workspace, approve):
    root, task_id = workspace
    created = make_backup(root, task_id)
    destination = root / "restore"
    destination.mkdir()
    (destination / "a.txt").write_text("old", encoding="utf-8")
    (destination / "keep.txt").write_text("keep", encoding="utf-8")

    previewed = payload(
        backup.backup_control_tool(
            "preview",
            archive=created["archive"],
            destination=str(destination),
            overwrite=True,
            task_id=task_id,
        )
    )
    data = payload(
        backup.backup_control_tool(
            "restore",
            archive=created["archive"],
            destination=str(destination),
            confirm=True,
            overwrite=True,
            task_id=task_id,
        )
    )

    assert previewed["would_write"] is True
    assert data["ok"] is True, data
    assert data["verified"] is True
    assert data["file_count"] == 3
    assert (destination / "a.txt").read_text(encoding="utf-8") == "hello\n"
    assert (destination / "sub" / "b.txt").read_text(encoding="utf-8") == "world\n"
    assert (destination / "binary.dat").read_bytes() == bytes(range(256))
    assert (destination / "empty").is_dir()
    assert (destination / "keep.txt").read_text(encoding="utf-8") == "keep"
    assert approve[0]["arguments"]["overwrite"] is True


def test_restore_with_overwrite_refuses_to_replace_a_folder(workspace, approve):
    root, task_id = workspace
    created = make_backup(root, task_id)
    destination = root / "restore"
    destination.mkdir()
    (destination / "a.txt").mkdir()
    (destination / "a.txt" / "inside.txt").write_text("inside", encoding="utf-8")

    data = payload(
        backup.backup_control_tool(
            "restore",
            archive=created["archive"],
            destination=str(destination),
            confirm=True,
            overwrite=True,
            task_id=task_id,
        )
    )

    assert data["ok"] is False
    assert data["code"] == "backup_restore_directory_conflict"
    assert (destination / "a.txt").is_dir()
    assert (destination / "a.txt" / "inside.txt").read_text(encoding="utf-8") == "inside"
    assert approve == []


def test_restore_requires_an_existing_destination(workspace, approve):
    root, task_id = workspace
    created = make_backup(root, task_id)

    data = payload(
        backup.backup_control_tool(
            "restore",
            archive=created["archive"],
            destination=str(root / "missing"),
            confirm=True,
            task_id=task_id,
        )
    )

    assert data["code"] == "backup_destination_missing"
    assert not (root / "missing").exists()


def test_restore_rejects_a_manifest_that_escapes_the_destination(workspace, approve):
    root, task_id = workspace
    archive = root / "backups" / "evil.zip"
    archive.parent.mkdir()
    manifest = manifest_payload({"../escape.txt": b"pwned"}, directories=["../escape-dir"])
    craft_zip(archive, manifest, {"../escape.txt": b"pwned"})
    destination = root / "restore"
    destination.mkdir()

    data = payload(
        backup.backup_control_tool(
            "restore",
            archive=str(archive),
            destination=str(destination),
            confirm=True,
            task_id=task_id,
        )
    )

    assert data["code"] == "backup_entry_unsafe"
    assert not (root / "escape.txt").exists()
    assert list(destination.iterdir()) == []


def test_restore_rejects_an_archive_whose_hash_does_not_match(workspace, approve):
    root, task_id = workspace
    archive = root / "backups" / "corrupt.zip"
    archive.parent.mkdir()
    manifest = manifest_payload({"a.txt": b"good"})
    craft_zip(archive, manifest, {"a.txt": b"evil"})
    destination = root / "restore"
    destination.mkdir()

    data = payload(
        backup.backup_control_tool(
            "restore",
            archive=str(archive),
            destination=str(destination),
            confirm=True,
            task_id=task_id,
        )
    )

    assert data["ok"] is False
    assert data["code"] == "backup_verify_failed"
    assert data["restored"] == 0
    assert list(destination.iterdir()) == []


def test_restore_respects_the_size_limit_from_the_manifest(workspace, approve):
    root, task_id = workspace
    archive = root / "backups" / "big.zip"
    archive.parent.mkdir()
    data_bytes = b"x" * (2 * 1024 * 1024)
    manifest = manifest_payload({"big.bin": data_bytes})
    craft_zip(archive, manifest, {"big.bin": data_bytes})
    destination = root / "restore"
    destination.mkdir()

    data = payload(
        backup.backup_control_tool(
            "restore",
            archive=str(archive),
            destination=str(destination),
            max_size_mb=1,
            confirm=True,
            task_id=task_id,
        )
    )

    assert data["code"] == "backup_too_large"
    assert list(destination.iterdir()) == []
    assert approve == []


def test_read_only_actions_do_not_ask_for_approval(workspace, monkeypatch):
    root, task_id = workspace
    created = make_backup(root, task_id)

    def forbid(*_args, **_kwargs):
        pytest.fail("list/preview must not request an approval card")

    monkeypatch.setattr(backup.ops, "request_ops_approval", forbid)
    listed = payload(
        backup.backup_control_tool("list", destination=str(root / "backups"), task_id=task_id)
    )
    previewed = payload(
        backup.backup_control_tool("preview", archive=created["archive"], task_id=task_id)
    )

    assert listed["ok"] is True and previewed["ok"] is True


def test_unknown_action_is_a_coded_error(workspace):
    _root, task_id = workspace
    data = payload(backup.backup_control_tool("teleport", task_id=task_id))

    assert data["code"] == "backup_action_invalid"


def test_restore_refuses_an_archive_without_a_manifest(workspace, approve):
    root, task_id = workspace
    archive = root / "backups" / "plain.zip"
    archive.parent.mkdir()
    with zipfile.ZipFile(archive, "w") as handle:
        handle.writestr("a.txt", "no manifest")
    destination = root / "restore"
    destination.mkdir()

    data = payload(
        backup.backup_control_tool(
            "restore",
            archive=str(archive),
            destination=str(destination),
            confirm=True,
            task_id=task_id,
        )
    )

    assert data["code"] == "backup_manifest_missing"
    assert list(destination.iterdir()) == []


def test_restore_refuses_a_protected_destination(tmp_path, approve):
    task_id = f"backup-protected-{id(tmp_path)}"
    register_workspace_scope(task_id, "/")
    source = tmp_path / "tiny"
    source.mkdir()
    (source / "x.txt").write_text("x", encoding="utf-8")
    created = payload(
        backup.backup_control_tool(
            "create",
            source=str(source),
            destination=str(tmp_path),
            name="protected-dest",
            task_id=task_id,
        )
    )
    assert created["ok"] is True, created
    try:
        data = payload(
            backup.backup_control_tool(
                "restore",
                archive=created["archive"],
                destination="/System",
                confirm=True,
                task_id=task_id,
            )
        )
    finally:
        clear_workspace_scope(task_id)
        Path(created["archive"]).unlink(missing_ok=True)

    assert data["code"] == "backup_system_path_protected"


# ---------------------------------------------------------------------------
# tool_search
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("query", "expected"),
    [
        ("резервная копия", "backup_control"),
        ("бэкап", "backup_control"),
        ("восстановить из архива", "backup_control"),
        ("манифест sha256", "backup_control"),
        ("список резервных копий", "backup_control"),
        ("preview restore backup", "backup_control"),
        ("backup folder", "backup_control"),
    ],
)
def test_russian_and_english_queries_find_the_backup_tool(query, expected):
    from tools.registry import registry
    from tools.tool_search_catalog import build_catalog, search_catalog

    names = [
        "git", "system_snapshot", "process_control", "port_control",
        "service_control", "package_control", "backup_control", "ssh_control",
        "archive_write",
    ]
    catalog = build_catalog(registry.get_definitions(set(names)))
    hits = [entry.name for entry in search_catalog(catalog, query, limit=5)]
    assert expected in hits, (query, hits)
