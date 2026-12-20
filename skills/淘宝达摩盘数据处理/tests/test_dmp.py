from __future__ import annotations

import importlib
import json
import subprocess
import sys
from pathlib import Path

import pytest
from openpyxl import Workbook

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
try:
    reports = importlib.import_module("dmp")
    io = importlib.import_module("report_io")
finally:
    sys.path.pop(0)

DEMO = ROOT / "examples"
KIND = "product"
SHOP = "橙子样品铺"
DATE = "2030-05-01"


def use(data, directory, *, name="custom.json", kind=KIND, **kwargs):
    dest = directory / name
    dest.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    return reports.process(kind, [dest], **kwargs)


def sample(kind=KIND):
    return json.loads((DEMO / f"{kind}.json").read_text(encoding="utf-8"))


@pytest.mark.parametrize("kind", list(reports.KINDS))
def test_offline_examples(kind):
    report = reports.process(
        kind, [DEMO / f"{kind}.json"], start=DATE, end=DATE, shop=SHOP
    )
    assert report["明细"] and report["分日"] and report["报表"] == kind


def test_store_and_dates(tmp_path):
    with pytest.raises(ValueError, match="店铺"):
        use(sample(), tmp_path, shop="样品分铺")
    with pytest.raises(ValueError, match="日期|缺日"):
        use(sample(), tmp_path, end="2030-05-02")
    row = sample()[0]
    row.pop("店铺名称")
    with pytest.raises(ValueError, match="店铺"):
        use([row], tmp_path, shop=SHOP)


def test_duplicate_across_files():
    source = DEMO / f"{KIND}.json"
    with pytest.raises(ValueError, match="重复"):
        reports.process(KIND, [source, source])


def test_read_export_formats(tmp_path):
    first = sample()[0]
    book = Workbook()
    book.active.append(["报表摘要"])
    book.active.append(list(first))
    book.active.append(list(first.values()))
    excel = tmp_path / "sample.xlsx"
    book.save(excel)
    csv = tmp_path / "sample.csv"
    second = {**first, "日期": "2030-05-02"}
    import csv as csv_module

    with csv.open("w", encoding="utf-8-sig", newline="") as dest:
        writer = csv_module.DictWriter(dest, fieldnames=second)
        writer.writeheader()
        writer.writerow(second)
    assert len(reports.process(KIND, [excel, csv], shop=SHOP)["分日"]) == 2


def test_conflicting_dates_missing_data_and_malformed_numbers(tmp_path):
    with pytest.raises(ValueError, match="重复表头"):
        io.read(_text_file(tmp_path, "日期, 日期\n2030-05-01,2030-05-01\n"))
    row = sample()[0]
    with pytest.raises(ValueError):
        use([dict(row, 统计日期=DATE)], tmp_path)
    with pytest.raises(ValueError):
        use([dict(row, 日期="2030-02-30")], tmp_path)
    with pytest.raises(ValueError):
        use([], tmp_path)
    for bad in ["", None, "NaN", "1,2", "-1", True]:
        with pytest.raises(ValueError):
            io.amount(bad)


def _text_file(directory, text):
    path = directory / "input.csv"
    path.write_text(text, encoding="utf8")
    return path


def test_cli_writes_new_file_only(tmp_path, monkeypatch, capsys):
    output = tmp_path / "result.json"
    args = [
        sys.executable,
        "-B",
        "-X",
        "utf8",
        str(ROOT / "scripts" / "dmp.py"),
        KIND,
        str(DEMO / f"{KIND}.json"),
        "--out",
        str(output),
    ]
    subprocess.run(args, check=True, cwd=tmp_path)
    before = output.read_bytes()
    assert json.loads(before)["店铺核对"] == "未指定店铺"
    monkeypatch.setattr(sys, "argv", args[4:])
    assert io.run(reports.KINDS, reports.process) == 2
    assert output.read_bytes() == before


def test_market_cost_missing_and_rounding(tmp_path):
    result = use(sample(), tmp_path)
    first = result["明细"][0]
    stat = result["分日"][0]
    assert first["product_id"] == "0008" and first["click_rate"] == 0.125
    assert stat["营销推广消耗"] is None and str(stat["笔单价"]) == "105.10"
    assert stat["流量分项与总量不等的行数"] == 1


def test_keys_and_rate(tmp_path):
    row = sample()[0]
    for value in [True, 1.23, "1E23"]:
        with pytest.raises(ValueError):
            use([dict(row, 宝贝ID=value)], tmp_path)
    with pytest.raises(ValueError):
        use([dict(row, 免费搜索点击率=15)], tmp_path)
    with pytest.raises(ValueError):
        use(sample("shop"), tmp_path)


def test_empty_rate_is_not_zero(tmp_path):
    result = use(sample("shop"), tmp_path, kind="shop")
    assert result["明细"][0]["click_rate"] is None
