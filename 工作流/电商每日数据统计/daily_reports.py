"""每次下载一张淘宝或京东报表并保存原件。"""

import argparse
from datetime import date, datetime, timedelta
from hashlib import file_digest, sha256
import json
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
from uuid import uuid4

from download_catalog import ALIASES, CATALOG

ROOT = Path(__file__).resolve().parent
TABLE_CHECKS = {
    "taobao-shop-daily": "shop", "taobao-shop-flow": "flow", "taobao-product-data": "product",
    "jd-shop-daily": "overview", "jd-flow-sources": "flow", "jd-product-detail": "spu",
    "jd-self-shop-daily": "overview", "jd-self-product-detail": "spu",
}
MODE_NAMES = {"sycm": "个人空间模板", "taobao_product": "内置页面", "taobao_keywords": "内置页面", "jd": "内置页面",
              "profile": "店铺页面配置", "provider": "授权连接器"}
LOOKBACK = {"15 日分天": 15, "近 30 日": 30}
EXPLICIT_WINDOW = {"日期窗", "分日日期窗", "交易时间窗", "滚动窗口", "近三个月滚动",
                   "下单时间近 30 日", "单据日期近 30 日", "创建时间近 30 日至当前"}


def digest(path):
    with path.open("rb") as stream:
        return file_digest(stream, "sha256").hexdigest()


def check_download(path):
    with path.open("rb") as stream:
        sample = stream.read(4096)
    suffix = path.suffix.lower()
    if not sample or sample.lstrip().startswith(b"<"):
        raise ValueError("平台返回了空文件或网页内容。")
    if suffix in {".zip", ".xlsx"} and not sample.startswith((b"PK\x03\x04", b"PK\x05\x06")):
        raise ValueError("平台返回的文件类型与报表后缀不匹配。")
    if suffix == ".xls" and not sample.startswith(b"\xd0\xcf\x11\xe0"):
        raise ValueError("平台返回的 XLS 文件头不匹配。")
    if suffix == ".json":
        rows = json.loads(path.read_text(encoding="utf-8-sig"))
        if not isinstance(rows, (dict, list)) or not rows:
            raise ValueError("连接器返回的 JSON 缺少报表内容。")


def download(report, args, state_path, scratch):
    from playwright.sync_api import Error as BrowserError
    from playwright.sync_api import sync_playwright

    from browser_reports import (
        download_jd, download_taobao_keywords, download_taobao_product, download_taobao_saved,
    )
    from download_profile import download_profile, run_provider

    variables = {"report": args.report, "shop": args.shop, "date": args.day,
                 "start": args.start_day, "end": args.day}
    if report.mode == "provider":
        return run_provider(args.profile_data, variables, scratch)
    with sync_playwright() as playwright:
        try:
            browser = playwright.chromium.connect_over_cdp(
                f"http://127.0.0.1:{args.port}", timeout=10_000,
            )
        except BrowserError:
            raise ValueError("连不上指定的本机 Chrome，请检查启动参数和端口。") from None
        if len(browser.contexts) != 1:
            raise ValueError("请在独立的 Chrome 配置中保留一个已登录的浏览器会话。")
        page = browser.contexts[0].new_page()
        try:
            if args.profile_data:
                return download_profile(page, report, args.profile_data, variables, state_path, scratch)
            if report.mode == "jd":
                return download_jd(page, report.target, args.shop, args.day, scratch, state_path)
            if report.mode == "sycm":
                return download_taobao_saved(page, args.shop, args.name or report.target, scratch)
            if report.mode == "taobao_keywords":
                return download_taobao_keywords(page, args.shop, args.day, scratch, report.target)
            return download_taobao_product(page, args.shop, args.day, scratch)
        except (BrowserError, AssertionError) as exc:
            raise ValueError(
                f"平台页面或导出未就绪 ({type(exc).__name__})。请核对店铺、日期和原任务。"
            ) from None
        finally:
            if not page.is_closed():
                page.close()


def verify_table(args, report, raw, result):
    check = subprocess.run(
        [
            sys.executable, "-B", "-X", "utf8", str(ROOT / "report_files.py"),
            report.platform, TABLE_CHECKS[args.report], str(raw), args.day, args.shop, str(result),
        ],
        check=False,
    )
    if check.returncode:
        raise ValueError("原件的日期、店铺或表头未通过内容校验。")


