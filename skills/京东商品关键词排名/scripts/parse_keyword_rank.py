"""京东商智按天导出文件核验、商品关键词排名整理。"""

import argparse
import csv
import json
import re
from datetime import date, datetime, timedelta
from decimal import Decimal, InvalidOperation
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from xml.etree.ElementTree import ParseError
from zipfile import BadZipFile

from openpyxl import Workbook, load_workbook
from openpyxl.utils.exceptions import InvalidFileException

DEFAULT_KEYWORD_RANK_MAPPING = {
    "date": ["日期", "时间", "统计日期"],
    "product_name": ["商品名称", "商品信息"],
    "sku_id": ["skuid", "SKU ID", "sku_id", "skuId", "商品编号"],
    "search_term": ["搜索词", "关键词"],
    "product_rank": ["商品排名", "排名"],
    "search_users": ["搜索人数"],
    "impression_count": ["曝光次数"],
    "click_count": ["点击次数"],
    "payment_amount": ["成交金额"],
    "payment_item_count": ["成交商品件数", "成交件数"],
}


def _norm_text(text: str) -> str:
    value = str(text).strip().lower()
    value = value.replace("（", "(").replace("）", ")")
    value = re.sub(r"\s+", "", value)
    value = re.sub(r"[\-_/]", "", value)
    return value


def _build_rename_map(columns: list[str]) -> tuple[dict, list[str]]:
    norm_to_real = {_norm_text(column): column for column in columns}
    rename_map = {}
    missing_target = []
    for target, aliases in DEFAULT_KEYWORD_RANK_MAPPING.items():
        picked = None
        for alias in [target, *aliases]:
            real = norm_to_real.get(_norm_text(alias))
            if real:
                picked = real
                break
        if picked:
            rename_map[picked] = target
        else:
            missing_target.append(target)
    return rename_map, missing_target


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


def as_number(raw, *, amount=False):
    text = clean(raw)
    if text in {"", "-", "--", "—", "——"}:
        return None
    if not re.fullmatch(r"(?:[0-9]+|[0-9]{1,3}(?:,[0-9]{3})+)(?:\.[0-9]+)?", text):
        raise ValueError("数字列格式异常")
    try:
        value = Decimal(text.replace(",", ""))
    except InvalidOperation:
        raise ValueError("数字列格式异常") from None
    if len(value.as_tuple().digits) > 15:
        raise ValueError("数值超过可可靠导出的精度")
    if amount:
        return value
    if not value == value.to_integral_value():
        raise ValueError("排名和次数应为整数")
    return int(value)


def parse_day(path, day):
    columns, rows = read_table(path)
    rename, missing = _build_rename_map(columns)
    if {"sku_id", "search_term", "product_rank"} & set(missing):
        raise ValueError("缺少 SKU ID、搜索词或商品排名列")
    for target, names in DEFAULT_KEYWORD_RANK_MAPPING.items():
        aliases = {_norm_text(word) for word in [target, *names]}
        if sum(_norm_text(c) in aliases for c in columns) > 1:
            raise ValueError("同一指标对应多列")
    results = {}
    for row in rows:
        values = {rename[c]: x for c, x in zip(columns, row) if c in rename}
        if "date" in values:
            d = values["date"]
            actual = (
                d.date().isoformat()
                if isinstance(d, datetime)
                else clean(d).replace("/", "-")
            )
            if actual != day.isoformat():
                raise ValueError("明细日期与文件日期不同")
        sku = clean(values["sku_id"])
        if not re.fullmatch(r"[0-9]+", sku) or (
            not isinstance(values["sku_id"], str) and len(sku) > 15
        ):
            raise ValueError("商品编号应为数字，长编号请使用文本")
        term = clean(values["search_term"])
        rank = as_number(values["product_rank"])
        if not term or rank == 0:
            raise ValueError("搜索词为空或排名为零，请核实")
        record = (
            rank,
            clean(values.get("product_name")),
            clean(values.get("search_users")),
            as_number(values.get("impression_count")),
            as_number(values.get("click_count")),
            as_number(values.get("payment_amount"), amount=True),
            as_number(values.get("payment_item_count")),
        )
        if (sku, term) in results and results[(sku, term)] != record:
            raise ValueError("同日同商品同词的明细相互冲突")
        results[(sku, term)] = record
    return results, len(rows) - len(results), "date" in missing


