"""品牌新享三渠道商品统计与单表导出。"""

from __future__ import annotations

import argparse
import json
import math
import re
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from openpyxl import Workbook, load_workbook
from openpyxl.formatting.rule import DataBarRule
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.worksheet.table import Table, TableStyleInfo

DEFAULT_URL = "https://qn.taobao.com/home.htm/qianniu-alimama-ppxx/"
CHANNELS = ("新客礼金", "新品礼金", "老客礼金")
HEADERS = ("礼金渠道", "商品ID", "报名时间", "费率", "星级", "首单礼金金额（元）")
SAMPLE = Path(__file__).resolve().parents[1] / "samples" / "benefits.json"


def validate_source_url(url: str) -> None:
    parts = urlsplit(url)
    if (
        parts.scheme != "https"
        or parts.netloc != "qn.taobao.com"
        or parts.path.rstrip("/") != "/home.htm/qianniu-alimama-ppxx"
    ):
        raise ValueError("仅允许淘宝品牌新享页面链接")


def load_payload(json_path: Path) -> dict:
    payload = json.loads(json_path.read_text(encoding="utf-8"))
    if not isinstance(payload, dict) or not isinstance(payload.get("rows"), list):
        raise ValueError("礼金渠道明细 JSON 结构无效")  # noqa: TRY004 - 统一报告输入文件格式错误
    if not isinstance(payload.get("summary"), dict):
        raise ValueError("礼金渠道明细 JSON 缺少 summary")  # noqa: TRY004 - 同上
    return payload


def validate_payload(payload: dict) -> None:
    rows = payload["rows"]
    summary = payload["summary"]
    expected = sum(item["row_count"] for item in summary.get("channels", []))
    if expected != len(rows) or summary.get("row_count") != len(rows):
        raise ValueError(
            f"明细数量与摘要不一致：rows={len(rows)}, summary={summary.get('row_count')}, "
            f"channels={expected}"
        )
    required = {
        "channel",
        "product_id",
        "signup_time",
        "fee_rate",
        "stars",
        "first_order_gift_amount",
    }
    for index, row in enumerate(rows, start=1):
        missing = required - row.keys()
        if missing:
            raise ValueError(f"第{index}条记录缺少字段：{sorted(missing)}")
        if row["channel"] not in CHANNELS:
            raise ValueError(f"第{index}条记录渠道无效：{row['channel']}")


def _parse_datetime(value: str) -> datetime:
    return datetime.strptime(value, "%Y-%m-%d %H:%M:%S")  # noqa: DTZ007 - Excel 需要无时区的页面原时间


def validate_complete(payload: dict) -> None:
    validate_payload(payload)
    summary = payload["summary"]
    if summary.get("filter_status") != "生效中" or summary.get("detail_failure_count") != 0:
        raise ValueError("须明确限定生效中并确认详情全部读取成功")
    if [item["channel"] for item in summary["channels"]] != list(CHANNELS):
        raise ValueError("三渠道摘要不完整或顺序错误")
    for item in summary["channels"]:
        rows = [row for row in payload["rows"] if row["channel"] == item["channel"]]
        if len(rows) != item["row_count"] or len({row["marketing_id"] for row in rows}) != len(
            rows
        ):
            raise ValueError("渠道内营销ID重复或数量不匹配")
        shown = sum(row["first_order_gift_amount"] is not None for row in rows)
        if shown != item["amount_shown_count"]:
            raise ValueError("渠道内金额显示数量不匹配")
        for row in rows:
            for field in ("product_id", "marketing_id"):
                if not isinstance(row[field], str) or not re.fullmatch("[0-9]+", row[field]):
                    raise ValueError("请用纯数字文本表示商品ID和营销ID")
            for field in ("fee_rate", "stars", "first_order_gift_amount"):
                value = row[field]
                if value is not None and (
                    type(value) not in (int, float) or not math.isfinite(value) or value < 0
                ):
                    raise ValueError(f"{field} 数值无效")


