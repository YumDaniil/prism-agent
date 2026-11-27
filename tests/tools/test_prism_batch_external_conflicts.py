"""Integration regressions: an external writer must survive Prism batch rollback.

Run with HOME, HERMES_HOME, PRISM_HOME, TMPDIR and pytest's --basetemp all
inside .prism-build-scratch. No actual user skills or external services are used.
"""
import json
import os
import tempfile
from pathlib import Path

import pytest

from tools import skill_manager_tool as manager
from tools import skill_usage as usage
from tools import skill_ledger


@pytest.fixture
def prism_skill(tmp_path, monkeypatch):
    scratch = (Path(__file__).resolve().parents[2] / '.prism-build-scratch').resolve()
    if not tmp_path.resolve().is_relative_to(scratch):
        pytest.skip("requires the documented .prism-build-scratch-isolated TMPDIR/HOME setup")
    for key in ('HOME', 'HERMES_HOME', 'PRISM_HOME', 'TMPDIR'):
        value = os.environ.get(key)
        if not value or not Path(value).is_absolute() or not Path(value).resolve().is_relative_to(scratch):
            pytest.skip(f"requires {key} inside .prism-build-scratch")
    assert Path(tempfile.gettempdir()).resolve() == Path(os.environ['TMPDIR']).resolve()
    stat = os.statvfs(scratch)
    if stat.f_bavail * stat.f_frsize < 50 * 1024**3:
        pytest.skip("requires at least 50 GiB free in .prism-build-scratch")

    home = tmp_path / 'hermes'
    skill = home / 'skills' / 'demo'
    refs = skill / 'references'
    refs.mkdir(parents=True)
    (skill / 'SKILL.md').write_text('---\nname: demo\ndescription: Demo.\n---\n\nBody\n')
    (refs / 'target.txt').write_text('original target')
    (refs / 'other.txt').write_text('original other')
    monkeypatch.setenv('HERMES_HOME', str(home))
    monkeypatch.setattr(manager, '_is_prism_session', lambda: True)
    monkeypatch.setattr(manager, '_skills_dir', lambda: skill.parent)
    monkeypatch.setattr(manager, '_find_skill', lambda name: {'path': skill} if name == 'demo' else None)
    monkeypatch.setattr('agent.skill_utils.get_all_skills_dirs', lambda: [skill.parent])
    monkeypatch.setattr(manager, '_request_prism_skill_approval', lambda *a, **k: None)
    monkeypatch.setattr(manager, '_record_success', lambda *a, **k: None)
    monkeypatch.setattr(manager, '_security_scan_skill', lambda *a: None)
    monkeypatch.setattr(skill_ledger, 'capture_before', lambda *a, **k: [])
    monkeypatch.setattr(usage, 'bundled_skill_status', lambda *a: False)
    monkeypatch.setattr(usage, '_read_bundled_manifest_entries', lambda: set())
    return home, skill


@pytest.mark.parametrize('conflict', ['target', 'other', 'new'])
@pytest.mark.parametrize('failure', ['error_result', 'exception', 'interrupt'])
def test_external_changes_survive_failed_prism_batch(prism_skill, monkeypatch, caplog, conflict, failure):
    home, skill = prism_skill
    target = skill / 'references' / 'target.txt'
    foreign = {'target': target, 'other': skill / 'references' / 'other.txt',
               'new': skill / 'references' / 'external.txt'}[conflict]
    dispatch = manager._skill_manage_from
    called = []

    def inject_at_second_op(op, **kwargs):
        called.append(op['file_path'])
        if len(called) == 1:
            result = dispatch(op, **kwargs)
            assert json.loads(result)['success'], result
            assert target.read_text() == 'batch target'
            return result
        foreign.write_text('external edit')
        if failure == 'error_result':
            return json.dumps({'success': False, 'error': 'injected failure'})
        if failure == 'exception':
            raise RuntimeError('injected failure')
        raise KeyboardInterrupt('injected interruption')

    monkeypatch.setattr(manager, '_skill_manage_from', inject_at_second_op)
    operations = [
        {'action': 'write_file', 'name': 'demo', 'file_path': 'references/target.txt',
         'file_content': 'batch target'},
        {'action': 'write_file', 'name': 'demo', 'file_path': 'references/second.txt',
         'file_content': 'batch second'},
    ]
    if failure == 'interrupt':
        with pytest.raises(KeyboardInterrupt):
            manager.skill_manage(action='', name='', operations=operations)
        message = caplog.text
    else:
        result = json.loads(manager.skill_manage(action='', name='', operations=operations))
        assert result.get('success') is False, result
        message = json.dumps(result).lower()
    assert len(called) == 2, 'The real first mutation and injected failure must both execute'
    assert foreign.read_text() == 'external edit'
    assert 'all touched skills rolled back' not in message.lower()
    assert any(word in message.lower() for word in ('failed', 'incomplete', 'conflict', 'partial'))
    # Locate retained pre-batch data without coupling to a particular backup layout.
    backups = [p for p in home.rglob('target.txt') if p != target and p.is_file()
               and p.read_text() == 'original target']
    assert backups, f'No recoverable pre-batch target remains under {home}'
