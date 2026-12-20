import json
import runpy
from pathlib import Path

import pytest

BASE = Path(__file__).resolve().parents[1]

api = runpy.run_path(str(BASE / "scripts/media.py"))
preview = api["preview"]
plan = BASE / "examples/plan.json"


def test_plan():
    result = preview(plan)
    assert result["part_frames"] == [24, 18, 18]
    assert result["frames"] == 60
    assert "verified_seconds" not in result


def test_real_render_and_insert(tmp_path):
    out = tmp_path / "成片.mp4"
    result = preview(plan, out)
    assert out.stat().st_size > 0 and result["verified_seconds"] == pytest.approx(
        2, abs=0.002
    )
    with pytest.raises(ValueError, match="全新"):
        preview(plan, out)
    doc = {
        "aspect": "9:16",
        "shots": [
            {
                "id": "extract",
                "method": "live",
                "in_ms": 100,
                "duration_ms": 500,
                "files": [out.name],
            }
        ],
    }
    source = tmp_path / "extract.json"
    source.write_text(json.dumps(doc), encoding="utf-8")
    extract = tmp_path / "cut.mp4"
    assert preview(source, extract)["verified_seconds"] == pytest.approx(0.5, abs=0.002)
    doc["shots"][0]["duration_ms"] = 3100
    source.write_text(json.dumps(doc), encoding="utf-8")
    with pytest.raises(ValueError, match="帧数"):
        preview(source, tmp_path / "too-long.mp4")
    assert not (tmp_path / "too-long.mp4").exists()


@pytest.mark.parametrize(
    "changes",
    [
        {"depends_on": ["switch"]},
        {"id": "switch"},
        {"depends_on": ["missing"]},
        {"duration_ms": 0},
        {"method": "live"},
        {"files": ["../x.png"]},
        {"method": "pair"},
    ],
)
def test_preflight(tmp_path, changes):
    data = json.loads(plan.read_text(encoding="utf-8"))
    data["shots"][0].update(changes)
    target = tmp_path / "bad.json"
    for pattern in plan.parent.glob("*.ppm"):
        (tmp_path / pattern.name).write_bytes(pattern.read_bytes())
    target.write_text(json.dumps(data), encoding="utf-8")
    with pytest.raises(ValueError):
        preview(target)


def test_pair_needs_two_frames(tmp_path):
    data = {
        "shots": [
            {
                "id": "x",
                "method": "pair",
                "duration_ms": 30,
                "files": ["a.png", "b.png"],
            }
        ]
    }
    target = tmp_path / "bad.json"
    target.write_text(json.dumps(data), encoding="utf-8")
    with pytest.raises(ValueError, match="一帧"):
        preview(target)
