"""内容和地域分报表处理。仅在明确允许时合并地域指标分片。"""

from __future__ import annotations

import json
from typing import Any

import pandas as pd
from wxt_fields import ReportConfig

_REGION_SUM_COLUMNS = (
    "impressions",
    "clicks",
    "spend",
    "transaction_amount",
    "transaction_orders",
)
_REGION_RATIO_COLUMNS = {"click_rate": ("clicks", "impressions")}
_REGION_DIMENSION_COLUMNS = ("province", "subject_id", "scene_id", "campaign_name")


def _db_columns(config):
    return [
        *config.key_columns,
        *_REGION_DIMENSION_COLUMNS,
        *_REGION_SUM_COLUMNS,
        "click_rate",
        "raw_payload_json",
    ]


def _aggregate_region_duplicate_rows(
    frame: pd.DataFrame, config: ReportConfig
) -> pd.DataFrame:
    key_columns = list(config.key_columns)
    if not frame.duplicated(key_columns, keep=False).any():
        return frame
    records: list[dict[str, Any]] = []
    for _key, group in frame.groupby(key_columns, sort=False, dropna=False):
        if len(group) == 1:
            records.append(group.iloc[0].to_dict())
            continue
        inconsistent = [
            column
            for column in _REGION_DIMENSION_COLUMNS
            if group[column].dropna().nunique() > 1
        ]
        if inconsistent:
            raise ValueError("地域重复自然键存在不一致维度: " + ", ".join(inconsistent))
        record = group.iloc[0].to_dict()
        for column in _REGION_SUM_COLUMNS:
            values = group[column].dropna()
            record[column] = values.sum() if not values.empty else None
        for column, (numerator, denominator) in _REGION_RATIO_COLUMNS.items():
            denominator_value = record[denominator]
            if denominator_value:
                record[column] = record[numerator] / denominator_value
                continue
            values = group[column].dropna().unique()
            record[column] = values[0] if len(values) == 1 else None
        record["raw_payload_json"] = json.dumps(
            {
                "aggregation": "natural_key_sum",
                "source_rows": [
                    json.loads(value) for value in group["raw_payload_json"]
                ],
            },
            ensure_ascii=False,
            sort_keys=True,
        )
        records.append(record)
    return pd.DataFrame(records).reindex(columns=_db_columns(config))


def _validate_rows(
    frame: pd.DataFrame, config: ReportConfig, expected: set[str]
) -> None:
    actual_dates = set(frame["stat_date"].dropna().astype(str))
    if actual_dates != expected:
        raise ValueError(
            f"报表日期集合不匹配: expected={sorted(expected)}, actual={sorted(actual_dates)}"
        )
    for column in config.key_columns:
        if frame[column].isna().any():
            raise ValueError(f"自然键列存在空值: {column}")
    duplicated = frame.duplicated(list(config.key_columns), keep=False)
    if duplicated.any():
        keys = (
            frame.loc[duplicated, list(config.key_columns)].head(5).to_dict("records")
        )
        raise ValueError(f"报表存在重复自然键: {keys}")
