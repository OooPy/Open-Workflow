"""生意参谋商品流量日报的分批清单、断点核验与合并。"""

import argparse
import csv
import json
import re
from datetime import date, datetime
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from xml.etree.ElementTree import ParseError
from zipfile import BadZipFile

from openpyxl import Workbook, load_workbook
from openpyxl.utils.exceptions import InvalidFileException


def resolve_ids(arg: str) -> list[str]:
    raw = arg.strip()
    path = Path(raw)
    text = path.read_text(encoding="utf-8-sig") if path.is_file() else raw
    seen, out = set(), []
    for tok in re.split(r"[,\s]+", text):
        t = tok.strip()
        if t and re.fullmatch(r"\d{4,}", t) and t not in seen:
            seen.add(t)
            out.append(t)
    return out


def chunks(seq, n):
    for i in range(0, len(seq), n):
        yield seq[i : i + n]


def rows_from(path):
    if path.suffix.lower() == ".csv":
        with path.open(encoding="utf-8-sig", newline="") as stream:
            yield from csv.reader(stream, strict=True)
        return
    book = load_workbook(path, read_only=True, data_only=False)
    try:
        for row in book.worksheets[0].iter_rows():
            if any(cell.data_type in {"f", "e"} for cell in row):
                raise ValueError("报表含公式或错误值，请核对后另存为纯值")
            yield [cell.value for cell in row]
    finally:
        book.close()


def clean(value):
    return "" if value is None else str(value).strip()


def read_table(path):
    try:
        rows = [row for row in rows_from(path) if any(clean(x) for x in row)]
    except (
        OSError,
        ValueError,
        KeyError,
        IndexError,
        BadZipFile,
        ParseError,
        csv.Error,
        InvalidFileException,
    ) as error:
        raise ValueError("文件读取失败，请检查编码和报表内容") from error
    if len(rows) < 2:
        raise ValueError("没有明细，请独立核验空报表")
    header = list(map(clean, rows[0]))
    if not all(header) or len(set(header)) != len(header):
        raise ValueError("列名缺失或重复")
    if any(len(row) != len(header) for row in rows[1:]):
        raise ValueError("明细与表头的列数不同")
    return header, rows[1:]


def append_text_safe(sheet, values):
    sheet.append(values)
    for cell in sheet[sheet.max_row]:
        if isinstance(cell.value, str):
            if len(cell.value) > 32767:
                raise ValueError("文本超过单元格容量")
            cell.data_type = "s"


def save_new(book, path):
    if path.suffix.lower() != ".xlsx":
        raise ValueError("结果文件须使用 .xlsx 扩展名")
    stream = BytesIO()
    book.save(stream)
    stream.seek(0)
    check = load_workbook(stream, read_only=True)
    try:
        for sheet in book:
            if check[sheet.title].max_row != sheet.max_row:
                raise ValueError("结果工作簿行数回读失败")
    finally:
        check.close()
    with path.open("xb") as dest:
        dest.write(stream.getvalue())


def split_plan(path, size):
    if not 1 <= size <= 10:
        raise ValueError("批量须为 1 到 10")
    raw = path.read_text(encoding="utf-8-sig")
    if not re.fullmatch(r"[0-9,\s]+", raw):
        raise ValueError("清单只接受数字、英文逗号和空白")
    given = list(dict.fromkeys(re.findall(r"[0-9]+", raw)))
    ids = resolve_ids(str(path))
    if not given or ids != given:
        raise ValueError("商品编号至少四位，或读取期间清单发生变化")
    return list(chunks(ids, size))


def unique_column(header, aliases):
    found = [
        i for i, c in enumerate(header) if re.sub(r"\s+", "", c.lower()) in aliases
    ]
    if len(found) != 1:
        raise ValueError("请检查商品编号和日期列，要求每种各一列")
    return found[0]


