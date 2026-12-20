"""统一得物商品销售日报中的数值、比率和来源文件。"""

from __future__ import annotations

import sys
from pathlib import Path

# 支持使用隔离模式直接启动本地脚本。
if __name__ == "__main__" and sys.flags.isolated:
    sys.path.insert(0, str(Path(__file__).resolve().parent))

from decimal import Decimal

from daily_data_sync import parse_sales_source_evidence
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

KINDS = ("sales",)
REQUIRED = {
    "date": DATE,
    "spu": ("SPUID", "商品SPU", "SPU"),
    "orders": ("支付订单数", "支付单量"),
    "sales": ("支付金额", "支付金额(元)"),
    "quantity": ("我的销量", "销量", "销售件数"),
}
# 空格会在表头规范化时去除。
EXTRA = {
    "visits": ("商详访问人数", "访客数"),
    "rate": ("商详转化率",),
    "code": ("商品货号", "货号"),
}


def parse_number(val):
    if not val or val == "-" or val == "None":
        return None
    val = val.replace(",", "").replace("元", "").replace("¥", "").strip()
    try:
        return float(val)
    except ValueError:
        return None


def parse_percent(val):
    if not val or val == "-" or val == "None":
        return None
    val = val.replace("%", "").strip()
    try:
        return float(val) / 100
    except ValueError:
        return None


def _parse(rows, _):
    for row in project(rows, {**REQUIRED, **EXTRA}):
        require(row, REQUIRED)
        current = day(row["date"])
        code = as_id(row["spu"])
        quantity = count(row["quantity"])
        orders = count(row["orders"])
        sales = amount(row["sales"])
        raw_rate = text(row.get("rate"))
        rate = None
        if raw_rate not in {"", "-", "--"}:
            if raw_rate.endswith("%"):
                amount(raw_rate[:-1])
                rate = parse_percent(raw_rate)
            else:
                rate = float(amount(raw_rate))
            if rate is None or not 0 <= rate <= 1:
                raise ValueError("商详转化率须为小数或带百分号")
        visits = None
        if text(row.get("visits")) not in {"", "-", "--"}:
            raw = text(row["visits"])
            visits = count(raw)
            if parse_number(raw) != visits:
                raise ValueError("商详访问人数异常或超出可精确表示范围")
        yield {
            "日期": current,
            "SPUID": code,
            "货号": text(row.get("code")) or None,
            "支付订单数": orders,
            "支付金额": sales,
            "销量": quantity,
            "商详转化率": rate,
            "商详访问人数": visits,
        }


def evidence(path, digest=""):
    resolved = str(path.resolve(strict=True))
    if "\n" in resolved or "\r" in resolved:
        raise ValueError("文件路径含换行")
    return parse_sales_source_evidence(
        f"source_file={resolved}\nsource_sha256={digest}"
    )[1]


def process(kind, paths, *, shop=None, start=None, end=None):
    """核对本地得物商品报表，按日汇总并附文件指纹。"""
    if kind not in KINDS:
        raise ValueError("未知报表")
    fingerprints = [evidence(p) for p in paths]
    rows = load_files(paths, _parse, shop=shop)
    for path, digest in zip(paths, fingerprints, strict=True):
        evidence(path, digest)
    dates = coverage([r["日期"] for r in rows], start, end)
    if len({(r["日期"], r["SPUID"]) for r in rows}) != len(rows):
        raise ValueError("重复的日期与 SPUID 组合，请先排除渠道分行或重复文件")
    days = []
    for current in dates:
        group = [r for r in rows if r["日期"] == current]
        orders = sum(r["支付订单数"] for r in group)
        gmv = sum(r["支付金额"] for r in group)
        days.append(
            {
                "日期": current,
                "商品数": len(group),
                "支付金额": gmv,
                "支付订单数": orders,
                "销量": sum(r["销量"] for r in group),
                "笔单价": (gmv / orders).quantize(Decimal("0.01")) if orders else None,
                "零销量商品数": sum(r["销量"] == 0 for r in group),
            }
        )
    return {"报表": kind, "分日": days, "明细": rows, "输入SHA256": fingerprints}


if __name__ == "__main__":
    raise SystemExit(run(KINDS, process))
