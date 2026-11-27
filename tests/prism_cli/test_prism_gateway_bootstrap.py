from types import ModuleType, SimpleNamespace
import sys

import prism_cli.main as prism_main


def _gateway_server():
    server = SimpleNamespace(_methods={}, _LONG_HANDLERS=frozenset())

    def register_method(name, handler):
        server._methods[name] = handler

    server.register_method = register_method
    server._ok = lambda rid, result: {"jsonrpc": "2.0", "id": rid, "result": result}
    server._err = lambda rid, code, message: {
        "jsonrpc": "2.0", "id": rid, "error": {"code": code, "message": message}
    }
    server._profile_scoped = lambda handler: handler
    return server


def test_prism_bootstrap_registers_handlers_and_dispatches_capabilities():
    server = _gateway_server()

    registered = prism_main.register_prism_gateway_handlers(server)

    assert registered is server
    assert "prism.capabilities.list" in server._methods
    assert "prism.execute" in server._methods
    assert "prism.execute" in server._LONG_HANDLERS
    response = server._methods["prism.capabilities.list"]("test-id", {})
    assert response["result"]["modes"]


def test_prism_serve_registers_handlers_before_starting_gateway(monkeypatch, tmp_path):
    calls = []
    entrypoint = ModuleType("hermes_cli.main")
    setattr(entrypoint, "main", lambda: calls.append("gateway") or 0)
    monkeypatch.setitem(sys.modules, "hermes_cli.main", entrypoint)
    monkeypatch.setenv("PRISM_HOME", str(tmp_path / "runtime"))
    monkeypatch.setattr(
        prism_main,
        "register_prism_gateway_handlers",
        lambda: calls.append("handlers"),
    )
    monkeypatch.setattr(
        "prism_cli.startup_maintenance.cleanup_runtime_artifacts",
        lambda _home: calls.append("cleanup") or {},
    )
    monkeypatch.setattr(
        "prism_cli.cron_runtime.start_cron_runtime",
        lambda: calls.append("cron"),
    )
    monkeypatch.setattr(sys, "argv", ["prism", "serve", "--port", "9119"])

    assert prism_main.main() == 0
    assert calls == ["cleanup", "handlers", "cron", "gateway"]


def test_prism_non_serve_command_does_not_load_prism_gateway(monkeypatch, tmp_path):
    calls = []
    entrypoint = ModuleType("hermes_cli.main")
    setattr(entrypoint, "main", lambda: calls.append("gateway") or 0)
    monkeypatch.setitem(sys.modules, "hermes_cli.main", entrypoint)
    monkeypatch.setenv("PRISM_HOME", str(tmp_path / "runtime"))
    monkeypatch.setattr(
        prism_main,
        "register_prism_gateway_handlers",
        lambda: calls.append("handlers"),
    )
    monkeypatch.setattr(sys, "argv", ["prism", "doctor"])

    assert prism_main.main() == 0
    assert calls == ["gateway"]
