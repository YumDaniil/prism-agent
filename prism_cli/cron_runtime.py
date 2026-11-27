"""Prism-owned cron ticker for the desktop Core process.

The Prism app launches the Core as ``prism_cli.private_beta_boot serve`` — a
``hermes serve`` backend, not a gateway.  Hermes starts its in-process cron
ticker for that shape only when ``HERMES_DESKTOP=1`` is set; Prism's launcher
never sets it, so the Core served requests while no ticker ran at all.  The
``ticker_heartbeat`` file froze at the timestamp of the last build that did set
the variable (~23 days), and scheduled jobs silently stopped firing.

This module starts the ticker explicitly for Prism and keeps it supervised:

* a scheduler that returns/raises unexpectedly is restarted with backoff;
* a scheduler thread that is still alive but stopped heartbeating past the
  staleness window is abandoned and a replacement is spawned (the per-store
  ``cron/.tick.lock`` still serializes firing, so a stuck thread cannot
  double-run a job);
* ``stop()`` ends the supervisor and lets the daemon threads exit with the
  process.
"""

from __future__ import annotations

import inspect
import logging
import os
import threading
from typing import Any, Callable, Optional

logger = logging.getLogger("prism_cli.cron_runtime")

DEFAULT_INTERVAL_SECONDS = 60
# Same threshold `hermes cron status` uses: three missed ticks plus slack.
DEFAULT_STALE_AFTER_SECONDS = 3 * 60 + 20
_POLL_SECONDS = 30.0
_RESTART_BACKOFF_MAX_SECONDS = 300.0


def _default_scheduler() -> Any:
    from cron.scheduler_provider import resolve_cron_scheduler

    return resolve_cron_scheduler()


def _default_profile_homes() -> list:
    """Every profile the desktop backend owns; the ticker re-reads this each cycle."""
    from hermes_cli.profiles import profiles_to_serve

    return list(profiles_to_serve(multiplex=True))


def _default_heartbeat_age() -> Optional[float]:
    from cron.jobs import get_ticker_heartbeat_age

    return get_ticker_heartbeat_age()


