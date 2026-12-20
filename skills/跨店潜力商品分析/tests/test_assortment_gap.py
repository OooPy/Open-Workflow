"""Offline checks for the public command and its sample files."""

import json
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


def run(*args, fails=False):
    proc = subprocess.run(
        [
            sys.executable,
            "-I",
            "-B",
            "-X",
            "utf8",
            str(ROOT / "scripts" / "potential_style_core.py"),
            *map(str, args),
        ],
        cwd=ROOT,
        capture_output=True,
        encoding="utf-8",
        timeout=20,
        check=False,
    )
    if fails:
        assert proc.returncode == 2 and not proc.stdout, proc.stderr
        assert "Traceback" not in proc.stderr
        return proc.stderr
    assert proc.returncode == 0, proc.stderr
    return json.loads(proc.stdout)


OPTS = ["--mine", "甲", "--peer", "乙", "--minimum", 10, "--attribute", "材质"]


def catalog(tmp_path, body):
    path = tmp_path / "catalog.csv"
    path.write_text("店铺,货号,销量,材质\n甲,X,3,木\n" + body, encoding="utf-8-sig")
    return path


def test_multiple_peers():
    data = run("examples/catalog.txt", *OPTS, "--peer", "丙", "--attribute", "颜色")[
        "对照"
    ]
    assert data["乙"]["潜力候选"] == [{"货号": "P03", "销量": 15}]
    assert data["丙"]["潜力候选"] == [{"货号": "P06", "销量": 10}]
    assert data["乙"]["对方独有销量待核"] == ["P05"]
    assert data["乙"]["共同货号"] == ["P01"]
    assert data["乙"]["本店独有"] == ["P02"]
    view = data["乙"]["对方全店属性对照"]
    assert view["零销商品"] == ["P04"] and view["销量缺失"] == 1
    assert sorted(x["占比差"] for x in view["属性"]["材质"]["分布"]) == [-1, 1]


def test_ties_and_missing_attributes(tmp_path):
    data = run(catalog(tmp_path, "乙,x,3,木\n乙,Y,3,竹\n乙,Z,0,\n"), *OPTS)["对照"][
        "乙"
    ]
    assert data["共同货号"] == []
    group = data["对方全店属性对照"]
    assert group["畅销商品"] == ["Y", "x"]
    assert all(r["占比差"] is None for r in group["属性"]["材质"]["分布"])


@pytest.mark.parametrize(
    "row", ["乙,X,1,木\n乙,X,3,竹", "乙,,2,木", "乙,X,-1,竹", "乙,X,NA,竹", "丙,X,3,木"]
)
def test_invalid_input(tmp_path, row):
    run(catalog(tmp_path, row), *OPTS, fails=True)


@pytest.mark.parametrize(
    "row,good",
    [
        (["乙", "001", 3, "木"], True),
        (["乙", 1, 3, "木"], False),
        (["乙", "002", "=1+2", "木"], False),
    ],
)
def test_excel_text_keys_and_saved_values(tmp_path, row, good):
    from openpyxl import Workbook

    book = Workbook()
    sheet = book.active
    sheet.append(["店铺", "货号", "销量", "材质"])
    sheet.append(["甲", "001", 5, "竹"])
    sheet.append(row)
    book.create_sheet("说明")
    path = tmp_path / "catalog.xlsx"
    book.save(path)
    run(path, *OPTS, fails=True)
    data = run(path, *OPTS, "--sheet", sheet.title, fails=not good)
    if good:
        assert data["对照"]["乙"]["共同货号"] == ["001"]


@pytest.mark.parametrize(
    "options", [["--peer", "甲"], ["--top", "nan"], ["--minimum", 0]]
)
def test_bad_parameters(options):
    run("examples/catalog.txt", *OPTS, *options, fails=True)
