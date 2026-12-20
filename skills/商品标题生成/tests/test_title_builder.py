import json
import runpy
from pathlib import Path

import pytest

root = Path(__file__).resolve().parents[1]
api = runpy.run_path(str(root / "scripts/title_rules.py"))
build = api["build"]
rows = json.loads((root / "examples/products.json").read_text(encoding="utf8"))


def test_samples():
    assert [build(x)["状态"] for x in rows] == ["生成", "保留", "待核"]
    assert build(rows[0])["标题"] == "30年随行杯轻量蓝色350mL"
    assert build(rows[1], limit=1)["标题"] == "橙色书签"
    assert build(rows[2], year=2030)["状态"] == "待核"


def test_years():
    item = {"货号": "0", "类目": "夹子", "属性": ["短款"]}
    assert build(item)["状态"] == "待核"
    assert build(item, year="31SS")["标题"] == "31年夹子短款"
    assert build(rows[0], year=2031)["标题"].startswith("30年")
    assert build(item, use_year=False)["标题"] == "夹子短款"


def test_limit():
    assert build(rows[0], limit=13)["状态"] == "待核"
    small = build(rows[0], limit=14)
    assert small["单位"] == 14 and small["未纳入"] == ["蓝色", "350mL"]


@pytest.mark.parametrize("value", [{}, {"货号": 2}, {"货号": "x", "已有标题": 2}])
def test_malformed(value):
    with pytest.raises(ValueError):
        build(value)
