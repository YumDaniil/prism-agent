"""ffmpeg binary selection for Prism's media tools.

The regressions covered here are the 0.1.7.7 live bug: PATH pointed at a
Homebrew ffmpeg without libass while the bundled build had it, so subtitle
burning refused to work.  These tests pin the order (bundled → PATH), the
libass probe and the user-facing error.
"""

from __future__ import annotations

import json
import stat

import pytest

from tools import prism_media_common as media
from tools.prism_media_common import MediaToolError

LIBASS_FILTERS = (
    "Filters:\n"
    " .. ass               V->V       Render ASS subtitles onto input video using the libass library.\n"
    " .. subtitles         V->V       Render text subtitles onto input video using the libass library.\n"
    " .. drawtext          V->V       Draw text on top of video frames.\n"
)
NO_LIBASS_FILTERS = (
    "Filters:\n"
    " .. drawtext          V->V       Draw text on top of video frames.\n"
)


def fake_ffmpeg(directory, *, libass: bool = True, runs: bool = True):
    """An executable stand-in that answers ``-filters`` like ffmpeg."""
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / "ffmpeg"
    filters = LIBASS_FILTERS if libass else NO_LIBASS_FILTERS
    script = "#!/bin/sh\n"
    if not runs:
        script += "exit 1\n"
    script += (
        'case " $* " in\n'
        '  *" -filters "*)\n'
        "    cat <<'PRISM_FILTERS'\n"
        f"{filters}"
        "PRISM_FILTERS\n"
        "    exit 0\n"
        "    ;;\n"
        "esac\n"
        "exit 0\n"
    )
    path.write_text(script, encoding="utf-8")
    path.chmod(path.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
    return path


@pytest.fixture(autouse=True)
def fresh_capability_cache(monkeypatch):
    monkeypatch.delenv("PRISM_FFMPEG", raising=False)
    media.clear_capability_cache()
    yield
    media.clear_capability_cache()


# ── discovery ───────────────────────────────────────────────────────────────


def test_bundled_candidates_read_versioned_tool_dirs_newest_first(tmp_path):
    root = tmp_path / "tools"
    old = fake_ffmpeg(root / "ffmpeg-8.0.0-darwin-arm64")
    new = fake_ffmpeg(root / "ffmpeg-9.0.1-darwin-arm64")

    candidates = media._bundled_candidates("ffmpeg", roots=[root], runtime_dirs=[])

    assert candidates == [str(new), str(old)]


def test_bundled_candidates_put_runtime_adjacent_build_first(tmp_path):
    runtime = tmp_path / "PrismRuntime"
    next_to_runtime = fake_ffmpeg(runtime / "bin")
    managed = fake_ffmpeg(tmp_path / "tools" / "ffmpeg-9.0.1-darwin-arm64")

    candidates = media._bundled_candidates(
        "ffmpeg", roots=[tmp_path / "tools"], runtime_dirs=[runtime]
    )

    assert candidates == [str(next_to_runtime), str(managed)]


def test_filter_parser_matches_real_ffmpeg_layout():
    text = (
        "Filters:\n"
        " .. ass               V->V       Render ASS subtitles.\n"
        " T.. subtitles        V->V       Render text subtitles.\n"
    )
    assert media._parse_filter_list(text) == frozenset({"ass", "subtitles"})


# ── ordering: bundled before PATH ───────────────────────────────────────────


def test_ffmpeg_path_prefers_bundled_over_path(monkeypatch, tmp_path):
    bundled = fake_ffmpeg(tmp_path / "bundled")
    on_path = fake_ffmpeg(tmp_path / "pathbin")
    monkeypatch.setattr(media, "_bundled_candidates", lambda name: [str(bundled)])
    monkeypatch.setattr(media, "_path_candidates", lambda name: [str(on_path)])
    monkeypatch.setenv("PATH", str(on_path.parent))

    assert media.ffmpeg_path() == str(bundled)


def test_ffmpeg_path_skips_a_bundled_binary_that_cannot_run(monkeypatch, tmp_path):
    broken = fake_ffmpeg(tmp_path / "bundled", runs=False)
    on_path = fake_ffmpeg(tmp_path / "pathbin")
    monkeypatch.setattr(media, "_bundled_candidates", lambda name: [str(broken)])
    monkeypatch.setenv("PATH", str(on_path.parent))

    assert media.ffmpeg_path() == str(on_path)


# ── libass selection for burn ───────────────────────────────────────────────


def test_burn_selection_prefers_bundled_build_with_libass(monkeypatch, tmp_path):
    bundled = fake_ffmpeg(tmp_path / "bundled", libass=True)
    on_path = fake_ffmpeg(tmp_path / "pathbin", libass=True)
    monkeypatch.setattr(media, "_bundled_candidates", lambda name: [str(bundled)])
    monkeypatch.setattr(media, "_path_candidates", lambda name: [str(on_path)])

    binary = media.ffmpeg_for_subtitles()

    assert binary.path == str(bundled)
    assert binary.has_libass is True


def test_burn_selection_falls_back_to_path_when_bundled_lacks_libass(monkeypatch, tmp_path):
    bundled = fake_ffmpeg(tmp_path / "bundled", libass=False)
    on_path = fake_ffmpeg(tmp_path / "pathbin", libass=True)
    monkeypatch.setattr(media, "_bundled_candidates", lambda name: [str(bundled)])
    monkeypatch.setattr(media, "_path_candidates", lambda name: [str(on_path)])

    binary = media.ffmpeg_for_subtitles()

    assert binary.path == str(on_path)
    assert binary.has_libass is True


def test_burn_selection_skips_broken_builds(monkeypatch, tmp_path):
    broken = fake_ffmpeg(tmp_path / "bundled", runs=False)
    working = fake_ffmpeg(tmp_path / "pathbin", libass=True)
    monkeypatch.setattr(media, "_bundled_candidates", lambda name: [str(broken)])
    monkeypatch.setattr(media, "_path_candidates", lambda name: [str(working)])

    assert media.ffmpeg_for_subtitles().path == str(working)


def test_no_libass_anywhere_returns_coded_error_with_hint(monkeypatch, tmp_path):
    bundled = fake_ffmpeg(tmp_path / "bundled", libass=False)
    on_path = fake_ffmpeg(tmp_path / "pathbin", libass=False)
    monkeypatch.setattr(media, "_bundled_candidates", lambda name: [str(bundled)])
    monkeypatch.setattr(media, "_path_candidates", lambda name: [str(on_path)])

    with pytest.raises(MediaToolError) as excinfo:
        media.ffmpeg_for_subtitles()

    error = excinfo.value
    assert error.code == "ffmpeg_missing_libass"
    message = str(error)
    assert "libass" in message
    assert "brew install ffmpeg" in message
    assert "PRISM_FFMPEG" in message
    assert error.params["ffmpeg_path"] == str(bundled)
    assert error.params["ffmpeg_has_libass"] is False


def test_libass_error_json_carries_ffmpeg_fields(monkeypatch, tmp_path):
    bundled = fake_ffmpeg(tmp_path / "bundled", libass=False)
    monkeypatch.setattr(media, "_bundled_candidates", lambda name: [str(bundled)])
    monkeypatch.setattr(media, "_path_candidates", lambda name: [])

    with pytest.raises(MediaToolError) as excinfo:
        media.ffmpeg_for_subtitles()

    payload = json.loads(media.error_from_exception(excinfo.value))
    assert payload["ok"] is False
    assert payload["code"] == "ffmpeg_missing_libass"
    assert payload["ffmpeg_path"] == str(bundled)
    assert payload["ffmpeg_has_libass"] is False
    assert "libass" in payload["error"]


def test_explicit_override_is_a_pin_even_without_libass(monkeypatch, tmp_path):
    override = fake_ffmpeg(tmp_path / "custom", libass=False)
    bundled = fake_ffmpeg(tmp_path / "bundled", libass=True)
    monkeypatch.setenv("PRISM_FFMPEG", str(override))
    monkeypatch.setattr(media, "_bundled_candidates", lambda name: [str(bundled)])

    assert media.ffmpeg_path() == str(override)
    with pytest.raises(MediaToolError) as excinfo:
        media.ffmpeg_for_subtitles()
    assert excinfo.value.code == "ffmpeg_missing_libass"


def test_ffmpeg_binary_reports_libass(monkeypatch, tmp_path):
    bundled = fake_ffmpeg(tmp_path / "bundled", libass=True)
    monkeypatch.setattr(media, "ffmpeg_path", lambda: str(bundled))

    binary = media.ffmpeg_binary()

    assert binary.path == str(bundled)
    assert binary.has_libass is True
