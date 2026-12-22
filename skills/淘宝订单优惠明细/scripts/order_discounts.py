"""使用本机已登录的千牛会话，只读查询一笔订单的优惠明细。"""

import argparse
from decimal import Decimal
import json
from pathlib import Path
import re
import sys
from urllib.parse import urlencode, urlsplit


SOLD = "https://qn.taobao.com/home.htm/trade-platform/tp/sold"
DETAIL = "https://trade.taobao.com/trade/detail/trade_order_detail_qian_niu.htm"
DRAWER = "消费者视角优惠明细"
DEFERRED = "先用后付确认收货后再付款"
ORDER_NO = re.compile(r"[0-9]{10,25}")
AMOUNT = re.compile(r"[+-]?(?:[0-9]+|[0-9]{1,3}(?:,[0-9]{3})+)(?:\.[0-9]{1,2})?")
FIXTURE = Path(__file__).resolve().parents[1] / "examples" / "order.json"
DEMO_ORDER = "0000000001"


# 服务端返回其他订单字段时，只把核对身份及优惠所需的数据交给本机程序。
READ_DETAIL = r"""
async ({url, drawer, seller}) => {
  const unavailable = message => ({error: message});
  const numericText = value => typeof value === "string" || Number.isSafeInteger(value)
    ? String(value).trim() : "";
  const price = value => typeof value === "string" || typeof value === "number" ? value : null;
  const stop = /安全验证|访问过于频繁|操作过于频繁|查询过于频繁|FAIL_SYS_USER_VALIDATE|RGV587_ERROR/i;
  const signIn = /请先登录|登录已失效|扫码登录|SESSION_EXPIRED/i;
  let response;
  try {
    response = await fetch(url, {
      credentials: "include", cache: "no-store", redirect: "manual",
      headers: {Accept: "application/json, text/plain, */*"},
      signal: AbortSignal.timeout(15000),
    });
  } catch {
    return unavailable("订单详情请求失败或超时。");
  }
  if ([403, 429].includes(response.status)) return unavailable("平台要求验证或限制访问。");
  if (response.status === 401 || response.type === "opaqueredirect") {
    return unavailable("订单页要求重新登录或验证。");
  }
  if (!response.ok) return unavailable("订单详情暂不可用，请用千牛核对订单和账号权限。");
  const bytes = await response.arrayBuffer();
  const header = response.headers.get("content-type") || "";
  const charset = header.match(/charset\s*=\s*["']?([^;\s"']+)/i)?.[1];
  let text;
  let result;
  try {
    if (charset) {
      text = new TextDecoder(charset).decode(bytes);
    } else {
      try {
        text = new TextDecoder("utf-8", {fatal: true}).decode(bytes);
      } catch {
        text = new TextDecoder("gb18030").decode(bytes);
      }
    }
    result = JSON.parse(text);
  } catch {
    if (stop.test(text || "")) return unavailable("平台要求验证或限制访问。");
    if (signIn.test(text || "")) return unavailable("千牛登录已失效。");
    return unavailable("平台没有返回可识别的订单详情结构。");
  }
  if (!result || typeof result !== "object") return unavailable("未读到订单详情。");
  const hint = [result.code, result.message, result.error, result.ret].filter(Boolean).join(" ");
  if (stop.test(hint)) return unavailable("平台要求验证或限制访问。");
  if (signIn.test(hint)) return unavailable("千牛登录已失效。");
  const main = result.mainOrder;
  if (!main || !Array.isArray(main.subOrders)) return unavailable("未读到授权订单的详情。");
  if (seller && numericText(main.seller?.id) !== seller) return unavailable("订单卖家身份不符。");

  const projectRows = rows => (Array.isArray(rows) ? rows : [])
    .filter(row => typeof row?.label === "string")
    .map(row => ({
      name: row.label.trim(), amount: price(row.amount ?? row.value),
      children: projectRows(row.subItems),
    }));
  const panels = Array.isArray(result.soldDetailPriceModule) ? result.soldDetailPriceModule : [];
  const consumers = panels.filter(panel => panel?.onClick?.main?.params?.title === drawer);
  if (consumers.length !== 1) return unavailable("未找到唯一的消费者视角优惠明细。");
  const panel = consumers[0];
  const params = panel.onClick.main.params;
  const versions = [];
  if (Array.isArray(params.priceBlockList) && params.priceBlockList.length) {
    versions.push(projectRows(params.priceBlockList.flatMap(block => {
      if (block?.type === "TOTAL" || block?.key === "itemTotalFee") {
        return [{...block, label: "商品总价"}];
      }
      if (block?.type === "ACTUAL" || block?.key === "actual") return [{...block, label: "实付款"}];
      return Array.isArray(block?.items) ? block.items : [];
    })));
  }
  if (Array.isArray(params.schemaContent)) {
    const blocks = params.schemaContent.filter(block => block?.type === "PriceComposition");
    if (blocks.length === 1 && Array.isArray(blocks[0].params?.compose)) {
      versions.push(projectRows(blocks[0].params.compose));
    }
  }
  const merchant = panels.filter(panel => panel?.params?.title === "商家实收");
  if (merchant.length > 1) return unavailable("商家实收有多条候选，需人工核对。");
  return {
    order: numericText(main.idStr ?? main.id),
    children: main.subOrders.map(child => ({
      order: numericText(child.idStr ?? child.id),
      quantity: numericText(child.quantity),
      promotions: (Array.isArray(child.promotionInfo) ? child.promotionInfo : []).flatMap(
        group => (Array.isArray(group?.content) ? group.content : [])
          .map(item => item?.value).filter(value => typeof value === "string" && value.length <= 200),
      ),
    })),
    consumer: price(panel.params?.price),
    merchant: price(merchant[0]?.params?.price),
    versions,
  };
}
"""