def merge_passes(read_pass, page_size: int = 10) -> tuple[list, int, int]:
    """同渠道按营销ID取并集，页数或总量变化时停止。"""
    unique = {}
    expected = None
    for attempt in range(1, 6):
        pages = read_pass()
        if not pages:
            if expected is not None:
                raise ValueError("重读时总数变化")
            return [], 0, attempt
        if (
            any(len(page) != page_size for page in pages[:-1])
            or not 1 <= len(pages[-1]) <= page_size
        ):
            raise ValueError("分页行数异常")
        total = (len(pages) - 1) * page_size + len(pages[-1])
        if expected is not None and total != expected:
            raise ValueError("重读时总数变化")
        expected = total
        for page in pages:
            for row in page:
                mid = row["marketing_id"]
                if mid in unique and unique[mid] != row:
                    raise ValueError("同一营销ID的明细发生变化")
                unique[mid] = row
        if len(unique) == expected:
            return list(unique.values()), len(pages), attempt
        if len(unique) > expected:
            raise ValueError("唯一营销ID超过页面总数")
    raise ValueError("五次读取后营销ID仍不足")


def parse_gift_amount(text: str) -> float | None:
    for pattern in (
        r"[¥￥]\s*(\d+(?:\.\d+)?)\s*首单礼金",
        r"首单礼金[：:\s]*[¥￥]\s*(\d+(?:\.\d+)?)",
    ):
        match = re.search(pattern, text)
        if match:
            return float(match.group(1))
    if "首单礼金" in text:
        raise ValueError("发现首单礼金但无法识别金额")
    return None


def assemble(read_channel, read_amount) -> dict:
    rows, summaries, amounts = [], [], {}
    for channel in CHANNELS:
        items, pages, passes = merge_passes(lambda name=channel: read_channel(name))
        for item in items:
            product_id = item["product_id"]
            if product_id not in amounts:
                amounts[product_id] = read_amount(product_id)
            rows.append(
                {**item, "channel": channel, "first_order_gift_amount": amounts[product_id]}
            )
        summaries.append(
            {
                "channel": channel,
                "row_count": len(items),
                "page_count": pages,
                "passes": passes,
                "star_blank_count": sum(item["stars"] is None for item in items),
                "amount_shown_count": sum(
                    amounts[item["product_id"]] is not None for item in items
                ),
            }
        )
    return {
        "rows": rows,
        "summary": {
            "filter_status": "生效中",
            "row_count": len(rows),
            "detail_failure_count": 0,
            "unique_product_id_count": len(amounts),
            "channels": summaries,
        },
    }


def build_workbook(payload: dict, output_dir: Path) -> Path:
    validate_complete(payload)
    rows = sorted(
        payload["rows"],
        key=lambda row: (
            CHANNELS.index(row["channel"]),
            -_parse_datetime(row["signup_time"]).timestamp(),
            row["product_id"],
        ),
    )
    summary = payload["summary"]
    output_dir.mkdir(parents=True, exist_ok=True)
    output_path = output_dir / "淘宝品牌新享统计.xlsx"

    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "礼金渠道统计"
    sheet.sheet_view.showGridLines = False
    sheet.freeze_panes = "A6"

    sheet.merge_cells("A1:F1")
    sheet["A1"] = "淘宝品牌新享三礼金渠道商品统计"
    sheet["A1"].fill = PatternFill("solid", fgColor="1F4E78")
    sheet["A1"].font = Font(name="Microsoft YaHei", size=16, bold=True, color="FFFFFF")
    sheet["A1"].alignment = Alignment(vertical="center")
    sheet.row_dimensions[1].height = 26

    channel_text = "，".join(
        f"{item['channel']} {item['row_count']} 条（金额显示 {item['amount_shown_count']} 条）"
        for item in summary["channels"]
    )
    notes = (
        "仅含生效中的新客、新品和老客礼金",
        f"共 {len(rows)} 条，{channel_text}",
        "页面未显示星级或首单礼金时对应单元格留空。",
    )
    for row_number, text in enumerate(notes, start=2):
        sheet.merge_cells(start_row=row_number, start_column=1, end_row=row_number, end_column=6)
        cell = sheet.cell(row=row_number, column=1, value=text)
        cell.font = Font(name="Microsoft YaHei", size=10, color="5B6573")
        cell.alignment = Alignment(vertical="center", wrap_text=True)
        sheet.row_dimensions[row_number].height = 25 if row_number > 2 else 20

    for column, value in enumerate(HEADERS, start=1):
        cell = sheet.cell(row=5, column=column, value=value)
        cell.fill = PatternFill("solid", fgColor="0F6B8A")
        cell.font = Font(name="Microsoft YaHei", size=10, bold=True, color="FFFFFF")
        cell.alignment = Alignment(horizontal="center", vertical="center")

    for row_number, item in enumerate(rows, start=6):
        values = (
            item["channel"],
            str(item["product_id"]),
            _parse_datetime(item["signup_time"]),
            item["fee_rate"],
            item["stars"],
            item["first_order_gift_amount"],
        )
        for column, value in enumerate(values, start=1):
            cell = sheet.cell(row=row_number, column=column, value=value)
            cell.font = Font(name="Microsoft YaHei", size=10, color="1F2937")
            cell.alignment = Alignment(vertical="center")
        sheet.cell(row=row_number, column=2).number_format = "@"
        sheet.cell(row=row_number, column=3).number_format = "yyyy-mm-dd hh:mm:ss"
        sheet.cell(row=row_number, column=4).number_format = "0%"
        sheet.cell(row=row_number, column=5).number_format = "0"
        sheet.cell(row=row_number, column=6).number_format = "¥#,##0.00"

    if rows:
        last_row = len(rows) + 5
        table = Table(
            displayName="TaobaoBrandNewBenefits",
            ref=f"A5:F{last_row}",
        )
        table.tableStyleInfo = TableStyleInfo(
            name="TableStyleMedium2",
            showFirstColumn=False,
            showLastColumn=False,
            showRowStripes=True,
            showColumnStripes=False,
        )
        sheet.add_table(table)
        sheet.conditional_formatting.add(
            f"F6:F{last_row}",
            DataBarRule(start_type="min", end_type="max", color="4F81BD", showValue=True),
        )
    widths = {"A": 14, "B": 18, "C": 21, "D": 10, "E": 9, "F": 21}
    for column, width in widths.items():
        sheet.column_dimensions[column].width = width

    with output_path.open("xb") as file:
        workbook.save(file)
    workbook.close()
    verify_workbook(output_path, expected_rows=len(rows))
    return output_path


