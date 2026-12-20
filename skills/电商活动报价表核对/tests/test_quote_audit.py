import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

from moonlight_pricing import analyze, main
from openpyxl import Workbook


def write(path, rows):
    book = Workbook()
    for row in rows:
        book.active.append(row)
    book.save(path)
    book.close()
    return path


@pytest.fixture
def pair(tmp_path):
    return (
        write(
            tmp_path / "offer.xlsx",
            [
                ["活动日"],
                ["SPU", "报价", "类目"],
                ["007", 100, "用具"],
                ["008", 80, "户外"],
            ],
        ),
        write(
            tmp_path / "catalog.xlsx",
            [
                ["商品编码", "成本", "类目"],
                ["007", "56.50", "用具"],
                ["009", 12, "用具"],
            ],
        ),
    )


def test_outer_match_and_margin(pair):
    report = analyze(*pair, "0.9", "0.10", "4", "20")
    assert report["unmatched_offers"] == ["008"]
    assert report["summary"] == {"达标": 1, "未达标": 0, "待核": 1}
    hit, miss = report["items"]
    assert (hit["price"], hit["profit"]) == ("90.00", "20.50")
    assert hit["id"] == "007"
    assert miss["profit"] is None
    assert hit["source_rows"] == [3]


def test_negative_margin(pair):
    assert analyze(*pair, "0.5", "0", "0", "0")["items"][0]["status"] == "未达标"


def test_duplicate_disagree(pair):
    write(pair[0], [["SPU", "报价"], ["007", 1], ["007", 2]])
    with pytest.raises(ValueError, match="冲突"):
        analyze(*pair, "1", "0", "0", "0")


def test_exact_duplicate_trace(pair):
    write(pair[0], [["SPU", "报价"], ["007", 1], ["007", 1]])
    assert analyze(*pair, "1", "0", "0", "0")["items"][0]["source_rows"] == [2, 3]


@pytest.mark.parametrize("price", ["=1+1", None, 0, "NaN", -1])
def test_never_fabricate_price(price, pair):
    write(pair[0], [["SPU", "报价"], ["007", price]])
    assert analyze(*pair, "1", "0", "0", "0")["items"][0]["price"] is None


def test_category_mismatch(pair):
    write(pair[0], [["SPU", "报价", "类目"], ["007", 100, "器材"]])
    item = analyze(*pair, "1", "0", "0", "0")["items"][0]
    assert item["status"] == "待核" and item["profit"] is None


@pytest.mark.parametrize("row", [["SKU", "报价"], ["SPU", "报价", "基准价"]])
def test_no_guessing_columns(pair, row):
    write(pair[0], [row, ["007", 1]])
    with pytest.raises(ValueError):
        analyze(*pair, "1", "0", "0", "0")


@pytest.mark.parametrize(
    "values",
    [
        ("0", "0", "0", "0"),
        ("1.1", "0", "0", "0"),
        ("1", "1", "0", "0"),
        ("1", "0", "-1", "0"),
        ("1", "0", "0", "NaN"),
    ],
)
def test_invalid_parameter(pair, values):
    with pytest.raises(ValueError):
        analyze(*pair, *values)


def test_example(capsys):
    main(["--demo"])
    doc = json.loads(capsys.readouterr().out)
    assert set(doc["summary"].values()) == {1}
