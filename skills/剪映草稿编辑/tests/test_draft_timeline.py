import importlib.util
import json
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location(
    "build_draft", ROOT / "scripts/jianying_draft.py"
)
draft = importlib.util.module_from_spec(spec)
spec.loader.exec_module(draft)
validate = draft.timeline.validate


@pytest.fixture
def plan():
    return json.loads((ROOT / "examples/plan.json").read_text(encoding="utf-8"))


def test_timeline(plan):
    assert validate(plan) == {
        "video": 2,
        "audio": 1,
        "text": 1,
        "duration": 4,
        "warnings": [],
    }
    plan["shots"][1]["timeline_start"] = 3
    assert validate(plan)["warnings"]


@pytest.mark.parametrize(
    "field,value",
    [
        ("speed", 0),
        ("duration", 0),
        ("source_in", -1),
        ("timeline_start", 1),
        ("speed", float("nan")),
        ("speed", True),
        ("original_audio_volume", -1),
        ("clip_settings", {"alpha": 2}),
        ("id", "A"),
    ],
)
def test_invalid_shots(plan, field, value):
    plan["shots"][1][field] = value
    with pytest.raises(ValueError):
        validate(plan)


def test_music_and_text_bounds(plan):
    plan["music"]["segments"][0]["fade_in"] = 4
    with pytest.raises(ValueError, match="配乐"):
        validate(plan)
    del plan["music"]
    plan["texts"][0]["duration"] = 4
    with pytest.raises(ValueError, match="字幕"):
        validate(plan)


def test_media_integrity(plan, tmp_path, monkeypatch):
    (tmp_path / "sample.mp4").write_bytes(b"test")
    (tmp_path / "tone.wav").write_bytes(b"tone")
    monkeypatch.setattr(
        draft,
        "probe_file",
        lambda p: {
            "streams": [
                {
                    "codec_type": "video" if p.suffix == ".mp4" else "audio",
                    "duration": "6",
                }
            ]
        },
    )
    frozen = draft.freeze(plan, tmp_path)
    draft.check_source_hashes(frozen)
    assert "source_sha256" not in plan["shots"][0]
    (tmp_path / "tone.wav").write_bytes(b"edited")
    with pytest.raises(ValueError, match="音乐"):
        draft.check_source_hashes(frozen)
    (tmp_path / "sample.mp4").write_bytes(b"new")
    with pytest.raises(ValueError, match="素材"):
        draft.check_source_hashes(frozen)


def test_silent_or_short_clip(plan, tmp_path, monkeypatch):
    (tmp_path / "sample.mp4").write_bytes(b"test")
    monkeypatch.setattr(
        draft,
        "probe_file",
        lambda p: {"streams": [{"codec_type": "video", "duration": "2"}]},
    )
    with pytest.raises(ValueError, match="超出素材"):
        draft.freeze(plan, tmp_path)
    plan["shots"][0]["original_audio_volume"] = 1
    with pytest.raises(ValueError, match="音轨"):
        draft.freeze(plan, tmp_path)


def test_track_readback(plan):
    expected = validate(plan)
    content = {
        "duration": 4_000_000,
        "tracks": [
            {"type": name, "segments": [{}] * expected[name]}
            for name in ("audio", "video", "text")
        ],
    }
    assert draft.verify_content(content, expected)["video"] == 2
    content["duration"] = 0
    with pytest.raises(ValueError, match="时长"):
        draft.verify_content(content, expected)
    content["tracks"].pop()
    with pytest.raises(ValueError, match="片段"):
        draft.verify_content(content, expected)
