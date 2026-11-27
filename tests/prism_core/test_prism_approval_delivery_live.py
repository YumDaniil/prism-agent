"""Live approval-delivery test: real gateway, real WebSocket window, real tool call.

Nothing about the approval path is mocked here.  The test starts ``prism_cli.main
serve`` as a separate process, connects to its ``/api/ws`` endpoint as the
desktop window would, runs one real ``prism.execute`` turn, receives the
server->client ``approval`` request, answers it, and checks that the gated
``prism_terminal`` tool actually ran.

The only stand-in is the model endpoint: a local OpenAI-compatible server that
emits one ``prism_terminal`` tool call for the probe prompt.  The approval
publication, queue, transport, decoding and execution are the production ones,
which is exactly the seam that unit tests with a fake notify callback miss.

Run with::

    .venv/bin/python -m pytest -m integration \
        tests/prism_core/test_prism_approval_delivery_live.py -q
"""

from __future__ import annotations

import asyncio
import datetime
import json
import os
import socket
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

websockets = pytest.importorskip("websockets")

REPO_ROOT = Path(__file__).resolve().parents[2]
MARKER_PROMPT = "APPROVAL_DELIVERY_PROBE"
PROOF_PATH = Path("/tmp/prism-approval-delivery-proof.txt")
PROOF_CONTENT = "APPROVAL-DELIVERY-OK"


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


class _StubModelHandler(BaseHTTPRequestHandler):
    """OpenAI-compatible endpoint that asks for ``prism_terminal`` once."""

    protocol_version = "HTTP/1.1"
    tool_call_served = False

    def log_message(self, _fmt, *_args):  # keep pytest output clean
        pass

    def _json(self, payload: dict, status: int = 200) -> None:
        body = json.dumps(payload).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self) -> None:  # noqa: N802 - http.server API
        if self.path.rstrip("/").endswith("/models"):
            self._json({"object": "list", "data": [{"id": "stub-model", "object": "model"}]})
            return
        self._json({"error": "not found"}, 404)

    def do_POST(self) -> None:  # noqa: N802 - http.server API
        length = int(self.headers.get("Content-Length") or 0)
        payload = json.loads(self.rfile.read(length) or b"{}")
        texts = []
        for message in payload.get("messages") or []:
            content = message.get("content")
            if isinstance(content, str):
                texts.append(content)
            elif isinstance(content, list):
                texts.extend(str(part.get("text") or "") for part in content if isinstance(part, dict))
        tool_names = {
            str((tool.get("function") or {}).get("name") or "")
            for tool in payload.get("tools") or []
            if isinstance(tool, dict)
        }
        # The marker also appears in the auxiliary title-generation prompt; only
        # the main agent request advertises the terminal tool.
        wants_tool = MARKER_PROMPT in "\n".join(texts) and "prism_terminal" in tool_names
        serve_tool = wants_tool and not type(self).tool_call_served
        if serve_tool:
            type(self).tool_call_served = True
        arguments = json.dumps({"command": f"echo {PROOF_CONTENT} >> {PROOF_PATH}"})
        if not payload.get("stream"):
            choice = (
                {
                    "index": 0,
                    "message": {
                        "role": "assistant",
                        "content": None,
                        "tool_calls": [
                            {
                                "index": 0,
                                "id": "call_live_approval",
                                "type": "function",
                                "function": {"name": "prism_terminal", "arguments": arguments},
                            }
                        ],
                    },
                    "finish_reason": "tool_calls",
                }
                if serve_tool
                else {
                    "index": 0,
                    "message": {"role": "assistant", "content": "Approval probe finished."},
                    "finish_reason": "stop",
                }
            )
            self._json(
                {
                    "id": "chatcmpl-live-approval",
                    "object": "chat.completion",
                    "model": "stub-model",
                    "choices": [choice],
                    "usage": {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2},
                }
            )
            return

        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Cache-Control", "no-cache")
        self.send_header("Connection", "keep-alive")
        self.end_headers()
        if serve_tool:
            chunks = [
                {
                    "choices": [
                        {
                            "index": 0,
                            "delta": {
                                "role": "assistant",
                                "tool_calls": [
                                    {
                                        "index": 0,
                                        "id": "call_live_approval",
                                        "type": "function",
                                        "function": {"name": "prism_terminal", "arguments": ""},
                                    }
                                ],
                            },
                            "finish_reason": None,
                        }
                    ]
                },
                {
                    "choices": [
                        {
                            "index": 0,
                            "delta": {"tool_calls": [{"index": 0, "function": {"arguments": arguments}}]},
                            "finish_reason": None,
                        }
                    ]
                },
                {"choices": [{"index": 0, "delta": {}, "finish_reason": "tool_calls"}]},
            ]
        else:
            chunks = [
                {
                    "choices": [
                        {
                            "index": 0,
                            "delta": {"role": "assistant", "content": "Approval probe finished."},
                            "finish_reason": None,
                        }
                    ]
                },
                {"choices": [{"index": 0, "delta": {}, "finish_reason": "stop"}]},
            ]
        for chunk in chunks:
            frame = {
                "id": "chatcmpl-live-approval",
                "object": "chat.completion.chunk",
                "model": "stub-model",
                **chunk,
            }
            self.wfile.write(f"data: {json.dumps(frame)}\n\n".encode())
            self.wfile.flush()
        self.wfile.write(b"data: [DONE]\n\n")
        self.wfile.flush()


