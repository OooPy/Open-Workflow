"""商品排行的日期、比例和表头校验。"""

from __future__ import annotations

from datetime import date, datetime, timedelta
from numbers import Real
from typing import Any

import pandas as pd
from report_io import amount, normalized, text

CORE_SOURCE_COLUMNS = (
    "统计日期",
    "商品ID",
    "商品名称",
    "商品访客数",
    "支付买家数",
    "支付金额",
    "商品支付转化率",
)
COLUMN_SPECS = tuple((field, field, "", "") for field in CORE_SOURCE_COLUMNS)


def _is_missing(value):
    return text(value) in {"", "-", "--", "—"}


def _normalized_header(value):
    return normalized(value).replace("id", "ID")


def _parse_number(value):
    return float(amount(value))


def _parse_date(value: Any) -> str | None:
    if _is_missing(value):
        return None
    if isinstance(value, datetime):
        return value.date().isoformat()
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, Real) and (not isinstance(value, bool)):
        return (date(1899, 12, 30) + timedelta(days=float(value))).isoformat()
    try:
        return pd.Timestamp(str(value).strip()).date().isoformat()
    except (TypeError, ValueError) as exc:
        raise ValueError(f"无法解析日期 {value!r}") from exc


def _parse_percentage(value: Any) -> float | None:
    if _is_missing(value):
        return None
    has_percent_sign = isinstance(value, str) and value.strip().endswith("%")
    cleaned = value.strip()[:-1] if has_percent_sign else value
    number = _parse_number(cleaned)
    if number is None:
        return None
    if has_percent_sign or 1 < abs(number) <= 100:
        number /= 100
    return number


def _resolve_source_columns(frame: pd.DataFrame) -> tuple[dict[str, str], list[str]]:
    normalized_to_actual: dict[str, str] = {}
    for column in frame.columns:
        normalized = _normalized_header(column)
        if normalized in normalized_to_actual:
            raise ValueError(f"规范化后出现重复列: {normalized}")
        normalized_to_actual[normalized] = str(column)
    missing_core = [
        column for column in CORE_SOURCE_COLUMNS if column not in normalized_to_actual
    ]
    if missing_core:
        raise ValueError("缺失核心列: " + ", ".join(missing_core))
    missing_optional = [
        source_name
        for source_name, _db_name, _db_type, _parser_name in COLUMN_SPECS
        if source_name not in normalized_to_actual
        and source_name not in CORE_SOURCE_COLUMNS
    ]
    return (normalized_to_actual, missing_optional)
