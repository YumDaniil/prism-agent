#!/usr/bin/env python3
"""Model-free runtime namespace smoke test for Prism checkpoint 01."""

from __future__ import annotations

import os
import subprocess
import sys
import tempfile
from pathlib import Path

from prism_paths import PrismPaths, get_prism_home, get_prism_paths


REPO = Path(__file__).resolve().parents[1]
FORBIDDEN_HERMES_HOME = Path.home() / ".hermes"


def _targeted_snapshot(root: Path) -> dict[str, tuple[int, int]]:
    """Capture only state-bearing paths; do not read credential contents."""
    result: dict[str, tuple[int, int]] = {}
    for relative in ("state.db", "logs", "sessions", "memories", "skills", "plugins", "mcp", "auth", "cache"):
        path = root / relative
        if path.is_file():
            stat = path.stat()
            result[relative] = (stat.st_size, stat.st_mtime_ns)
        elif path.is_dir():
            for child in path.rglob("*"):
                if child.is_file():
                    stat = child.stat()
                    result[str(child.relative_to(root))] = (stat.st_size, stat.st_mtime_ns)
    return result


def _run_cli(home: Path, argument: str) -> tuple[int, set[Path], str]:
    env = os.environ.copy()
    env.update(
        {
            "PRISM_HOME": str(home),
            "HERMES_HOME": "",
            "HOME": str(home.parent / "os-home"),
            "PYTHONPATH": str(REPO),
            "PYTHONNOUSERSITE": "1",
        }
    )
    completed = subprocess.run(
        [sys.executable, "-m", "prism_cli.main", argument],
        cwd=REPO,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    files = {path.relative_to(home) for path in home.rglob("*") if path.is_file()}
    return completed.returncode, files, completed.stdout + completed.stderr


def main() -> int:
    hermes_before = _targeted_snapshot(FORBIDDEN_HERMES_HOME)
    with tempfile.TemporaryDirectory(prefix="prism-runtime-a-") as first_dir, tempfile.TemporaryDirectory(
        prefix="prism-runtime-b-"
    ) as second_dir:
        first = Path(first_dir)
        second = Path(second_dir)
        previous_prism_home = os.environ.pop("PRISM_HOME", None)
        try:
            try:
                get_prism_home()
            except RuntimeError:
                pass
            else:
                raise AssertionError("missing PRISM_HOME did not fail closed")
        finally:
            if previous_prism_home is not None:
                os.environ["PRISM_HOME"] = previous_prism_home
        for home in (first, second):
            paths = PrismPaths(home)
            assert paths.config.parent == home
            assert paths.env.parent == home
            assert paths.state_db == home / "state.db"
            assert paths.logs == home / "logs"
            assert paths.sessions == home / "sessions"
            assert paths.memory == home / "memories"
            assert paths.skills == home / "skills"
            assert paths.plugins == home / "plugins"
            assert paths.mcp == home / "mcp"
            assert paths.auth == home / "auth.json"
            assert paths.cache == home / "cache"

        rc_a, files_a, output_a = _run_cli(first, "--help")
        rc_b, files_b, output_b = _run_cli(second, "--help")
        if rc_a != 0 or rc_b != 0:
            print(output_a[-2000:] + output_b[-2000:], file=sys.stderr)
            return 1
        if "usage: prism " not in output_a or "Prism Agent" not in output_a:
            raise AssertionError("Prism help did not expose the Prism CLI identity")
        if not files_a and not files_b:
            raise AssertionError("help smoke produced no Prism runtime files")
        if files_a != files_b:
            raise AssertionError(f"temporary Prism homes diverged: {files_a} != {files_b}")
        if any(str(path).startswith(str(FORBIDDEN_HERMES_HOME)) for path in (first, second)):
            raise AssertionError("temporary Prism home unexpectedly resolved under Hermes home")
        if _targeted_snapshot(FORBIDDEN_HERMES_HOME) != hermes_before:
            raise AssertionError("Prism help changed Hermes state-bearing paths")
        rc_version, _, version_output = _run_cli(first, "--version")
        if rc_version != 0 or "Prism Agent v0.1.0" not in version_output:
            raise AssertionError(f"Prism --version failed: rc={rc_version}")

        print(f"help_exit_codes: A={rc_a} B={rc_b}")
        print(f"version_exit_code: {rc_version}")
        print(f"isolated_file_set: {sorted(str(path) for path in files_a)}")
        print(f"hermes_state_unchanged: {_targeted_snapshot(FORBIDDEN_HERMES_HOME) == hermes_before}")
        os.environ["PRISM_HOME"] = str(first)
        print(f"resolved_home: {get_prism_paths().root}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