class _WindowClient:
    """Just enough of the desktop protocol to act as Prism's window."""

    def __init__(self, url: str) -> None:
        self.url = url
        self.ws = None
        self.next_id = 1
        self.inbox: list[dict] = []
        self.pump: asyncio.Task | None = None

    async def connect(self) -> dict:
        self.ws = await websockets.connect(self.url, subprotocols=["jsonrpc"], max_size=16 * 1024 * 1024)
        ready = json.loads(await self.ws.recv())
        assert ready["method"] == "event" and ready["params"]["type"] == "gateway.ready"
        self.pump = asyncio.create_task(self._pump())
        return ready

    async def _pump(self) -> None:
        async for raw in self.ws:
            self.inbox.append(json.loads(raw))

    async def rpc(self, method: str, params: dict | None = None, timeout: float = 240) -> dict:
        request_id = self.next_id
        self.next_id += 1
        await self.ws.send(
            json.dumps({"jsonrpc": "2.0", "id": request_id, "method": method, "params": params or {}})
        )
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            for index, frame in enumerate(self.inbox):
                if frame.get("id") == request_id and "method" not in frame:
                    self.inbox.pop(index)
                    return frame
            await asyncio.sleep(0.02)
        raise TimeoutError(f"{method} did not answer in {timeout}s")

    async def wait_server_request(self, method: str, timeout: float = 120) -> dict:
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            for index, frame in enumerate(self.inbox):
                if frame.get("method") == method and isinstance(frame.get("id"), str):
                    self.inbox.pop(index)
                    return frame
            await asyncio.sleep(0.05)
        raise TimeoutError(f"no {method} server request within {timeout}s")

    async def respond(self, frame: dict, result: dict) -> None:
        await self.ws.send(json.dumps({"jsonrpc": "2.0", "id": frame["id"], "result": result}))

    async def close(self) -> None:
        if self.pump is not None:
            self.pump.cancel()
        if self.ws is not None:
            await self.ws.close()


def _wait_for_backend(port: int, process: subprocess.Popen, timeout: float = 90) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if process.poll() is not None:
            raise RuntimeError(f"Prism Core exited early with {process.returncode}")
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
            sock.settimeout(0.5)
            if sock.connect_ex(("127.0.0.1", port)) == 0:
                return
        time.sleep(0.25)
    raise TimeoutError("Prism Core did not listen in time")


