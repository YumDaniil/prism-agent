"""Synthetic regression tests for atomic skill batch recovery."""
import json
from pathlib import Path

import pytest

from tools import skill_manager_batch as batch
from tools import skill_manager_tool as manager
from tools import skill_usage as usage


@pytest.fixture
def setup_skill(tmp_path, monkeypatch):
    home = tmp_path / 'home'
    skills = home / 'skills'
    skill = skills / 'demo'
    skill.mkdir(parents=True)
    original = '---\nname: demo\ndescription: Demo.\n---\n\nOriginal\n'
    (skill / 'SKILL.md').write_text(original)
    (skills / '.bundled_manifest').write_text('')
    monkeypatch.setattr(usage, '_skills_dir', lambda: skills)
    monkeypatch.setattr(manager, '_skills_dir', lambda: skills)
    monkeypatch.setattr(manager, '_find_skill', lambda name: {'path': skill} if (skill / 'SKILL.md').exists() else None)
    monkeypatch.setattr(manager, '_is_prism_session', lambda: False)
    monkeypatch.setattr(manager, '_run_write_gate', lambda f: None)
    usage.record_created('demo', agent_created=False, skill_path=skill)
    return skill, original


def ops():
    return [{'action': 'patch', 'name': 'demo'}, {'action': 'patch', 'name': 'demo'}]


def forbid_snapshot_rmtree(monkeypatch):
    real_rmtree = batch.shutil.rmtree

    def guarded_rmtree(path, *args, **kwargs):
        if any(part.startswith('.skill_batch_') for part in Path(path).parts):
            pytest.fail('Prism must not remove snapshot trees with rmtree')
        return real_rmtree(path, *args, **kwargs)

    monkeypatch.setattr(batch.shutil, 'rmtree', guarded_rmtree)


def test_exception_rolls_back_and_preserves_provenance(setup_skill, monkeypatch):
    skill, original = setup_skill
    calls = 0
    def action(*args, **kwargs):
        nonlocal calls
        calls += 1
        if calls == 1:
            (skill / 'SKILL.md').write_text(original.replace('Original', 'Changed'))
            return json.dumps({'success': True})
        raise RuntimeError('injected failure')
    monkeypatch.setattr(manager, '_skill_manage_from', action)
    result = json.loads(batch._skill_manage_batch(ops()))
    assert not result['success']
    assert (skill / 'SKILL.md').read_text() == original
    assert usage.bundled_skill_status('demo', skill) is False
    assert manager._prism_system_skill_guard('demo', action='patch') is None


def test_exception_and_failed_rollback_keep_snapshot(setup_skill, monkeypatch, tmp_path):
    skill, original = setup_skill
    monkeypatch.setattr(manager, '_skill_manage_from', lambda *a, **k: (_ for _ in ()).throw(RuntimeError('operation failure')))
    monkeypatch.setattr(batch, '_restore_snapshot', lambda *a: (_ for _ in ()).throw(OSError('restore failure')))
    result = json.loads(batch._skill_manage_batch(ops()))
    assert not result['success']
    assert 'ROLLBACK FAILED' in result['error']
    path = Path(result['error'].split("snapshot preserved at '")[1].split("'")[0])
    assert (path / 'SKILL.md').read_text() == original


def test_failed_result_rollback_keeps_user_editable(setup_skill, monkeypatch):
    skill, original = setup_skill
    monkeypatch.setattr(manager, '_skill_manage_from', lambda *a, **k: json.dumps({'success': False, 'error': 'failure'}))
    result = json.loads(batch._skill_manage_batch(ops()))
    assert not result['success']
    assert (skill / 'SKILL.md').read_text() == original
    assert usage.bundled_skill_status('demo', skill) is False
    assert manager._prism_system_skill_guard('demo', action='patch') is None


