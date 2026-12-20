import json
import runpy
from pathlib import Path

import pytest

BASE = Path(__file__).resolve().parents[1]

api = runpy.run_path(str(BASE / "scripts/video_agent.py"))
search = api["search"]
rows = json.loads((BASE / "examples/catalog.json").read_text(encoding="utf-8"))


def test_order_and_minimal_export():
    data = search(rows, "桥头 桥头 雨停", limit=1)
    assert data["matched"] == 2
    assert data["items"][0]["id"] == "c2"
    assert data["items"][0]["in_ms"] == 1200
    assert "location" not in data["items"][0]
    assert "transcript" not in data["items"][0]
    assert search(rows, "雨停", include_text=True)["items"][0]["location"] == "桥头"


def test_dates_and_description():
    assert search(rows, "路灯", "2030-04-02", "2030-04-02")["matched"] == 1
    assert search(rows, "路灯", "2030-04-03")["items"] == []
    assert search(rows, "TRAIN")["items"][0]["id"] == "c3"
    assert search(rows, "故事")["matched"] == 1


@pytest.mark.parametrize(
    "bad", [{"time": "2030-02-30"}, {"id": "c2"}, {"out_ms": 0}, {"description": False}]
)
def test_invalid_record(bad):
    with pytest.raises(ValueError):
        search([{**rows[0], **bad}, rows[1]])


def test_invalid_bounds():
    with pytest.raises(ValueError):
        search(rows, "", "2030-04-04", "2030-04-03")
    with pytest.raises(ValueError):
        search(rows, limit=0)


def test_new_file_only(tmp_path):
    out = tmp_path / "selection.json"
    api["emit"](search(rows), out)
    with pytest.raises(FileExistsError):
        api["emit"]({}, out)
    assert json.loads(out.read_text(encoding="utf-8"))["matched"] == 3
