import json
import runpy
from datetime import date
from pathlib import Path
from unittest.mock import MagicMock

import pytest

ROOT = Path(__file__).resolve().parents[1]
api = runpy.run_path(str(ROOT / "scripts/fetch_product_flow.py"))
day = date(2031, 3, 1)


@pytest.fixture
def inputs(tmp_path):
    plan = json.loads((ROOT / "examples/download.json").read_text(encoding="utf-8"))
    plan["reports"][1]["file"] = "第二批.csv"
    items = [
        {**r, "status": "已核验" if i == 0 else "待下载"}
        for i, r in enumerate(plan["reports"])
    ]
    page = MagicMock()
    page.url = "https://sycm.taobao.com/"
    page.get_by_text.return_value.count.return_value = 1
    page.frames = [page]
    rows = page.locator.return_value.filter.return_value
    rows.count.return_value = 1
    button = rows.get_by_text.return_value
    button.count.return_value = 1
    download = page.expect_download.return_value.__enter__.return_value.value
    download.suggested_filename = "第二批.csv"
    download.save_as.side_effect = lambda path: Path(path).write_text(
        "商品ID,日期\n1003,2031-03-01\n", encoding="utf-8"
    )
    return page, plan, items, button, download


def test_download_pending(tmp_path, inputs):
    page, plan, items, button, _ = inputs
    api["download_pending"](page, plan, items, day, day, tmp_path)
    assert [p.name for p in tmp_path.iterdir()] == ["batch-002.csv"]
    button.click.assert_called_once()
    page.locator.return_value.filter.return_value.get_by_text.assert_called_once_with(
        "下载", exact=True
    )


@pytest.mark.parametrize(
    "mismatch", ["origin", "account", "batch", "filename", "product"]
)
def test_reject_other_reports(tmp_path, inputs, mismatch):
    page, plan, items, button, download = inputs
    if mismatch == "origin":
        page.url = "https://example.org/"
    if mismatch == "account":
        page.get_by_text.return_value.is_visible.return_value = False
    if mismatch == "batch":
        plan["reports"][0]["ids"] = ["9000"]
    if mismatch == "filename":
        download.suggested_filename = "不匹配.csv"
    if mismatch == "product":
        download.save_as.side_effect = lambda path: Path(path).write_text(
            "商品ID,日期\n1004,2031-03-01\n", encoding="utf-8"
        )
    with pytest.raises(ValueError):
        api["download_pending"](page, plan, items, day, day, tmp_path)
    assert not list(tmp_path.iterdir())
    if mismatch in {"origin", "account", "batch"}:
        button.click.assert_not_called()