def order_id(value):
    if not isinstance(value, str) or not ORDER_NO.fullmatch(value):
        raise ValueError("订单号必须为 10 至 25 位的原始数字文本。")
    return value


def cents(value):
    text = re.sub(r"[\s￥¥]", "", str(value)).replace("−", "-")
    if not AMOUNT.fullmatch(text):
        raise ValueError("金额格式无法核对。")
    return int(Decimal(text.replace(",", "")) * 100)


def yuan(value):
    return f"{Decimal(value).scaleb(-2):.2f}" if value is not None else None


def one_amount(rows, names, *, required=True):
    found = [row["amount"] for row in rows if row["name"] in names]
    if not found and not required:
        return None
    if len(found) != 1:
        raise ValueError("订单汇总金额缺失或存在歧义。")
    return cents(found[0])


def line_result(line):
    amount = line["amount"]
    return {
        "名称": line["name"],
        "金额": yuan(cents(amount)) if amount not in (None, "") else None,
        "子项": [line_result(child) for child in line["children"]],
    }


def price_result(rows, buyer):
    original = one_amount(rows, {"商品总价"})
    actual = one_amount(rows, {"实付款", "合计"})
    pending = one_amount(rows, {DEFERRED}, required=False)
    if min(original, actual, pending if pending is not None else 0) < 0:
        raise ValueError("订单汇总金额为负值，需核对。")
    if buyer not in (None, "") and cents(buyer) != actual:
        raise ValueError("优惠明细实付与订单摘要不一致。")
    adjustments = [
        line for line in rows
        if line["name"] not in {"商品总价", "实付款", "合计", DEFERRED}
        and not (line["name"] == "用户实付" and line["amount"] in (None, "") and pending is not None)
    ]
    if original + sum(cents(line["amount"]) for line in adjustments) != actual + (pending or 0):
        raise ValueError("订单分项合计与实付或待付不符。")
    return {
        "商品总价": yuan(original),
        "消费者实付": yuan(actual),
        "先用后付待付": yuan(pending),
        "订单金额分项": [line_result(line) for line in adjustments],
    }


def normalize(result, requested):
    if not isinstance(result, dict):
        raise ValueError("订单结果格式无效。")
    if result.get("error"):
        raise ValueError(result["error"])
    main = order_id(result["order"])
    children = {}
    for entry in result["children"]:
        child = order_id(entry["order"])
        qty = re.fullmatch(r"[xX×]?\s*([0-9]+)", entry["quantity"])
        if child in children or not qty or int(qty[1]) < 1:
            raise ValueError("子订单编号或件数无法核对。")
        children[child] = {"子订单号": child, "件数": int(qty[1]), "优惠说明": entry["promotions"]}
    if not children or (requested != main and requested not in children):
        raise ValueError("返回结果与所查订单号不一致。")
    versions = [price_result(rows, result["consumer"]) for rows in result["versions"]]
    if not versions:
        raise ValueError("页面未返回可识别的优惠明细。")
    if any(version_key(version) != version_key(versions[0]) for version in versions[1:]):
        raise ValueError("订单的两种优惠展示结构不一致，需核对。")
    merchant = result["merchant"]
    return {
        "查询订单号": requested,
        "查询层级": "主订单" if requested == main else "子订单",
        "主订单号": main,
        "金额层级": "整笔主订单",
        **versions[0],
        "商家实收": yuan(cents(merchant)) if merchant not in (None, "") else None,
        "子订单": list(children.values()) if requested == main else [children[requested]],
    }


