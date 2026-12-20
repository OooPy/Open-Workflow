import json
import runpy
from pathlib import Path

import pytest

BASE = Path(__file__).resolve().parents[1]

api = runpy.run_path(str(BASE / "scripts/planning.py"))
check = api["check"]


@pytest.fixture
def plan():
    return json.loads((BASE / "examples/short.json").read_text(encoding="utf-8"))


def test_cover_crop_and_overlap(plan):
    result = check(plan)
    assert result["seconds"] == 4
    assert result["review_ids"] == ["s2"]
    crop = result["shots"][0]["crop"]
    assert crop["width"] * 1200 / (crop["height"] * 900) == pytest.approx(9 / 16)
    assert crop["x"] <= 0.47 and crop["x"] + crop["width"] >= 0.82


def test_missing_region_needs_review(plan):
    del plan["assets"][0]["regions"]
    assert check(plan)["shots"][0]["review"] == "未标注主体"


def test_portrait_edge(plan):
    plan["assets"][1].update(
        width=540, height=1200, regions=[{"x": 0, "y": 0.9, "width": 1, "height": 0.1}]
    )
    result = check(plan)
    assert result["status"] == "ok"
    assert result["shots"][1]["crop"]["y"] == pytest.approx(0.2)


@pytest.mark.parametrize(
    "edit",
    [
        {"id": "s1"},
        {"asset": "unknown"},
        {"source_in": 30},
        {"overlap": 7},
        {"start": 55},
        {"end": 118},
        {"source_in": -1},
        {"end": True},
    ],
)
def test_invalid_timeline(plan, edit):
    plan["clips"][1].update(edit)
    with pytest.raises(ValueError):
        check(plan)


@pytest.mark.parametrize(
    "edit",
    [
        {"must_include": ["unused"], "exclude": []},
        {"exclude": ["arch"]},
        {"exclude": ["missing"]},
    ],
)
def test_invalid_selection(plan, edit):
    with pytest.raises(ValueError):
        check({**plan, **edit})


def test_invalid_box(plan):
    plan["assets"][0]["regions"][0]["x"] = 0.91
    with pytest.raises(ValueError):
        check(plan)
