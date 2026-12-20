import json
import runpy
from pathlib import Path

import pytest
from openpyxl import Workbook

root = Path(__file__).resolve().parents[1]
api = runpy.run_path(str(root / "scripts/netting.py"))
demo = json.loads((root / "examples/bills.json").read_text(encoding="utf8"))
summary = api["summarize"]
load = api["load_bill"]


def test_demo():
    data = summary(demo)
    assert data["汇总"] == {
        "净额": "42.00",
        "笔数": {"候选": 2, "排除": 1, "重复": 1, "待核对": 1},
        "分类": {"餐饮": "25.00", "日用": "17.00"},
    }
    assert "p1_r1" not in str(data)


def test_separate_accounts():
    assert summary([demo[0], dict(demo[1], owner="Z")])["汇总"]["净额"] == "30.00"


@pytest.mark.parametrize(
    "change",
    [
        {"status": "未知"},
        {"amount": "-1"},
        {"amount": "1.005"},
        {"amount": "NaN"},
        {"category_raw": "转账"},
    ],
)
def test_not_ready(change):
    row = summary([dict(demo[0], **change)])["明细"][0]
    assert row["状态"] == "待核对" and row["净支出"] is None


def test_conflicts():
    assert summary([demo[0], dict(demo[0], amount="31")])["汇总"]["净额"] == "0.00"
    assert summary([demo[0], dict(demo[1], amount="31")])["汇总"]["笔数"]["待核对"] >= 1
    assert summary([demo[0], dict(demo[1], amount="30")])["汇总"]["净额"] == "0.00"


def test_wechat_refunds():
    original = dict(demo[2], counterparty="样例")
    receipt = dict(
        original,
        order_id="return",
        direction="收入",
        amount="3",
        status="退款成功",
        refund_original_id="p2",
    )
    assert summary([original, receipt])["汇总"]["净额"] == "17.00"
    assert summary([original, dict(receipt, amount="4")])["汇总"]["净额"] == "0.00"


def test_files(tmp_path):
    csv = tmp_path / "a.csv"
    csv.write_text(
        "页首\n交易时间,交易分类,交易对方,收/支,金额,交易状态,交易订单号\n"
        "2030-01-01 00:00:00,餐饮,示例,支出,30,交易成功,p1\n",
        encoding="gb18030",
    )
    xlsx = tmp_path / "w.xlsx"
    book = Workbook()
    book.active.append(
        [
            "交易时间",
            "交易类型",
            "交易对方",
            "收/支",
            "金额(元)",
            "当前状态",
            "交易单号",
        ]
    )
    book.active.append(
        ["2030-01-02 10:00:00", "出行", "样例", "支出", "￥20.00", "支付成功", "002"]
    )
    book.save(xlsx)
    assert (
        summary(load("A", "alipay", csv, 1) + load("B", "wechat", xlsx, 2))["汇总"][
            "净额"
        ]
        == "50.00"
    )
    with pytest.raises(ValueError):
        load("A", "alipay", xlsx, 1)
