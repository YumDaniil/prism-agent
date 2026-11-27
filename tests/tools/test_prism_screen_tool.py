"""Prism screenshot_capture: approval, TCC denial, argv shape and dimensions."""

from __future__ import annotations

import json
import struct
import subprocess
import zlib
from pathlib import Path

import pytest

from tools import prism_screen_tool as screen
from tools.prism_workspace import clear_workspace_scope, register_workspace_scope


def payload(result: str) -> dict:
    value = json.loads(result)
    assert isinstance(value, dict)
    return value


def screenshots(root: Path) -> list[Path]:
    """Only the files this tool could have written (the test home may hold others)."""
    return [path for path in root.iterdir() if path.name.startswith("screenshot-")]


def png_bytes(width: int = 64, height: int = 32) -> bytes:
    raw = b"".join(b"\x00" + b"\x00" * width * 3 for _ in range(height))

    def chunk(kind: bytes, data: bytes) -> bytes:
        return (
            struct.pack(">I", len(data))
            + kind
            + data
            + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF)
        )

    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0))
        + chunk(b"IDAT", zlib.compress(raw))
        + chunk(b"IEND", b"")
    )


def jpeg_bytes(width: int = 30, height: int = 20) -> bytes:
    """A minimal JPEG header with an SOF0 frame (enough for the dimension parser)."""
    sof = b"\x08" + struct.pack(">HH", height, width) + b"\x03" + b"\x01\x11\x00" * 3
    return (
        b"\xff\xd8" + b"\xff\xc0" + struct.pack(">H", len(sof) + 2) + sof + b"\xff\xd9"
    )


@pytest.fixture
def workspace(tmp_path):
    register_workspace_scope("screen-test", tmp_path)
    try:
        yield tmp_path
    finally:
        clear_workspace_scope("screen-test")


@pytest.fixture
def capture(monkeypatch, workspace):
    """Permission granted, approval accepted, a fake screencapture writing a PNG."""
    calls: list[list[str]] = []

    monkeypatch.setattr(screen, "screen_recording_allowed", lambda: True)
    monkeypatch.setattr(screen, "_request_approval", lambda args, description: None)
    monkeypatch.setattr(screen, "_capture_binary", lambda: "/usr/sbin/screencapture")

    def run(arguments, timeout):
        calls.append(arguments)
        Path(arguments[-1]).write_bytes(png_bytes())
        return subprocess.CompletedProcess(arguments, 0, "", "")

    monkeypatch.setattr(screen, "_run_capture", run)
    return calls


class TestSuccessfulCapture:
    def test_screen_capture_returns_absolute_path_and_dimensions(
        self, capture, workspace
    ):
        result = payload(screen.screenshot_capture_tool(task_id="screen-test"))

        assert result["ok"] is True
        assert result["captured"] is True
        assert result["mode"] == "screen"
        assert result["format"] == "png"
        assert result["width"] == 64
        assert result["height"] == 32
        assert result["bytes"] > 0
        target = Path(result["path"])
        assert target.is_absolute()
        assert target.parent == workspace.resolve()
        assert target.exists()
        assert target.read_bytes().startswith(b"\x89PNG")

    def test_no_temporary_file_is_left_behind(self, capture, workspace):
        payload(screen.screenshot_capture_tool(task_id="screen-test"))

        assert [
            path.name for path in workspace.iterdir() if path.name.startswith(".")
        ] == []

    def test_temporary_file_is_not_hidden(self, capture):
        """screencapture refuses to write dot-files; the temp name must not be one."""
        payload(screen.screenshot_capture_tool(task_id="screen-test"))

        temporary = Path(capture[0][-1])
        assert not temporary.name.startswith(".")
        assert ".prism-tmp-" in temporary.name
        assert not temporary.exists()

    def test_custom_path_and_overwrite(self, capture, workspace):
        first = payload(
            screen.screenshot_capture_tool(
                path=str(workspace / "shot.png"), task_id="screen-test"
            )
        )
        assert first["path"].endswith("/shot.png")

        again = payload(
            screen.screenshot_capture_tool(
                path=str(workspace / "shot.png"), overwrite=True, task_id="screen-test"
            )
        )
        assert again["ok"] is True

    def test_directory_path_gets_a_generated_name(self, capture, workspace):
        result = payload(
            screen.screenshot_capture_tool(path=str(workspace) + "/", task_id="screen-test")
        )

        assert result["ok"] is True
        target = Path(result["path"])
        assert target.parent == workspace.resolve()
        assert target.name.startswith("screenshot-") and target.suffix == ".png"

    def test_jpeg_format_uses_jpg_and_returns_dimensions(self, monkeypatch, capture):
        def run(arguments, timeout):
            capture.append(arguments)
            Path(arguments[-1]).write_bytes(jpeg_bytes())
            return subprocess.CompletedProcess(arguments, 0, "", "")

        monkeypatch.setattr(screen, "_run_capture", run)
        result = payload(
            screen.screenshot_capture_tool(format="jpeg", task_id="screen-test")
        )

        assert result["format"] == "jpeg"
        assert result["width"] == 30
        assert result["height"] == 20
        assert result["path"].endswith(".jpg")
        assert "-t" in capture[0] and "jpg" in capture[0]

    def test_window_capture_targets_the_window_id(self, capture):
        result = payload(
            screen.screenshot_capture_tool(
                mode="window", window_id=4242, shadow=False, task_id="screen-test"
            )
        )

        argv = capture[0]
        assert "-l4242" in argv
        assert "-o" in argv
        assert "-w" not in argv
        assert result["window_id"] == 4242

    def test_display_selection_passes_dash_d(self, capture):
        result = payload(
            screen.screenshot_capture_tool(display=2, task_id="screen-test")
        )

        assert "-D2" in capture[0]
        assert result["display"] == 2


