"""Read local daily product metrics, preserving missing values and exact item identity."""

import argparse
import csv
import json
import math
import re
import sys
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from keyword_panel import keywords
from profit_panel import trend

IDENTITY = ("日期", "店铺", "货号")
MONEY = {"成交金额", "退款金额", "消耗", "推广成交金额", "利润"}
DAY = (
    "成交金额",
    "订单数",
    "退款金额",
    "访客数",
    "加购人数",
    "消耗",
    "推广成交金额",
    "展现量",
    "点击量",
    "利润",
)
WORD = ("关键词", "展现量", "点击量", "排名")


def number(raw, name, line):
    if not raw:
        return None
    fmt = r"-?[0-9]{1,15}(?:\.[0-9]{1,2})?" if name in MONEY else r"[0-9]{1,15}"
    if not re.fullmatch(fmt, raw):
        raise ValueError(f"第 {line} 条记录的{name}不是合规数值")
    value = int(Decimal(raw) * 100) if name in MONEY else int(raw)
    if (name != "利润" and value < 0) or (name == "排名" and value == 0):
        raise ValueError(f"第 {line} 条记录的{name}超出范围")
    return value


def read_file(path, shop, item, start, end, word=False):
    columns = WORD if word else DAY
    indexed = {}
    with path.open(encoding="utf-8-sig", newline="") as file:
        table = csv.DictReader(file, strict=True)
        fields = table.fieldnames or []
        required = {*IDENTITY, *columns}
        if len(fields) != len(set(fields)) or not required <= set(fields):
            raise ValueError("缺少必需字段或表头重名，请按示例检查列名")
        for line, row in enumerate(table, 2):
            if None in row or None in row.values():
                raise ValueError(f"第 {line} 条记录列数不符")
            if not all(row[k].strip() for k in IDENTITY):
                raise ValueError(f"第 {line} 条记录缺少日期或商品身份")
            if row["店铺"].strip() != shop or row["货号"].strip() != item:
                continue
            try:
                day = date.fromisoformat(row["日期"].strip())
            except ValueError:
                raise ValueError(f"第 {line} 条记录日期无效") from None
            if not start <= day <= end:
                continue
            key = row["关键词"].strip() if word else None
            if word and (not key or key == "None"):
                raise ValueError(f"第 {line} 条记录缺关键词")
            identity = (day, key)
            if identity in indexed:
                raise ValueError(f"第 {line} 条记录与同一统计粒度的其他记录重复")
            values = {
                k: number(row[k].strip(), k, line) for k in columns if k != "关键词"
            }
            indexed[identity] = values
    return indexed


def ratio(a, b):
    return round(a / b, 6) if a is not None and b else None


def units(cents):
    return f"{Decimal(cents) / 100:.2f}" if cents is not None else None


def summarize(days, data, limit):
    if not data:
        raise ValueError("目标区间没有该店此货号的日报")
    gaps = [d.isoformat() for d in days if (d, None) not in data]
    series = {name: [data.get((d, None), {}).get(name) for d in days] for name in DAY}
    unknown = {
        name: [
            day.isoformat() for day, v in zip(days, values, strict=True) if v is None
        ]
        for name, values in series.items()
    }
    total = {k: None if unknown[k] else sum(v) for k, v in series.items()}
    profit = [p / 100 if p is not None else None for p in series["利润"]]
    return {
        "已有日数": len(data),
        "缺失日期": gaps,
        "指标缺口": {k: v for k, v in unknown.items() if v},
        "销售": {
            "成交金额": units(total["成交金额"]),
            "订单数": total["订单数"],
            "退款金额": units(total["退款金额"]),
            "金额退款率": ratio(total["退款金额"], total["成交金额"]),
        },
        "流量": {
            "访客日人次": total["访客数"],
            "加购日人次": total["加购人数"],
            "加购率": ratio(total["加购人数"], total["访客数"]),
        },
        "推广": {
            "消耗": units(total["消耗"]),
            "推广成交金额": units(total["推广成交金额"]),
            "展现量": total["展现量"],
            "点击量": total["点击量"],
            "投产比": ratio(total["推广成交金额"], total["消耗"]),
            "点击率": ratio(total["点击量"], total["展现量"]),
            "平均点击花费": ratio(
                total["消耗"], 100 * total["点击量"] if total["点击量"] else None
            ),
        },
        "利润": {
            "合计": units(total["利润"]),
            "偏离阈值": limit,
            **trend(profit, limit),
            "逐日": {
                d.isoformat(): units(v)
                for d, v in zip(days, series["利润"], strict=True)
            },
        },
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("daily", type=Path, help="UTF-8 商品日报 CSV")
    parser.add_argument("--shop", required=True, help="店铺别名")
    parser.add_argument("--item", required=True, help="完整货号")
    parser.add_argument(
        "--start", type=date.fromisoformat, required=True, help="起始日"
    )
    parser.add_argument(
        "--through", type=date.fromisoformat, required=True, help="截止日"
    )
    parser.add_argument("--keywords", type=Path, help="可选的关键词日报 CSV")
    parser.add_argument(
        "--z-limit", type=float, default=2.0, help="末日利润偏离提醒阈值"
    )
    args = parser.parse_args()
    span = (args.through - args.start).days + 1
    if not 1 <= span <= 3660 or not math.isfinite(args.z_limit) or args.z_limit <= 0:
        parser.error("区间长度须为 1 至 3660 天，偏离阈值须为正数")
    days = [args.start + timedelta(days=i) for i in range(span)]
    scope = args.shop, args.item, args.start, args.through
    try:
        report = summarize(days, read_file(args.daily, *scope), args.z_limit)
        report["关键词"] = None
        report["关键词覆盖"] = "未提供关键词日报"
        if args.keywords:
            entries = read_file(args.keywords, *scope, word=True)
            words = [
                {
                    "keyword": key,
                    "impressions": r["展现量"],
                    "clicks": r["点击量"],
                    "rank": r["排名"],
                }
                for (_, key), r in entries.items()
            ]
            report["关键词"] = keywords(words) if words else None
            report["关键词覆盖"] = {
                "有记录日期": sorted({day.isoformat() for day, _ in entries}),
                "说明": "仅汇总已观察到的关键词记录，缺日不能视为零。",
            }
    except (OSError, UnicodeError, csv.Error):
        parser.error("读取失败，请检查文件格式和编码")
    except ValueError as exc:
        parser.error(str(exc))
    print(json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False))


if __name__ == "__main__":
    main()