def test_builtin_stays_blocked_after_rollback(setup_skill, monkeypatch):
    skill, original = setup_skill
    (skill.parent / '.bundled_manifest').write_text('demo:hash\n')
    monkeypatch.setattr(manager, '_skill_manage_from', lambda *a, **k: json.dumps({'success': False, 'error': 'failure'}))
    result = json.loads(batch._skill_manage_batch(ops()))
    assert not result['success']
    assert usage.bundled_skill_status('demo', skill) is True
    # Patch is allowed because it creates a separate user override; in-place edit/delete is not.
    assert manager._prism_system_skill_guard('demo', action='patch') is None
    assert 'BLOCKED' in manager._prism_system_skill_guard('demo', action='edit')


@pytest.mark.parametrize('interruption', [KeyboardInterrupt, SystemExit])
def test_interrupt_rolls_back_then_propagates(setup_skill, monkeypatch, interruption):
    skill, original = setup_skill
    def action(*args, **kwargs):
        (skill / 'SKILL.md').write_text(original.replace('Original', 'Changed'))
        raise interruption()
    monkeypatch.setattr(manager, '_skill_manage_from', action)
    with pytest.raises(interruption):
        batch._skill_manage_batch(ops())
    assert (skill / 'SKILL.md').read_text() == original
    assert usage.bundled_skill_status('demo', skill) is False


def test_interrupt_during_rollback_keeps_snapshot(setup_skill, monkeypatch, tmp_path):
    skill, original = setup_skill
    monkeypatch.setattr(manager, '_skill_manage_from', lambda *a, **k: json.dumps({'success': False}))
    monkeypatch.setattr(batch, '_restore_snapshot', lambda *a: (_ for _ in ()).throw(KeyboardInterrupt()))
    monkeypatch.setattr(batch.tempfile, 'tempdir', str(tmp_path))
    with pytest.raises(KeyboardInterrupt):
        batch._skill_manage_batch(ops())
    snapshots = list(tmp_path.glob('skill_batch_*/demo/SKILL.md'))
    assert len(snapshots) == 1
    assert snapshots[0].read_text() == original


def test_replaced_directory_is_not_rebound_or_overwritten(setup_skill, monkeypatch):
    skill, original = setup_skill
    def action(*args, **kwargs):
        skill.rename(skill.with_name('original-moved'))
        skill.mkdir()
        (skill / 'SKILL.md').write_text(original.replace('Original', 'Impostor'))
        return json.dumps({'success': False})
    monkeypatch.setattr(manager, '_skill_manage_from', action)
    result = json.loads(batch._skill_manage_batch(ops()))
    assert 'ROLLBACK FAILED' in result['error']
    assert 'Impostor' in (skill / 'SKILL.md').read_text()
    assert usage.bundled_skill_status('demo', skill) is None
    snapshot = Path(result['error'].split("snapshot preserved at '")[1].split("'")[0])
    assert (snapshot / 'SKILL.md').read_text() == original


def test_replaced_with_symlink_is_not_touched(setup_skill, monkeypatch, tmp_path):
    skill, original = setup_skill
    target = tmp_path / 'unrelated'
    target.mkdir()
    (target / 'SKILL.md').write_text(original.replace('Original', 'Unrelated'))
    def action(*args, **kwargs):
        skill.rename(skill.with_name('original-moved'))
        skill.symlink_to(target, target_is_directory=True)
        return json.dumps({'success': False})
    monkeypatch.setattr(manager, '_skill_manage_from', action)
    result = json.loads(batch._skill_manage_batch(ops()))
    assert 'ROLLBACK FAILED' in result['error']
    assert 'Unrelated' in (target / 'SKILL.md').read_text()
    snapshot = Path(result['error'].split("snapshot preserved at '")[1].split("'")[0])
    assert (snapshot / 'SKILL.md').read_text() == original


