"""Prism's own cron ticker: it must start, survive a dead scheduler, and stop."""

from __future__ import annotations

import time

from prism_cli import cron_runtime


class _Scheduler:
    """Scheduler double: 'loop' blocks on stop_event, 'return' leaves immediately."""

    def __init__(self, calls, mode="loop"):
        self.calls = calls
        self.mode = mode

    def start(self, stop_event, **kwargs):
        self.calls.append(kwargs)
        if self.mode == "return":
            return
        if self.mode == "raise":
            raise RuntimeError("boom")
        while not stop_event.wait(0.01):
            pass


def _wait_for(predicate, timeout=5.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return True
        time.sleep(0.01)
    return predicate()


def _supervisor(factory, **kwargs):
    return cron_runtime.CronTickerSupervisor(
        interval=1,
        poll=0.01,
        stale_after=kwargs.pop("stale_after", 60),
        scheduler_factory=factory,
        profile_homes=lambda: [],
        heartbeat_age=kwargs.pop("heartbeat_age", lambda: 0.0),
        **kwargs,
    )


def test_ticker_restarts_after_scheduler_returns_unexpectedly():
    calls = []
    modes = iter(["return", "loop"])

    def factory():
        return _Scheduler(calls, next(modes))

    supervisor = _supervisor(factory, name="test-cron-restart").start()
    try:
        assert _wait_for(lambda: len(calls) >= 2), "supervisor did not respawn a dead ticker"
        assert supervisor.restarts >= 1
        assert supervisor.is_alive()
    finally:
        supervisor.stop()
    assert not supervisor.is_alive()
    assert calls[0]["interval"] == 1


def test_ticker_restarts_after_scheduler_crash():
    calls = []

    def factory():
        mode = "raise" if len(calls) == 0 else "loop"
        return _Scheduler(calls, mode)

    supervisor = _supervisor(factory, name="test-cron-crash").start()
    try:
        assert _wait_for(lambda: len(calls) >= 2), "supervisor did not restart after an exception"
    finally:
        supervisor.stop()
    assert not supervisor.is_alive()


def test_stale_heartbeat_replaces_a_stuck_scheduler():
    calls = []
    supervisor = _supervisor(
        lambda: _Scheduler(calls, "loop"),
        stale_after=0.05,
        heartbeat_age=lambda: 9999.0,
        name="test-cron-stale",
    ).start()
    try:
        assert _wait_for(lambda: len(calls) >= 2, timeout=5), "stale ticker was never replaced"
        assert supervisor.restarts >= 1
    finally:
        supervisor.stop()
    assert not supervisor.is_alive()


def test_start_is_idempotent_and_honours_hermes_desktop(monkeypatch):
    cron_runtime.stop_cron_runtime()
    monkeypatch.setenv("HERMES_DESKTOP", "1")
    assert cron_runtime.start_cron_runtime() is None

    monkeypatch.setenv("HERMES_DESKTOP", "0")
    calls = []

    def factory():
        return _Scheduler(calls, "loop")

    first = cron_runtime.start_cron_runtime(
        scheduler_factory=factory, profile_homes=lambda: [], heartbeat_age=lambda: 0.0,
        poll=0.01, stale_after=60,
    )
    try:
        second = cron_runtime.start_cron_runtime()
        assert first is not None
        assert second is first
        assert _wait_for(lambda: len(calls) >= 1), "scheduler never started"
        assert len(calls) == 1
    finally:
        cron_runtime.stop_cron_runtime()
    assert not first.is_alive()


def test_stop_is_safe_without_start():
    supervisor = cron_runtime.CronTickerSupervisor(scheduler_factory=lambda: None)
    supervisor.stop(timeout=0.1)
    assert not supervisor.is_alive()
