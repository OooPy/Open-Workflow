"""按单一报表粒度核对投放效果，禁止混合维度相加。"""

from __future__ import annotations

import sys
from pathlib import Path

# 支持使用隔离模式直接启动本地脚本。
if __name__ == "__main__" and sys.flags.isolated:
    sys.path.insert(0, str(Path(__file__).resolve().parent))

import json
from decimal import Decimal

import pandas as pd
import wxt_account
import wxt_auxiliary
import wxt_detail
from report_io import (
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
from wxt_fields import BASE, FIELDS, REGION_META, configuration

KINDS = FIELDS


def ratio(numerator, denominator):
    if not denominator:
        return None
    return (Decimal(str(numerator)) / Decimal(str(denominator))).quantize(
        Decimal("0.000001")
    )


def _parse(kind, rows):
    required = {**BASE, **FIELDS[kind]}
    fields = {**required, "click_rate": ("点击率",)}
    if kind == "region":
        fields.update(REGION_META)
    for values in project(rows, fields):
        require(values, required)
        entry = {"stat_date": day(values["stat_date"])}
        for name in FIELDS[kind]:
            raw = as_id(values[name])
            entry[name] = (
                wxt_account._parse_identifier(raw) if name.endswith("_id") else raw
            )
        for name in ("impressions", "clicks", "transaction_orders"):
            entry[name] = count(values[name])
        for name in ("spend", "transaction_amount"):
            entry[name] = amount(values[name])
        rate = wxt_detail._parse_ratio(values.get("click_rate"))
        if rate is not None and not 0 <= rate <= 1:
            raise ValueError("点击率需用小数或百分号表示")
        entry["click_rate"] = rate
        if kind == "region":
            for key in REGION_META:
                entry[key] = text(values.get(key))
            # 仅保留汇总核对所需的字段，不将原始报表的其他列带入结果。
            entry["raw_payload_json"] = json.dumps(
                entry, ensure_ascii=False, default=str
            )
        yield entry


def _metrics(items):
    result = {
        key: sum(row[key] for row in items)
        for key in (
            "impressions",
            "clicks",
            "transaction_orders",
            "spend",
            "transaction_amount",
        )
    }
    result.update(
        roi=ratio(result["transaction_amount"], result["spend"]),
        ctr=ratio(result["clicks"], result["impressions"]),
        cpc=ratio(result["spend"], result["clicks"]),
        cvr=ratio(result["transaction_orders"], result["clicks"]),
    )
    return result


def process(kind, paths, *, shop=None, start=None, end=None, regional_parts=False):
    """万相台单类型报表核验，按每天的合计重新计算投产比、点击率和转化率。"""
    if regional_parts and kind != "region":
        raise ValueError("只有地域表可明确合并指标分片")
    items = load_files(paths, lambda rows, _: _parse(kind, rows), shop=shop)
    dates = coverage([r["stat_date"] for r in items], start, end)
    first, last, expected = wxt_account._date_range(dates[0], dates[-1])
    config = configuration(kind)
    frame = pd.DataFrame(items)
    if kind in {"daily", "scene"}:
        wxt_account._validate_rows(frame, kind, expected)
    elif kind in {"plan", "product", "crowd"}:
        wxt_detail._validate_rows(frame, config, first, last)
    else:
        if regional_parts:
            if frame.duplicated(
                [*config.key_columns, *wxt_auxiliary._REGION_SUM_COLUMNS]
            ).any():
                raise ValueError("完全相同的地域指标疑似重复导入，不能作为分片处理")
            frame = wxt_auxiliary._aggregate_region_duplicate_rows(frame, config)
        wxt_auxiliary._validate_rows(frame, config, set(expected))
    records = frame.astype(object).where(frame.notna(), None).to_dict("records")
    for row in records:
        if kind == "region":
            proof = json.loads(row.pop("raw_payload_json"))
            row["分片数"] = len(proof.get("source_rows", [proof]))
        row.update(_metrics([row]))
    totals = [
        {"日期": d, **_metrics([r for r in records if r["stat_date"] == d])}
        for d in dates
    ]
    return {
        "报表": kind,
        "分日": totals,
        "明细": records,
        "合并分片数": len(items) - len(records),
    }


if __name__ == "__main__":
    raise SystemExit(
        run(
            KINDS,
            process,
            flags={"--regional-parts": "确认同地域键为指标分片后才可合并"},
        )
    )