def test_create_in_existing_directory_then_patch_failure_preserves_files(setup_skill, monkeypatch):
    skill, _ = setup_skill
    (skill / 'SKILL.md').unlink()
    (skill / 'unrelated.txt').write_bytes(b'original\x00data')
    file_identity = (skill / 'unrelated.txt').stat().st_ino
    identity = (skill.stat().st_dev, skill.stat().st_ino)
    monkeypatch.setattr(manager, '_resolve_skill_dir', lambda name, category=None: skill)
    monkeypatch.setattr(manager, '_record_success', lambda *a, **k: None)
    result = json.loads(batch._skill_manage_batch([
        {'action': 'create', 'name': 'demo', 'content': '---\nname: demo\ndescription: Demo.\n---\n\nBody\n'},
        {'action': 'patch', 'name': 'demo', 'old_string': 'absent', 'new_string': 'x'},
    ]))
    assert not result['success']
    assert skill.is_dir()
    assert (skill.stat().st_dev, skill.stat().st_ino) == identity
    assert sorted(p.name for p in skill.iterdir()) == ['unrelated.txt']
    assert (skill / 'unrelated.txt').read_bytes() == b'original\x00data'
    assert (skill / 'unrelated.txt').stat().st_ino == file_identity


@pytest.mark.parametrize('failure', ['scanner', 'scanner_exception', 'interrupt', 'replace'])
def test_existing_create_target_failure_is_safe(setup_skill, monkeypatch, failure):
    skill, _ = setup_skill
    (skill / 'SKILL.md').unlink()
    keep = skill / 'keep.txt'
    keep.write_text('do not delete')
    identity = skill.stat().st_ino
    monkeypatch.setattr(manager, '_resolve_skill_dir', lambda name, category=None: skill)
    monkeypatch.setattr(manager, '_record_success', lambda *a, **k: None)
    content = '---\nname: demo\ndescription: Demo.\n---\n\nBody\n'
    operations = [{'action': 'create', 'name': 'demo', 'content': content},
                  {'action': 'patch', 'name': 'demo', 'old_string': 'missing', 'new_string': 'x'}]
    if failure == 'scanner':
        monkeypatch.setattr(manager, '_security_scan_skill', lambda *a: 'scanner blocked')
    elif failure == 'scanner_exception':
        monkeypatch.setattr(manager, '_security_scan_skill', lambda *a: (_ for _ in ()).throw(RuntimeError('scanner error')))
    elif failure == 'interrupt':
        monkeypatch.setattr(manager, '_security_scan_skill', lambda *a: (_ for _ in ()).throw(KeyboardInterrupt()))
    else:
        def scan(*args):
            skill.rename(skill.with_name('moved'))
            skill.mkdir()
            (skill / 'SKILL.md').write_text('replacement')
            (skill / 'foreign.txt').write_text('untouched')
            return 'scanner blocked'
        # Replace after successful create, avoiding _create_skill's own cleanup.
        original_dispatch = manager._skill_manage_from
        def dispatch(op, **kwargs):
            if op['action'] == 'patch':
                scan()
                return json.dumps({'success': False})
            return original_dispatch(op, **kwargs)
        monkeypatch.setattr(manager, '_skill_manage_from', dispatch)
    if failure == 'interrupt':
        with pytest.raises(KeyboardInterrupt):
            batch._skill_manage_batch(operations)
    else:
        result = json.loads(batch._skill_manage_batch(operations))
        assert not result['success']
    if failure == 'replace':
        assert 'ROLLBACK FAILED' in result['error']
        assert (skill / 'foreign.txt').read_text() == 'untouched'
        assert (skill.with_name('moved') / 'keep.txt').read_text() == 'do not delete'
    else:
        assert skill.stat().st_ino == identity
        assert keep.read_text() == 'do not delete'
        assert not (skill / 'SKILL.md').exists()


