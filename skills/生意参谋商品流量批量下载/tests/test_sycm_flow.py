import runpy
from datetime import date
from pathlib import Path

import pytest
from openpyxl import Workbook, load_workbook

api = runpy.run_path(
    str(Path(__file__).resolve().parents[1] / "scripts/fetch_product_flow.py")
)
day = date(2031, 3, 1)
header = "商品ID,日期,来源\n"


def run(folder, size=2):
    return api["collect"](
        folder / "products.txt", folder, day, day, size, folder / "summary.xlsx"
    )


def test_demo(tmp_path):
    out = tmp_path / "summary.xlsx"
    result = api["demo"](tmp_path, out)
    assert result["complete"] and result["verified_rows"] == 3
    book = load_workbook(out)
    assert book.active["A4"].value == "batch-002"
    book.close()
    with pytest.raises(FileExistsError):
        run(tmp_path)


def test_resume(tmp_path):
    (tmp_path / "products.txt").write_text("0101 0101,0102", encoding="utf-8")
    (tmp_path / "batch-002.csv").write_text(
        header + "0102,2031-03-01,=1+1\n", encoding="utf-8"
    )
    result = run(tmp_path, 1)
    assert [item["status"] for item in result["batches"]] == ["待下载", "已核验"]
    assert not (tmp_path / "summary.xlsx").exists()
    w = Workbook()
    w.active.append(["商品ID", "日期", "来源"])
    w.active.append(["0101", day, "推荐"])
    w.save(tmp_path / "batch-001.xlsx")
    assert run(tmp_path, 1)["complete"]
    b = load_workbook(tmp_path / "summary.xlsx")
    assert b.active["B2"].value == "0101"
    assert b.active["D3"].data_type == "s"
    b.close()


@pytest.mark.parametrize(
    "data",
    [
        "",
        header + "1001,2031-03-01,推荐",
        header + "1002,2031-03-02,搜索",
        header + "1002,2031-03-01",
        header + "1002,2031-03-01,推荐\n1003,2031-03-01,搜索",
    ],
)
def test_invalid_batches(tmp_path, data):
    (tmp_path / "products.txt").write_text("1002", encoding="utf-8")
    (tmp_path / "batch-001.csv").write_text(data, encoding="utf-8")
    assert run(tmp_path)["batches"][0]["status"] == "待核对"
    assert not (tmp_path / "summary.xlsx").exists()


def test_conflicting_number(tmp_path):
    (tmp_path / "products.txt").write_text("1002", encoding="utf-8")
    for suffix in ("csv", "xlsx"):
        (tmp_path / f"batch-001.{suffix}").touch()
    with pytest.raises(ValueError):
        run(tmp_path)


def test_invalid_id(tmp_path):
    (tmp_path / "products.txt").write_text("1002,12", encoding="utf-8")
    with pytest.raises(ValueError):
        run(tmp_path)
