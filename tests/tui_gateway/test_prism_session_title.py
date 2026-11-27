"""Stored-session title RPC tests; edits must not resume a live agent."""

from contextlib import nullcontext
from typing import Any, Callable, cast


def test_prism_session_title_updates_and_reads_a_stored_session_without_resume(monkeypatch):
    from prism_cli.main import register_prism_gateway_handlers
    from tui_gateway import server

    class SessionStore:
        def __init__(self):
            self.rows = {"stored-1": "Old title"}
            self.writes = []

        def get_session(self, session_id):
            title = self.rows.get(session_id)
            return {"title": title} if title is not None else None

        def get_session_title(self, session_id):
            return self.rows.get(session_id)

        def set_session_title(self, session_id, title):
            if session_id not in self.rows:
                return False
            self.rows[session_id] = title
            self.writes.append((session_id, title))
            return True

    store = SessionStore()
    monkeypatch.setattr(server, "_profile_db", lambda _params, writer=False: nullcontext(store))
    register_prism_gateway_handlers(server)
    handler = cast(Callable[[int, dict[str, Any]], dict[str, Any]], server._methods.get("prism.session.title"))

    assert callable(handler), "Prism must register stored-session title updates"
    updated = handler(1, {"session_id": "stored-1", "title": "  New title  "})
    read_back = handler(2, {"session_id": "stored-1"})

    assert "error" not in updated
    assert updated["result"] == {"title": "New title", "session_key": "stored-1"}
    assert read_back["result"] == {"title": "New title", "session_key": "stored-1"}
    assert store.writes == [("stored-1", "New title")]


def test_prism_session_title_treats_explicit_null_as_read(monkeypatch):
    from prism_cli.main import register_prism_gateway_handlers
    from tui_gateway import server

    class SessionStore:
        def __init__(self):
            self.rows = {"stored-1": "Existing title"}
            self.writes = []

        def get_session(self, session_id):
            title = self.rows.get(session_id)
            return {"title": title} if title is not None else None

        def get_session_title(self, session_id):
            return self.rows.get(session_id)

        def set_session_title(self, session_id, title):
            self.rows[session_id] = title
            self.writes.append((session_id, title))
            return True

    store = SessionStore()
    writer_flags = []

    def profile_db(_params, writer=False):
        writer_flags.append(writer)
        return nullcontext(store)

    monkeypatch.setattr(server, "_profile_db", profile_db)
    register_prism_gateway_handlers(server)
    handler = cast(Callable[[int, dict[str, Any]], dict[str, Any]], server._methods.get("prism.session.title"))

    assert callable(handler), "Prism must register stored-session title reads"
    response = handler(3, {"session_id": "stored-1", "title": None})

    assert "error" not in response
    assert response["result"] == {"title": "Existing title", "session_key": "stored-1"}
    assert store.writes == []
    assert writer_flags == [False]


def test_prism_session_title_rejects_unknown_stored_session(monkeypatch):
    from prism_cli.main import register_prism_gateway_handlers
    from tui_gateway import server

    class EmptyStore:
        def get_session(self, _session_id):
            return None

    monkeypatch.setattr(server, "_profile_db", lambda _params, writer=False: nullcontext(EmptyStore()))
    register_prism_gateway_handlers(server)
    handler = cast(Callable[[int, dict[str, Any]], dict[str, Any]], server._methods.get("prism.session.title"))

    assert callable(handler)
    response = handler(2, {"session_id": "missing"})

    assert response["error"]["code"] == 4002
