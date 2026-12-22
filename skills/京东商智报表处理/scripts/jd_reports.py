"""商智交易、SPU 与渠道报表。"""

from __future__ import annotations

import sys
from pathlib import Path

# 支持使用隔离模式直接启动本地脚本。
if __name__ == "__main__" and sys.flags.isolated:
    sys.path.insert(0, str(Path(__file__).resolve().parent))

from decimal import Decimal

import pandas as pd
from parse_flow_sources import CHANNEL_COLUMNS, _normalize_hierarchy, _to_text
from parse_product_detail import _normalize_row_date, _parse_rate, _parse_text
from parse_sales import _build_rename_map, _norm_text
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

BASE = {
    "date": DATE,
    "amount": ("成交金额", "支付金额", "成交金额(元)"),
    "orders": ("成交单量", "支付单量", "成交订单数"),
}
CH = {
    k: (label,)
    for k, label in zip(
        CHANNEL_COLUMNS, ("一级渠道", "二级渠道", "三级渠道", "四级渠道"), strict=True
    )
}
KINDS = {
    "overview": {
        "visitors": ("访客数", "店铺访客数"),
        "buyers": ("成交客户数", "支付买家数"),
    },
    "spu": {"spu": ("SPU", "SPUID", "商品SPU"), "visitors": ("商品访客数", "访客数")},
    "flow": {
        **CH,
        "visitors": ("引入商详访客数", "访客数"),
        "amount": (*BASE["amount"], "引入成交金额"),
        "orders": (*BASE["orders"], "引入成交单量"),
    },
}
RATE = ("成交转化率", "店铺成交转化率", "访客成交转化率")


def _parse(kind, rows, path):
    fields = {**BASE, **KINDS[kind]}
    mapping = {**fields, "rate": RATE}
    aliases = {k: list(v) for k, v in mapping.items()}
    # 商智多份导出可能含两列同义指标。先拒绝歧义，再按同一规则映射。
    project(rows[:1], {k: (k, *v) for k, v in mapping.items()}, _norm_text)
    rename, _ = _build_rename_map(list(rows[0]), aliases)
    for raw in rows:
        row = {dest: raw[source] for source, dest in rename.items()}
        require(row, {k: v for k, v in fields.items() if k not in CHANNEL_COLUMNS[1:]})
        current = _normalize_row_date(day(row["date"]), path, None)
        item = {
            "date": current,
            "amount": amount(row["amount"]),
            "orders": count(row["orders"]),
            "visitors": count(row["visitors"]),
        }
        if kind == "flow":
            gap = False
            for channel in CHANNEL_COLUMNS:
                value = _to_text(row.get(channel))
                if value is None:
                    gap = True
                if value is not None and gap:
                    raise ValueError("渠道层级跳级")
                item[channel] = value
            if not item[CHANNEL_COLUMNS[0]]:
                raise ValueError("一级渠道不可为空")
        elif kind == "spu":
            item["spu"] = _parse_text(as_id(row["spu"]))
        else:
            item["buyers"] = count(row["buyers"])
        rate = text(row.get("rate"))
        if rate not in {"", "-", "--"}:
            item["rate"] = _parse_rate(rate)
            if item["rate"] is None or not 0 <= item["rate"] <= 1:
                raise ValueError("转化率需使用小数或百分号")
        yield item


def process(kind, paths, *, shop=None, start=None, end=None):
    """按报表粒度汇总商智数据，渠道表只累加叶节点。"""
    rows = load_files(paths, lambda r, p: _parse(kind, r, p), shop=shop)
    dates = coverage([r["date"] for r in rows], start, end)
    keys = {
        "overview": ["date"],
        "spu": ["date", "spu"],
        "flow": ["date", *CHANNEL_COLUMNS],
    }[kind]
    frame = pd.DataFrame(rows)
    if frame.duplicated(keys).any():
        raise ValueError("日期和报表维度重复")
    leaves = rows
    if kind == "flow":
        # 先把父渠道置于同日子渠道前面，再对同一天的路径去重。
        leaves = []
        for _, group in frame.groupby("date"):
            ordered = group.sort_values(
                CHANNEL_COLUMNS, na_position="first"
            ).reset_index(drop=True)
            kept = _normalize_hierarchy(ordered)
            if kept.duplicated(keys).any():
                raise ValueError("补齐后渠道路径重复")
            leaves.extend(
                kept.astype(object).where(kept.notna(), None).to_dict("records")
            )
    summary = []
    for current in dates:
        group = [row for row in leaves if row["date"] == current]
        orders = sum(row["orders"] for row in group)
        sales = sum(row["amount"] for row in group)
        stats = {
            "日期": current,
            "明细数": len(group),
            "成交单量": orders,
            "成交金额": sales,
            "笔单价": (sales / orders).quantize(Decimal("0.01")) if orders else None,
        }
        if kind == "overview":
            stats["访客数"] = group[0]["visitors"]
            stats["成交客户数"] = group[0]["buyers"]
        summary.append(stats)
    return {
        "报表": kind,
        "分日": summary,
        "明细": leaves,
        "过滤父渠道行数": len(rows) - len(leaves),
    }


if __name__ == "__main__":
    raise SystemExit(run(KINDS, process))