class TestPermissionAndApproval:
    def test_missing_screen_recording_permission_requests_and_opens_settings(
        self, monkeypatch, workspace
    ):
        called: list[str] = []
        monkeypatch.setattr(screen, "screen_recording_allowed", lambda: False)
        monkeypatch.setattr(
            screen,
            "request_screen_recording_access",
            lambda: called.append("request") or False,
        )
        monkeypatch.setattr(
            screen,
            "open_screen_recording_settings",
            lambda: called.append("settings") or True,
        )
        monkeypatch.setattr(
            screen, "_capture_binary", lambda: "/usr/sbin/screencapture"
        )
        monkeypatch.setattr(
            screen, "_run_capture", lambda *a, **k: called.append("capture")
        )
        monkeypatch.setattr(
            screen, "_request_approval", lambda *a, **k: called.append("approval")
        )

        result = payload(screen.screenshot_capture_tool(task_id="screen-test"))

        assert result["ok"] is False
        assert result["code"] == "screen_permission_denied"
        assert result["permission_requested"] is True
        assert result["permission_granted"] is False
        assert result["settings_opened"] is True
        assert result["restart_required"] is True
        assert "Запись экрана" in result["error"]
        assert "Системные настройки" in result["error"]
        assert "перезапустите" in result["error"]
        assert called == ["request", "settings"]
        assert screenshots(workspace) == []

    def test_retry_after_permission_is_granted_succeeds(
        self, monkeypatch, workspace
    ):
        state = {"allowed": False, "requested": 0}

        def request():
            state["requested"] += 1
            return False

        def capture(arguments, timeout):
            Path(arguments[-1]).write_bytes(png_bytes())
            return subprocess.CompletedProcess(arguments, 0, "", "")

        monkeypatch.setattr(screen, "screen_recording_allowed", lambda: state["allowed"])
        monkeypatch.setattr(screen, "request_screen_recording_access", request)
        monkeypatch.setattr(screen, "open_screen_recording_settings", lambda: True)
        monkeypatch.setattr(
            screen, "_capture_binary", lambda: "/usr/sbin/screencapture"
        )
        monkeypatch.setattr(screen, "_request_approval", lambda *a, **k: None)
        monkeypatch.setattr(screen, "_run_capture", capture)

        first = payload(screen.screenshot_capture_tool(task_id="screen-test"))
        assert first["code"] == "screen_permission_denied"
        assert state["requested"] == 1

        state["allowed"] = True
        second = payload(screen.screenshot_capture_tool(task_id="screen-test"))

        assert second["ok"] is True
        assert second["width"] == 64
        assert Path(second["path"]).is_absolute()
        assert Path(second["path"]).exists()
        # A granted retry must not raise the prompt again.
        assert state["requested"] == 1

    def test_permission_error_still_returns_instruction_without_native_prompt(
        self, monkeypatch, workspace
    ):
        def unavailable():
            raise OSError("CoreGraphics unavailable")

        monkeypatch.setattr(screen, "screen_recording_allowed", lambda: False)
        monkeypatch.setattr(screen, "request_screen_recording_access", unavailable)
        monkeypatch.setattr(screen, "open_screen_recording_settings", lambda: False)
        monkeypatch.setattr(
            screen, "_capture_binary", lambda: "/usr/sbin/screencapture"
        )

        result = payload(screen.screenshot_capture_tool(task_id="screen-test"))

        assert result["code"] == "screen_permission_denied"
        assert result["permission_requested"] is False
        assert result["settings_opened"] is False
        assert result["restart_required"] is True
        assert "перезапустите" in result["error"]

    def test_request_screen_recording_access_calls_cgrequest(self, monkeypatch):
        class FakeFunction:
            restype = None
            argtypes = None

            def __init__(self):
                self.calls = 0

            def __call__(self):
                self.calls += 1
                return False

        class FakeCoreGraphics:
            CGRequestScreenCaptureAccess = FakeFunction()

        core_graphics = FakeCoreGraphics()
        monkeypatch.setattr(screen, "_core_graphics", lambda: core_graphics)

        assert screen.request_screen_recording_access() is False
        assert core_graphics.CGRequestScreenCaptureAccess.calls == 1
        assert core_graphics.CGRequestScreenCaptureAccess.argtypes == []
        assert core_graphics.CGRequestScreenCaptureAccess.restype is not None

    @pytest.mark.macos_only
    def test_open_screen_recording_settings_uses_the_exact_pane(self, monkeypatch):
        seen: list[list[str]] = []

        def run(argv, **kwargs):
            seen.append(list(argv))
            return subprocess.CompletedProcess(argv, 0, "", "")

        monkeypatch.setattr(screen.subprocess, "run", run)

        assert screen.open_screen_recording_settings() is True
        assert seen == [["open", screen.SCREEN_SETTINGS_URL]]
        assert "Privacy_ScreenCapture" in screen.SCREEN_SETTINGS_URL

    @pytest.mark.macos_only
    def test_open_screen_recording_settings_never_raises(self, monkeypatch):
        def boom(*_args, **_kwargs):
            raise OSError("open is missing")

        monkeypatch.setattr(screen.subprocess, "run", boom)

        assert screen.open_screen_recording_settings() is False

    def test_denied_approval_prevents_capture(self, monkeypatch, workspace):
        called: list[int] = []
        monkeypatch.setattr(screen, "screen_recording_allowed", lambda: True)
        monkeypatch.setattr(
            screen, "_capture_binary", lambda: "/usr/sbin/screencapture"
        )
        monkeypatch.setattr(screen, "_run_capture", lambda *a, **k: called.append(1))
        monkeypatch.setattr(
            screen,
            "_request_approval",
            lambda *a, **k: "Пользователь запретил действие",
        )

        result = payload(screen.screenshot_capture_tool(task_id="screen-test"))

        assert result["code"] == "approval_denied"
        assert "запретил" in result["error"].lower()
        assert called == []
        assert screenshots(workspace) == []

    @pytest.mark.parametrize(
        "blocked,code",
        [
            ("Пользователь не ответил вовремя", "approval_timeout"),
            ("Подтверждение не доставлено: окно закрыто", "approval_not_delivered"),
            (
                "BLOCKED: this action requires an active Prism session",
                "approval_wrong_surface",
            ),
        ],
    )
    def test_approval_failures_are_coded(self, monkeypatch, workspace, blocked, code):
        monkeypatch.setattr(screen, "screen_recording_allowed", lambda: True)
        monkeypatch.setattr(
            screen, "_capture_binary", lambda: "/usr/sbin/screencapture"
        )
        monkeypatch.setattr(screen, "_request_approval", lambda *a, **k: blocked)

        result = payload(screen.screenshot_capture_tool(task_id="screen-test"))

        assert result["code"] == code
        assert screenshots(workspace) == []


