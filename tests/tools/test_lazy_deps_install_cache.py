"""A failed lazy install must not be retried on every Core start."""

from __future__ import annotations

import json
import time

import pytest

import tools.lazy_deps as ld


class _Result(ld._InstallResult):
    pass


@pytest.fixture()
def env(tmp_path, monkeypatch):
    cache = tmp_path / "cache" / "lazy_deps_installs.json"
    monkeypatch.setattr(ld, "_install_cache_path", lambda: cache)
    monkeypatch.setattr(ld, "_is_satisfied", lambda spec: False)
    monkeypatch.setattr(ld, "_allow_lazy_installs", lambda: True)
    monkeypatch.setitem(ld.LAZY_DEPS, "test.feature", ("pkg-one==1.0", "pkg-two==2.0"))
    monkeypatch.delenv(ld._INSTALL_CACHE_ENV, raising=False)
    monkeypatch.delenv(ld._INSTALL_RETRY_ENV, raising=False)
    return cache


def _failing_installer(calls):
    def _install(specs, **kwargs):
        calls.append(specs)
        return _Result(False, "", "network unreachable")

    return _install


def test_failed_install_is_not_retried(env, monkeypatch):
    calls = []
    monkeypatch.setattr(ld, "_venv_pip_install", _failing_installer(calls))

    with pytest.raises(ld.FeatureUnavailable, match="pip install failed"):
        ld.ensure("test.feature", prompt=False)
    with pytest.raises(ld.FeatureUnavailable, match="recent install attempt failed"):
        ld.ensure("test.feature", prompt=False)

    assert len(calls) == 1
    payload = json.loads(env.read_text(encoding="utf-8"))
    assert payload["test.feature"]["status"] == "failed"
    assert payload["test.feature"]["fingerprint"]


def test_expired_failure_is_retried(env, monkeypatch):
    calls = []
    monkeypatch.setattr(ld, "_venv_pip_install", _failing_installer(calls))
    monkeypatch.setenv(ld._INSTALL_RETRY_ENV, "0.05")

    with pytest.raises(ld.FeatureUnavailable):
        ld.ensure("test.feature", prompt=False)
    time.sleep(0.1)
    with pytest.raises(ld.FeatureUnavailable):
        ld.ensure("test.feature", prompt=False)

    assert len(calls) == 2


def test_changed_specs_invalidate_the_cached_failure(env, monkeypatch):
    calls = []
    monkeypatch.setattr(ld, "_venv_pip_install", _failing_installer(calls))

    with pytest.raises(ld.FeatureUnavailable):
        ld.ensure("test.feature", prompt=False)
    monkeypatch.setitem(ld.LAZY_DEPS, "test.feature", ("pkg-one==1.1",))
    with pytest.raises(ld.FeatureUnavailable):
        ld.ensure("test.feature", prompt=False)

    assert len(calls) == 2


def test_successful_install_clears_the_cached_failure(env, monkeypatch):
    calls = []
    monkeypatch.setattr(ld, "_venv_pip_install", _failing_installer(calls))
    with pytest.raises(ld.FeatureUnavailable):
        ld.ensure("test.feature", prompt=False)

    installed = {"done": False}

    def _install(specs, **kwargs):
        calls.append(specs)
        installed["done"] = True
        return _Result(True, "", "")

    monkeypatch.setattr(ld, "_venv_pip_install", _install)
    monkeypatch.setattr(ld, "_is_satisfied", lambda spec: installed["done"])
    installed["done"] = True  # a manual install or another process made it available
    ld.ensure("test.feature", prompt=False)

    payload = json.loads(env.read_text(encoding="utf-8"))
    assert "test.feature" not in payload


def test_cache_can_be_disabled(env, monkeypatch):
    calls = []
    monkeypatch.setenv(ld._INSTALL_CACHE_ENV, "0")
    monkeypatch.setattr(ld, "_venv_pip_install", _failing_installer(calls))

    for _ in range(2):
        with pytest.raises(ld.FeatureUnavailable):
            ld.ensure("test.feature", prompt=False)

    assert len(calls) == 2
    assert not env.exists()


def test_unreadable_cache_never_blocks_an_install(env, monkeypatch):
    env.parent.mkdir(parents=True, exist_ok=True)
    env.write_text("not json", encoding="utf-8")
    calls = []
    monkeypatch.setattr(ld, "_venv_pip_install", _failing_installer(calls))

    with pytest.raises(ld.FeatureUnavailable):
        ld.ensure("test.feature", prompt=False)
    assert len(calls) == 1
    # The corrupt file was replaced by a valid entry.
    assert json.loads(env.read_text(encoding="utf-8"))["test.feature"]["status"] == "failed"
