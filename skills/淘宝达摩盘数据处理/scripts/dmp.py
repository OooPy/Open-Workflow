"""达摩盘两种报表分开核对，避免重复累计店铺与商品。"""

from __future__ import annotations

import sys
from pathlib import Path

# 支持使用隔离模式直接启动本地脚本。
if __name__ == "__main__" and sys.flags.isolated:
    sys.path.insert(0, str(Path(__file__).resolve().parent))

import re
from datetime import date, datetime
from decimal import Decimal
from numbers import Real
from typing import Any

import pandas as pd
from report_io import (
    DATE,
    amount,
    as_id,
    count,
    coverage,
    day,
    load_files,
    project,
    require,
    run,
    text,
)

KINDS = {"product": "宝贝", "shop": "店铺"}
BASE = {
    "stat_date": DATE,
    "sales": ("支付金额", "支付金额(元)"),
    "orders": ("支付笔数", "支付订单数"),
    "ipv": ("IPV", "浏览量"),
}
ITEM = {
    "product_id": ("宝贝ID", "商品ID"),
    "stage": ("货品成长阶段",),
    "category": ("类目", "商品类目"),
}
EXTRA = {
    "click_rate": ("免费搜索点击率",),
    "market": ("营销推广IPV",),
    "organic": ("非推广IPV",),
    "spend": ("营销推广消耗", "营销推广消耗(元)"),
}


def _is_missing(value):
    return text(value) in {"", "-", "--", "—"}


def _parse_number(value):
    return float(amount(value))


def _key_columns(kind):
    return ("stat_date", "product_id") if kind == "product" else ("stat_date",)


def _parse_identifier(value: Any) -> str | None:
    if _is_missing(value):
        return None
    if isinstance(value, bool):
        raise ValueError(f"布尔值不是有效标识: {value!r}")  # noqa: TRY004 - 表格字段值不合法
    if isinstance(value, Real):
        number = float(value)
        if not number.is_integer():
            raise ValueError(f"标识列出现小数: {value!r}")
        return str(int(number))
    text = str(value).strip()
    return text[:-2] if re.fullmatch("\\d+\\.0", text) else text


def _parse_date(value: Any) -> str | None:
    if _is_missing(value):
        return None
    if isinstance(value, datetime):
        return value.date().isoformat()
    if isinstance(value, date):
        return value.isoformat()
    text = str(value).strip()
    if re.fullmatch("\\d{8}(?:\\.0)?", text):
        return datetime.strptime(text[:8], "%Y%m%d").date().isoformat()  # noqa: DTZ007 - 仅解析日历日期
    try:
        return date.fromisoformat(text).isoformat()
    except ValueError as exc:
        raise ValueError(f"无法解析日期 {value!r}") from exc


def _parse_percentage(value: Any) -> float | None:
    if _is_missing(value):
        return None
    has_sign = isinstance(value, str) and value.strip().endswith("%")
    cleaned = value.strip()[:-1] if has_sign else value
    number = _parse_number(cleaned)
    if number is None:
        return None
    return number / 100 if has_sign else number


def _validate_rows(frame: pd.DataFrame, report_kind: str, target_date: str) -> None:
    required = (
        {"stat_date", "product_id"} if report_kind == "product" else {"stat_date"}
    )
    for column in required:
        if frame[column].isna().any():
            raise ValueError(f"自然键列 {column!r} 存在空值")
    report_dates = sorted(frame["stat_date"].unique().tolist())
    if report_dates != [target_date]:
        raise ValueError(
            f"目标日期 {target_date} 与报表日期不一致: {', '.join(report_dates)}"
        )
    keys = list(_key_columns(report_kind))
    duplicated = frame.duplicated(subset=keys, keep=False)
    if duplicated.any():
        label = "日期+宝贝ID" if report_kind == "product" else "日期"
        values = frame.loc[duplicated, keys].to_dict("records")
        raise ValueError(f"报表存在重复的{label}自然键: {values}")


def _parse(kind, rows):
    fields = {**BASE, **EXTRA}
    needed = BASE
    if kind == "product":
        fields.update(ITEM)
        needed = {**BASE, "product_id": ITEM["product_id"]}
    for entry in project(rows, fields):
        require(entry, needed)
        entry["stat_date"] = day(_parse_date(entry["stat_date"]))
        if kind == "product":
            entry["product_id"] = _parse_identifier(as_id(entry["product_id"]))
        entry["sales"] = amount(entry["sales"])
        entry["orders"] = count(entry["orders"])
        entry["ipv"] = count(entry["ipv"])
        for name in ("market", "organic", "spend"):
            value = entry.get(name)
            if _is_missing(value):
                entry[name] = None
            else:
                entry[name] = amount(value) if name == "spend" else count(value)
        rate = _parse_percentage(entry.get("click_rate"))
        if rate is not None and not 0 <= rate <= 1:
            raise ValueError("免费搜索点击率超出范围，应使用小数或带百分号")
        entry["click_rate"] = rate
        yield entry


def process(kind, paths, *, shop=None, start=None, end=None):
    """按商品或店铺检查支付、推广和自然流量。"""
    if kind not in KINDS:
        raise ValueError("未知报表")
    entries = load_files(paths, lambda rows, _: _parse(kind, rows), shop=shop)
    dates = coverage([r["stat_date"] for r in entries], start, end)
    daily = []
    for current in dates:
        group = [r for r in entries if r["stat_date"] == current]
        _validate_rows(pd.DataFrame(group), kind, current)
        orders = sum(row["orders"] for row in group)
        sales = sum(row["sales"] for row in group)
        visits = sum(row["ipv"] for row in group)
        costs = [row["spend"] for row in group]
        spend = sum(costs, Decimal(0)) if None not in costs else None
        daily.append(
            {
                "日期": current,
                "笔数": orders,
                "支付金额": sales,
                "IPV": visits,
                "笔单价": (sales / orders).quantize(Decimal("0.01"))
                if orders
                else None,
                "营销推广消耗": spend,
                "流量分项与总量不等的行数": sum(
                    r["market"] + r["organic"] != r["ipv"]
                    for r in group
                    if r["market"] is not None and r["organic"] is not None
                ),
                "缺少流量分项的行数": sum(
                    r["market"] is None or r["organic"] is None for r in group
                ),
            }
        )
    return {"报表": kind, "分日": daily, "明细": entries}


if __name__ == "__main__":
    raise SystemExit(run(KINDS, process))