class TestErrors:
    def test_existing_file_without_overwrite(self, capture, workspace):
        target = workspace / "existing.png"
        target.write_bytes(png_bytes())
        before = target.read_bytes()

        result = payload(
            screen.screenshot_capture_tool(path=str(target), task_id="screen-test")
        )

        assert result["code"] == "output_exists"
        assert target.read_bytes() == before
        assert capture == []

    def test_parent_missing(self, capture, workspace):
        result = payload(
            screen.screenshot_capture_tool(
                path=str(workspace / "missing" / "shot.png"), task_id="screen-test"
            )
        )

        assert result["code"] == "parent_missing"
        assert capture == []

    def test_format_mismatch(self, capture, workspace):
        result = payload(
            screen.screenshot_capture_tool(
                path=str(workspace / "shot.jpg"), format="png", task_id="screen-test"
            )
        )

        assert result["code"] == "format_mismatch"
        assert capture == []

    def test_outside_workspace_is_denied(self, monkeypatch, tmp_path):
        inside = tmp_path / "inside"
        inside.mkdir()
        outside = tmp_path / "outside"
        outside.mkdir()
        register_workspace_scope("screen-outside", inside)
        try:
            monkeypatch.setattr(screen, "screen_recording_allowed", lambda: True)
            monkeypatch.setattr(
                screen, "_capture_binary", lambda: "/usr/sbin/screencapture"
            )
            monkeypatch.setattr(screen, "_request_approval", lambda *a, **k: None)
            result = payload(
                screen.screenshot_capture_tool(
                    path=str(outside / "shot.png"), task_id="screen-outside"
                )
            )
        finally:
            clear_workspace_scope("screen-outside")

        assert result["code"] == "path_outside_workspace"

    def test_nonzero_exit_with_permission_wording(self, monkeypatch, workspace):
        monkeypatch.setattr(screen, "screen_recording_allowed", lambda: True)
        monkeypatch.setattr(
            screen, "_capture_binary", lambda: "/usr/sbin/screencapture"
        )
        monkeypatch.setattr(screen, "_request_approval", lambda *a, **k: None)
        monkeypatch.setattr(
            screen,
            "_run_capture",
            lambda args, timeout: subprocess.CompletedProcess(
                args, 1, "", "screencapture: not authorized to capture screen"
            ),
        )

        result = payload(screen.screenshot_capture_tool(task_id="screen-test"))

        assert result["code"] == "screen_permission_denied"
        assert result["restart_required"] is True
        # The preflight said "allowed", so this path must not claim that a
        # system prompt was just shown or that Settings was opened.
        assert "Системный запрос показан" not in result["error"]
        assert "перезапустите" in result["error"]

    def test_nonzero_exit_is_capture_failed(self, monkeypatch, workspace):
        monkeypatch.setattr(screen, "screen_recording_allowed", lambda: True)
        monkeypatch.setattr(
            screen, "_capture_binary", lambda: "/usr/sbin/screencapture"
        )
        monkeypatch.setattr(screen, "_request_approval", lambda *a, **k: None)
        monkeypatch.setattr(
            screen,
            "_run_capture",
            lambda args, timeout: subprocess.CompletedProcess(
                args, 1, "", "display is asleep"
            ),
        )

        result = payload(screen.screenshot_capture_tool(task_id="screen-test"))

        assert result["code"] == "capture_failed"
        assert "display is asleep" in result["error"]

    def test_empty_output_is_not_a_success(self, monkeypatch, workspace):
        monkeypatch.setattr(screen, "screen_recording_allowed", lambda: True)
        monkeypatch.setattr(
            screen, "_capture_binary", lambda: "/usr/sbin/screencapture"
        )
        monkeypatch.setattr(screen, "_request_approval", lambda *a, **k: None)
        monkeypatch.setattr(
            screen,
            "_run_capture",
            lambda args, timeout: subprocess.CompletedProcess(args, 0, "", ""),
        )

        result = payload(screen.screenshot_capture_tool(task_id="screen-test"))

        assert result["code"] == "capture_empty"

    def test_missing_screencapture_binary(self, monkeypatch, workspace):
        monkeypatch.setattr(screen, "_capture_binary", lambda: None)

        result = payload(screen.screenshot_capture_tool(task_id="screen-test"))

        assert result["code"] == "screencapture_unavailable"

    def test_non_macos_platform(self, monkeypatch, workspace):
        monkeypatch.setattr(screen.sys, "platform", "linux")
        monkeypatch.setattr(screen, "_capture_binary", lambda: None)

        result = payload(screen.screenshot_capture_tool(task_id="screen-test"))

        assert result["code"] == "platform_unsupported"

    @pytest.mark.parametrize(
        "kwargs,code",
        [
            ({"mode": "video"}, "mode_invalid"),
            ({"format": "gif"}, "format_invalid"),
            ({"window_id": 0}, "window_id_invalid"),
            ({"display": 0}, "display_invalid"),
        ],
    )
    def test_argument_errors(self, capture, kwargs, code):
        result = payload(
            screen.screenshot_capture_tool(task_id="screen-test", **kwargs)
        )

        assert result["code"] == code
        assert capture == []

    def test_window_with_display_is_rejected(self, capture):
        result = payload(
            screen.screenshot_capture_tool(
                mode="window", display=1, task_id="screen-test"
            )
        )

        assert result["code"] == "display_invalid"


def test_dimension_parsers_read_real_headers():
    assert screen.png_dimensions(png_bytes(101, 55)) == (101, 55)
    assert screen.jpeg_dimensions(jpeg_bytes(33, 44)) == (33, 44)
    assert screen.png_dimensions(b"not a png") is None
    assert screen.jpeg_dimensions(b"not a jpeg") is None


def test_registry_dispatch_uses_the_prism_handler(capture):
    from tools.registry import registry

    result = payload(registry.dispatch("screenshot_capture", {}, task_id="screen-test"))

    assert result["ok"] is True
    assert result["width"] == 64


def test_real_subprocess_path_reports_an_empty_capture(monkeypatch, workspace):
    """Exercise _run_capture itself with a real executable, not a Python stub."""
    monkeypatch.setattr(screen, "screen_recording_allowed", lambda: True)
    monkeypatch.setattr(screen, "_request_approval", lambda *a, **k: None)
    monkeypatch.setattr(screen, "_capture_binary", lambda: "/usr/bin/true")

    result = payload(screen.screenshot_capture_tool(task_id="screen-test"))

    assert result["code"] == "capture_empty"
    assert screenshots(workspace) == []
