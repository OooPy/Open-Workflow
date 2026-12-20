import json
import runpy
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
api = runpy.run_path(str(ROOT / "scripts/check_fields.py"))


def test_samples():
    for name, n in [("sample", 0), ("invalid", 3)]:
        doc = json.loads((ROOT / "examples" / (name + ".json")).read_text(encoding="utf-8"))
        report = api["check"](doc)
        assert len(report["issues"]) == n and report["valid"] == int(not n)


def test_dates():
    convert = api["milliseconds"]
    assert convert("2030-01-02T09:00:00+08:00") == convert("2030-01-02T01:00:00Z")
    with pytest.raises(ValueError):
        convert("2030-01-02T09:00:00")


@pytest.mark.parametrize(
    "kind,good,bad",
    [
        (2, 0, False),
        (3, "蓝", ["蓝"]),
        (4, ["蓝"], ["蓝", "蓝"]),
        (5, 10**12, 10**9),
        (7, False, 0),
        (11, [{"id": "<USER>"}], ["name"]),
        (15, {"link": "https://example.org"}, "text"),
        (17, [{"file_token": "<FILE>"}], ["file"]),
        (18, ["<RECORD>"], {"id": "x"}),
        (21, ["<RECORD>"], "x"),
    ],
)
def test_types(kind, good, bad):
    assert api["problem"]({"type": kind}, good) is None
    assert api["problem"]({"type": kind}, bad)


def test_schema_guard():
    assert api["problem"]({"type": 20}, 1)
    assert api["problem"]({"type": 4, "property": {"options": [{"name": "A"}]}}, ["B"])
    with pytest.raises(ValueError):
        api["unique"]([("key", 1), ("key", 2)])
