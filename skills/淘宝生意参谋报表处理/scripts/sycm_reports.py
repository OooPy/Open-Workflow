"""生意参谋报表按商品、店铺和渠道分别核对。"""

from __future__ import annotations

import sys
from pathlib import Path

# 支持使用隔离模式直接启动本地脚本。
if __name__ == "__main__" and sys.flags.isolated:
    sys.path.insert(0, str(Path(__file__).resolve().parent))

import pandas as pd
import product_data
import shop_daily
import shop_flow
from report_io import (
    DATE,
    SHOP,
    amount,
    as_id,
    count,
    coverage,
    day,
    load_files,
    project,
    require,
    run,
)

KINDS = {"product": product_data, "shop": shop_daily, "flow": shop_flow}
# 只投影必要字段。商品报表不强制店铺列，但指定店铺时该列必须存在。
ALIASES = {
    "统计日期": DATE,
    "店铺名称": SHOP,
    "支付金额": ("支付金额", "支付金额(元)"),
    "支付买家数": ("支付买家数", "支付人数"),
    "商品访客数": ("商品访客数", "访客数"),
    "商品支付转化率": ("商品支付转化率", "支付转化率"),
    "商品ID": ("商品ID", "宝贝ID"),
    "商品名称": ("商品名称", "商品标题"),
}


def _parse(kind, rows):
    module = KINDS[kind]
    fields = {key: ALIASES.get(key, (key,)) for key in module.CORE_SOURCE_COLUMNS}
    selected = project(rows, fields)
    module._resolve_source_columns(pd.DataFrame(selected))
    product = kind == "product"
    for values in selected:
        require(
            values,
            {
                key: aliases
                for key, aliases in fields.items()
                if key not in {"二级流量来源", "三级流量来源"}
            },
        )
        prefix = "商品" if product else ""
        rate = module._parse_percentage(values[prefix + "支付转化率"])
        if rate is None or not 0 <= rate <= 1:
            raise ValueError("转化率为空或超出范围")
        current = module._parse_date(day(values["统计日期"]))
        row = {
            "stat_date": current,
            "visitors": count(values[prefix + "访客数"]),
            "payment_amount": amount(values["支付金额"]),
            "payment_buyers": count(values["支付买家数"]),
            "payment_conversion_rate": rate,
        }
        if product:
            code = as_id(values["商品ID"])
            clean = code.removesuffix(".0")
            row["product_id"] = clean if clean.isdigit() else code
            row["product_name"] = as_id(values["商品名称"])
        else:
            row["shop_name"] = as_id(values["店铺名称"])
        if kind == "flow":
            level = count(values["来源层级"])
            row["source_level"] = level
            for number, key in enumerate(
                ["一级流量来源", "二级流量来源", "三级流量来源"], 1
            ):
                row[f"level_{number}_source"] = (
                    as_id(values[key]) if number <= level else ""
                )
        yield row


def process(kind, paths, *, shop=None, start=None, end=None):
    """检查商品排行、店铺日报或三级流量，并输出分日统计。"""
    rows = load_files(paths, lambda data, _: _parse(kind, data), shop=shop)
    dates = coverage([r["stat_date"] for r in rows], start, end)
    daily = []
    for current in dates:
        items = [r for r in rows if r["stat_date"] == current]
        frame = pd.DataFrame(items)
        if kind == "product":
            if frame.duplicated(["stat_date", "product_id"]).any():
                raise ValueError("日期与商品 ID 组合重复")
        else:
            KINDS[kind]._validate_rows(frame, current)
        # 不把上级渠道和下级渠道叠加，也不把跨商品访客人次当成去重人数。
        for level in sorted({r.get("source_level", 0) for r in items}):
            group = [r for r in items if r.get("source_level", 0) == level]
            summary = {
                "日期": current,
                "行数": len(group),
                "支付金额": sum(r["payment_amount"] for r in group),
            }
            if kind == "shop":
                summary.update(
                    访客数=group[0]["visitors"],
                    支付买家数=group[0]["payment_buyers"],
                    支付转化率=group[0]["payment_conversion_rate"],
                )
            if kind == "flow":
                summary["来源层级"] = level
            if kind == "product":
                summary["支付金额最高商品"] = max(
                    group, key=lambda x: x["payment_amount"]
                )["product_id"]
            daily.append(summary)
    if kind == "product":
        rows.sort(key=lambda x: (x["stat_date"], -x["payment_amount"], x["product_id"]))
    return {"报表": kind, "分日": daily, "明细": rows}


if __name__ == "__main__":
    raise SystemExit(run(KINDS, process))
