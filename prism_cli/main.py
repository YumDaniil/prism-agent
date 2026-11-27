"""Prism Agent launcher around the Hermes-compatible CLI core."""

from __future__ import annotations

import os
import sys
import argparse
import json
import signal
import threading
from datetime import datetime
from pathlib import Path


def _coder_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="prism coder", description="Run the technical Coder MVP seam.")
    actions = parser.add_subparsers(dest="action", required=True)

    plan = actions.add_parser("plan", help="Prepare a read-only plan")
    plan.add_argument("--workspace", required=True)
    plan.add_argument("--task", required=True)
    plan.add_argument("--file", action="append", default=[])
    plan.add_argument("--session-id", default="coder-plan")
    plan.add_argument("--live", action="store_true", help="Use the configured Hermes provider route")

    review = actions.add_parser("review", help="Run a read-only review")
    review.add_argument("--workspace", required=True)

    for name, help_text in (("implement", "Apply one approved file change"), ("test", "Run one approved test command")):
        action = actions.add_parser(name, help=help_text)
        action.add_argument("--workspace", required=True)
        action.add_argument("--approve", action="store_true")
        if name == "implement":
            action.add_argument("--target", required=True)
            action.add_argument("--content", required=True)
        else:
            action.add_argument("--command", required=True)
    return parser


def _coder_metadata(response, *, route: str) -> dict[str, object]:
    return {
        "status": response.status.value,
        "answer_length": len(response.final_answer),
        "tool_calls": list(response.tool_calls_summary),
        "errors": list(response.errors),
        "route": route,
        "changed_files": list(response.changed_files),
        "verification": response.verification_status,
    }


def _run_coder(argv: list[str]) -> int:
    args = _coder_parser().parse_args(argv)
    from hermes_state import SessionDB
    from prism_core.coder import CoderCheckout
    from prism_core.contracts import ResultStatus
    from prism_core.session import PrismSessionAdapter

    workspace = str(Path(args.workspace).expanduser())
    db = SessionDB()
    route = "offline-deterministic"
    gateway = None
    if args.action == "plan" and args.live:
        from prism_core.adapters.hermes_compat import (
            HermesCompatibilityAdapter,
            HermesModelGateway,
            create_hermes_execution_backend,
        )
        from prism_modes import PRODUCTION_MODE_REGISTRY
        from hermes_cli.config import load_config
        from hermes_cli.oneshot import _resolve_model_and_provider

        backend = create_hermes_execution_backend("live")
        gateway = HermesModelGateway(
            HermesCompatibilityAdapter(PRODUCTION_MODE_REGISTRY, backend),
            workspace_context={"root": workspace},
        )
        choice = _resolve_model_and_provider(load_config(), None, None)
        route = f"{choice.provider or 'auto'}/{choice.model} via configured Hermes runtime"
    checkout = CoderCheckout(
        session=PrismSessionAdapter(db, prism_home=os.environ["PRISM_HOME"]),
        gateway=gateway,
    )
    try:
        if args.action == "plan":
            response = checkout.plan(args.task, workspace=workspace, files=args.file, session_id=args.session_id)
        elif args.action == "review":
            response = checkout.review(workspace=workspace)
        elif args.action == "implement":
            response = checkout.implement(
                args.target, args.content, workspace=workspace,
                approved=True if args.approve else None,
                approved_plan={"approved": True} if args.approve else None,
            )
        else:
            response = checkout.test(args.command, workspace=workspace, approved=True if args.approve else None)
    except ValueError as exc:
        response = checkout._result(ResultStatus.FAILED, "Coder request rejected.", errors=(str(exc),))
    print(json.dumps(_coder_metadata(response, route=route), sort_keys=True))
    close = getattr(db, "close", None)
    if close:
        close()
    return 0 if response.status.value in {"success", "partial", "pending_approval", "not_verified"} else 1