def run_report(args, today):
    from filelock import FileLock, Timeout

    report = CATALOG[args.report]
    yesterday = (today - timedelta(days=1)).isoformat()
    snapshot_or_current = report.window == "时点快照" or args.report == "jd-self-order-export"
    if args.start_day > args.day or args.day > (today.isoformat() if snapshot_or_current else yesterday):
        raise ValueError("报表的开始或结束日期超出可用范围。")
    shop_key = sha256(args.shop.encode("utf-8")).hexdigest()[:16]
    period = args.day if args.start_day == args.day else f"{args.start_day}_{args.day}"
    folder = args.out.resolve() / period / shop_key / args.report
    folder.mkdir(parents=True, exist_ok=True)
    state = folder / "导出任务.json"
    receipt = folder / "回执.json"
    template = hashlib_profile(args.profile_data) if args.profile_data else (args.name or report.target)
    try:
        with FileLock(folder / ".run.lock", timeout=0):
            if receipt.exists():
                record = json.loads(receipt.read_text(encoding="utf-8"))
                raw = folder / record["原件"]
                if (
                    raw.parent != folder
                    or record["店铺"] != args.shop
                    or record["报表"] != args.report
                    or record["日期"] != args.day
                    or record["开始日期"] != args.start_day
                    or record["模板"] != template
                    or digest(raw) != record["原件校验"]
                    or (
                        bool(record.get("结果")) != args.check_table
                        or (args.check_table and digest(folder / "结果.json") != record["结果校验"])
                    )
                ):
                    raise ValueError("已有报表回执校验失败，请核对输出目录。")
                return receipt
            if not args.profile_data and not state.exists() and report.mode in {"sycm", "jd"} and args.day != yesterday:
                raise ValueError("内置商智和淘宝日更模板的首次下载按昨日取数。")
            with TemporaryDirectory(dir=folder) as location:
                scratch = Path(location)
                raw = download(report, args, state, scratch)
                result = scratch / "结果.json"
                try:
                    check_download(raw)
                    if args.check_table:
                        verify_table(args, report, raw, result)
                except ValueError as error:
                    candidate = folder / f"待核-{uuid4().hex}{raw.suffix}"
                    shutil.move(raw, candidate)
                    raise ValueError(f"{error} 待核原件保存在 {candidate}") from None
                record = {
                    "报表": args.report,
                    "日期": args.day,
                    "开始日期": args.start_day,
                    "店铺": args.shop,
                    "模板": template,
                    "来源": (
                        "连接器" if report.mode == "provider"
                        else args.profile_data["export"]["mode"] if args.profile_data
                        else "平台报表"
                    ),
                    "原件": raw.name,
                    "原件校验": digest(raw),
                }
                if args.check_table:
                    record.update({"结果": result.name, "结果校验": digest(result)})
                    result.replace(folder / result.name)
                scratch_receipt = scratch / receipt.name
                scratch_receipt.write_text(
                    json.dumps(record, ensure_ascii=False, indent=2), encoding="utf-8",
                )
                raw.replace(folder / raw.name)
                scratch_receipt.replace(receipt)
    except Timeout:
        raise ValueError("这家店的同一日报表正在执行，请稍后查看原结果。") from None
    return receipt


def hashlib_profile(profile):
    return sha256(json.dumps(profile, ensure_ascii=False, sort_keys=True).encode("utf-8")).hexdigest()


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--list", action="store_true", help="列出可独立下载的报表 ID")
    parser.add_argument("report", metavar="报表ID", nargs="?", help="一次选择一张报表")
    parser.add_argument("--describe", action="store_true", help="显示所选报表的下载流程")
    parser.add_argument("--platform", choices=("taobao", "jd"), help="仅列出指定平台")
    parser.add_argument("--shop", help="报表后台可见的精确店铺显示名")
    parser.add_argument("--port", type=int, help="本机 Chrome 独立配置的调试端口")
    parser.add_argument("--date", type=date.fromisoformat, help="业务结束日期，日表默认北京时间昨日")
    parser.add_argument("--start", type=date.fromisoformat, help="日期窗的开始日期，用于店铺页面配置和连接器")
    parser.add_argument("--profile", type=Path, help="自己店铺的页面或授权连接器配置")
    parser.add_argument("--check-table", action="store_true", help="为支持的报表额外校验数据列和业务日")
    parser.add_argument("--name", help="仅用于淘宝个人空间，指定用户自己保存的报表名称")
    parser.add_argument("--out", type=Path, default=ROOT / "output", help="本地输出目录")
    args = parser.parse_args(argv)
    if args.list:
        for report_id, report in CATALOG.items():
            if not args.platform or args.platform == report.platform:
                print(f"{report_id}\t{report.title}\t{MODE_NAMES[report.mode]}")
        return 0
    args.report = ALIASES.get(args.report, args.report)
    if args.report not in CATALOG:
        parser.error("请选择一张报表。用 --list 查看报表 ID。")
    report = CATALOG[args.report]
    if args.describe:
        print(f"{report.title}｜{report.source}｜{report.window}｜{MODE_NAMES[report.mode]}\n{report.route}")
        if report.target.startswith("https://"):
            print(report.target)
        return 0
    if not args.shop or not args.shop.strip() or (
        report.mode != "provider" and not 1 <= (args.port or 0) <= 65535
    ):
        parser.error("请提供店铺显示名。网页导出还需提供本机 Chrome 端口。")
    if report.mode in {"profile", "provider"} and not args.profile:
        parser.error("该表需要 --profile。可先用 --describe 查看流程，配置范例见 README。")
    if args.name is not None and (report.mode != "sycm" or args.profile or not args.name.strip()):
        parser.error("--name 只用于淘宝个人空间已保存的报表。")
    if args.check_table and args.report not in TABLE_CHECKS:
        parser.error("该表默认保留平台原件和下载回执。")
    if args.start and not args.profile:
        parser.error("内置流程按单日运行，日期窗仅用于页面配置和连接器。")
    if args.check_table and args.start and args.start != args.date:
        parser.error("表格内容校验仅支持单日下载。")
    from browser_reports import SHANGHAI
    from download_profile import read_profile

    args.shop = args.shop.strip()
    today = datetime.now(SHANGHAI).date()
    default_day = today if report.window == "时点快照" else today - timedelta(days=1)
    end_day = args.date or default_day
    if args.profile and report.window in EXPLICIT_WINDOW and not args.start:
        parser.error("该表需要日期窗，请按平台字段提供 --start。可用 --date 修改结束日。")
    default_start = end_day - timedelta(days=LOOKBACK.get(report.window, 1) - 1)
    args.day = end_day.isoformat()
    args.start_day = (args.start or default_start).isoformat()
    try:
        args.profile_data = read_profile(args.profile, args.report) if args.profile else None
        receipt = run_report(args, today)
    except (OSError, ValueError, KeyError, TypeError) as exc:
        print(str(exc), file=sys.stderr)
        return 2
    print(f"已保存 {args.report} {args.day}，回执 {receipt}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