class CronTickerSupervisor:
    """Keep one in-process cron ticker running for the life of the Core process."""

    def __init__(
        self,
        *,
        interval: int = DEFAULT_INTERVAL_SECONDS,
        stale_after: float = DEFAULT_STALE_AFTER_SECONDS,
        poll: float = _POLL_SECONDS,
        scheduler_factory: Callable[[], Any] = _default_scheduler,
        profile_homes: Callable[[], list] = _default_profile_homes,
        heartbeat_age: Callable[[], Optional[float]] = _default_heartbeat_age,
        name: str = "prism-cron",
    ) -> None:
        self.interval = max(1, int(interval))
        self.stale_after = max(1.0, float(stale_after))
        self.poll = max(0.01, float(poll))
        self._scheduler_factory = scheduler_factory
        self._profile_homes = profile_homes
        self._heartbeat_age = heartbeat_age
        self._name = name
        self._stop = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self._lock = threading.Lock()
        self.restarts = 0

    # -- lifecycle -------------------------------------------------------
    def start(self) -> "CronTickerSupervisor":
        with self._lock:
            if self._thread is not None and self._thread.is_alive():
                return self
            self._stop.clear()
            self._thread = threading.Thread(
                target=self._run, name=f"{self._name}-supervisor", daemon=True
            )
            self._thread.start()
        return self

    def stop(self, timeout: float = 5.0) -> None:
        self._stop.set()
        thread = self._thread
        if thread is not None and thread is not threading.current_thread():
            thread.join(timeout=max(0.0, timeout))

    def is_alive(self) -> bool:
        return bool(self._thread is not None and self._thread.is_alive())

    # -- supervisor loop -------------------------------------------------
    def _run(self) -> None:
        failures = 0
        while not self._stop.is_set():
            worker = threading.Thread(
                target=self._run_scheduler, name=f"{self._name}-ticker", daemon=True
            )
            worker.start()
            started = _monotonic()
            stale = False
            while not self._stop.is_set() and worker.is_alive():
                self._stop.wait(self.poll)
                if self._stop.is_set() or not worker.is_alive():
                    break
                # Grace period covers the first heartbeat write of a fresh process,
                # which may sit next to a days-old file from the previous run.
                if _monotonic() - started < self.stale_after:
                    continue
                try:
                    age = self._heartbeat_age()
                except Exception:  # noqa: BLE001 - a broken status read must not kill the supervisor
                    logger.debug("Could not read the cron ticker heartbeat", exc_info=True)
                    age = None
                if age is not None and age > self.stale_after:
                    stale = True
                    logger.error(
                        "Prism cron ticker has not written a heartbeat for %.0fs; "
                        "abandoning the stuck thread and starting a replacement",
                        age,
                    )
                    break
            if self._stop.is_set():
                return
            self.restarts += 1
            failures = 0 if stale else failures + 1
            delay = 0.0 if stale else min(1.0 * (2 ** max(0, failures - 1)), _RESTART_BACKOFF_MAX_SECONDS)
            logger.error(
                "Prism cron ticker stopped unexpectedly (restart #%d); restarting in %.0fs",
                self.restarts,
                delay,
            )
            if self._stop.wait(delay):
                return

    def _run_scheduler(self) -> None:
        """Run one scheduler lifetime; never let an exception escape the thread."""
        try:
            scheduler = self._scheduler_factory()
            scheduler.start(self._stop, **self._start_kwargs(scheduler))
        except BaseException:  # noqa: BLE001 - a dead ticker must never kill the Core
            if not self._stop.is_set():
                logger.exception("Prism cron ticker crashed")

    def _start_kwargs(self, scheduler: Any) -> dict[str, Any]:
        """Only pass keywords the resolved provider accepts (external providers differ)."""
        try:
            parameters = inspect.signature(scheduler.start).parameters
        except (TypeError, ValueError):
            return {"interval": self.interval}
        accepts_extra = any(
            parameter.kind is inspect.Parameter.VAR_KEYWORD for parameter in parameters.values()
        )
        kwargs: dict[str, Any] = {}
        if accepts_extra or "interval" in parameters:
            kwargs["interval"] = self.interval
        if accepts_extra or "profile_homes" in parameters:
            kwargs["profile_homes"] = self._profile_homes
        return kwargs


def _monotonic() -> float:
    import time

    return time.monotonic()


_supervisors: list[CronTickerSupervisor] = []
_supervisors_lock = threading.Lock()


def start_cron_runtime(**kwargs: Any) -> Optional[CronTickerSupervisor]:
    """Start the Prism cron supervisor once per process; returns it (or None).

    ``HERMES_DESKTOP=1`` means the shared desktop backend already owns a ticker
    (an older launcher or a developer run); adding a second one would only race
    heartbeats, so stand down in that case.
    """
    if os.environ.get("HERMES_DESKTOP") == "1":
        logger.info("Prism cron ticker skipped: HERMES_DESKTOP already owns one")
        return None
    with _supervisors_lock:
        for supervisor in _supervisors:
            if supervisor.is_alive():
                return supervisor
        supervisor = CronTickerSupervisor(**kwargs).start()
        _supervisors.append(supervisor)
        logger.info(
            "Prism cron ticker started (interval=%ds, profile_homes=%s)",
            supervisor.interval,
            "multiplex",
        )
        return supervisor


def stop_cron_runtime(timeout: float = 5.0) -> None:
    """Stop every supervisor this process started (best effort)."""
    with _supervisors_lock:
        supervisors = list(_supervisors)
        _supervisors.clear()
    for supervisor in supervisors:
        supervisor.stop(timeout=timeout)


__all__ = ["CronTickerSupervisor", "start_cron_runtime", "stop_cron_runtime"]
