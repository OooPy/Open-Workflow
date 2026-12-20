from __future__ import annotations

import csv
import importlib.util
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "collect.py"
SPEC = importlib.util.spec_from_file_location("discount_collect", SCRIPT)
assert SPEC and SPEC.loader
app = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(app)


def test_sample_readback(tmp_path, monkeypatch):
    output = tmp_path / "result"
    monkeypatch.setattr(sys, "argv", [str(SCRIPT), "--demo", "--output-dir", str(output)])
    app.main()
    summary = json.loads((output / "统计摘要.json").read_text(encoding="utf-8"))
    assert summary["status_counts"] == {"生效中": 2, "待开始": 1}
    assert summary["row_count"] == summary["unique_product_id_count"] == 3
    assert summary["page_count"] == 2
    assert summary["blank_buyer_count"] == summary["blank_turnover_count"] == 1
    records = json.loads((output / "商品明细.json").read_text(encoding="utf-8"))
    assert records[0]["近30日成交额"] == 1234.5
    assert records[1]["近30日购买人数"] is None
    assert records[2]["近30日购买人数"] == 0
    with (output / "商品明细.csv").open(encoding="utf-8-sig", newline="") as file:
        rows = list(csv.DictReader(file))
    assert [row["商品ID"] for row in rows] == ["001", "002", "003"]
    assert rows[1]["近30日成交额"] == ""
    with pytest.raises(FileExistsError):
        app.main()


def test_page_checks():
    row = ["", "商品ID 004", "1", "1", "生效中"]
    with pytest.raises(ValueError, match="页数"):
        app.summarize([[row]], 2, 1)
    with pytest.raises(ValueError, match="数量"):
        app.summarize([[row], [row]], 3, 2)
    with pytest.raises(ValueError, match="重复"):
        app.summarize([[row], [row]], 2, 1)
    records, summary = app.summarize([], 0, 50)
    assert not records and summary["row_count"] == 0


@pytest.mark.parametrize(
    "cells",
    [
        ["", "商品ID 004", "", "1"],
        ["", "商品ID ABC", "", "1", "生效中"],
        ["", "商品ID 004", "NaN", "1", "生效中"],
        ["", "商品ID 004", "0", "1", "=1+1"],
    ],
)
def test_bad_row(cells):
    with pytest.raises(ValueError):
        app.parse_cells(cells)


def test_wrong_site():
    with pytest.raises(ValueError):
        app.validate_url("https://example.org/")
