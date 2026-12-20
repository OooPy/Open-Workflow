"""Compare two saved workbooks with user-supplied pricing assumptions."""

from __future__ import annotations

import argparse
import json
import sys
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any
from zipfile import BadZipFile

from openpyxl import Workbook

sys.path.insert(0, str(Path(__file__).resolve().parent))
from moonlight_workbook import SourceRow, has_saved_value, read_rows

CENT = Decimal("0.01")


def _decimal_value(value: Any, *, allow_zero: bool = False) -> Decimal | None:
    try:
        number = Decimal(str(value).strip())
    except InvalidOperation:
        return None
    if number.is_finite() and (number > 0 or (allow_zero and number == 0)):
        return number
    return None


def _offers_by_spuid(
    offers: dict[str, list[SourceRow]],
) -> dict[str, tuple[Decimal | None, Any]]:
    values = {}
    for spuid, rows in offers.items():
        prices = {_decimal_value(row.fields["price"]) for row in rows}
        prices.discard(None)
        categories = {
            row.fields["category"]
            for row in rows
            if has_saved_value(row.fields.get("category"))
        }
        if len(prices) > 1 or len(categories) > 1:
            field = "有效价格" if len(prices) > 1 else "三级类目"
            locations = "、".join(row.location for row in rows)
            raise ValueError(f"SPUID {spuid} 的{field}冲突：{locations}")
        values[spuid] = (next(iter(prices), None), next(iter(categories), None))
    return values


def _amount(value: Decimal | None) -> str | None:
    if value is None:
        return None
    return str(value.quantize(CENT, rounding=ROUND_HALF_UP))


def analyze(
    offers,
    catalog,
    discount,
    fee,
    fixed,
    min_profit,
    *,
    offer_sheet=None,
    catalog_sheet=None,
):
    params = [
        _decimal_value(x, allow_zero=True) for x in (discount, fee, fixed, min_profit)
    ]
    if None in params:
        raise ValueError("折扣系数、费率、固定费和最低利润均需为非负有限数字")
    factor, rate, charge, minimum = params
    if not 0 < factor <= 1 or rate >= 1:
        raise ValueError("折扣系数需大于零且不超过一，费率需小于一")
    bids = read_rows(offers, "price", offer_sheet)
    products = read_rows(catalog, "cost", catalog_sheet)
    lookup = _offers_by_spuid(bids)
    items = []
    summary = {"达标": 0, "未达标": 0, "待核": 0}
    for key, entries in products.items():
        if len(entries) > 1:
            raise ValueError(f"货盘商品编码 {key} 重复，请核对成本来源")
        info = entries[0]
        cost = _decimal_value(info.fields["cost"], allow_zero=True)
        ref, category = lookup.get(key, (None, None))
        issues = []
        if key not in bids:
            issues.append("缺报价行")
        elif any(_decimal_value(row.fields["price"]) is None for row in bids[key]):
            issues.append("报价缺失或无效")
        if cost is None:
            issues.append("成本缺失或无效")
        if category and info.fields["category"] and category != info.fields["category"]:
            issues.append("类目不一致")
        price = profit = None
        status = "待核"
        if not issues:
            price = (ref * factor).quantize(CENT, rounding=ROUND_HALF_UP)
            profit = (price * (1 - rate) - cost - charge).quantize(
                CENT, rounding=ROUND_HALF_UP
            )
            status = "达标" if profit >= minimum else "未达标"
        summary[status] += 1
        items.append(
            {
                "id": key,
                "price": _amount(price),
                "profit": _amount(profit),
                "status": status,
                "issues": issues,
                "catalog_row": info.row_number,
                "source_rows": [row.row_number for row in bids.get(key, [])],
            }
        )
    return {
        "assumptions": dict(
            zip(("discount", "fee", "fixed", "min_profit"), map(str, params))
        ),
        "summary": summary,
        "unmatched_offers": sorted(bids.keys() - products.keys()),
        "items": items,
    }


def demo():
    data = json.loads(
        (
            Path(__file__).resolve().parents[1] / "examples" / "price_case.json"
        ).read_text(encoding="utf-8")
    )
    with TemporaryDirectory() as folder:
        files = []
        for category in ("offers", "catalog"):
            path = Path(folder) / (category + ".xlsx")
            book = Workbook()
            for row in data[category]:
                book.active.append(row)
            book.save(path)
            book.close()
            files.append(path)
        return analyze(*files, **data["assumptions"])


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="对照报价和货盘，检查冲突并试算单件活动利润"
    )
    parser.add_argument("--demo", action="store_true", help="只使用内置虚构数据")
    parser.add_argument("--offers", type=Path, help="报价 XLSX")
    parser.add_argument("--catalog", type=Path, help="货盘 XLSX")
    parser.add_argument("--offer-sheet", help="报价表名")
    parser.add_argument("--catalog-sheet", help="货盘表名")
    parser.add_argument("--discount", help="成交价相对基准价的系数")
    parser.add_argument("--fee", help="按成交价扣除的费率，小数表示")
    parser.add_argument("--fixed", help="单件固定费用")
    parser.add_argument("--min-profit", help="每件最低利润")
    args = vars(parser.parse_args(argv))
    use_demo = args.pop("demo")
    if use_demo and any(v is not None for v in args.values()):
        parser.error("示例模式不能与外部文件或参数混用")
    if not use_demo and any(
        args[key] is None
        for key in ("offers", "catalog", "discount", "fee", "fixed", "min_profit")
    ):
        parser.error("请提供两份文件和全部四项假设，或使用 --demo")
    try:
        report = demo() if use_demo else analyze(**args)
    except (OSError, ValueError, InvalidOperation, BadZipFile) as err:
        parser.error(str(err))
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