def test_orphan_rollback_does_not_delete_unrelated_new_file(setup_skill, monkeypatch):
    skill, _ = setup_skill
    (skill / 'SKILL.md').unlink()
    (skill / 'keep').write_text('old')
    monkeypatch.setattr(manager, '_resolve_skill_dir', lambda name, category=None: skill)
    monkeypatch.setattr(manager, '_record_success', lambda *a, **k: None)
    dispatch = manager._skill_manage_from
    def action(op, **kwargs):
        if op['action'] == 'patch':
            (skill / 'foreign').write_text('new')
            return json.dumps({'success': False})
        return dispatch(op, **kwargs)
    monkeypatch.setattr(manager, '_skill_manage_from', action)
    result = json.loads(batch._skill_manage_batch([
        {'action': 'create', 'name': 'demo', 'content': '---\nname: demo\ndescription: Demo.\n---\n\nBody\n'},
        {'action': 'patch', 'name': 'demo', 'old_string': 'absent', 'new_string': 'x'},
    ]))
    assert 'ROLLBACK FAILED' in result['error']
    assert (skill / 'foreign').read_text() == 'new'
    assert (skill / 'keep').read_text() == 'old'
    snapshot = Path(result['error'].split("snapshot preserved at '")[1].split("'")[0])
    assert (snapshot / 'keep').read_text() == 'old'


def test_real_prism_patch_after_failed_batch(setup_skill, monkeypatch):
    skill, original = setup_skill
    monkeypatch.setattr(manager, '_is_prism_session', lambda: True)
    monkeypatch.setattr(manager, '_request_prism_skill_approval', lambda *a, **k: None)
    monkeypatch.setattr(manager, '_record_success', lambda *a, **k: None)
    monkeypatch.setattr('agent.skill_utils.get_all_skills_dirs', lambda: [skill.parent])
    monkeypatch.setattr('agent.skill_utils.get_skill_create_dir', lambda: skill.parent)
    with monkeypatch.context() as patcher:
        patcher.setattr(manager, '_skill_manage_from', lambda *a, **k: json.dumps({'success': False}))
        assert not json.loads(batch._skill_manage_batch(ops()))['success']
    result = json.loads(manager.skill_manage(action='patch', name='demo',
                                             old_string='Original', new_string='Edited'))
    assert result['success'], result
    assert (skill / 'SKILL.md').read_text() == original.replace('Original', 'Edited')


@pytest.mark.parametrize("failure", [RuntimeError, KeyboardInterrupt, SystemExit])
@pytest.mark.parametrize("existing", [False, True])
def test_external_changes_survive_failed_batch(setup_skill, monkeypatch, caplog, failure, existing):
    skill, original = setup_skill
    monkeypatch.setattr(manager, '_is_prism_session', lambda: True)
    monkeypatch.setenv('PRISM_HOME', str(skill.parent.parent))
    if existing:
        (skill / "unrelated").write_text("before")
    else:
        (skill / "SKILL.md").unlink()
        skill.rmdir()
        monkeypatch.setattr(manager, "_resolve_skill_dir", lambda name, category=None: skill)
    def action(*args, **kwargs):
        skill.mkdir(exist_ok=True)
        (skill / "SKILL.md").write_text(original.replace("Original", "Batch"))
        (skill / "unrelated").write_text("external")
        raise failure("injected")
    monkeypatch.setattr(manager, "_skill_manage_from", action)
    operations = ([{"action": "patch", "name": "demo"}] if existing else
                  [{"action": "create", "name": "demo", "content": original}])
    if failure in (KeyboardInterrupt, SystemExit):
        with pytest.raises(failure):
            batch._skill_manage_batch(operations)
        message = caplog.text
    else:
        message = json.loads(batch._skill_manage_batch(operations))["error"]
    assert (skill / "SKILL.md").read_text() == original.replace("Original", "Batch")
    assert (skill / "unrelated").read_text() == "external"
    assert "ROLLBACK FAILED" in message
    assert "snapshot" in message
    if failure in (KeyboardInterrupt, SystemExit):
        snapshot_root = Path(message.split("snapshot root '")[1].split("'")[0])
        assert snapshot_root.is_dir()
        assert str(snapshot_root) in message
    if existing:
        snapshot = Path(message.split("snapshot preserved at '")[1].split("'")[0])
        assert snapshot.is_dir()
        assert str(snapshot) in message
        assert (snapshot / "SKILL.md").read_text() == original
        assert (snapshot / "unrelated").read_text() == "before"


