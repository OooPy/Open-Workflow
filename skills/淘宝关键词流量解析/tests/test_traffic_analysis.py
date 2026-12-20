from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path

import pytest
from openpyxl import load_workbook

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "extract_traffic_analysis.py"
SPEC = importlib.util.spec_from_file_location("traffic_collect", SCRIPT)
assert SPEC and SPEC.loader
app = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(app)


def test_demo_report(tmp_path, monkeypatch):
    folder = tmp_path / "result"
    monkeypatch.setattr(sys, "argv", [str(SCRIPT), "--demo", "--output-dir", str(folder)])
    app.main()
    workbook = load_workbook(folder / "关键词市场行情.xlsx", data_only=True)
    try:
        sheet = workbook.active
        assert sheet.max_row == 6 and sheet.max_column == 12
        assert sheet["A3"].value == "纸船书签"
        assert sheet["K3"].value == "★值得投(蓝海)"
        assert sheet["L3"].value == "1.2~1.5元"
        assert sheet["H4"].value == 5
        assert sheet["K4"].value == "○可投(中等)"
        assert sheet["L5"].value == "-"
        assert sheet["K6"].value == "暂无数据"
        assert sheet["B6"].value is None and sheet["L6"].value is None
    finally:
        workbook.close()


def test_grade_thresholds_and_bonus():
    assert "不投" in app.grade_word(4999, 1, 3)[0]
    assert "蓝海" in app.grade_word(15000, 1000, 1.2)[0]
    assert "转化高" in app.grade_word(5000, 3000, 1.5)[0]
    assert "谨慎" in app.grade_word(8000, 1000, 0.9)[0]
    assert "中等" in app.grade_word(8000, 1000, 0.9, 5)[0]


def test_encode_only(capsys):
    app.encode_words(["a b"])
    assert app.ENTRY + "?word=a%20b" in capsys.readouterr().out


@pytest.mark.parametrize(
    "patch", [{"avg_price": None}, {"click_cvr": "1.2"}, {"search_index": -1}, {"no_data": True}]
)
def test_invalid_data(patch):
    row = {
        "word": "纸船",
        "search_index": 100,
        "competition_index": 2,
        "avg_price": 0.4,
        "click_cvr": "1.2%",
    }
    with pytest.raises(ValueError):
        app.check_row({**row, **patch})


def test_no_formula_or_duplicate_word(tmp_path):
    source = tmp_path / "example.jsonl"
    line = json.dumps({"word": "=1+1", "no_data": True}) + "\n"
    source.write_text(line, encoding="utf-8")
    path = app.build_report(source, out_dir=tmp_path)
    workbook = load_workbook(path)
    try:
        assert workbook.active["A3"].data_type == "s"
    finally:
        workbook.close()
    source.write_text(line * 2, encoding="utf-8")
    with pytest.raises(ValueError, match="重复"):
        app.build_report(source, out_dir=tmp_path)


def test_online_requires_both_arguments(monkeypatch):
    monkeypatch.setattr(sys, "argv", [str(SCRIPT), "--query", "纸船"])
    with pytest.raises(SystemExit):
        app.main()