def version_key(version):
    def lines_key(lines):
        return sorted(
            json.dumps([line["名称"], line["金额"], lines_key(line["子项"])], ensure_ascii=False)
            for line in lines
        )

    return (
        version["商品总价"], version["消费者实付"], version["先用后付待付"],
        lines_key(version["订单金额分项"]),
    )


def verify_shop(page, shop):
    from playwright.sync_api import expect

    parsed = urlsplit(page.url)
    if (
        parsed.scheme != "https" or parsed.netloc != "qn.taobao.com"
        or parsed.path.rstrip("/") != urlsplit(SOLD).path
    ):
        raise ValueError("请在指定的 Chrome 窗口登录千牛并打开已卖出的宝贝。")
    marker = page.get_by_text(shop, exact=True).and_(page.locator(":visible"))
    expect(marker).to_have_count(1, timeout=12_000)
    expect(marker).to_be_visible()


def read_order(page, requested, shop, seller):
    verify_shop(page, shop)
    params = urlencode({"bizOrderId": requested, "sifg": "0", "isQnNew": "true", "isHideNick": "true"})
    response = page.evaluate(READ_DETAIL, {"url": f"{DETAIL}?{params}", "drawer": DRAWER, "seller": seller})
    verify_shop(page, shop)
    return normalize(response, requested)


def collect(port, requested, shop, seller):
    from playwright.sync_api import Error as BrowserError
    from playwright.sync_api import sync_playwright

    with sync_playwright() as playwright:
        try:
            browser = playwright.chromium.connect_over_cdp(f"http://127.0.0.1:{port}", timeout=10_000)
            pages = [
                page for context in browser.contexts for page in context.pages
                if page.url.split("?", 1)[0].split("#", 1)[0].rstrip("/") == SOLD
            ]
            if len(pages) != 1:
                raise ValueError("专用 Chrome 中应只打开一个千牛「已卖出的宝贝」页。")
            return read_order(pages[0], requested, shop, seller)
        except (BrowserError, AssertionError) as error:
            raise ValueError(
                f"浏览器、店铺身份或详情页面暂不可核对（{type(error).__name__}）。"
            ) from None


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("order", nargs="?", help="平台原订单号文本")
    parser.add_argument("--shop", help="千牛页面可见的准确店铺显示名")
    parser.add_argument("--port", type=int, help="独立 Chrome 的本机调试端口")
    parser.add_argument("--seller-id", help="可选，额外比对平台返回的卖家编号")
    parser.add_argument("--out", type=Path, help="新建本地 JSON 文件，真实查询必填")
    parser.add_argument("--demo", action="store_true", help="试跑虚构订单")
    args = parser.parse_args(argv)
    if args.demo and any((args.order, args.shop, args.port, args.seller_id)):
        parser.error("--demo 只使用虚构数据。")
    if not args.demo and (
        args.order is None or not (args.shop or "").strip() or not 1 <= (args.port or 0) <= 65535
        or args.out is None
    ):
        parser.error("真实查询需要订单号、--shop、--port 和 --out。")
    try:
        if args.out is not None and (args.out.suffix.lower() != ".json" or args.out.exists()):
            raise ValueError("--out 须指向尚不存在的本地 JSON 文件。")
        if args.demo:
            result = normalize(json.loads(FIXTURE.read_text(encoding="utf-8")), DEMO_ORDER)
        else:
            result = collect(args.port, order_id(args.order), args.shop.strip(), args.seller_id)
        serialized = json.dumps(result, ensure_ascii=False, indent=2)
        if args.out is None:
            print(serialized)
        else:
            args.out.parent.mkdir(parents=True, exist_ok=True)
            with args.out.open("x", encoding="utf-8") as stream:
                stream.write(serialized + "\n")
            print("已取得并核对优惠明细，结果已保存至指定的本地文件。")
    except (ValueError, OSError, TypeError, KeyError, ImportError) as error:
        print(f"查询待核。{error}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
