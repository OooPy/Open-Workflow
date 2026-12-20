"""Compare assortment gaps and sales-group attributes across local product lists."""

import argparse
import csv
import json
import math
from collections import Counter
from pathlib import Path
from zipfile import BadZipFile


def clean_str(value):
    return value.strip()


def _index_rows_by_erp(rows: list[dict]) -> dict[str, dict]:
    by_erp: dict[str, dict] = {}
    for r in rows:
        erp = clean_str(r.get("erp_code"))
        if erp and erp not in by_erp:
            by_erp[erp] = r
    return by_erp


def partition_by_sales_rank(
    rows: list[dict], top_pct: float = 0.1, sales_field: str = "outbound_30d"
) -> tuple[list[dict], list[dict], list[dict]]:
    has_sales = [r for r in rows if (r.get(sales_field) or 0) > 0]
    has_sales.sort(key=lambda r: r.get(sales_field) or 0, reverse=True)
    good_n = max(1, int(len(has_sales) * top_pct)) if has_sales else 0
    good = has_sales[:good_n]
    bad = [r for r in rows if (r.get(sales_field) or 0) == 0]
    good_ids = {id(r) for r in good}
    bad_ids = {id(r) for r in bad}
    mid = [r for r in rows if id(r) not in good_ids and id(r) not in bad_ids]
    return (good, bad, mid)


def rows(path, sheet):
    if path.suffix.lower() == ".xlsx":
        import openpyxl

        workbook = openpyxl.load_workbook(path, read_only=True, data_only=False)
        try:
            if not sheet and len(workbook.sheetnames) != 1:
                raise ValueError("工作簿包含多个工作表，须用 --sheet 指定")
            if sheet and sheet not in workbook.sheetnames:
                raise ValueError("工作表不存在")
            for row in workbook[sheet or workbook.sheetnames[0]].iter_rows():
                if any(cell.data_type in {"f", "e"} for cell in row):
                    raise ValueError("请导入仅含保存值的副本，不支持公式或错误单元格")
                yield [cell.value for cell in row]
        finally:
            workbook.close()
    else:
        if sheet:
            raise ValueError("仅 XLSX 支持 --sheet")
        with path.open(encoding="utf-8-sig", newline="") as file:
            yield from csv.reader(file, strict=True)


def text(value):
    return "" if value is None else str(value).strip()


def records(source, stores, attrs):
    header = [text(x) for x in next(source, [])]
    if (
        not all(header)
        or len(set(header)) != len(header)
        or not {"店铺", "货号", "销量", *attrs} <= set(header)
    ):
        raise ValueError("缺少店铺、货号、销量或指定属性，或存在空白、重复表头")
    catalog = {name: [] for name in stores}
    seen = {}
    for line, values in enumerate(source, 2):
        if not any(text(value) for value in values):
            continue
        if len(values) != len(header):
            raise ValueError(f"第 {line} 条记录列数不符")
        row = dict(zip(header, values, strict=True))
        store = text(row["店铺"])
        if not store:
            raise ValueError(f"第 {line} 条记录缺店铺")
        if store not in stores:
            continue
        if not isinstance(row["货号"], str) or not text(row["货号"]):
            raise ValueError(f"第 {line} 条记录须提供文本货号，防止丢失前导零")
        item = row["货号"].strip()
        key = store, item
        if key in seen:
            raise ValueError(f"第 {seen[key]} 和 {line} 条记录在同店货号重复，请先核对")
        seen[key] = line
        sales = text(row["销量"])
        if sales and not sales.isdecimal():
            raise ValueError(f"第 {line} 条记录销量须为非负整数或空白")
        catalog[store].append(
            {
                "erp_code": item,
                "units": int(sales) if sales else None,
                "attributes": {k: text(row[k]) for k in attrs},
            }
        )
    if not all(catalog.values()):
        raise ValueError("有指定店铺未找到商品，不能当作空货盘")
    return {name: _index_rows_by_erp(items) for name, items in catalog.items()}