def verify_batch(path, ids, start, end):
    header, rows = read_table(path)
    if "_来源批次" in header:
        raise ValueError("输入疑似已合并")
    product = unique_column(
        header, {"商品id", "宝贝id", "商品编号", "itemid", "item_id"}
    )
    day = unique_column(header, {"日期", "统计日期", "数据日期", "date"})
    actual = set()
    for row in rows:
        raw_id = row[product]
        if isinstance(raw_id, (int, float)) and len(str(raw_id)) > 15:
            raise ValueError("长商品编号须以文本格式导出")
        actual.add(clean(raw_id))
        value = row[day]
        try:
            observed = (
                value.date()
                if isinstance(value, datetime)
                else date.fromisoformat(clean(value).replace("/", "-"))
            )
        except ValueError:
            raise ValueError("日期不是有效的年月日") from None
        if not start <= observed <= end:
            raise ValueError("数据日期超出请求范围")
    if actual != set(ids):
        raise ValueError(
            f"商品覆盖不一致，缺少 {len(set(ids) - actual)} 项，多出 {len(actual - set(ids))} 项"
        )
    return header, rows


def collect(ids_file, folder, start, end, size=10, output=None):
    if start > end or not folder.is_dir():
        raise ValueError("核对起止日期及现有报表目录")
    batches = split_plan(ids_file, size)
    header = None
    combined = []
    notes = []
    expected = {f"batch-{i:03}" for i in range(1, len(batches) + 1)}
    files = {}
    for path in folder.iterdir():
        if path.name.startswith("batch-") and path.suffix.lower() in {".csv", ".xlsx"}:
            if path.stem not in expected or path.stem in files or not path.is_file():
                raise ValueError("存在多余或同号批次，请核对目录")
            files[path.stem] = path
    for index, ids in enumerate(batches, 1):
        name = f"batch-{index:03}"
        item = {"batch": name, "ids": ids}
        notes.append(item)
        if name not in files:
            item["status"] = "待下载"
            continue
        try:
            columns, rows = verify_batch(files[name], ids, start, end)
            if header is not None and header != columns:
                raise ValueError("与前面批次列名或顺序不一致")
        except ValueError as error:
            item.update(status="待核对", reason=str(error))
            continue
        header = columns
        combined.extend([[name, *row] for row in rows])
        item.update(status="已核验", rows=len(rows))
    ready = all(item["status"] == "已核验" for item in notes)
    if ready and output is not None:
        book = Workbook()
        sheet = book.active
        sheet.title = "商品流量"
        append_text_safe(sheet, ["_来源批次", *header])
        for row in combined:
            append_text_safe(sheet, row)
        sheet.freeze_panes = "B2"
        sheet.auto_filter.ref = sheet.dimensions
        save_new(book, output)
    return {
        "complete": ready,
        "written": ready and output is not None,
        "verified_rows": len(combined),
        "batches": notes,
    }


def demo(folder, output):
    sample = json.loads(
        (Path(__file__).resolve().parents[1] / "examples/flow.json").read_text(
            encoding="utf-8"
        )
    )
    ids = folder / "products.txt"
    ids.write_text("\n".join(sample["ids"]), encoding="utf-8")
    for i, rows in enumerate(sample["batches"], 1):
        with (folder / f"batch-{i:03}.csv").open(
            "x", encoding="utf-8", newline=""
        ) as dest:
            csv.writer(dest).writerows([sample["header"], *rows])
    day = date.fromisoformat(sample["date"])
    return collect(ids, folder, day, day, 2, output)


def check_browser_plan(plan, items, start, end):
    if (
        not isinstance(plan, dict)
        or not isinstance(plan.get("account"), str)
        or not plan["account"].strip()
        or plan.get("start") != start.isoformat()
        or plan.get("end") != end.isoformat()
        or not isinstance(plan.get("reports"), list)
        or len(plan["reports"]) != len(items)
    ):
        raise ValueError("核对店铺显示名、日期和批次总数")
    names = set()
    for item, report in zip(items, plan["reports"]):
        if (
            not isinstance(report, dict)
            or report.get("batch") != item["batch"]
            or report.get("ids") != item["ids"]
            or not isinstance(report.get("name"), str)
            or not report["name"].strip()
            or report["name"] in names
            or not isinstance(report.get("file"), str)
            or Path(report["file"]).suffix.lower() not in {".xlsx", ".csv"}
        ):
            raise ValueError("核对批次、编号、唯一报表名和预期文件名")
        names.add(report["name"])
        if item["status"] == "待核对":
            raise ValueError("请先核对异常批次")


