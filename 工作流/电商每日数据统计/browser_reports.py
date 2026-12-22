"""通过已登录的本机 Chrome 调用平台的报表导出界面。"""

from collections import Counter
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import re
from time import monotonic
from urllib.parse import parse_qs, urlencode, urlsplit

from playwright.sync_api import TimeoutError as BrowserTimeout
from playwright.sync_api import expect


SHANGHAI = timezone(timedelta(hours=8))
SYCM = "https://sycm.taobao.com"
TAOBAO_SAVED = SYCM + "/lyone/auto_analysis/my_space?tab=fetch"
JD = "https://jdsz.jd.com/szweb/view"
JD_QUEUE = JD + "/reports-center/download-center.html"
JD_PAGES = {
    "overview": JD + "/tradeAnalysis/tradeSummary.html",
    "flow": JD + "/view-source/view-flow.html",
    "spu": JD + "/product/productDetail.html",
}
JD_QUEUE_NAMES = {"flow": "流量来源", "spu": "商品明细"}
STAMP = re.compile(r"\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}")
DAY = re.compile(r"\d{4}-\d{2}-\d{2}")
QUEUE_STATUS = re.compile(r"生成中|等待生成|排队中|已生成|已完成|失败|下载")
SUFFIXES = {".csv", ".xls", ".xlsx", ".zip"}


def visible_text(scope, text):
    return scope.get_by_text(text, exact=True).and_(scope.locator(":visible"))


def open_page(page, url, shop):
    page.goto(url, wait_until="domcontentloaded", timeout=30_000)
    check_shop(page, url, shop)


def origin(url):
    parsed = urlsplit(url)
    return parsed.scheme, parsed.netloc


def check_shop(page, expected_url, shop):
    if origin(page.url) != origin(expected_url):
        raise ValueError("页面跳出了平台，请先在专用浏览器登录。")
    name = visible_text(page, shop)
    try:
        expect(name).to_have_count(1, timeout=20_000)
        expect(name).to_be_visible()
    except AssertionError:
        raise ValueError("页面未显示唯一的指定店铺，请核对店铺、权限和登录状态。") from None


def save_download(page, button, folder):
    with page.expect_download(timeout=90_000) as pending:
        button.click(timeout=15_000)
    download = pending.value
    suffix = Path(download.suggested_filename).suffix.lower()
    if suffix not in SUFFIXES:
        raise ValueError("下载得到未知格式，请查看原导出结果。")
    target = folder / ("原件" + suffix)
    download.save_as(str(target))
    if not target.stat().st_size:
        raise ValueError("平台返回空文件。")
    return target


def saved_row(page, name):
    # 生意参谋可能把取数列表渲染在同源 iframe 中。
    deadline = monotonic() + 20
    while monotonic() < deadline:
        matches = []
        for frame in page.frames:
            if origin(frame.url) == origin(SYCM):
                matches.extend(
                    frame.locator("tr:visible").filter(has=visible_text(frame, name)).all()
                )
        if len(matches) == 1:
            return matches[0]
        if len(matches) > 1:
            break
        page.wait_for_timeout(250)
    raise ValueError("请在生意参谋个人空间核对唯一的同名已保存报表。")


def signed_report_url(url):
    parsed = urlsplit(url)
    host = parsed.hostname or ""
    domains = ("aliyuncs.com", "alicloud.com", "alicdn.com", "taobao.com", "alibaba.com")
    return (
        parsed.scheme == "https"
        and not parsed.username
        and not parsed.password
        and any(host == domain or host.endswith("." + domain) for domain in domains)
    )


