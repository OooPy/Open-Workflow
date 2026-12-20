"""关键词市场数据、可选的本品加购率和本地 Excel 报告。"""

from __future__ import annotations

import argparse
import json
import math
import re
import urllib.parse
from datetime import datetime, timezone
from pathlib import Path

from openpyxl import Workbook, load_workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

SAMPLES = Path(__file__).resolve().parents[1] / "samples"
ENTRY = "https://one.alimama.com/index.html#!/insight/search/traffic-analysis/index"
COLUMNS = (
    "关键词",
    "搜索指数",
    "竞争指数",
    "搜/竞比",
    "市场均价(元)",
    "市场转化率",
    "本品访客",
    "本品加购率%",
    "最大展现出价",
    "高展现出价",
    "判定",
    "建议出价",
)

CDP_EXTRACT_FN = r"""
async () => {
  for (let i = 0; i < 40; i++) {
    if (document.body.innerText.includes('词的特性') || document.body.innerText.includes('暂无数据')) break;
    await new Promise(r => setTimeout(r, 200));
  }
  const t = document.body.innerText;
  if (/请重新登录|安全验证|访问受限/.test(t)) throw new Error('请人工完成登录验证');
  if (!t.includes('词的特性')) {
    if (t.includes('暂无数据')) return { no_data: true };
    throw new Error('页面未就绪');
  }
  const out = {};
  const charSec = (t.split('词的特性')[1] || '').split('流量趋势')[0];
  const nums0 = (charSec.split('。')[0].match(/[（(]\s*([\d,]+)\s*[)）]/g) || []);
  if (nums0.length >= 1) out.search_index = parseInt(nums0[0].replace(/[()（）,\s]/g,''));
  if (nums0.length >= 2) out.competition_index = parseInt(nums0[1].replace(/[()（）,\s]/g,''));
  const mP = charSec.match(/平均出价为\s*([\d.]+)/); if (mP) out.avg_price = parseFloat(mP[1]);
  const mC = charSec.match(/平均点击转化为\s*([\d.]+%)/); if (mC) out.click_cvr = mC[1];
  const mI = charSec.match(/展现指数（即类目下获得的付费曝光量）为\s*(\d+)/); if (mI) out.impression_index = parseInt(mI[1]);
  const mT = charSec.match(/(节促热搜词|流量黑马词|行业热门词|洼地机会词|长尾词|品牌词)/); if (mT) out.word_type = mT[1];
  const mW = charSec.match(/周环比\s*(-?[\d.]+%)/); if (mW) out.weekly_trend = mW[1];
  const compSec = (t.split('竞争情况')[1] || '').split('人群特征')[0];
  const mL = compSec.match(/\n\s*(激烈|中等|较小|极小)/); if (mL) out.competition_level = mL[1];
  const mBR = compSec.match(/出价在\s*\[([\d.]+),([\d.]+)\]\s*元获得的展现量最多/); if (mBR) out.best_price_range = `${mBR[1]}~${mBR[2]}`;
  const mTR = compSec.match(/出价在\s*\[([\d.]+),([\d.]+)\]\s*元宝贝拿到的平均展现量/); if (mTR) out.top_price_range = `${mTR[1]}~${mTR[2]}`;
  return out;
}
"""

# 判定规则（与 SKILL.md 一致）
SEARCH_TOO_SMALL = 5000  # 搜索指数低于此值 = 市场太小


def encode_words(words: list[str]) -> None:
    """打印一批词的流量解析 URL。"""
    base = "https://one.alimama.com/index.html#!/insight/search/traffic-analysis/index?word="
    for i, w in enumerate(words, 1):
        print(f"{i}|{w}|{base}{urllib.parse.quote(w)}")


def grade_word(si: int, ci: int, cvr: float, my_cart: float = 0) -> tuple[str, str]:
    """判定一个词值不值得投。返回 (判定文本, 颜色hex)。"""
    if si < SEARCH_TOO_SMALL:
        return "不投(市场太小)", "F2F2F2"
    ratio = si / ci if ci else 0
    # 本品加购率加分：≥5% 可上调一档
    bonus = my_cart >= 5
    if ratio >= 15 and cvr >= 1.2:
        return "★值得投(蓝海)", "C6EFCE"
    if (ratio >= 8 and cvr >= 1.0) or (ratio >= 8 and bonus):
        return "○可投(中等)", "FFEB9C"
    if cvr >= 1.5 or (cvr >= 1.2 and bonus):
        return "○可投(转化高)", "C6EFCE"
    return "△谨慎(红海)", "FCE4D6"


