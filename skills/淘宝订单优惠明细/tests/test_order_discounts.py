from copy import deepcopy
import json
from pathlib import Path
import sys
from urllib.parse import parse_qs, urlsplit

from playwright.sync_api import sync_playwright
import pytest


sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from order_discounts import (  # noqa: E402
    DEMO_ORDER, DETAIL, DRAWER, FIXTURE, SOLD,
    main, normalize, read_order,
)


CHILD = "0000000002"
SHOP = "虚构样品店"


def fixture():
    return json.loads(FIXTURE.read_text(encoding="utf-8"))


def test_demo_separates_discounts_from_totals():
    result = normalize(fixture(), DEMO_ORDER)
    assert result["消费者实付"] == "97.00"
    assert result["商家实收"] == "95.00"
    assert result["金额层级"] == "整笔主订单"
    assert result["订单金额分项"][0]["子项"][0]["金额"] == "-8.00"
    assert result["订单金额分项"][1]["名称"] == "运费"
    assert result["子订单"][0]["子订单号"] == CHILD


def test_child_query_keeps_order_level_adjustments():
    sample = fixture()
    sample["children"].append({"order": "0000000003", "quantity": "1", "promotions": []})
    result = normalize(sample, CHILD)
    assert result["查询层级"] == "子订单"
    assert result["金额层级"] == "整笔主订单"
    assert [row["子订单号"] for row in result["子订单"]] == [CHILD]


def test_reject_wrong_identity_and_bad_totals():
    with pytest.raises(ValueError, match="订单号不一致"):
        normalize(fixture(), "0000000099")
    sample = fixture()
    sample["versions"][0][2]["amount"] = "4.00"
    with pytest.raises(ValueError, match="分项合计"):
        normalize(sample, DEMO_ORDER)


def test_reads_both_versions_with_different_order():
    sample = fixture()
    sample["versions"].append(list(reversed(deepcopy(sample["versions"][0]))))
    assert normalize(sample, DEMO_ORDER)["消费者实付"] == "97.00"


def test_deferred_amount_is_not_a_discount():
    sample = fixture()
    sample["consumer"] = ""
    sample["versions"][0][-1]["amount"] = "0.00"
    sample["versions"][0].append(
        {"name": "先用后付确认收货后再付款", "amount": "97.00", "children": []}
    )
    result = normalize(sample, DEMO_ORDER)
    assert result["先用后付待付"] == "97.00"
    assert result["消费者实付"] == "0.00"
    assert [line["名称"] for line in result["订单金额分项"]] == ["店铺优惠", "运费"]


def test_output_is_create_only(tmp_path, capsys):
    output = tmp_path / "demo.json"
    assert main(["--demo", "--out", str(output)]) == 0
    saved = output.read_bytes()
    assert main(["--demo", "--out", str(output)]) == 2
    assert output.read_bytes() == saved
    assert DEMO_ORDER not in capsys.readouterr().out


@pytest.fixture
def page(tmp_path):
    profile = tmp_path / "profile"
    profile.mkdir()
    artifacts = tmp_path / "artifacts"
    artifacts.mkdir()
    with sync_playwright() as playwright:
        context = playwright.chromium.launch_persistent_context(profile, artifacts_dir=artifacts)
        try:
            yield context.pages[0]
        finally:
            context.close()


def test_read_one_order_in_browser_and_exclude_unrelated_fields(page):
    sample = fixture()
    shape = {
        "mainOrder": {
            "id": DEMO_ORDER,
            "seller": {"id": "7"},
            "recipient": "虚构测试资料",
            "subOrders": [
                {
                    "idStr": CHILD, "quantity": "2",
                    "promotionInfo": [{"content": [{"value": "虚构优惠说明"}]}],
                }
            ],
        },
        "soldDetailPriceModule": [
            {
                "params": {"price": sample["consumer"]},
                "onClick": {"main": {"params": {
                    "title": DRAWER,
                    "schemaContent": [{"type": "PriceComposition", "params": {"compose": [
                        {"label": row["name"], "amount": row["amount"]}
                        for row in sample["versions"][0]
                    ]}}],
                }}},
            },
            {"params": {"title": "商家实收", "price": "95.00"}},
        ],
    }
    calls = []

    def handle(route):
        url = route.request.url
        if url == SOLD:
            route.fulfill(content_type="text/html; charset=utf-8", body=f"<b>{SHOP}</b>")
        elif url.startswith(DETAIL + "?"):
            calls.append(parse_qs(urlsplit(url).query)["bizOrderId"])
            assert route.request.method == "GET"
            route.fulfill(
                headers={"Access-Control-Allow-Origin": "https://qn.taobao.com",
                         "Access-Control-Allow-Credentials": "true",
                         "Content-Type": "application/json; charset=utf-8"},
                body=json.dumps(shape, ensure_ascii=False),
            )
        else:
            route.abort()

    page.context.route("**/*", handle)
    page.goto(SOLD)
    result = read_order(page, CHILD, SHOP, "7")
    assert calls == [[CHILD]]
    assert result["消费者实付"] == "97.00"
    assert result["子订单"][0]["优惠说明"] == ["虚构优惠说明"]
    assert "虚构测试资料" not in json.dumps(result, ensure_ascii=False)
    with pytest.raises(ValueError, match="卖家身份"):
        read_order(page, CHILD, SHOP, "8")
