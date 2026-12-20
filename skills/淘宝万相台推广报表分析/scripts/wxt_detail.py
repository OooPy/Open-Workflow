"""按计划及其下属主体或人群核对明细。"""

from __future__ import annotations

from typing import Any

import pandas as pd
from report_io import amount
from wxt_account import _is_missing
from wxt_fields import ReportConfig


def _parse_number(raw):
    return float(amount(raw))


def _validate_rows(
    frame: pd.DataFrame, config: ReportConfig, start_date: str, end_date: str
) -> None:
    for source_name, db_name in zip(
        config.key_source_columns, config.key_columns, strict=True
    ):
        if frame[db_name].isna().any():
            raise ValueError(f"自然键列 {source_name!r} 存在空值")
    expected_dates = set(pd.date_range(start_date, end_date).strftime("%Y-%m-%d"))
    observed_dates = set(frame["stat_date"].dropna().tolist())
    if observed_dates != expected_dates:
        expected = ", ".join(sorted(expected_dates))
        observed = ", ".join(sorted(observed_dates)) or "<空>"
        raise ValueError(f"日期范围不匹配；预期 {expected}，实际 {observed}")
    duplicated = frame.duplicated(list(config.key_columns), keep=False)
    if duplicated.any():
        keys = (
            frame.loc[duplicated, list(config.key_columns)].head(5).to_dict("records")
        )
        raise ValueError(f"报表存在重复自然键: {keys}")


def _parse_ratio(value: Any) -> float | None:
    if _is_missing(value):
        return None
    has_percent_sign = isinstance(value, str) and value.strip().endswith("%")
    cleaned = value.strip()[:-1] if has_percent_sign else value
    number = _parse_number(cleaned)
    if number is not None and has_percent_sign:
        return number / 100
    return number