def suggest_price(avg_price: float, grade_text: str) -> str:
    """建议出价 = 均价 × 1.2~1.5。"""
    if "不投" in grade_text:
        return "-"
    low = round(avg_price * 1.2, 2)
    high = round(avg_price * 1.5, 2)
    return f"{low}~{high}元"


def check_row(row: dict) -> None:
    word = row.get("word")
    if not isinstance(word, str) or not word.strip():
        raise ValueError("关键词缺失")
    if row.get("no_data") is True:
        if {"search_index", "competition_index", "avg_price", "click_cvr"} & row.keys():
            raise ValueError("无数据标记与行情字段冲突")
        return
    for field in ("search_index", "competition_index"):
        if type(row.get(field)) is not int or row[field] < 0:
            raise ValueError(f"请检查 {field}")
    price = row.get("avg_price")
    if type(price) not in (int, float) or not math.isfinite(price) or price < 0:
        raise ValueError("平均出价无效")
    cvr = row.get("click_cvr")
    if (
        not isinstance(cvr, str)
        or not re.fullmatch(r"\d+(?:\.\d+)?%", cvr)
        or float(cvr[:-1]) > 100
    ):
        raise ValueError("点击转化率须为 0% 到 100% 的百分数")


def collect(port: int, words: list[str]) -> list[dict]:
    from playwright.sync_api import sync_playwright

    if (
        not 1 <= len(words) <= 30
        or len(set(words)) != len(words)
        or any(not w.strip() for w in words)
    ):
        raise ValueError("每批限 1 至 30 个非空且不重复的关键词")
    with sync_playwright() as playwright:
        browser = playwright.chromium.connect_over_cdp(f"http://127.0.0.1:{port}")
        tabs = [
            tab
            for context in browser.contexts
            for tab in context.pages
            if tab.url.split("?")[0].rstrip("/") == ENTRY
        ]
        if len(tabs) != 1:
            raise RuntimeError("请仅打开一个已登录的流量解析页面")
        rows = []
        for word in words:
            page = tabs[0].context.new_page()
            try:
                url = ENTRY + "?word=" + urllib.parse.quote(word, safe="")
                page.goto(url, wait_until="domcontentloaded")
                data = page.evaluate(CDP_EXTRACT_FN)
                if page.url != url:
                    raise RuntimeError("页面地址发生变化，请检查登录状态和匹配词")
                row = {"word": word, **data}
                check_row(row)
                rows.append(row)
            finally:
                page.close()
    return rows


def load_plan(path: Path | None) -> dict:
    if path is None:
        return {}
    result = {}
    for plan in json.loads(path.read_text(encoding="utf-8"))["plans"]:
        for item in plan["推荐关键词"]:
            word = item["关键词"]
            if word in result and result[word] != item:
                raise ValueError("同一关键词的本品数据冲突")
            rate = item.get("加购率%")
            if rate is not None and (type(rate) not in (int, float) or not 0 <= rate <= 100):
                raise ValueError("加购率须为 0 到 100 的数字")
            result[word] = item
    return result


def report_row(row: dict, mine: dict) -> tuple[list, str]:
    if row.get("no_data") is True:
        return [
            row["word"],
            *([None] * 5),
            mine.get("访客"),
            mine.get("加购率%"),
            None,
            None,
            "暂无数据",
            None,
        ], "F2F2F2"
    si, ci = row["search_index"], row["competition_index"]
    ratio = round(si / ci, 1) if ci else None
    cvr = float(row["click_cvr"][:-1])
    grade, color = grade_word(si, ci, cvr, mine.get("加购率%") or 0)
    return [
        row["word"],
        si,
        ci,
        ratio,
        row["avg_price"],
        row["click_cvr"],
        mine.get("访客"),
        mine.get("加购率%"),
        row.get("best_price_range"),
        row.get("top_price_range"),
        grade,
        suggest_price(row["avg_price"], grade),
    ], color