def _research_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="prism research", description="Evidence-first read-only search and extraction.")
    parser.add_argument("--query", required=True, help="Non-empty factual research query")
    parser.add_argument("--depth", choices=("quick", "deep"), default="quick", help="Query expansion depth")
    parser.add_argument("--output", choices=("text", "json"), default="text", help="Result format")
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--fixture", help="Offline JSON search/extract fixture")
    source.add_argument("--live", action="store_true", help="Public read-only Wikipedia search/extract smoke")
    parser.add_argument("--timeout", type=float, default=10.0, help="Per adapter call timeout in seconds")
    parser.add_argument("--retry", type=int, default=0, help="Additional adapter attempts")
    parser.add_argument("--freshness-cutoff", help="Reject evidence published before this timezone-aware ISO timestamp")
    parser.add_argument("--provider", choices=("openai-codex",), default="openai-codex")
    parser.add_argument("--model", choices=("gpt-5.6-luna",), default="gpt-5.6-luna")
    return parser


def _run_research(argv: list[str]) -> int:
    args = _research_parser().parse_args(argv)
    from prism_cli.research import render_text, run_research

    cancellation = threading.Event()
    previous_handlers = {}
    def request_cancel(signum, _frame):
        cancellation.set()
    for signum in (signal.SIGINT, signal.SIGTERM):
        previous_handlers[signum] = signal.getsignal(signum)
        signal.signal(signum, request_cancel)
    try:
        payload = run_research(
            query=args.query, depth=args.depth, fixture_path=args.fixture, live=args.live,
            timeout=args.timeout, retries=args.retry, provider=args.provider, model=args.model,
            freshness_cutoff=datetime.fromisoformat(args.freshness_cutoff) if args.freshness_cutoff else None,
            cancellation=cancellation,
        )
    except (ValueError, OSError, json.JSONDecodeError) as exc:
        print(str(exc), file=sys.stderr)
        return 2
    finally:
        for signum, handler in previous_handlers.items():
            signal.signal(signum, handler)
    print(json.dumps(payload, sort_keys=True) if args.output == "json" else render_text(payload))
    if "cancelled" in payload["errors"]:
        return 130
    return 0 if payload["status"] == "success" else 1


def register_prism_gateway_handlers(server_module=None):
    """Install Prism-owned RPC handlers into the shared Gateway at Prism startup."""
    if server_module is None:
        from tui_gateway import server as server_module

    from tui_gateway import methods_prism

    methods_prism.register(server_module)
    server_module._LONG_HANDLERS = server_module._LONG_HANDLERS | frozenset({"prism.execute"})
    return server_module


def _serve_port(argv: list[str]) -> int | None:
    """Port from a ``serve`` argv, for the lock metadata only; None when absent/malformed."""
    for index, value in enumerate(argv):
        candidate = None
        if value == "--port" and index + 1 < len(argv):
            candidate = argv[index + 1]
        elif value.startswith("--port="):
            candidate = value.split("=", 1)[1]
        if candidate is not None:
            try:
                return int(candidate)
            except ValueError:
                return None
    return None


