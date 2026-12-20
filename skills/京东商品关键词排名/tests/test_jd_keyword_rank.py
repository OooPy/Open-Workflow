import runpy
from datetime import date, timedelta
from pathlib import Path

import pytest
from openpyxl import Workbook, load_workbook

api = runpy.run_path(
    str(Path(__file__).resolve().parents[1] / "scripts/parse_keyword_rank.py")
)
day = date(2031, 4, 1)
header = "SKU ID,搜索词,商品排名,点击次数\n"


def write(folder, offset, body):
    path = folder / f"{day + timedelta(days=offset)}-rank.csv"
    path.write_text(body, encoding="utf-8")
    return path


def test_demo(tmp_path):
    out = tmp_path / "demo.xlsx"
    result = api["demo"](tmp_path, out)
    assert result["rows"] == 3 and not result["filename_dates"]
    b = load_workbook(out)
    s = b.active
    assert (s["B2"].value, s["E3"].value, s["G2"].value) == ("0007", 3, "30~40")
    assert s["D4"].value is None and s["I4"].value == 0
    b.close()


def test_missing_date(tmp_path):
    out = tmp_path / "out.xlsx"
    write(tmp_path, 0, header + "1,搜索,4,0")
    result = api["compile_days"](tmp_path, day, day + timedelta(days=1), out)
    assert result["missing_days"] == ["2031-04-02"] and not out.exists()


def test_skip_intermediate_term(tmp_path):
    out = tmp_path / "out.xlsx"
    write(tmp_path, 0, header + "1,搜索,4,0\n1,搜索,4,0")
    write(tmp_path, 1, header + "1,别的词,1,7")
    write(tmp_path, 2, header + "1,搜索,1,6")
    result = api["compile_days"](tmp_path, day, day + timedelta(days=2), out)
    assert result["duplicates"] == 1 and len(result["filename_dates"]) == 3
    b = load_workbook(out)
    assert b.active["E4"].value is None
    b.close()


def test_day_excel(tmp_path):
    w = Workbook()
    w.active.append(["商品编号", "关键词", "排名", "统计日期"])
    w.active.append([11, "标签", 1, day])
    path = tmp_path / f"{day}.xlsx"
    w.save(path)
    assert api["compile_days"](tmp_path, day, day)["complete"]
    write(tmp_path, 0, header)
    with pytest.raises(ValueError):
        api["compile_days"](tmp_path, day, day)


@pytest.mark.parametrize(
    "body",
    [
        header + "1,搜索,4,1\n1,搜索,3,1",
        header + "1,搜索,2.5,1",
        header + "1,搜索,5,错",
        header + "1,搜索,0,4",
        "商品编号,搜索词,排名,日期\n1,标签,3,2031-04-03",
        "搜索词,排名\n词,5",
        "商品编号,SKU ID,搜索词,排名\n1,1,标签,2",
        header,
    ],
)
def test_reject(tmp_path, body):
    path = write(tmp_path, 0, body)
    with pytest.raises(ValueError):
        api["parse_day"](path, day)