@pytest.mark.integration
def test_live_gateway_publishes_a_real_approval_frame_and_runs_the_tool(tmp_path):
    if PROOF_PATH.exists():
        PROOF_PATH.unlink()
    _StubModelHandler.tool_call_served = False

    stub = ThreadingHTTPServer(("127.0.0.1", _free_port()), _StubModelHandler)
    stub_thread = threading.Thread(target=stub.serve_forever, daemon=True)
    stub_thread.start()

    core_port = _free_port()
    home = tmp_path / "runtime-home"
    home.mkdir()
    (home / "config.yaml").write_text(
        "model:\n"
        "  provider: custom\n"
        "  default: stub-model\n"
        f"  base_url: http://127.0.0.1:{stub.server_port}/v1\n"
        "  api_mode: chat_completions\n"
        "tools:\n"
        "  approval_mode: manual\n",
        encoding="utf-8",
    )
    token = "approval-delivery-token"
    environment = {
        key: value
        for key, value in os.environ.items()
        if key not in {"PYTHONPATH", "PRISM_HOME", "HERMES_HOME", "PRISM_PARENT_PID"}
    }
    environment.update(
        {
            "PRISM_HOME": str(home),
            "HERMES_HOME": str(home),
            "PYTHONPATH": str(REPO_ROOT),
            "PYTHONNOUSERSITE": "1",
            "PRISM_CLI": "1",
            "HERMES_DASHBOARD_SESSION_TOKEN": token,
            "OPENAI_API_KEY": "test-key",
            "OPENAI_BASE_URL": f"http://127.0.0.1:{stub.server_port}/v1",
        }
    )
    process = subprocess.Popen(
        [
            sys.executable,
            "-m",
            "prism_cli.main",
            "serve",
            "--host",
            "127.0.0.1",
            "--port",
            str(core_port),
            "--skip-build",
            "--isolated",
        ],
        cwd=str(REPO_ROOT),
        env=environment,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        start_new_session=True,
    )

    async def scenario() -> dict:
        client = _WindowClient(f"ws://127.0.0.1:{core_port}/api/ws?token={token}")
        deadline = time.monotonic() + 60
        while True:
            try:
                await client.connect()
                break
            except Exception:
                if time.monotonic() >= deadline:
                    raise
                await asyncio.sleep(0.25)
        try:
            created = await client.rpc("session.create", {"title": "approval-live"})
            runtime_id = created["result"]["session_id"]
            stored_id = created["result"]["stored_session_id"]
            execution = asyncio.create_task(
                client.rpc(
                    "prism.execute",
                    {
                        "mode_id": "universal",
                        "input": MARKER_PROMPT,
                        "session_id": stored_id,
                        "runtime_session_id": runtime_id,
                        "execution_id": "exec-approval-live",
                        "capabilities": [],
                        "workspace": {},
                    },
                )
            )
            frame = await client.wait_server_request("approval", timeout=120)
            assert frame["params"]["session_id"] == runtime_id
            assert frame["params"]["tool_name"] == "prism_terminal"
            assert frame["params"]["request_id"]
            assert frame["params"]["choices"] == ["once", "deny"]
            assert PROOF_PATH.exists() is False, "the gated command must not run before the decision"
            await client.respond(frame, {"choice": "once"})
            result = await execution
            return {"frame": frame, "result": result, "runtime_id": runtime_id}
        finally:
            await client.close()

    try:
        _wait_for_backend(core_port, process)
        outcome = asyncio.run(scenario())
    finally:
        try:
            os.killpg(process.pid, 15)
        except ProcessLookupError:
            pass
        try:
            process.wait(timeout=20)
        except subprocess.TimeoutExpired:
            os.killpg(process.pid, 9)
        stub.shutdown()
        stub.server_close()

    assert outcome["result"]["result"]["status"] == "success"
    assert PROOF_PATH.exists(), "the approved command did not run"
    assert PROOF_CONTENT in PROOF_PATH.read_text(encoding="utf-8")
    print(
        "APPROVAL_DELIVERY_EVIDENCE "
        + json.dumps(
            {
                "at": datetime.datetime.now(datetime.timezone(datetime.timedelta(hours=3))).isoformat(timespec="seconds"),
                "server_request_id": outcome["frame"]["id"],
                "runtime_session_id": outcome["runtime_id"],
                "request_id": outcome["frame"]["params"]["request_id"],
                "method": outcome["frame"]["method"],
                "choices": outcome["frame"]["params"]["choices"],
                "responded": {"choice": "once"},
                "status": outcome["result"]["result"]["status"],
                "proof": PROOF_PATH.read_text(encoding="utf-8").strip(),
            },
            ensure_ascii=False,
        ),
        flush=True,
    )