@pytest.mark.parametrize('interrupted', [False, True])
def test_prism_external_target_edit_is_not_rolled_back(setup_skill, monkeypatch, caplog, interrupted):
    skill, original = setup_skill
    monkeypatch.setattr(manager, '_is_prism_session', lambda: True)
    monkeypatch.setenv('PRISM_HOME', str(skill.parent.parent))
    forbid_snapshot_rmtree(monkeypatch)
    def action(*args, **kwargs):
        (skill / 'SKILL.md').write_text('external target edit')
        if interrupted:
            raise KeyboardInterrupt()
        return json.dumps({'success': False, 'error': 'failure'})
    monkeypatch.setattr(manager, '_skill_manage_from', action)
    if interrupted:
        with pytest.raises(KeyboardInterrupt):
            batch._skill_manage_batch(ops())
        message = caplog.text
    else:
        message = json.loads(batch._skill_manage_batch(ops()))['error']
    assert (skill / 'SKILL.md').read_text() == 'external target edit'
    assert 'ROLLBACK FAILED' in message
    snapshot = Path(message.split("snapshot preserved at '")[1].split("'")[0])
    assert (snapshot / 'SKILL.md').read_text() == original


@pytest.mark.parametrize('create', [False, True])
def test_prism_batch_scanner_does_not_erase_external_edit(setup_skill, monkeypatch, create):
    skill, original = setup_skill
    monkeypatch.setattr(manager, '_is_prism_session', lambda: True)
    monkeypatch.setenv('PRISM_HOME', str(skill.parent.parent))
    monkeypatch.setattr(manager, '_record_success', lambda *a, **k: None)
    monkeypatch.setattr(manager, '_request_prism_skill_approval', lambda *a, **k: None)
    monkeypatch.setattr('agent.skill_utils.get_all_skills_dirs', lambda: [skill.parent])
    monkeypatch.setattr('agent.skill_utils.get_skill_create_dir', lambda: skill.parent)
    if create:
        (skill / 'SKILL.md').unlink()
        monkeypatch.setattr(manager, '_resolve_skill_dir', lambda *a: skill)
    def scan(path):
        (skill / 'SKILL.md').write_text('external scanner edit')
        return 'blocked'
    monkeypatch.setattr(manager, '_security_scan_skill', scan)
    operation = ({'action': 'create', 'name': 'demo', 'content': original} if create else
                 {'action': 'patch', 'name': 'demo', 'old_string': 'Original', 'new_string': 'Batch'})
    result = json.loads(batch._skill_manage_batch([operation]))
    assert not result['success']
    assert (skill / 'SKILL.md').exists(), result
    assert (skill / 'SKILL.md').read_text() == 'external scanner edit', result
    assert 'ROLLBACK FAILED' in result['error']


@pytest.mark.parametrize("prism", [False, True])
@pytest.mark.parametrize("failure", [KeyboardInterrupt, SystemExit, OSError])
def test_snapshot_failure_preserves_partial_and_reports_safely(setup_skill, monkeypatch, caplog, tmp_path, prism, failure):
    skill, original = setup_skill
    monkeypatch.setattr(manager, "_is_prism_session", lambda: prism)
    monkeypatch.setenv("PRISM_HOME", str(skill.parent.parent))
    monkeypatch.setattr("hermes_constants.get_hermes_home", lambda: skill.parent.parent)
    monkeypatch.setattr(batch.tempfile, "tempdir", str(tmp_path))
    if prism:
        forbid_snapshot_rmtree(monkeypatch)
    def copy(source, target, **kwargs):
        target.mkdir()
        (target / "partial").write_text("partial")
        raise failure("SECRET-SENTINEL")
    monkeypatch.setattr(batch.shutil, "copytree", copy)
    monkeypatch.setattr(manager, "_skill_manage_from", lambda *a, **k: pytest.fail("operation ran"))
    if issubclass(failure, Exception):
        message = json.loads(batch._skill_manage_batch(ops()))["error"]
    else:
        with pytest.raises(failure):
            batch._skill_manage_batch(ops())
        message = caplog.text
    root = next((skill.parent.parent if prism else tmp_path).glob(".skill_batch_*" if prism else "skill_batch_*"))
    assert (root / "demo" / "partial").read_text() == "partial"
    assert str(root) in message and "partial" in message.lower()
    assert "SECRET-SENTINEL" not in message
    assert (skill / "SKILL.md").read_text() == original