def verify_workbook(path: Path, *, expected_rows: int) -> None:
    workbook = load_workbook(path, read_only=True, data_only=True)
    try:
        if workbook.sheetnames != ["礼金渠道统计"]:
            raise ValueError(f"工作表不符合单表合同：{workbook.sheetnames}")
        sheet = workbook["礼金渠道统计"]
        if sheet.max_row != expected_rows + 5 or sheet.max_column != len(HEADERS):
            raise ValueError("工作簿行列数回读不一致")
        headers = tuple(sheet.cell(row=5, column=index).value for index in range(1, 7))
        if headers != HEADERS:
            raise ValueError(f"工作簿表头回读不一致：{headers}")
        for row_number in range(6, sheet.max_row + 1):
            product_id = sheet.cell(row=row_number, column=2).value
            if not isinstance(product_id, str) or not product_id.isdigit():
                raise ValueError(f"第{row_number}行商品ID没有按文本保存")
    finally:
        workbook.close()


def read_channel(page, channel: str) -> list:
    page.goto(DEFAULT_URL, wait_until="domcontentloaded")
    validate_source_url(page.url)
    page.get_by_text(channel, exact=True).click()
    status = page.locator("th:visible").filter(
        has_text=re.compile("全部状态|审核中|待投放|生效中|暂停中|商家操作暂停")
    )
    if "生效中" not in status.inner_text():
        status.click()
        page.locator("li:visible, [role=option]:visible, [role=menuitem]:visible").filter(
            has_text=re.compile(r"^\s*生效中\s*$")
        ).click()
    status.filter(has_text="生效中").wait_for()
    page.wait_for_timeout(800)
    table = page.locator("table:visible").filter(has_text="报名时间").filter(has_text="全部费率")
    headers = table.locator("thead th").all_inner_texts()

    def find_column(label: str):
        return next((i for i, header in enumerate(headers) if label in header), None)

    signup, rate, stars = (find_column(label) for label in ("报名时间", "全部费率", "全部星级"))
    if signup is None or rate is None:
        raise ValueError("礼金商品表头已变化")
    if re.search(r"暂无数据|暂无商品", table.inner_text()):
        return []

    next_button = page.get_by_role("button", name=re.compile("下一页"))
    pager = next_button.locator("..")
    numbers = [int(t) for t in pager.locator("a").all_inner_texts() if t.strip().isdigit()]
    if not numbers or 1 not in numbers:
        raise ValueError("无法确认分页起点")
    pager.locator("a").filter(has_text=re.compile(r"^\s*1\s*$")).click()
    page.wait_for_timeout(500)
    pages = []
    rows = table.locator("tbody tr:visible")
    for index in range(1, max(numbers) + 1):
        validate_source_url(page.url)
        rows.first.wait_for()
        items = []
        for row in rows.all():
            text = row.inner_text()
            pid = re.search(r"商品ID[\s:：]+([0-9]+)", text)
            mid = re.search(r"营销ID[\s:：]+([0-9]+)", text)
            if not pid or not mid or "生效中" not in text:
                raise ValueError("商品ID、营销ID或生效状态无法核对")
            cells = row.locator("td")
            fee = re.search(r"([\d.]+)%", cells.nth(rate).inner_text())
            star = None
            if stars is not None:
                view = cells.nth(stars).locator('[mx-view*="mx-effects/star"]')
                if view.count():
                    star = re.search(r"[?&]num=([\d.]+)", view.get_attribute("mx-view") or "")
            items.append(
                {
                    "marketing_id": mid.group(1),
                    "product_id": pid.group(1),
                    "signup_time": cells.nth(signup).inner_text().strip(),
                    "fee_rate": float(fee.group(1)) / 100 if fee else None,
                    "stars": float(star.group(1)) if star else None,
                }
            )
        pages.append(items)
        if index == max(numbers):
            if next_button.is_enabled() and "disabled" not in (
                next_button.get_attribute("class") or ""
            ):
                raise ValueError("最后页仍可翻页，停止统计")
            break
        previous = rows.all_inner_texts()
        next_button.click()
        for _ in range(80):
            page.wait_for_timeout(200)
            current = rows.all_inner_texts()
            if current and current != previous and all("营销ID" in text for text in current):
                break
        else:
            raise RuntimeError("礼金商品翻页超时")
    return pages


