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
    reports = importlib.import_module("sycm_reports")
    io = importlib.import_module("report_io")
finally:
    sys.path.pop(0)

DEMO = ROOT / "examples"
KIND = "shop"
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
        str(ROOT / "scripts" / "sycm_reports.py"),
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


def test_flow_levels_are_not_summed(tmp_path):
    result = use(sample("flow"), tmp_path, kind="flow")
    assert [str(x["支付金额"]) for x in result["分日"]] == ["568.20", "568.20"]
    with pytest.raises(ValueError):
        use([dict(sample("flow")[0], 来源层级=4)], tmp_path, kind="flow")
    with pytest.raises(ValueError):
        use([dict(sample("flow")[0], 来源层级=2)], tmp_path, kind="flow")


def test_product_ranking_and_ambiguous_name(tmp_path):
    result = use(sample("product"), tmp_path, kind="product")
    assert result["明细"][0]["product_id"] == "0022"
    assert result["明细"][1]["payment_conversion_rate"] == 0.05
    with pytest.raises(ValueError):
        use([dict(sample("product")[0], 商品名称="--")], tmp_path, kind="product")


def test_ratio_conventions_and_missing_value(tmp_path):
    for value in [5, 0.05, "5%"]:
        result = use([dict(sample()[0], 支付转化率=value)], tmp_path)
        assert result["明细"][0]["payment_conversion_rate"] == 0.05
    with pytest.raises(ValueError):
        use([dict(sample()[0], 支付金额="-")], tmp_path)