def test_prism_successful_batches_preserve_each_snapshot(setup_skill, monkeypatch):
    skill, original = setup_skill
    runtime = skill.parent.parent
    old_snapshot = runtime / '.skill_batch_old'
    old_snapshot.mkdir()
    (old_snapshot / 'keep.txt').write_text('historical')
    monkeypatch.setattr(manager, '_is_prism_session', lambda: True)
    monkeypatch.setattr('hermes_constants.get_hermes_home', lambda: runtime)
    monkeypatch.setattr(manager, '_request_prism_skill_approval', lambda *a, **k: None)
    monkeypatch.setattr(manager, '_record_success', lambda *a, **k: None)
    monkeypatch.setattr('agent.skill_utils.get_all_skills_dirs', lambda: [skill.parent])
    monkeypatch.setattr('agent.skill_utils.get_skill_create_dir', lambda: skill.parent)
    forbid_snapshot_rmtree(monkeypatch)

    old, new = 'Original', 'First edit'
    created_snapshots = []
    for next_value in ('Second edit', 'Third edit'):
        result = json.loads(batch._skill_manage_batch([{
            'action': 'patch', 'name': 'demo',
            'old_string': old, 'new_string': new,
        }]))
        assert result['success'], result
        snapshot = Path(result['snapshot_preserved_at'])
        assert snapshot.is_dir()
        assert snapshot.parent == runtime
        assert (snapshot / 'demo' / 'SKILL.md').read_text() == original.replace('Original', old)
        assert (skill / 'SKILL.md').read_text() == original.replace('Original', new)
        created_snapshots.append(snapshot)
        old, new = new, next_value

    assert len({path.name for path in created_snapshots}) == 2
    assert sorted(path.name for path in runtime.glob('.skill_batch_*')) == sorted(
        ['.skill_batch_old', *(path.name for path in created_snapshots)])
    assert (old_snapshot / 'keep.txt').read_text() == 'historical'


def test_prism_successful_categorized_skill_batch_preserves_and_reports_snapshot(setup_skill, monkeypatch):
    skill, original = setup_skill
    runtime = skill.parent.parent
    monkeypatch.setattr(manager, '_is_prism_session', lambda: True)
    monkeypatch.setattr('hermes_constants.get_hermes_home', lambda: runtime)
    monkeypatch.setattr(manager, '_skill_manage_from', lambda *a, **k: json.dumps({'success': True}))

    result = json.loads(batch._skill_manage_batch([
        {'action': 'patch', 'name': 'category/demo'},
    ]))

    assert result['success'], result
    snapshot = Path(result['snapshot_preserved_at'])
    assert snapshot.is_dir()
    assert snapshot.parent == runtime
    assert (snapshot / 'category%2Fdemo' / 'SKILL.md').read_text() == original
    assert list(runtime.glob('.skill_batch_*')) == [snapshot]


def test_prism_success_does_not_delete_foreign_snapshot_entries(setup_skill, monkeypatch):
    skill, _ = setup_skill
    runtime = skill.parent.parent
    monkeypatch.setattr(manager, '_is_prism_session', lambda: True)
    monkeypatch.setattr('hermes_constants.get_hermes_home', lambda: runtime)
    def action(*args, **kwargs):
        root = next(runtime.glob('.skill_batch_*'))
        (root / 'foreign').write_text('keep')
        (root / 'demo' / 'foreign').write_text('keep nested')
        return json.dumps({'success': True})
    monkeypatch.setattr(manager, '_skill_manage_from', action)
    result = json.loads(batch._skill_manage_batch(ops()))
    root = Path(result['snapshot_preserved_at'])
    assert root.is_dir()
    assert (root / 'demo' / 'SKILL.md').read_text().startswith('---')
    assert (root / 'foreign').read_text() == 'keep'
    assert (root / 'demo' / 'foreign').read_text() == 'keep nested'


