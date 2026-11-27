"""Discovery surface for 0.1.6.7 media tools: registry, toolset, schema, tool_search."""

from __future__ import annotations

import json

import pytest

import tools.prism_image_tools  # noqa: F401  (registers image_edit)
import tools.prism_media_audio  # noqa: F401  (registers audio_edit)
import tools.prism_media_video  # noqa: F401  (registers video_edit)
from tools.registry import registry
from tools.tool_search_catalog import build_catalog, search_catalog
from toolsets import resolve_toolset

MEDIA_TOOLS = ["audio_edit", "video_edit"]


@pytest.fixture(scope="module")
def catalog():
    return build_catalog(registry.get_definitions(set(MEDIA_TOOLS)))


def definitions() -> dict[str, dict]:
    return {
        entry["function"]["name"]: entry["function"]
        for entry in registry.get_definitions(set(MEDIA_TOOLS))
    }


@pytest.mark.parametrize("name", MEDIA_TOOLS)
def test_tool_is_registered_in_the_media_toolset(name):
    entry = registry.get_entry(name)
    assert entry is not None, f"{name} is not registered"
    assert entry.toolset == "media"
    assert entry.schema["name"] == name
    assert entry.schema["description"]


def test_prism_media_resolves_to_both_editors():
    assert set(MEDIA_TOOLS) <= set(resolve_toolset("media"))


def test_prism_media_adds_image_editing_to_the_ffmpeg_tools():
    resolved = set(resolve_toolset("prism_media"))
    assert set(MEDIA_TOOLS) | {"image_edit", "image_upscale", "image_remove_background"} <= resolved


def test_schemas_are_valid_json_and_object_shaped():
    for name, function in definitions().items():
        parameters = function["parameters"]
        assert parameters["type"] == "object", name
        assert parameters["required"] == ["action"], name
        assert parameters.get("additionalProperties") is False, name
        assert parameters["properties"]["overwrite"]["default"] is False, name
        json.dumps(function)


def test_video_actions_cover_the_wave():
    actions = definitions()["video_edit"]["parameters"]["properties"]["action"]["enum"]
    assert set(actions) == {
        "trim", "concat", "speed", "crop", "rotate",
        "extract_audio", "gif", "text", "subtitles", "probe",
    }


def test_audio_actions_cover_the_wave():
    actions = definitions()["audio_edit"]["parameters"]["properties"]["action"]["enum"]
    assert set(actions) == {
        "trim", "concat", "volume", "normalize", "fade",
        "denoise", "convert", "extract", "probe",
    }


def test_overwrite_is_documented_as_a_confirmation_gate():
    for name in MEDIA_TOOLS:
        description = definitions()[name]["description"].lower()
        assert "overwrite=true" in description
        assert "confirmation" in description


@pytest.mark.parametrize(
    ("query", "expected"),
    [
        ("обрезать видео", "video_edit"),
        ("склеить видео", "video_edit"),
        ("ускорить видео", "video_edit"),
        ("кадрировать видео", "video_edit"),
        ("повернуть видео", "video_edit"),
        ("сделать гифку", "video_edit"),
        ("наложить текст на видео", "video_edit"),
        ("встроить субтитры", "video_edit"),
        ("обрезать аудио", "audio_edit"),
        ("склеить аудио", "audio_edit"),
        ("нормализовать громкость", "audio_edit"),
        ("убрать шум", "audio_edit"),
        ("конвертировать в mp3", "audio_edit"),
        ("затухание звука", "audio_edit"),
        ("громкость звука", "audio_edit"),
    ],
)
def test_russian_queries_reach_the_right_editor(catalog, query, expected):
    hits = [entry.name for entry in search_catalog(catalog, query, limit=5)]
    assert hits, f"query {query!r} returned nothing"
    assert hits[0] == expected, hits


@pytest.mark.parametrize(
    ("query", "expected"),
    [
        ("trim video", "video_edit"),
        ("concat video clips", "video_edit"),
        ("speed up video", "video_edit"),
        ("crop video", "video_edit"),
        ("rotate video", "video_edit"),
        ("video to gif", "video_edit"),
        ("text overlay", "video_edit"),
        ("subtitles", "video_edit"),
        ("trim audio", "audio_edit"),
        ("normalize audio", "audio_edit"),
        ("fade audio", "audio_edit"),
        ("denoise audio", "audio_edit"),
        ("convert audio to mp3", "audio_edit"),
    ],
)
def test_english_queries_reach_the_right_editor(catalog, query, expected):
    hits = [entry.name for entry in search_catalog(catalog, query, limit=5)]
    assert hits, f"query {query!r} returned nothing"
    assert hits[0] == expected, hits


def test_bridge_dispatch_finds_media_tools():
    from tools.tool_search import dispatch_tool_search

    result = json.loads(
        dispatch_tool_search(
            {"queries": ["обрезать видео", "убрать шум"], "limit": 3},
            current_tool_defs=registry.get_definitions(set(MEDIA_TOOLS)),
        )
    )
    assert result["total_available"] == len(MEDIA_TOOLS)
    assert [group["matches"][0] for group in result["results"]] == ["video_edit", "audio_edit"]