def download_taobao_saved(page, shop, name, folder):
    open_page(page, TAOBAO_SAVED, shop)
    row = saved_row(page, name)
    editor = visible_text(row, "编辑")
    try:
        # 只读取已保存报表的 ID，模板日期由平台的每日自动更新功能维护。
        editor.click(timeout=10_000)
        page.wait_for_url(re.compile(r"[?&]reportId=\d+(?:&|$)"), timeout=15_000)
    except BrowserTimeout:
        raise ValueError("未能打开已保存报表设置，请核对个人空间的模板权限。") from None
    ids = parse_qs(urlsplit(page.url).query).get("reportId", [])
    if origin(page.url) != origin(SYCM) or len(ids) != 1 or not ids[0].isdigit():
        raise ValueError("未能核对已保存报表的身份。")
    open_page(page, TAOBAO_SAVED, shop)
    row = saved_row(page, name)
    if re.search("数据生成中|报表生成中|等待生成|暂无数据", row.inner_text()):
        raise ValueError("生意参谋报表尚未生成，请稍后重跑单表。")
    button = visible_text(row, "下载")
    button.click(timeout=10_000)
    link_api = SYCM + "/lyone/fetchData/queryDownloadUrl.json?" + urlencode({"reportId": ids[0]})
    for _ in range(40):
        reply = page.request.get(link_api, timeout=10_000, max_redirects=0)
        try:
            if not reply.ok:
                raise ValueError("生意参谋下载记录不可读，请核对权限。")
            payload = reply.json()
        finally:
            reply.dispose()
        data = payload.get("data") or {}
        url = data.get("url")
        if str(data.get("status")) == "1" and isinstance(url, str) and url:
            break
        page.wait_for_timeout(3000)
    else:
        raise ValueError("生意参谋导出仍在生成，请先核对原任务。")
    if not signed_report_url(url):
        raise ValueError("平台返回了未知的下载地址，请在生意参谋核对。")
    response = page.request.get(url, timeout=60_000, max_redirects=0)
    try:
        content = response.body() if response.ok else b""
    finally:
        response.dispose()
    if not content.startswith(b"PK\x03\x04"):
        raise ValueError("生意参谋未返回有效的 XLSX 文件。")
    target = folder / "原件.xlsx"
    target.write_bytes(content)
    return target


def download_taobao_product(page, shop, day, folder):
    query = urlencode({"dateRange": f"{day}|{day}", "dateType": "day"})
    url = f"{SYCM}/cc/item_rank?{query}"
    open_page(page, url, shop)
    expect(page.locator("body")).to_contain_text("统计时间", timeout=30_000)
    expect(page.locator("body")).to_contain_text(day, timeout=30_000)
    if parse_qs(urlsplit(page.url).query).get("dateRange") != [f"{day}|{day}"]:
        raise ValueError("商品排行页面日期与所选业务日不符。")
    button = page.locator("a.sycm-cc-item-rank-download:visible")
    return save_download(page, button, folder)


def download_taobao_keywords(page, shop, day, folder, path):
    query = urlencode({"dateRange": f"{day}|{day}", "dateType": "day", "device": "2"})
    open_page(page, f"{path}?{query}", shop)
    expect(page.locator("body")).to_contain_text(day, timeout=30_000)
    if parse_qs(urlsplit(page.url).query).get("dateRange") != [f"{day}|{day}"]:
        raise ValueError("店铺关键词页面日期与业务日不符。")
    return save_download(page, visible_text(page, "下载"), folder)


def jd_select_day(page, day):
    tags = page.locator("li.jmt-combo-date-picker-list-tag:visible")
    for key in ("实时", "昨天"):
        tags.filter(has_text=re.compile(f"^\\s*{key}\\s*$")).click(timeout=15_000)
    page.get_by_role("button", name="查询", exact=True).click(timeout=15_000)
    date_echo = page.locator(".jmt-combo-date-picker-echo-item:visible").filter(
        has_text=re.compile(r"^\s*当前[：:]")
    )
    expect(date_echo).to_contain_text(day, timeout=30_000)
    if set(DAY.findall(date_echo.inner_text())) != {day}:
        raise ValueError("商智页面回显日期与所选业务日不符。")


def jd_confirm(page):
    return page.locator(":is(.jmt-dialog-portal, [role=dialog]) button:visible").filter(
        has_text=re.compile(r"^\s*确定\s*$")
    )