@pytest.mark.parametrize('mutation', ['replace', 'remove'])
def test_prism_success_keeps_replaced_or_incomplete_snapshot(setup_skill, monkeypatch, mutation):
    skill, original = setup_skill
    runtime = skill.parent.parent
    monkeypatch.setattr(manager, '_is_prism_session', lambda: True)
    monkeypatch.setattr('hermes_constants.get_hermes_home', lambda: runtime)

    changed = False
    def action(*args, **kwargs):
        nonlocal changed
        if not changed:
            root = next(runtime.glob('.skill_batch_*'))
            saved = root / 'demo' / 'SKILL.md'
            if mutation == 'replace':
                replacement = saved.with_name('replacement')
                replacement.write_text(original)
                replacement.replace(saved)
            else:
                saved.unlink()
            changed = True
        return json.dumps({'success': True})

    monkeypatch.setattr(manager, '_skill_manage_from', action)
    result = json.loads(batch._skill_manage_batch(ops()))

    assert result['success']
    root = Path(result['snapshot_preserved_at'])
    assert root.is_dir()
    if mutation == 'replace':
        assert (root / 'demo' / 'SKILL.md').read_text() == original
    else:
        assert not (root / 'demo' / 'SKILL.md').exists()


def test_prism_success_skips_snapshot_cleanup(setup_skill, monkeypatch, caplog):
    skill, original = setup_skill
    runtime = skill.parent.parent
    monkeypatch.setattr(manager, "_is_prism_session", lambda: True)
    monkeypatch.setattr("hermes_constants.get_hermes_home", lambda: runtime)
    monkeypatch.setattr(manager, "_skill_manage_from", lambda *a, **k: json.dumps({"success": True}))

    real_unlink = Path.unlink
    def forbidden_snapshot_unlink(path, *args, **kwargs):
        if any(part.startswith('.skill_batch_') for part in path.parts):
            pytest.fail('Prism must not unlink snapshot entries')
        return real_unlink(path, *args, **kwargs)
    monkeypatch.setattr(Path, 'unlink', forbidden_snapshot_unlink)
    forbid_snapshot_rmtree(monkeypatch)

    result = json.loads(batch._skill_manage_batch(ops()))
    assert result['success'], result
    root = Path(result['snapshot_preserved_at'])
    assert root.parent == runtime
    assert (root / 'demo' / 'SKILL.md').read_text() == original
    assert 'cleanup' not in caplog.text.lower()


def test_non_prism_cleanup_interrupt_reports_uncertain_snapshot_state(setup_skill, monkeypatch, caplog, tmp_path):
    skill, original = setup_skill
    monkeypatch.setattr(manager, "_is_prism_session", lambda: False)
    monkeypatch.setattr("hermes_constants.get_hermes_home", lambda: skill.parent.parent)
    monkeypatch.setattr(batch.tempfile, "tempdir", str(tmp_path))
    monkeypatch.setattr(manager, "_skill_manage_from", lambda *a, **k: json.dumps({"success": True}))

    def interrupted_rmtree(path, **kwargs):
        (Path(path) / "demo" / "SKILL.md").unlink()
        raise KeyboardInterrupt("SECRET-SENTINEL")
    monkeypatch.setattr(batch.shutil, "rmtree", interrupted_rmtree)
    with pytest.raises(KeyboardInterrupt):
        batch._skill_manage_batch(ops())
    root = next(tmp_path.glob("skill_batch_*"))
    assert str(root) in caplog.text
    assert "cleanup" in caplog.text.lower() and "incomplete" in caplog.text.lower()
    assert "SECRET-SENTINEL" not in caplog.text
    assert (skill / "SKILL.md").read_text() == original
    assert not (root / "demo" / "SKILL.md").exists()
