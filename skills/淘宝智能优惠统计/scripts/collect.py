"""读取智能优惠活动商品，按页面总数核对后导出本地明细。"""

from __future__ import annotations

import argparse
import asyncio
import csv
import json
import math
import re
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import TYPE_CHECKING
from urllib.parse import urlsplit

if TYPE_CHECKING:
    from playwright.async_api import Page

ALLOWED_HOST = "myseller.taobao.com"
ALLOWED_PATH = "/home.htm/whale-accountant/redShopDiscount"
SAMPLE = Path(__file__).resolve().parents[1] / "samples" / "pages.json"
FIELDS = ("商品ID", "状态", "近30日成交额", "近30日购买人数")


def validate_url(url: str) -> None:
    from urllib.parse import urlsplit

    parts = urlsplit(url)
    if parts.scheme != "https" or parts.netloc != ALLOWED_HOST or parts.path != ALLOWED_PATH:
        raise ValueError("仅允许淘宝卖家后台智能优惠活动链接")


def parse_number(text: str, *, integer: bool = False):
    value = text.strip().replace(",", "").replace("￥", "").replace("¥", "")
    if not value:
        return None
    return int(value) if integer else float(value)


def parse_cells(cells: list[str]) -> dict:
    if not isinstance(cells, list) or len(cells) < 5:
        raise ValueError("商品表的列结构已变化")
    item = re.search(r"商品ID[\s:：]+([0-9]+)\b", cells[1])
    status = cells[4].strip()
    if not item or not status or status.startswith(("=", "+", "-", "@")):
        raise ValueError("商品ID或状态无效")
    turnover = parse_number(cells[2])
    buyers = parse_number(cells[3], integer=True)
    if turnover is not None and not math.isfinite(turnover):
        raise ValueError("成交额无效")
    if buyers is not None and buyers < 0:
        raise ValueError("购买人数无效")
    return dict(zip(FIELDS, (item.group(1), status, turnover, buyers), strict=True))


def summarize(pages: list, total: int, page_size: int) -> tuple[list[dict], dict]:
    if type(total) is not int or type(page_size) is not int or total < 0 or page_size <= 0:
        raise ValueError("总数和每页数量不合法")
    if len(pages) != math.ceil(total / page_size):
        raise ValueError("页数与页面总数不一致")
    records = []
    for index, rows in enumerate(pages):
        if len(rows) != min(page_size, total - index * page_size):
            raise ValueError(f"第{index + 1}页商品数量不一致")
        records.extend(parse_cells(cells) for cells in rows)

    ids = {item["商品ID"] for item in records}
    if len(records) != total or len(ids) != total:
        raise ValueError("商品ID重复或记录不完整")
    counts = Counter(item["状态"] for item in records)
    return records, {
        "row_count": len(records),
        "unique_product_id_count": len(ids),
        "page_size": page_size,
        "page_count": len(pages),
        "status_counts": dict(sorted(counts.items())),
        "blank_turnover_count": sum(item["近30日成交额"] is None for item in records),
        "blank_buyer_count": sum(item["近30日购买人数"] is None for item in records),
    }


async def drawer_total(page: Page) -> int:
    validate_url(page.url)
    drawer = page.locator("div.next-drawer-body:visible")
    if await drawer.count() != 1:
        raise RuntimeError("请手动打开一个活动的商品列表并保持可见")
    text = await drawer.inner_text()
    match = re.search(r"共\s*([\d,]+)\s*项数据", text)
    if not match:
        raise RuntimeError("无法识别商品总数")
    return int(match.group(1).replace(",", ""))


async def set_page_size_50(page: Page) -> int:
    combo = page.get_by_role("combobox", name="请选择每页显示几条")
    if await combo.get_attribute("aria-valuetext") != "50":
        await combo.click()
        await page.locator("li[role='option']").filter(has_text=re.compile(r"^50$")).click()
        await page.wait_for_timeout(2_000)
    label = await page.locator("button.next-pagination-item.next-current").get_attribute(
        "aria-label"
    )
    match = re.search(r"共(\d+)页", label or "")
    if not match:
        raise RuntimeError("无法识别页面总页数")
    return int(match.group(1))