def read_amount(page, pid: str):
    if not re.fullmatch("[0-9]+", pid):
        raise ValueError("无效商品ID")
    response = page.goto(
        f"https://item.taobao.com/item.htm?id={pid}", wait_until="domcontentloaded"
    )
    url = urlsplit(page.url)
    if (
        not response
        or not response.ok
        or url.scheme != "https"
        or url.netloc != "item.taobao.com"
        or parse_qs(url.query).get("id") != [pid]
    ):
        raise RuntimeError("详情页读取失败或发生跳转，请手动核对")
    page.get_by_text(re.compile("立即购买|加入购物车")).first.wait_for()
    text = page.locator("body").inner_text()
    if re.search("请重新登录|安全验证|访问受限", text):
        raise RuntimeError("请先在本机完成验证")
    return parse_gift_amount(text)


def collect(port: int) -> dict:
    from playwright.sync_api import sync_playwright

    with sync_playwright() as playwright:
        browser = playwright.chromium.connect_over_cdp(f"http://127.0.0.1:{port}")
        targets = [
            tab
            for context in browser.contexts
            for tab in context.pages
            if tab.url.split("?")[0].split("#")[0].rstrip("/") == DEFAULT_URL.rstrip("/")
        ]
        if len(targets) != 1:
            raise RuntimeError("请仅打开一个已登录的品牌新享页面")
        page = targets[0].context.new_page()
        try:
            return assemble(
                lambda name: read_channel(page, name), lambda pid: read_amount(page, pid)
            )
        finally:
            page.close()


def main() -> None:
    parser = argparse.ArgumentParser(description="只读统计品牌新享三个礼金渠道并生成 Excel")
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--demo", action="store_true", help="使用虚构礼金样例")
    source.add_argument("--from-json", type=Path, help="以礼金渠道明细 JSON 重建 Excel")
    source.add_argument("--port", type=int, help="仅连接本机本人已授权的品牌新享页面")
    parser.add_argument("--output-dir", type=Path, help="新建的结果目录")
    args = parser.parse_args()
    if args.port is not None:
        if not 1 <= args.port <= 65535:
            parser.error("端口必须在 1 到 65535 之间")
        data = collect(args.port)
    else:
        data = load_payload(SAMPLE if args.demo else args.from_json)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S_%f")
    folder = args.output_dir or Path("output") / f"品牌新享_{stamp}"
    folder.mkdir(parents=True, exist_ok=False)
    output = build_workbook(data, folder)
    if args.port is not None:
        (folder / "礼金渠道明细.json").write_text(
            json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8"
        )
    summary = json.dumps(data["summary"], ensure_ascii=False, indent=2)
    (folder / "统计摘要.json").write_text(summary, encoding="utf-8")
    print(f"共 {len(data['rows'])} 条，Excel 已回读 {output}")


if __name__ == "__main__":
    main()
