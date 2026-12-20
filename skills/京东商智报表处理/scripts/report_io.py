"""离线报表共用的输入、表头和输出约定，可随本技能独立使用。"""

from __future__ import annotations

import argparse
import csv
import json
import re
import sys
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path
from zipfile import BadZipFile

from openpyxl import load_workbook

DATE = ("日期", "统计日期", "时间", "date")
SHOP = ("店铺名称", "店铺", "店铺名", "shop")


def text(value):
    return "" if value is None else str(value).strip()


def normalized(value):
    return "".join(text(value).lower().split()).replace("（", "(").replace("）", ")")


def day(value):
    if isinstance(value, datetime):
        return value.date().isoformat()
    raw = text(value).replace("/", "-")
    if re.fullmatch(r"\d{8}", raw):
        raw = f"{raw[:4]}-{raw[4:6]}-{raw[6:]}"
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", raw):
        raise ValueError("需要完整的年月日")
    return date.fromisoformat(raw).isoformat()


def amount(value):
    raw = text(value).removeprefix("¥").removeprefix("￥").removesuffix("元").strip()
    if not re.fullmatch(r"(?:\d+|\d{1,3}(?:,\d{3})+)(?:\.\d+)?", raw):
        raise ValueError("金额或数值为空、负数或格式错误")
    return Decimal(raw.replace(",", ""))


def count(value):
    number = amount(value)
    if number != int(number):
        raise ValueError("计数必须为整数")
    return int(number)


def as_id(value):
    if isinstance(value, (float, int)) and (
        isinstance(value, bool) or not float(value).is_integer() or abs(value) >= 10**15
    ):
        raise ValueError("编号疑似丢失精度，请在导出前改成文本")
    result = text(value)
    if result in {"", "-", "--", "—"} or re.fullmatch(
        r"\d+(?:\.\d+)?[Ee][+-]?\d+", result
    ):
        raise ValueError("标识为空或为科学计数法")
    return result


def _records(lines):
    headers = None
    for i, line in enumerate(lines, 1):
        if headers is None:
            if i > 10:
                break
            if not {normalized(x) for x in line}.intersection(DATE):
                continue
            headers = [text(x) for x in line]
            used = [normalized(x) for x in headers if x]
            if len(used) != len(set(used)):
                raise ValueError("重复表头")
            continue
        if not any(text(x) for x in line):
            continue
        if any(text(x) for x in line[len(headers) :]):
            raise ValueError(f"第 {i} 行超出表头范围")
        yield {
            k: line[j] if j < len(line) else None for j, k in enumerate(headers) if k
        }
    if headers is None:
        raise ValueError("前十行未找到日期表头")


def read(path):
    suffix = path.suffix.lower()
    if suffix == ".csv":
        with path.open("r", encoding="utf-8-sig", newline="") as stream:
            rows = list(_records(csv.reader(stream, strict=True)))
    elif suffix == ".xlsx":
        workbook = load_workbook(path, read_only=True, data_only=True)
        try:
            rows = list(_records(workbook.worksheets[0].values))
        finally:
            workbook.close()
    elif suffix == ".json":
        rows = json.loads(path.read_text(encoding="utf-8-sig"))
    else:
        raise ValueError("支持 CSV、XLSX 和 JSON")
    if (
        not isinstance(rows, list)
        or not rows
        or not all(isinstance(row, dict) and row for row in rows)
    ):
        raise ValueError("没有可核验的数据行")
    return rows


def project(rows, fields, normalize=normalized):
    """一列只能对应一个字段。同名或别名冲突时拒绝猜测。"""
    keys = set(rows[0])
    if any(set(row) != keys for row in rows):
        raise ValueError("同一文件内各行字段不同")
    names = [normalize(k) for k in keys]
    if len(names) != len(set(names)):
        raise ValueError("规范化后重复表头")
    selected = {}
    for key, aliases in fields.items():
        accepted = {normalize(label) for label in aliases}
        hits = [label for label in keys if normalize(label) in accepted]
        if len(hits) > 1:
            raise ValueError(f"字段冲突 {aliases[0]}")
        if hits:
            selected[key] = hits[0]
    return [{k: row[original] for k, original in selected.items()} for row in rows]


def load_files(paths, parse, *, shop=None):
    merged, shops = [], set()
    if not paths:
        raise ValueError("缺少输入文件")
    for index, path in enumerate(paths, 1):
        rows = read(path)
        for ident in project(rows, {"shop": SHOP}):
            name = text(ident.get("shop"))
            if (shop is not None and (not name or shop != name)) or (
                "shop" in ident and not name
            ):
                raise ValueError(f"第 {index} 份文件未通过店铺核对")
            shops.add(name)
        if len(shops) != 1:
            raise ValueError("店铺不同或部分文件缺少店铺列，不能合并")
        try:
            merged.extend(parse(rows, path))
        except (ValueError, InvalidOperation) as exc:
            raise ValueError(f"第 {index} 份文件核对失败，{exc}") from exc
    return merged


def coverage(dates, start, end):
    actual = set(dates)
    if not actual:
        raise ValueError("缺少日期")
    lower = date.fromisoformat(day(start or min(actual)))
    upper = date.fromisoformat(day(end or max(actual)))
    if upper < lower:
        raise ValueError("起始日期晚于结束日期")
    if (
        min(actual) != lower.isoformat()
        or max(actual) != upper.isoformat()
        or len(actual) != (upper - lower).days + 1
    ):
        raise ValueError("日期范围不符或中间缺日")
    return sorted(actual)


def require(row, fields):
    missing = [labels[0] for key, labels in fields.items() if not text(row.get(key))]
    if missing:
        raise ValueError("缺少必填字段或为空 " + "、".join(missing))


def run(choices, process, *, flags=None):
    parser = argparse.ArgumentParser(description=process.__doc__)
    parser.add_argument("kind", choices=choices, help="报表类型")
    parser.add_argument("files", type=Path, nargs="+", help="同一类型的报表")
    parser.add_argument("--shop", help="逐行核对店铺全名")
    parser.add_argument("--start", help="首日 YYYY-MM-DD")
    parser.add_argument("--end", help="末日 YYYY-MM-DD")
    parser.add_argument("--out", type=Path, help="输出到新建的 JSON 文件")
    for option, label in (flags or {}).items():
        parser.add_argument(option, action="store_true", help=label)
    args = parser.parse_args()
    try:
        params = vars(args).copy()
        params.pop("out")
        params["paths"] = params.pop("files")
        result = process(**params)
        result["店铺核对"] = "已指定并核对" if args.shop else "未指定店铺"
        report = json.dumps(
            result, ensure_ascii=False, indent=2, default=str, allow_nan=False
        )
        if args.out:
            with args.out.open("x", encoding="utf-8") as out:
                out.write(report + "\n")
        else:
            print(report)
    except (
        ValueError,
        InvalidOperation,
        OSError,
        csv.Error,
        BadZipFile,
        OverflowError,
    ) as exc:
        print(f"核对失败，{exc}", file=sys.stderr)
        return 2
    return 0
