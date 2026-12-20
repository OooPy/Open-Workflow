"""核对分日总表和场景表，按完整日期窗口检查。"""

from __future__ import annotations

import re
from datetime import date, timedelta
from numbers import Real
from typing import Any

import pandas as pd
from report_io import day, text
from wxt_fields import BASE, FIELDS


def _is_missing(value):
    return text(value) in {"", "-", "--", "—"}


def _date_text(value, *, label):
    if day(value) == "9999-12-31":
        raise ValueError(f"{label} 不在有效范围")
    return day(value)


def _column_specs(kind):
    return [
        (choices[0], key, "", "") for key, choices in {**BASE, **FIELDS[kind]}.items()
    ]


def _key_columns(kind):
    return ("stat_date", *FIELDS[kind])


def _date_range(
    start_date: str | date, end_date: str | date
) -> tuple[str, str, list[str]]:
    start_text = _date_text(start_date, label="开始日期")
    end_text = _date_text(end_date, label="结束日期")
    start_value = date.fromisoformat(start_text)
    end_value = date.fromisoformat(end_text)
    if start_value > end_value:
        raise ValueError(f"开始日期不能晚于结束日期: {start_text} > {end_text}")
    expected_dates: list[str] = []
    cursor = start_value
    while cursor <= end_value:
        expected_dates.append(cursor.isoformat())
        cursor += timedelta(days=1)
    return (start_text, end_text, expected_dates)


def _validate_rows(
    frame: pd.DataFrame, report_kind: str, expected_dates: list[str]
) -> None:
    specs = _column_specs(report_kind)
    for source_name, db_name, _db_type, _parser_name in specs:
        missing = frame[db_name].isna()
        if db_name == "cart_cost":
            missing &= frame["cart_additions"].ne(0)
        if missing.any():
            raise ValueError(f"必需列 {source_name!r} 存在空值")
    actual_dates = sorted(frame["stat_date"].unique().tolist())
    if actual_dates != expected_dates:
        raise ValueError(
            f"报表日期范围与目标不一致: 目标={expected_dates[0]}~{expected_dates[-1]}, 实际={','.join(actual_dates)}"
        )
    keys = list(_key_columns(report_kind))
    duplicated = frame.duplicated(subset=keys, keep=False)
    if duplicated.any():
        label = "日期" if report_kind == "daily" else "日期+场景名字"
        values = frame.loc[duplicated, keys].to_dict("records")
        raise ValueError(f"报表存在重复的{label}自然键: {values}")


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