def locate_report(page, account, name):
    origin = "https://sycm.taobao.com/"
    if not page.url.startswith(origin):
        raise ValueError("页面已离开生意参谋")
    labels = page.get_by_text(account, exact=True)
    if labels.count() != 1 or not labels.is_visible():
        raise ValueError("店铺显示名不存在或不唯一")
    controls = []
    for frame in page.frames:
        if not frame.url.startswith(origin):
            continue
        marker = frame.get_by_text(name, exact=True)
        rows = frame.locator("tr:visible").filter(has=marker)
        if rows.count() > 1:
            raise ValueError("报表同名，无法选择")
        if rows.count() == 1:
            action = rows.get_by_text("下载", exact=True)
            if (
                action.count() != 1
                or not action.is_visible()
                or not action.is_enabled()
            ):
                raise ValueError("下载按钮未就绪或不唯一")
            controls.append(action)
    if len(controls) != 1:
        raise ValueError("请检查报表是否已就绪并在当前页唯一可见")
    return controls[0]


def download_pending(page, plan, items, start, end, folder):
    check_browser_plan(plan, items, start, end)
    for report, item in zip(plan["reports"], items):
        if item["status"] != "待下载":
            continue
        control = locate_report(page, plan["account"], report["name"])
        with page.expect_download(timeout=60000) as pending:
            control.click(timeout=10000)
        artifact = pending.value
        if artifact.suggested_filename != report["file"]:
            raise ValueError("文件名与本批记录不符，请核实原下载")
        suffix = Path(report["file"]).suffix.lower()
        with TemporaryDirectory(dir=folder) as scratch:
            path = Path(scratch) / ("report" + suffix)
            artifact.save_as(str(path))
            verify_batch(path, item["ids"], start, end)
            with (folder / (item["batch"] + suffix)).open("xb") as dest:
                dest.write(path.read_bytes())


def fetch(plan_path, port, state, start, end, folder):
    if not 1 <= port <= 65535:
        raise ValueError("请使用有效的本机端口")
    plan = json.loads(plan_path.read_text(encoding="utf-8-sig"))
    check_browser_plan(plan, state["batches"], start, end)
    if state["complete"]:
        return
    try:
        from playwright.sync_api import Error as BrowserError
        from playwright.sync_api import sync_playwright
    except ImportError:
        raise ValueError("可选网页下载需要 playwright") from None
    try:
        with sync_playwright() as pw:
            browser = pw.chromium.connect_over_cdp(
                f"http://127.0.0.1:{port}", timeout=10000
            )
            pages = [
                page
                for context in browser.contexts
                for page in context.pages
                if page.url.startswith("https://sycm.taobao.com/")
            ]
            if len(pages) != 1:
                raise ValueError("请只打开一个生意参谋取数报表页")
            download_pending(pages[0], plan, state["batches"], start, end, folder)
    except BrowserError:
        raise ValueError(
            "浏览器连接或下载未完成，先核对原任务、页面和已下载文件"
        ) from None


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--demo", action="store_true", help="虚构的两批离线样例")
    parser.add_argument("--ids", type=Path, help="商品编号文本文件")
    parser.add_argument("--folder", type=Path, help="当批独立报表目录")
    parser.add_argument("--start", type=date.fromisoformat)
    parser.add_argument("--end", type=date.fromisoformat)
    parser.add_argument("--size", type=int, default=10, help="每批 1 到 10 个商品")
    parser.add_argument(
        "--output", type=Path, help="指定新 .xlsx，仅全部批次通过才生成"
    )
    parser.add_argument("--download", type=Path, help="仅按授权清单下载已就绪的报表")
    parser.add_argument("--port", type=int, help="已授权的本机浏览器端口")
    args = parser.parse_args()
    if bool(args.download) != (args.port is not None) or (args.demo and args.download):
        parser.error("--download 和 --port 必须配合使用，且不能用于演示")
    params = [args.ids, args.folder, args.start, args.end]
    try:
        if args.demo and not any(params):
            with TemporaryDirectory() as folder:
                result = demo(Path(folder), args.output)
        elif all(params) and not args.demo:
            if args.download:
                state = collect(*params, args.size)
                fetch(
                    args.download, args.port, state, args.start, args.end, args.folder
                )
            result = collect(*params, args.size, args.output)
        else:
            parser.error("只用 --demo，或提供 --ids --folder --start --end")
    except OSError:
        parser.error("文件读写失败，核对目录、权限和结果是否已存在")
    except ValueError as e:
        parser.error(str(e))
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if result["complete"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
