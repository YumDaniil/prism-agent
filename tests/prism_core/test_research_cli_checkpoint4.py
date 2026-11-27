from __future__ import annotations

import json
import os
import signal
import subprocess
import sys
import time
from pathlib import Path

import pytest

from prism_cli.research import FixtureExtract, FixtureSearch, run_research
from prism_core.research import ResearchRequest, ResearchService

ROOT = Path(__file__).resolve().parents[2]


def fixture(path: Path, *, content: str = "Prism launched on 2026-05-01.", search_error: str | None = None) -> None:
    page_content = f"{content} Fixture source context." if content else ""
    data = {
        "search": {"default": ["https://official.test/release", "https://report.test/release"]},
        "extract": {
            "https://official.test/release": {
                "title": "Official release",
                "source_type": "official",
                "content": page_content,
                "published_at": "2026-05-01T00:00:00+00:00",
                "independent_group": "official-publisher",
                "claims": ([{"claim": content, "relation": "supports", "claim_id": "fixture-fact"}] if content else []),
            },
            "https://report.test/release": {
                "title": "Independent report",
                "source_type": "article",
                "content": f"{content} According to an independent report. Context." if content else "",
                "published_at": "2026-05-02T00:00:00+00:00",
                "independent_group": "independent-publisher",
                "claims": ([{"claim": content, "relation": "supports", "claim_id": "fixture-fact"}] if content else []),
            },
        },
    }
    if search_error:
        data["search_error"] = search_error
    path.write_text(json.dumps(data), encoding="utf-8")


def invoke(home: Path, *args: str) -> subprocess.CompletedProcess[str]:
    env = os.environ.copy()
    env["PRISM_HOME"] = str(home)
    env["PYTHONPATH"] = str(ROOT)
    return subprocess.run(
        ["python", "-m", "prism_cli.main", "research", *args],
        cwd=ROOT,
        env=env,
        text=True,
        capture_output=True,
        check=False,
    )


def test_research_help_exposes_query_depth_and_output(tmp_path: Path):
    result = invoke(tmp_path / "help-home", "--help")
    assert result.returncode == 0
    assert "query" in result.stdout
    assert "quick" in result.stdout and "deep" in result.stdout
    assert "--output" in result.stdout
    assert "--fixture" in result.stdout


def test_fixture_quick_and_deep_json_have_evidence_contract(tmp_path: Path):
    data = tmp_path / "fixture.json"
    fixture(data)
    for depth in ("quick", "deep"):
        result = invoke(tmp_path / depth, "--query", "When did Prism launch?", "--depth", depth, "--fixture", str(data), "--output", "json")
        assert result.returncode == 0, result.stderr
        payload = json.loads(result.stdout)
        assert payload["status"] == "success"
        assert payload["depth"] == depth
        assert payload["citations"]
        assert payload["facts"]
        assert "inferences" in payload
        assert "uncertainties" in payload
        assert payload["sources"][0]["evidence"]
        assert payload["metadata"]["route"] == "offline-fixture/search-extract"


def test_fixture_text_has_citations_and_metadata(tmp_path: Path):
    data = tmp_path / "fixture.json"
    fixture(data)
    result = invoke(tmp_path / "home", "--query", "When did Prism launch?", "--fixture", str(data), "--output", "text")
    assert result.returncode == 0
    assert "Citations:" in result.stdout
    assert "Facts:" in result.stdout
    assert "Evidence:" in result.stdout
    assert "offline-fixture/search-extract" in result.stdout


@pytest.mark.parametrize("query", ["", "   "])
def test_empty_query_is_rejected(tmp_path: Path, query: str):
    result = invoke(tmp_path / "home", "--query", query, "--fixture", str(tmp_path / "missing.json"))
    assert result.returncode == 2
    assert "non-empty" in result.stderr


def test_missing_evidence_and_provider_failure_are_failed_results(tmp_path: Path):
    empty = tmp_path / "empty.json"
    fixture(empty, content="")
    result = invoke(tmp_path / "home1", "--query", "facts", "--fixture", str(empty), "--output", "json")
    assert result.returncode == 1
    assert json.loads(result.stdout)["errors"]

    failed = tmp_path / "failed.json"
    fixture(failed, search_error="provider down")
    result = invoke(tmp_path / "home2", "--query", "facts", "--fixture", str(failed), "--output", "json")
    assert result.returncode == 1
    assert "search_error" in json.loads(result.stdout)["errors"]