async def wait_page(page: Page, page_number: int, total_pages: int):
    await page.wait_for_function(
        """
        ([expected, total]) => {
          const current = document.querySelector('button.next-pagination-item.next-current');
          return current && current.textContent.trim() === String(expected)
            && (current.getAttribute('aria-label') || '').includes(`共${total}页`);
        }
        """,
        arg=[page_number, total_pages],
        timeout=30_000,
    )
    rows = page.locator("div.next-drawer-body tbody tr.next-table-row")
    await rows.first.wait_for(state="visible", timeout=30_000)
    return rows


async def collect(port: int) -> tuple[list[dict], dict]:
    from playwright.async_api import async_playwright

    async with async_playwright() as playwright:
        browser = await playwright.chromium.connect_over_cdp(f"http://127.0.0.1:{port}")
        tabs = [
            page
            for context in browser.contexts
            for page in context.pages
            if urlsplit(page.url).path == ALLOWED_PATH and urlsplit(page.url).netloc == ALLOWED_HOST
        ]
        if len(tabs) != 1:
            raise RuntimeError("本机须且仅须打开一个已登录的智能优惠活动页")
        page = tabs[0]
        total = await drawer_total(page)
        if not total:
            return summarize([], total, 50)
        count = await set_page_size_50(page)
        if count != math.ceil(total / 50):
            raise RuntimeError("页数与商品总数不一致")
        pages = []
        for number in range(1, count + 1):
            rows = await wait_page(page, number, count)
            if await drawer_total(page) != total:
                raise RuntimeError("读取期间商品总数发生变化")
            cells = await rows.evaluate_all(
                """nodes => nodes.map(row => Array.from(
                  row.querySelectorAll("td[role='gridcell']")
                ).map(cell => (cell.innerText || '').trim()))"""
            )
            if not cells:
                raise RuntimeError(f"第{number}页无商品")
            pages.append(cells)
            if number < count:
                old_id = parse_cells(cells[0])["商品ID"]
                await page.locator(
                    "div.next-drawer-body:visible button.next-pagination-item.next-next"
                ).click()
                for _ in range(100):
                    text = await rows.first.inner_text()
                    item = re.search(r"商品ID[\s:：]+([0-9]+)\b", text)
                    if item and item.group(1) != old_id:
                        break
                    await page.wait_for_timeout(300)
                else:
                    raise RuntimeError(f"第{number + 1}页加载超时")
        return summarize(pages, total, 50)


def write_outputs(output_dir: Path, records: list[dict], summary: dict) -> None:
    output_dir.mkdir(parents=True, exist_ok=False)
    (output_dir / "商品明细.json").write_text(
        json.dumps(records, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    (output_dir / "统计摘要.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    with (output_dir / "商品明细.csv").open("w", encoding="utf-8-sig", newline="") as file:
        writer = csv.DictWriter(
            file,
            fieldnames=["商品ID", "状态", "近30日成交额", "近30日购买人数"],
        )
        writer.writeheader()
        writer.writerows(records)


def main() -> None:
    parser = argparse.ArgumentParser(description="只读核对淘宝智能优惠活动的分页商品")
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--demo", action="store_true", help="使用虚构分页样例")
    source.add_argument("--from-json", type=Path, help="本地分页 JSON")
    source.add_argument("--port", type=int, help="仅连接本机本人已授权的活动标签页")
    parser.add_argument("--output-dir", type=Path, help="新建的结果目录")
    args = parser.parse_args()
    if args.port is not None:
        if not 1 <= args.port <= 65535:
            parser.error("端口必须在 1 到 65535 之间")
        records, summary = asyncio.run(collect(args.port))
    else:
        data = json.loads((SAMPLE if args.demo else args.from_json).read_text(encoding="utf-8"))
        records, summary = summarize(data["pages"], data["total"], data["page_size"])
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S_%f")
    output_dir = args.output_dir or Path("output") / f"智能优惠_{stamp}"
    write_outputs(output_dir, records, summary)
    print(json.dumps(summary, ensure_ascii=False))
    print(f"结果目录 {output_dir}")


if __name__ == "__main__":
    main()
