import json
import runpy
from pathlib import Path

import pytest

BASE = Path(__file__).resolve().parents[1]

api = runpy.run_path(str(BASE / "scripts/dewu_full_content_generate.py"))
plan = api["plan"]


@pytest.fixture
def brief():
    return json.loads((BASE / "examples/brief.json").read_text(encoding="utf-8"))


def test_roles_angles_facts(brief):
    result = plan(brief)
    assert result == plan(brief)
    assert len(result["groups"]) == 2
    assert result["skipped_briefs"] == [3]
    first, second = result["groups"]
    assert first["key"] != second["key"]
    assert first["shots"][0]["role"] != second["shots"][0]["role"]
    for group in result["groups"]:
        assert len({s["angle"] for s in group["shots"]}) == 3
        assert {s["fact"] for s in group["shots"]} == set(brief["facts"])
        assert brief["product"] in group["caption"]


def test_history_and_new_scene(brief):
    result = plan(brief)
    again = plan(brief, result)
    assert not again["groups"] and again["keys"] == result["keys"]
    brief["briefs"][0]["scene"] = "画廊"
    changed = plan(brief, again)
    assert len(changed["groups"]) == 1
    assert len(changed["keys"]) == 3


@pytest.mark.parametrize(
    "edit",
    [
        {"angles": ["近景"]},
        {"angles": ["近景", " 近景", "远景"]},
        {"patterns": [["开场", "细节", "未知"]]},
        {"facts": []},
        {"sku": "a|b"},
        {"briefs": [{}]},
    ],
)
def test_bad_spec(brief, edit):
    with pytest.raises(ValueError):
        plan({**brief, **edit})


def test_bad_history(brief):
    with pytest.raises(ValueError):
        plan(brief, {"keys": ["invalid"]})