def test_two_prism_homes_are_isolated_and_hermes_state_is_untouched(tmp_path: Path):
    data = tmp_path / "fixture.json"
    fixture(data)
    home_a, home_b = tmp_path / "a", tmp_path / "b"
    home_a.mkdir(); home_b.mkdir()
    before_a = sorted(home_a.iterdir())
    before_b = sorted(home_b.iterdir())
    assert invoke(home_a, "--query", "facts", "--fixture", str(data)).returncode == 0
    assert invoke(home_b, "--query", "facts", "--fixture", str(data)).returncode == 0
    assert sorted(home_a.iterdir()) == before_a
    assert sorted(home_b.iterdir()) == before_b
    assert not (home_a / "hermes.db").exists()
    assert not (home_b / "hermes.db").exists()


def test_retry_timeout_and_cancellation_are_explicit():
    class RetrySearch(FixtureSearch):
        attempts = 0
        def search(self, query, *, timeout_seconds, cancellation):
            self.attempts += 1
            if self.attempts == 1:
                raise TimeoutError("slow")
            return super().search(query, timeout_seconds=timeout_seconds, cancellation=cancellation)

    search = RetrySearch({"default": ["https://official.test/release"]})
    service = ResearchService(search=search, extract=FixtureExtract({"https://official.test/release": {"title": "t", "source_type": "official", "content": "A fact."}}), retry_attempts=1)
    result = service.run(ResearchRequest("facts"), session_id="test")
    assert result.status.value == "success"
    assert search.attempts == 5

    class CancelSearch(FixtureSearch):
        def search(self, query, *, timeout_seconds, cancellation):
            cancellation.set()
            return super().search(query, timeout_seconds=timeout_seconds, cancellation=cancellation)

    cancelled = ResearchService(search=CancelSearch({"default": ["https://official.test/release"]}), extract=FixtureExtract({"https://official.test/release": {"title": "t", "source_type": "official", "content": "A fact."}})).run(ResearchRequest("facts"), session_id="cancel")
    assert cancelled.errors == ("cancelled",)


@pytest.mark.parametrize("termination_signal", [signal.SIGINT, signal.SIGTERM])
def test_signal_returns_documented_cancellation_code_and_no_success(tmp_path: Path, termination_signal):
    data = tmp_path / "slow.json"
    search_started = tmp_path / "search-started"
    data.write_text(json.dumps({
        "search_delay": 2,
        "search": {"default": ["https://official.test/release"]},
        "extract": {"https://official.test/release": {"content": "A fact."}},
    }), encoding="utf-8")
    env = os.environ.copy()
    env["PRISM_HOME"] = str(tmp_path / "home")
    env["PYTHONPATH"] = str(ROOT)
    bootstrap = '''
import runpy
import sys
from pathlib import Path
from prism_cli.research import FixtureSearch

original_search = FixtureSearch.search
marker = Path(sys.argv[1])

def mark_search_started(self, query, *, timeout_seconds, cancellation):
    marker.write_text("ready", encoding="utf-8")
    return original_search(self, query, timeout_seconds=timeout_seconds, cancellation=cancellation)

FixtureSearch.search = mark_search_started
sys.argv = ["prism", "research", "--query", "facts", "--fixture", sys.argv[2], "--output", "json", "--retry", "3"]
runpy.run_module("prism_cli.main", run_name="__main__")
'''
    process = subprocess.Popen(
        [sys.executable, "-c", bootstrap, str(search_started), str(data)],
        cwd=ROOT, env=env, text=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
    )
    deadline = time.monotonic() + 5
    while not search_started.exists() and process.poll() is None and time.monotonic() < deadline:
        time.sleep(0.01)
    if not search_started.exists():
        if process.poll() is None:
            process.kill()
        stdout, stderr = process.communicate(timeout=5)
        pytest.fail(f"research search did not start: {stdout} {stderr}")
    process.send_signal(termination_signal)
    stdout, stderr = process.communicate(timeout=5)
    assert process.returncode == 130, (stdout, stderr)
    payload = json.loads(stdout)
    assert payload["status"] != "success"
    assert payload["errors"] == ["cancelled"]


def test_cancelled_retry_does_not_restart_operation():
    class RetryCancelled:
        attempts = 0
        def search(self, query, *, timeout_seconds, cancellation):
            self.attempts += 1
            cancellation.set()
            raise TimeoutError("slow")

    search = RetryCancelled()
    result = ResearchService(search=search, extract=FixtureExtract({}), retry_attempts=4).run(
        ResearchRequest("facts"), session_id="retry-cancel"
    )
    assert result.errors == ("cancelled",)
    assert search.attempts == 1