def build_report(
    jsonl_path: Path,
    product_id: str = "",
    shop: str = "",
    my_kw_json: Path | None = None,
    out_dir: Path | None = None,
) -> Path:
    rows = [
        json.loads(line)
        for line in jsonl_path.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    for row in rows:
        check_row(row)
    if not rows or len({row["word"] for row in rows}) != len(rows):
        raise ValueError("请提供非空且无重复词的行情文件")
    plan = load_plan(my_kw_json)
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "关键词市场分析"
    sheet.append([f"关键词市场行情分析  {shop}  {product_id}".rstrip()])
    sheet.merge_cells("A1:L1")
    sheet["A1"].font = Font(bold=True, size=13, color="1F4E79")
    sheet.append(COLUMNS)
    for cell in sheet[2]:
        cell.font = Font(bold=True, color="FFFFFF")
        cell.fill = PatternFill("solid", fgColor="4472C4")
        cell.alignment = Alignment(horizontal="center")
    for row in sorted(rows, key=lambda r: -r.get("search_index", -1)):
        values, color = report_row(row, plan.get(row["word"], {}))
        sheet.append(values)
        for cell in sheet[sheet.max_row]:
            if isinstance(cell.value, str):
                cell.data_type = "s"
            cell.fill = PatternFill("solid", fgColor=color)
    for index, width in enumerate((24, 12, 12, 10, 16, 14, 12, 16, 17, 17, 24, 16), 1):
        sheet.column_dimensions[get_column_letter(index)].width = width
    sheet.freeze_panes = "A3"
    sheet.auto_filter.ref = f"A2:L{sheet.max_row}"
    folder = out_dir or Path("output")
    folder.mkdir(parents=True, exist_ok=True)
    output = folder / "关键词市场行情.xlsx"
    with output.open("xb") as file:
        workbook.save(file)
    workbook.close()
    saved = load_workbook(output, read_only=True, data_only=True)
    try:
        if saved.active.max_row != len(rows) + 2 or saved.active.max_column != len(COLUMNS):
            raise ValueError("报告行列数回读不一致")
    finally:
        saved.close()
    return output


def main() -> None:
    parser = argparse.ArgumentParser(description="淘宝关键词流量解析与本地报告")
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--demo", action="store_true", help="使用虚构行情和加购样例")
    source.add_argument("--encode", nargs="+", help="仅生成流量解析链接")
    source.add_argument("--cdp-fn", action="store_true", help="仅打印页面读取函数供检查")
    source.add_argument("--report", type=Path, help="本地行情 JSONL 文件")
    source.add_argument("--query", nargs="+", help="查询本人已授权的 1 至 30 个关键词")
    parser.add_argument("--port", type=int, help="本机已登录流量解析页面的端口，配合 --query")
    parser.add_argument("--my-kw-json", type=Path, help="可选的本品关键词数据")
    parser.add_argument("--out-dir", "--output-dir", type=Path, help="新建的结果目录")
    args = parser.parse_args()
    if bool(args.query) != (args.port is not None):
        parser.error("--query 与 --port 必须成对提供")
    if args.encode:
        encode_words(args.encode)
        return
    if args.cdp_fn:
        print(CDP_EXTRACT_FN)
        return
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S_%f")
    folder = args.out_dir or Path("output") / f"关键词_{stamp}"
    source_file = args.report
    plan = args.my_kw_json
    if args.demo:
        source_file = SAMPLES / "market.jsonl"
        plan = plan or SAMPLES / "product.json"
    if args.query and not 1 <= args.port <= 65535:
        parser.error("端口必须在 1 到 65535 之间")
    folder.mkdir(parents=True, exist_ok=False)
    if args.query:
        data = collect(args.port, args.query)
        source_file = folder / "行情.jsonl"
        with source_file.open("x", encoding="utf-8") as file:
            for item in data:
                print(json.dumps(item, ensure_ascii=False), file=file)
    output = build_report(source_file, my_kw_json=plan, out_dir=folder)
    print(f"Excel 已回读 {output}")


if __name__ == "__main__":
    main()
