"""按用户自己核对的页面配置导出一张报表。"""

from collections import Counter
import csv
from hashlib import sha256
import json
from pathlib import Path
from string import Template
import subprocess
from time import monotonic
from urllib.parse import urlsplit

from playwright.sync_api import expect

from browser_reports import check_shop, open_page, save_download, SUFFIXES


HOSTS = {
    "taobao": {"sycm.taobao.com", "qn.taobao.com", "myseller.taobao.com", "b.alipay.com",
               "dmp.taobao.com", "one.alimama.com", "trade.taobao.com"},
    "jd": {"jdsz.jd.com", "jzt.jd.com", "wares-jdm.jd.com", "shop.jd.com",
           "vcnew.jd.com", "vcsetting.jd.com", "o.jdl.com"},
}


def profile_url(url, platform):
    parsed = urlsplit(url)
    if parsed.scheme != "https" or parsed.netloc not in HOSTS[platform]:
        raise ValueError("下载配置只接受对应平台的 HTTPS 后台地址。")
    return url


def read_profile(path, report_id):
    profile = json.loads(path.read_text(encoding="utf-8-sig"))
    if not isinstance(profile, dict) or profile.get("report") != report_id:
        raise ValueError("本机配置应为 JSON 对象，且 report 必须与所选报表 ID 一致。")
    return profile


def render(value, variables):
    return Template(value).substitute(variables)


def ui_steps(page, steps, variables, report):
    for step in steps:
        locator = page.locator(render(step["selector"], variables))
        action = step["action"]
        if action == "click":
            locator.click(timeout=15_000)
        elif action == "hover":
            locator.hover(timeout=15_000)
        elif action == "fill":
            locator.fill(render(step["value"], variables), timeout=15_000)
        elif action == "select":
            locator.select_option(label=render(step["value"], variables), timeout=15_000)
        elif action == "press":
            locator.press(step.get("key", "Enter"), timeout=15_000)
        elif action == "read_text":
            expect(locator).to_contain_text(render(step["value"], variables), timeout=20_000)
        elif action == "read_value":
            expect(locator).to_have_value(render(step["value"], variables), timeout=20_000)
        else:
            raise ValueError(f"未知报表页面步骤 {action}")
        profile_url(page.url, report.platform)


def queue_entries(page, queue, variables):
    required = [render(text, variables) for text in queue["match"]]
    if not required or not all(required):
        raise ValueError("下载队列须配置非空的任务匹配条件。")
    entries = []
    for row in page.locator(queue["rows"]).all():
        if row.is_visible() and all(text in row.inner_text() for text in required):
            key = row.locator(queue["key"]).inner_text(timeout=5000).strip()
            if not key:
                raise ValueError("任务行缺少身份字段。")
            entries.append((key, row))
    return entries


def download_from_queue(context, queue_cfg, report, variables, state, key, click, folder):
    url = profile_url(render(queue_cfg["url"], variables), report.platform)
    page = context.new_page()
    try:
        open_page(page, url, variables["shop"])
        page.locator(queue_cfg["ready"]).wait_for(timeout=30_000)
        if state.exists():
            saved = json.loads(state.read_text(encoding="utf-8"))
            if saved["profile"] != key:
                raise ValueError("已有导出任务的下载配置已变化，请先核对原任务。")
            before = Counter(saved["before"])
        else:
            before = Counter(item for item, _ in queue_entries(page, queue_cfg, variables))
            with state.open("x", encoding="utf-8") as stream:
                json.dump({"profile": key, "before": before}, stream, ensure_ascii=False)
            click()
        deadline = monotonic() + 180
        while monotonic() < deadline:
            check_shop(page, url, variables["shop"])
            entries = queue_entries(page, queue_cfg, variables)
            counts = Counter(item for item, _ in entries)
            new_rows = [row for item, row in entries if counts[item] > before[item]]
            if len(new_rows) > 1:
                raise ValueError("平台出现多个相符的下载任务，请核对本次任务。")
            if new_rows:
                row = new_rows[0]
                if queue_cfg.get("failed") and queue_cfg["failed"] in row.inner_text():
                    raise ValueError("平台报告本次任务失败，请核对原回执。")
                button = row.locator(queue_cfg["download"])
                if button.count() == 1 and button.is_visible() and button.is_enabled():
                    return save_download(page, button, folder)
            page.wait_for_timeout(3000)
            page.locator(queue_cfg["refresh"]).click(timeout=15_000)
        raise ValueError("原导出任务仍待核，重跑将继续查询原任务。")
    finally:
        page.close()


def download_profile(page, report, profile, variables, state, folder):
    url = profile_url(render(profile.get("url") or report.target, variables), report.platform)
    checks = profile["checks"]
    if not checks or any(item["action"] not in {"read_text", "read_value"} for item in checks):
        raise ValueError("请配置平台报表名称以及适用的日期或快照范围回读。")
    export = profile["export"]
    mode = export["mode"]
    if mode not in {"download", "queue", "table"}:
        raise ValueError("导出方式必须为 download、queue 或 table。")
    locator = page.locator(render(export["selector"], variables))
    if not (mode == "queue" and state.exists()):
        open_page(page, url, variables["shop"])
        ui_steps(page, profile.get("steps", []), variables, report)
        ui_steps(page, checks, variables, report)
        check_shop(page, url, variables["shop"])
    if mode == "download":
        return save_download(page, locator, folder)
    if mode == "table":
        expect(locator).to_have_count(1, timeout=15_000)
        entries = []
        for row in locator.locator("tr:visible").all():
            cells = row.locator("th:visible, td:visible").all_inner_texts()
            if cells:
                entries.append(cells)
        if len(entries) < 2:
            raise ValueError("未读到表头及数据行，请核对平台是否已出数。")
        target = folder / "原件.csv"
        with target.open("x", encoding="utf-8-sig", newline="") as stream:
            csv.writer(stream).writerows(entries)
        return target
    key = sha256(
        json.dumps([profile, variables], sort_keys=True, ensure_ascii=False).encode("utf-8")
    ).hexdigest()
    return download_from_queue(
        page.context, export["queue"], report, variables, state, key,
        lambda: locator.click(timeout=15_000), folder,
    )


def run_provider(profile, variables, folder):
    executable = Path(profile["program"])
    if not executable.is_absolute() or not executable.is_file() or executable.suffix.lower() in {
        ".cmd", ".bat", ".ps1",
    }:
        raise ValueError("请将 program 设为本机可信连接器的可执行文件绝对路径。")
    variables = {**variables, "output": str(folder)}
    command = [str(executable), *(render(arg, variables) for arg in profile["args"])]
    try:
        result = subprocess.run(
            command, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            timeout=600, check=False,
        )
    except subprocess.TimeoutExpired:
        raise ValueError("本机连接器超时，请查连接器原回执。") from None
    if result.returncode:
        raise ValueError(f"本机连接器返回 {result.returncode}，请查本地连接器的运行记录。")
    files = [
        file for file in folder.iterdir()
        if file.is_file() and not file.is_symlink()
        and file.suffix.lower() in SUFFIXES.union({".json"})
    ]
    if len(files) != 1 or files[0].stat().st_size == 0:
        raise ValueError("连接器须在指定目录生成一份非空原件。")
    return files[0].rename(folder / ("原件" + files[0].suffix.lower()))
