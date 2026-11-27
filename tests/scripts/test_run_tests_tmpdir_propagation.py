"""Regression coverage for isolated cache controls in the canonical test runner."""

from __future__ import annotations

import json
import os
import shlex
import shutil
import subprocess
import sys
from pathlib import Path


def _write_executable(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")
    path.chmod(0o755)


def test_run_tests_forwards_tmpdir_and_private_bytecode_prefix(tmp_path: Path) -> None:
    """The env -i child must receive temporary paths, without running pytest."""
    repo_root = Path(__file__).resolve().parents[2]
    isolated_root = tmp_path / "isolated checkout"
    scripts_dir = isolated_root / "scripts"
    scripts_dir.mkdir(parents=True)

    shutil.copy2(repo_root / "scripts" / "run_tests.sh", scripts_dir / "run_tests.sh")

    received_tmpdir = tmp_path / "received TMPDIR.txt"
    received_pycacheprefix = tmp_path / "received PYTHONPYCACHEPREFIX.txt"
    compileall_pycacheprefix = tmp_path / "compileall PYTHONPYCACHEPREFIX.txt"
    fake_runner = scripts_dir / "run_tests_parallel.py"
    _write_executable(
        fake_runner,
        "#!/bin/sh\n"
        "printf '%s' \"${TMPDIR-__UNSET__}\" > "
        f"{shlex.quote(str(received_tmpdir))}\n"
        "printf '%s' \"${PYTHONPYCACHEPREFIX-__UNSET__}\" > "
        f"{shlex.quote(str(received_pycacheprefix))}\n",
    )

    fake_bin = isolated_root / "fake bin"
    activate = isolated_root / ".venv" / "bin" / "activate"
    activate.parent.mkdir(parents=True, exist_ok=True)
    activate.write_text("# isolated test venv\n", encoding="utf-8")
    _write_executable(
        isolated_root / ".venv" / "bin" / "python",
        "#!/bin/sh\n"
        "if [ \"${1-}\" = \"-c\" ] && [ \"${2-}\" = \"import pytest\" ]; then\n"
        "  exit 0\n"
        "fi\n"
        "if [ \"${1-}\" = \"-m\" ] && [ \"${2-}\" = \"compileall\" ]; then\n"
        "  printf '%s' \"${PYTHONPYCACHEPREFIX-__UNSET__}\" > "
        f"{shlex.quote(str(compileall_pycacheprefix))}\n"
        "  exit 0\n"
        "fi\n"
        "exec \"$@\"\n",
    )
    _write_executable(
        fake_bin / "git",
        "#!/bin/sh\n"
        "if [ \"${1-}\" = \"ls-files\" ]; then\n"
        "  exit 0\n"
        "fi\n"
        "exit 97\n",
    )

    caller_tmpdir = tmp_path / "caller TMPDIR"
    caller_tmpdir.mkdir()
    private_pycacheprefix = tmp_path / "private pycache"
    private_pycacheprefix.mkdir()
    private_home = tmp_path / "private HOME"
    private_home.mkdir()
    env = {
        "HOME": str(private_home),
        "PATH": os.pathsep.join((str(fake_bin), os.defpath)),
        "TMPDIR": str(caller_tmpdir),
        "PYTHONPYCACHEPREFIX": str(private_pycacheprefix),
    }

    proc = subprocess.run(
        [str(scripts_dir / "run_tests.sh"), "tests/safe_probe.py", "-q"],
        cwd=isolated_root,
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        timeout=15,
        check=False,
    )

    assert proc.returncode == 0, proc.stdout
    actual_tmpdir = received_tmpdir.read_text(encoding="utf-8")
    assert actual_tmpdir == str(caller_tmpdir), (
        "canonical runner did not forward the caller's TMPDIR through env -i; "
        f"received {actual_tmpdir!r}, expected {str(caller_tmpdir)!r}\n"
        f"runner output:\n{proc.stdout}"
    )
    actual_pycacheprefix = received_pycacheprefix.read_text(encoding="utf-8")
    assert actual_pycacheprefix == str(private_pycacheprefix), (
        "canonical runner did not forward PYTHONPYCACHEPREFIX through env -i; "
        f"received {actual_pycacheprefix!r}, expected {str(private_pycacheprefix)!r}\n"
        f"runner output:\n{proc.stdout}"
    )
    actual_compileall_prefix = compileall_pycacheprefix.read_text(encoding="utf-8")
    assert actual_compileall_prefix == str(private_pycacheprefix), (
        "pre-run compileall did not receive PYTHONPYCACHEPREFIX; "
        f"received {actual_compileall_prefix!r}, expected {str(private_pycacheprefix)!r}"
    )


def test_run_tests_accepts_duration_file_with_explicit_files(tmp_path: Path) -> None:
    """The canonical --files invocation can read/write a private duration cache."""
    repo_root = Path(__file__).resolve().parents[2]
    isolated_root = tmp_path / "isolated checkout"
    scripts_dir = isolated_root / "scripts"
    scripts_dir.mkdir(parents=True)
    shutil.copy2(repo_root / "scripts" / "run_tests.sh", scripts_dir / "run_tests.sh")
    shutil.copy2(
        repo_root / "scripts" / "run_tests_parallel.py",
        scripts_dir / "run_tests_parallel.py",
    )

    probe_file = isolated_root / "tests" / "a_probe.py"
    second_probe_file = isolated_root / "tests" / "b_probe.py"
    probe_file.parent.mkdir(parents=True)
    for path in (probe_file, second_probe_file):
        path.write_text("def test_probe():\n    pass\n", encoding="utf-8")

    received_pytest_call = tmp_path / "pytest call.json"
    (isolated_root / "pytest.py").write_text(
        "import json, os, sys\n"
        "from pathlib import Path\n"
        f"record = {{'args': sys.argv[1:], 'pycacheprefix': os.environ.get('PYTHONPYCACHEPREFIX')}}\n"
        f"Path({str(received_pytest_call)!r}).write_text(json.dumps(record), encoding='utf-8')\n"
        "print('1 passed in 0.01s')\n",
        encoding="utf-8",
    )

    activate = isolated_root / ".venv" / "bin" / "activate"
    activate.parent.mkdir(parents=True)
    activate.write_text("# isolated test venv\n", encoding="utf-8")
    _write_executable(
        isolated_root / ".venv" / "bin" / "python",
        "#!/bin/sh\n"
        "if [ \"${1-}\" = \"-c\" ] && [ \"${2-}\" = \"import pytest\" ]; then\n"
        "  exit 0\n"
        "fi\n"
        f"exec {shlex.quote(sys.executable)} \"$@\"\n",
    )

    fake_bin = isolated_root / "fake bin"
    _write_executable(
        fake_bin / "git",
        "#!/bin/sh\n"
        "if [ \"${1-}\" = \"ls-files\" ]; then\n"
        "  printf '%s\\n' 'tests/a_probe.py' 'tests/b_probe.py'\n"
        "  exit 0\n"
        "fi\n"
        "exit 97\n",
    )

    private_home = tmp_path / "private HOME"
    private_home.mkdir()
    private_tmpdir = tmp_path / "private TMPDIR"
    private_tmpdir.mkdir()
    private_pycacheprefix = tmp_path / "private pycache"
    private_pycacheprefix.mkdir()
    env = {
        "HOME": str(private_home),
        "PATH": os.pathsep.join((str(fake_bin), os.defpath)),
        "TMPDIR": str(private_tmpdir),
        "PYTHONPYCACHEPREFIX": str(private_pycacheprefix),
    }
    runner = scripts_dir / "run_tests.sh"

    default_run = subprocess.run(
        [str(runner), "--files", "tests/a_probe.py", "-j", "1", "--file-retries", "0", "-q"],
        cwd=isolated_root,
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        timeout=30,
        check=False,
    )
    assert default_run.returncode == 0, default_run.stdout
    default_cache = isolated_root / "test_durations.json"
    default_data = json.loads(default_cache.read_text(encoding="utf-8"))
    assert set(default_data) == {"tests/a_probe.py"}
    assert isinstance(default_data["tests/a_probe.py"], float)

    default_cache.unlink()
    private_duration_cache = tmp_path / "private durations.json"
    private_duration_cache.write_text(
        json.dumps(
            {
                "preserved-entry": 12.5,
                "tests/a_probe.py": 1.0,
                "tests/b_probe.py": 100.0,
            }
        ),
        encoding="utf-8",
    )
    private_run = subprocess.run(
        [
            str(runner),
            "--files", "tests/a_probe.py:tests/b_probe.py",
            "--durations-file", str(private_duration_cache),
            "--slice", "1/2", "-j", "1", "--file-retries", "0",
            "--", "-p", "no:cacheprovider",
        ],
        cwd=isolated_root,
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        timeout=30,
        check=False,
    )
    assert private_run.returncode == 0, private_run.stdout
    pytest_call = json.loads(received_pytest_call.read_text(encoding="utf-8"))
    assert pytest_call["args"][0] == str(second_probe_file)
    assert pytest_call["args"][-2:] == ["-p", "no:cacheprovider"]
    assert "--durations-file" not in pytest_call["args"]
    assert str(private_duration_cache) not in pytest_call["args"]
    assert pytest_call["pycacheprefix"] == str(private_pycacheprefix)
    assert not default_cache.exists(), "private duration run wrote the checkout-default cache"
    private_data = json.loads(private_duration_cache.read_text(encoding="utf-8"))
    assert private_data["preserved-entry"] == 12.5
    assert private_data["tests/a_probe.py"] == 1.0
    assert isinstance(private_data["tests/b_probe.py"], float)

    assert not (isolated_root / ".pytest_cache").exists()
    assert not list(isolated_root.rglob("__pycache__"))