def main() -> int:
    """Run Prism with an explicit, isolated Prism runtime home."""
    # Before anything can capture sys.stdout (the stdio JSON transport binds it
    # at import): one atomic line writer for the shared Core journal.
    from prism_cli.journal import install_journal_streams

    install_journal_streams()
    if len(sys.argv) > 1 and sys.argv[1] == "--version":
        from prism_cli import __version__

        print(f"Prism Agent v{__version__}")
        return 0
    if not os.environ.get("PRISM_HOME", "").strip():
        print("Prism requires PRISM_HOME; set it to a Prism-owned directory.", file=sys.stderr)
        return 2
    # Existing beta homes were seeded with the public openai-codex route; the beta bundle
    # does not enable that provider. Rewrite only that exact retired default.
    try:
        from prism_cli.config_migration import (
            TARGET_MODEL,
            TARGET_PROVIDER,
            enable_prism_chat_memory,
            migrate_legacy_model_route,
        )

        if migrate_legacy_model_route(Path(os.environ["PRISM_HOME"]) / "config.yaml"):
            print(
                "Prism Core: migrated stale model route openai-codex/gpt-6-luna "
                f"to {TARGET_PROVIDER}/{TARGET_MODEL}",
                file=sys.stderr,
                flush=True,
            )
        enable_prism_chat_memory(Path(os.environ["PRISM_HOME"]) / "config.yaml")
    except Exception as exc:  # noqa: BLE001 — a config migration must never block startup
        print(f"Prism Core: model-route migration skipped: {exc}", file=sys.stderr, flush=True)
    if len(sys.argv) > 1 and sys.argv[1] == "serve":
        # One Core per runtime home. A second app instance (or a re-entered restart)
        # must not open the same SQLite state / WebSocket port behind the first one.
        from prism_cli.runtime_singleton import CoreAlreadyRunning, install_core_guard

        try:
            lock_path = install_core_guard(os.environ["PRISM_HOME"], port=_serve_port(sys.argv))
        except CoreAlreadyRunning as exc:
            print(str(exc), file=sys.stderr)
            return 75
        except OSError as exc:
            print(f"Prism Core: cannot acquire the runtime lock: {exc}", file=sys.stderr)
            return 2
        print(f"Prism Core: runtime lock acquired: {lock_path}", file=sys.stderr, flush=True)
    # The packaged app ships no skill files; install the starter pack once so
    # the skill library is not silently empty (never overwrites user skills).
    try:
        from prism_cli.skills_seed import ensure_builtin_skills

        ensure_builtin_skills()
    except Exception:
        pass
    if len(sys.argv) > 1 and sys.argv[1] == "coder":
        return _run_coder(sys.argv[2:])
    if len(sys.argv) > 1 and sys.argv[1] == "documents":
        from prism_cli.documents import run

        try:
            return run(sys.argv[2:])
        except (ValueError, OSError, json.JSONDecodeError) as exc:
            print(str(exc), file=sys.stderr)
            return 2
    if len(sys.argv) > 1 and sys.argv[1] == "research":
        return _run_research(sys.argv[2:])
    if len(sys.argv) > 1 and sys.argv[1] == "automation":
        from prism_cli.automation import run

        try:
            return run(sys.argv[2:])
        except (ValueError, OSError, json.JSONDecodeError) as exc:
            print(str(exc), file=sys.stderr)
            return 2
    os.environ["PRISM_CLI"] = "1"
    if len(sys.argv) > 1 and sys.argv[1] == "serve":
        # Remove artifacts left by earlier builds before anything reads them: a stale
        # planned-stop marker or an abandoned lock must not influence this run.
        try:
            from prism_cli.startup_maintenance import cleanup_runtime_artifacts

            cleanup_runtime_artifacts(Path(os.environ["PRISM_HOME"]))
        except Exception as exc:  # noqa: BLE001 - maintenance must never block startup
            print(f"Prism Core: startup artifact cleanup skipped: {exc}", file=sys.stderr, flush=True)
        try:
            register_prism_gateway_handlers()
        except Exception as exc:
            print(
                f"Prism Gateway handler registration failed closed ({type(exc).__name__}).",
                file=sys.stderr,
            )
            return 78
        # Prism's launcher does not set HERMES_DESKTOP, so the shared `serve` backend
        # never starts its cron ticker.  Run (and supervise) one here.
        try:
            from prism_cli.cron_runtime import start_cron_runtime

            start_cron_runtime()
        except Exception as exc:  # noqa: BLE001 - cron failure must not block chat
            print(f"Prism Core: cron ticker failed to start: {exc}", file=sys.stderr, flush=True)

    from hermes_cli.main import main as hermes_compatible_main

    result = hermes_compatible_main()
    return int(result) if isinstance(result, int) else 0


if __name__ == "__main__":
    raise SystemExit(main())
