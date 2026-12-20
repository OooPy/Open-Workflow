from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path

import pytest
from openpyxl import load_workbook

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "collect.py"
SPEC = importlib.util.spec_from_file_location("benefit_collect", SCRIPT)
assert SPEC and SPEC.loader
app = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(app)


def test_sample_readback(tmp_path, monkeypatch):
    folder = tmp_path / "result"
    monkeypatch.setattr(sys, "argv", [str(SCRIPT), "--demo", "--output-dir", str(folder)])
    app.main()
    summary = json.loads((folder / "统计摘要.json").read_text(encoding="utf-8"))
    assert summary["row_count"] == 3
    assert summary["unique_product_id_count"] == 2
    workbook = load_workbook(folder / "淘宝品牌新享统计.xlsx", data_only=True)
    try:
        assert workbook.sheetnames == ["礼金渠道统计"]
        sheet = workbook.active
        assert sheet["B6"].value == sheet["B8"].value == "001"
        assert sheet["E7"].value is None
        assert sheet["F7"].value is None
        assert sheet["D6"].value == 0.15
        assert sheet.tables["TaobaoBrandNewBenefits"].ref == "A5:F8"
    finally:
        workbook.close()


def test_rescan_deduplicates_by_marketing_id():
    a, b, c = ({"marketing_id": str(i)} for i in range(3))
    passes = iter([[[a, b], [b]], [[a, b], [c]]])
    assert app.merge_passes(lambda: next(passes), 2) == ([a, b, c], 2, 2)
    with pytest.raises(ValueError, match="仍不足"):
        app.merge_passes(lambda: [[a, b], [b]], 2)
    changed = iter([[[a, b], [b]], [[a, b]]])
    with pytest.raises(ValueError, match="总数变化"):
        app.merge_passes(lambda: next(changed), 2)


def test_deduplicate_details_across_channels():
    calls = []

    def detail(pid):
        calls.append(pid)
        return app.parse_gift_amount("首单礼金 ￥0")

    rows = app.load_payload(app.SAMPLE)["rows"]
    payload = app.assemble(lambda name: [[row for row in rows if row["channel"] == name]], detail)
    app.validate_complete(payload)
    assert calls == ["001", "002"]
    assert all(row["first_order_gift_amount"] == 0 for row in payload["rows"])
    assert app.parse_gift_amount("¥ 2.50 首单礼金") == 2.5
    assert app.parse_gift_amount("其他活动") is None
    with pytest.raises(ValueError, match="金额"):
        app.parse_gift_amount("首单礼金 详情待定")


def test_incomplete_data_and_invalid_site():
    with pytest.raises(ValueError):
        app.validate_source_url("https://example.org/")
    payload = app.load_payload(app.SAMPLE)
    payload["summary"]["detail_failure_count"] = 1
    with pytest.raises(ValueError, match="读取成功"):
        app.validate_complete(payload)
    payload["summary"]["detail_failure_count"] = 0
    payload["rows"][0]["channel"] = "老客礼金"
    with pytest.raises(ValueError, match="数量不匹配"):
        app.validate_complete(payload)
