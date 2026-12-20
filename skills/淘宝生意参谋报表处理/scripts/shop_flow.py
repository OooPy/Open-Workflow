"""店铺分层流量的日期、比例和表头校验。"""

from __future__ import annotations

from datetime import date, datetime, timedelta
from numbers import Real
from typing import Any

import pandas as pd
from report_io import amount, normalized, text

CORE_SOURCE_COLUMNS = (
    "统计日期",
    "店铺名称",
    "一级流量来源",
    "二级流量来源",
    "三级流量来源",
    "来源层级",
    "访客数",
    "支付买家数",
    "支付金额",
    "支付转化率",
)
KEY_COLUMNS = (
    "stat_date",
    "shop_name",
    "level_1_source",
    "level_2_source",
    "level_3_source",
    "source_level",
)
COLUMN_SPECS = tuple((field, field, "") for field in CORE_SOURCE_COLUMNS)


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


def _validate_rows(frame: pd.DataFrame, target_date: str) -> None:
    for source_name, db_name in (
        ("统计日期", "stat_date"),
        ("店铺名称", "shop_name"),
        ("一级流量来源", "level_1_source"),
        ("二级流量来源", "level_2_source"),
        ("三级流量来源", "level_3_source"),
        ("来源层级", "source_level"),
        ("访客数", "visitors"),
        ("支付买家数", "payment_buyers"),
        ("支付转化率", "payment_conversion_rate"),
        ("支付金额", "payment_amount"),
    ):
        if frame[db_name].isna().any():
            raise ValueError(f"核心列 {source_name!r} 存在空值")
    report_dates = sorted(frame["stat_date"].unique().tolist())
    if report_dates != [target_date]:
        raise ValueError(
            f"目标日期 {target_date} 与报表统计日期不一致: {', '.join(report_dates)}"
        )
    invalid_levels = sorted(
        set(frame.loc[~frame["source_level"].isin({1, 2, 3}), "source_level"])
    )
    if invalid_levels:
        raise ValueError(f"来源层级仅允许 1/2/3: {invalid_levels}")
    duplicated = frame.duplicated(subset=list(KEY_COLUMNS), keep=False)
    if duplicated.any():
        keys = frame.loc[duplicated, list(KEY_COLUMNS)].to_dict("records")
        raise ValueError(f"报表存在重复的流量来源键: {keys}")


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
        for source_name, _db_name, _parser_name in COLUMN_SPECS
        if source_name not in normalized_to_actual
        and source_name not in CORE_SOURCE_COLUMNS
    ]
    return (normalized_to_actual, missing_optional)