def jd_export_controls(page, kind):
    if kind == "spu":
        visible_text(page, "SPU").click(timeout=15_000)
    label = "下载" if kind == "spu" else "下载数据"
    trigger = page.get_by_role("button", name=label, exact=True)
    if kind == "overview":
        page.locator('[class*="summary-card-index-main-info"]:visible').filter(
            has_text=re.compile(r"\d")
        ).first.wait_for(timeout=60_000)
        trigger.hover(timeout=30_000)
        page.locator("span.jmt-dropdown-option-label:visible").filter(
            has_text=re.compile(r"^\s*分天下载\s*$")
        ).click(timeout=15_000)
    else:
        trigger.click(timeout=30_000)
        values = ("segment", "0", "level4") if kind == "flow" else ("segment", "0")
        for value in values:
            radio = page.locator(f'input[type=radio][value="{value}"]:visible')
            radio.check(timeout=15_000)
            expect(radio).to_be_checked()
    return jd_confirm(page)


def jd_queue_rows(page, kind, day):
    rows = []
    for row in page.locator("tr:visible").all():
        text = " ".join(row.inner_text().split())
        stamp = STAMP.search(text)
        report_days = set(DAY.findall(STAMP.sub("", text)))
        if (
            JD_QUEUE_NAMES[kind] in text
            and "分天下载" in text
            and (kind != "spu" or "不包括对比时间" in text)
            and report_days == {day}
            and stamp is not None
        ):
            key = " ".join(QUEUE_STATUS.sub("", text).split())
            time = datetime.fromisoformat(stamp[0]).replace(tzinfo=SHANGHAI)
            rows.append((key, time, text, row))
    return rows


def jd_await_export(page, kind, shop, day, before, started, folder):
    deadline = monotonic() + (720 if kind == "spu" else 180)
    while monotonic() < deadline:
        check_shop(page, JD_QUEUE, shop)
        rows = [
            row for row in jd_queue_rows(page, kind, day)
            if row[1] >= started - timedelta(minutes=2)
        ]
        counts = Counter(row[0] for row in rows)
        new = [row for row in rows if counts[row[0]] > before[row[0]]]
        if len(new) > 1:
            raise ValueError("下载中心出现多个相符任务，请核对本次任务后再下载。")
        if new:
            _, _, text, row = new[0]
            if "失败" in text:
                raise ValueError("京东商智报告生成失败，请查看下载中心原任务。")
            if "已生成" in text or "已完成" in text:
                return save_download(page, visible_text(row, "下载"), folder)
        page.wait_for_timeout(3000)
        page.get_by_role("button", name="刷新", exact=True).click(timeout=15_000)
    raise ValueError("京东下载中心仍未得到可核对的本次报表。请先核对原任务，避免重复提交。")


def download_jd(page, kind, shop, day, folder, state_path):
    if kind != "overview" and state_path.exists():
        state = json.loads(state_path.read_text(encoding="utf-8"))
        open_page(page, JD_QUEUE, shop)
        page.locator("table:visible").first.wait_for(timeout=20_000)
        return jd_await_export(
            page, kind, shop, day, Counter(state["before"]),
            datetime.fromisoformat(state["started"]), folder,
        )
    open_page(page, JD_PAGES[kind], shop)
    jd_select_day(page, day)
    button = jd_export_controls(page, kind)
    if kind == "overview":
        return save_download(page, button, folder)
    queue = page.context.new_page()
    try:
        open_page(queue, JD_QUEUE, shop)
        queue.locator("table:visible").first.wait_for(timeout=20_000)
        expect(queue.get_by_role("button", name="刷新", exact=True)).to_be_visible(timeout=20_000)
        before = Counter(row[0] for row in jd_queue_rows(queue, kind, day))
        started = datetime.now(SHANGHAI)
        with state_path.open("x", encoding="utf-8") as stream:
            json.dump({"before": before, "started": started.isoformat()}, stream, ensure_ascii=False)
        button.click(timeout=15_000)
        return jd_await_export(queue, kind, shop, day, before, started, folder)
    finally:
        queue.close()
