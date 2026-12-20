"""Summarize the latest order state in a local, anonymized export."""

import argparse
import csv
import json
from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from pathlib import Path


@dataclass(frozen=True)
class Refund:
    so_id: str
    created: datetime
    state: str
    row: int


def _iter_time_windows(
    start: datetime, end: datetime, max_days: int = 7
) -> Iterable[tuple[datetime, datetime]]:
    cursor = start
    while cursor < end:
        nxt = min(cursor + timedelta(days=max_days), end)
        yield (cursor, nxt)
        cursor = nxt


def dedup_by_order(refunds: list[Refund]) -> list[Refund]:
    by_order: dict[str, Refund] = {}
    for r in refunds:
        if not r.so_id:
            continue
        existing = by_order.get(r.so_id)
        if existing is None or r.created > existing.created:
            by_order[r.so_id] = r
    return sorted(by_order.values(), key=lambda x: x.created, reverse=True)


def read_events(path):
    with path.open(encoding="utf-8-sig", newline="") as file:
        rows = csv.DictReader(file, strict=True)
        fields = rows.fieldnames or []
        if len(fields) != len(set(fields)) or not {
            "店铺",
            "订单",
            "更新时间",
            "状态",
        } <= set(fields):
            raise ValueError("表头须包含店铺、订单、更新时间、状态，且不可重名")
        for index, row in enumerate(rows, 2):
            if None in row or None in row.values():
                raise ValueError(f"第 {index} 条记录列数错误")
            shop, order, stamp, state = (
                row[key].strip() for key in ("店铺", "订单", "更新时间", "状态")
            )
            if not shop or not order:
                raise ValueError(f"第 {index} 条记录缺少店铺或订单")
            try:
                # Event times and window boundaries all use the report's local clock.
                updated = datetime.strptime(stamp, "%Y-%m-%d %H:%M:%S")  # noqa: DTZ007
            except ValueError:
                raise ValueError(f"第 {index} 条记录的更新时间无效") from None
            yield shop, Refund(order, updated, state, index)


def summarize(events, start, end, pending, closed, days):
    if not 1 <= days <= 366 or end <= start or end - start > timedelta(days=3660):
        raise ValueError("日期区间须为 1 至 3660 天，分组长度须为 1 至 366 天")
    if not pending or not closed or "" in (pending | closed) or pending & closed:
        raise ValueError("待处理与已结束名单须非空且互斥")

    # 状态快照在截止日冻结。同一订单不同店铺分别处理。
    shops = defaultdict(list)
    seen = 0
    after = 0
    for shop, event in events:
        seen += 1
        if event.created >= end:
            after += 1
        else:
            shops[shop].append(event)
    if not seen:
        raise ValueError("未提供事件，请核实数据覆盖")
    unresolved, tasks = [], []
    buckets = list(_iter_time_windows(start, end, days))
    counts = [
        {
            "起始日": a.date().isoformat(),
            "结束日": (b - timedelta(days=1)).date().isoformat(),
            "待处理": 0,
            "已结束": 0,
            "待核": 0,
        }
        for a, b in buckets
    ]
    prior = total = 0
    for entries in shops.values():
        by_revision = defaultdict(list)
        for r in entries:
            by_revision[r.so_id, r.created].append(r)
        latest = dedup_by_order(entries)
        total += len(latest)
        for item in latest:
            if item.created < start:
                prior += 1
                continue
            versions = by_revision[item.so_id, item.created]
            states = {v.state for v in versions}
            rows = [v.row for v in versions]
            bucket = counts[(item.created - start).days // days]
            if len(states) > 1 or item.state not in pending | closed:
                bucket["待核"] += 1
                unresolved.append(
                    {
                        "记录号": rows,
                        "原因": "最新状态冲突" if len(states) > 1 else "状态未分类",
                    }
                )
            elif item.state in pending:
                bucket["待处理"] += 1
                tasks.append(
                    {
                        "记录号": rows,
                        "更新时间": item.created.isoformat(timespec="seconds"),
                    }
                )
            else:
                bucket["已结束"] += 1
    return {
        "输入记录": seen,
        "截止日后记录": after,
        "合并记录": seen - after - total,
        "早于起始日的订单": prior,
        "区间订单": total - prior,
        "待处理": len(tasks),
        "已结束": total - prior - len(tasks) - len(unresolved),
        "待核": len(unresolved),
        "分段": counts,
        "待处理清单": tasks,
        "待核清单": unresolved,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("events", type=Path, help="UTF-8 售后事件 CSV")
    parser.add_argument("--start", required=True, help="起始日（含）")
    parser.add_argument("--through", required=True, help="截止日（含）")
    parser.add_argument("--days", type=int, default=7, help="分段天数")
    parser.add_argument("--pending", action="append", help="待处理状态，可重复")
    parser.add_argument("--closed", action="append", help="已结束状态，可重复")
    args = parser.parse_args()
    try:
        start = datetime.combine(date.fromisoformat(args.start), time.min)
        end = datetime.combine(date.fromisoformat(args.through), time.min) + timedelta(
            days=1
        )
        report = summarize(
            read_events(args.events),
            start,
            end,
            {v.strip() for v in (args.pending or ["处理中", "待处理"])},
            {v.strip() for v in (args.closed or ["已结束", "已关闭"])},
            args.days,
        )
    except (OSError, UnicodeError, csv.Error):
        parser.error("读取失败，请检查文件、编码与 CSV 格式")
    except OverflowError:
        parser.error("日期超出支持范围")
    except ValueError as exc:
        parser.error(str(exc))
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
