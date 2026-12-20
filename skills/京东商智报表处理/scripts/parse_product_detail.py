"""SPU 编号、比率和行日期。"""

import re
from pathlib import Path

import pandas as pd


def _extract_date_from_name(_):
    raise ValueError("日期缺失，不能根据文件名猜测")


def _parse_rate(val) -> float | None:
    if val is None or (isinstance(val, float) and pd.isna(val)):
        return None
    s = str(val).strip()
    if s.endswith("%"):
        return float(s[:-1]) / 100
    try:
        return float(s)
    except ValueError:
        return None


def _parse_text(val) -> str:
    if val is None or (isinstance(val, float) and pd.isna(val)):
        return ""
    s = str(val).strip()
    if re.fullmatch("\\d+\\.0", s):
        return s[:-2]
    return s


def _normalize_row_date(value, file_path: Path, target_date: str | None) -> str:
    if target_date:
        return target_date
    if value is None or (isinstance(value, float) and pd.isna(value)):
        return _extract_date_from_name(file_path)
    s = str(value).strip()
    if "~" in s:
        return ""
    dt = pd.to_datetime(s, errors="coerce")
    if pd.isna(dt):
        return _extract_date_from_name(file_path)
    return dt.strftime("%Y-%m-%d")