def compile_days(folder, start, end, output=None):
    if not folder.is_dir() or start > end:
        raise ValueError("核对输入目录与日期范围")
    by_day = {}
    for path in folder.iterdir():
        if path.suffix.lower() not in {".xlsx", ".csv"}:
            continue
        match = re.match(r"^(\d{4}-\d{2}-\d{2})(?:$|[-_ ])", path.stem)
        if not match:
            continue
        day = date.fromisoformat(match[1])
        if start <= day <= end:
            if day in by_day:
                raise ValueError("同一天出现多个文件，请保留一份已核对的报表")
            by_day[day] = path
    dates = [start + timedelta(days=i) for i in range((end - start).days + 1)]
    missing = [d.isoformat() for d in dates if d not in by_day]
    if missing:
        return {"complete": False, "missing_days": missing, "written": False}
    seen = {}
    detail = []
    repeats = 0
    filename_dates = []
    for day in dates:
        try:
            records, dupes, no_date = parse_day(by_day[day], day)
        except ValueError as exc:
            raise ValueError(f"{day.isoformat()} 明细校验未通过，{exc}") from exc
        if no_date:
            filename_dates.append(day.isoformat())
        repeats += dupes
        for pair, record in sorted(records.items()):
            last = seen.get(pair)
            now = record[0]
            change = last - now if last is not None and now is not None else None
            detail.append([day.isoformat(), *pair, now, change, *record[1:]])
        seen = {pair: row[0] for pair, row in records.items()}
    if output is not None:
        book = Workbook()
        sheet = book.active
        sheet.title = "关键词排名"
        sheet.append(
            [
                "日期",
                "SKU ID",
                "搜索词",
                "商品排名",
                "较前日提升",
                "商品名称",
                "搜索人数原值",
                "曝光次数",
                "点击次数",
                "成交金额",
                "成交件数",
            ]
        )
        for row in detail:
            append_text_safe(sheet, row)
        sheet.freeze_panes = "D2"
        sheet.auto_filter.ref = sheet.dimensions
        save_new(book, output)
    return {
        "complete": True,
        "days": len(dates),
        "rows": len(detail),
        "duplicates": repeats,
        "filename_dates": filename_dates,
        "written": output is not None,
    }


def demo(folder, output):
    sample = json.loads(
        (Path(__file__).resolve().parents[1] / "examples/ranks.json").read_text(
            encoding="utf-8"
        )
    )
    days = sorted(sample["days"])
    for day, rows in sample["days"].items():
        with (folder / f"{day}.csv").open("x", encoding="utf-8", newline="") as dest:
            csv.writer(dest).writerows([sample["header"], *rows])
    return compile_days(
        folder, date.fromisoformat(days[0]), date.fromisoformat(days[-1]), output
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--demo", action="store_true", help="虚构的两天样例")
    parser.add_argument("--folder", type=Path, help="按日导出目录")
    parser.add_argument("--start", type=date.fromisoformat)
    parser.add_argument("--end", type=date.fromisoformat)
    parser.add_argument("--output", type=Path, help="指定新 .xlsx，缺日期时不生成")
    args = parser.parse_args()
    params = [args.folder, args.start, args.end]
    try:
        if args.demo and not any(params):
            with TemporaryDirectory() as folder:
                result = demo(Path(folder), args.output)
        elif all(params) and not args.demo:
            result = compile_days(*params, args.output)
        else:
            parser.error("只用 --demo，或提供 --folder --start --end")
    except OSError:
        parser.error("文件读写失败，请核对目录、权限和结果是否已存在")
    except ValueError as exc:
        parser.error(str(exc))
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if result["complete"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