def traits(entries, attrs, top):
    measured = [r for r in entries if r["units"] is not None]
    high, zero, middle = partition_by_sales_rank(
        measured, top_pct=top, sales_field="units"
    )
    # Include all ties at the cutoff; file order should not decide membership.
    if high:
        cutoff = high[-1]["units"]
        high.extend(r for r in middle if r["units"] == cutoff)
    analysis = {}
    for attr in attrs:
        groups = [
            Counter(r["attributes"][attr] for r in subset if r["attributes"][attr])
            for subset in (high, zero)
        ]
        a, b = groups
        na, nb = sum(a.values()), sum(b.values())
        comparison = []
        for value in sorted(a.keys() | b.keys()):
            gap = round(a[value] / na - b[value] / nb, 4) if na and nb else None
            comparison.append(
                {
                    "取值": value,
                    "畅销款数": a[value],
                    "零销款数": b[value],
                    "占比差": gap,
                }
            )
        analysis[attr] = {"畅销有效样本": na, "零销有效样本": nb, "分布": comparison}
    return {
        "销量缺失": len(entries) - len(measured),
        "畅销商品": sorted(r["erp_code"] for r in high),
        "零销商品": sorted(r["erp_code"] for r in zero),
        "属性": analysis,
    }


def compare(catalog, mine, peers, attrs, top, minimum):
    own = catalog[mine]
    report = {"本店": mine, "最低销量": minimum, "排名比例": top, "对照": {}}
    for shop in peers:
        other = catalog[shop]
        missing = sorted(other.keys() - own.keys())
        candidates = [
            {"货号": code, "销量": other[code]["units"]}
            for code in missing
            if other[code]["units"] is not None and other[code]["units"] >= minimum
        ]
        report["对照"][shop] = {
            "本店独有": sorted(own.keys() - other.keys()),
            "共同货号": sorted(own.keys() & other.keys()),
            "对方独有": missing,
            "对方独有销量待核": [
                code for code in missing if other[code]["units"] is None
            ],
            "潜力候选": sorted(candidates, key=lambda row: (-row["销量"], row["货号"])),
            "对方全店属性对照": traits(other.values(), attrs, top),
        }
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("file", type=Path, help="同一观察期的 CSV 或 XLSX")
    parser.add_argument("--sheet", help="Excel 工作表")
    parser.add_argument("--mine", required=True, help="目标店铺")
    parser.add_argument(
        "--peer", action="append", required=True, help="对照店铺，可重复"
    )
    parser.add_argument(
        "--attribute", action="append", required=True, help="属性列，可重复"
    )
    parser.add_argument(
        "--minimum", type=int, required=True, help="候选最低销量，正整数"
    )
    parser.add_argument(
        "--top", type=float, default=0.25, help="正销量排名比例，范围 (0, 1]"
    )
    args = parser.parse_args()
    stores = [s.strip() for s in [args.mine, *args.peer]]
    attrs = [s.strip() for s in args.attribute]
    for values in [stores, attrs]:
        if len(set(values)) != len(values) or not all(values):
            parser.error("店铺、属性均须非空且各自不重复")
    if {"店铺", "货号", "销量"} & set(attrs):
        parser.error("属性列不能使用店铺、货号或销量字段")
    if not math.isfinite(args.top) or not 0 < args.top <= 1 or args.minimum < 1:
        parser.error("请核对排名比例和候选最低销量")
    try:
        source = rows(args.file, args.sheet)
        try:
            catalog = records(source, stores, attrs)
        finally:
            source.close()
    except ImportError:
        parser.error("处理 XLSX 需要安装 openpyxl")
    except (OSError, UnicodeError, csv.Error, BadZipFile, KeyError):
        parser.error("无法读取表格，请核对格式与编码")
    except ValueError as exc:
        parser.error(str(exc))
    print(
        json.dumps(
            compare(catalog, stores[0], stores[1:], attrs, args.top, args.minimum),
            ensure_ascii=False,
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
