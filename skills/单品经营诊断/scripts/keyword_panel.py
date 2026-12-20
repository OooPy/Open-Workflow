"""Aggregate only observed keyword dates and expose incomplete fields."""

from collections import Counter, defaultdict
from typing import Any


def _aggregate_by_keyword(
    rows: list[dict[str, Any]], keyword_field: str = "keyword"
) -> dict[str, dict[str, float]]:
    bucket: dict[str, dict[str, list[float]]] = defaultdict(
        lambda: {
            "visitors": [],
            "impressions": [],
            "clicks": [],
            "ctr": [],
            "cvr": [],
            "paid_amount": [],
            "orders": [],
            "rank": [],
            "spend": [],
            "gmv": [],
            "roi": [],
            "ppc": [],
        }
    )
    for r in rows:
        kw_raw = r.get(keyword_field)
        kw = str(kw_raw).strip() if kw_raw is not None else ""
        if not kw or kw == "None":
            continue
        b = bucket[kw]
        for field_name in b:
            v = r.get(field_name)
            if v is not None:
                b[field_name].append(v)
    result: dict[str, dict[str, float]] = {}
    for kw, lists in bucket.items():
        agg: dict[str, float] = {}
        for sum_field in (
            "visitors",
            "impressions",
            "clicks",
            "paid_amount",
            "orders",
            "spend",
            "gmv",
        ):
            vals = [v for v in lists[sum_field] if v is not None]
            agg[sum_field] = sum(vals) if vals else 0
        for avg_field in ("ctr", "cvr", "roi", "ppc"):
            vals = [v for v in lists[avg_field] if v is not None]
            agg[avg_field] = sum(vals) / len(vals) if vals else 0
        ranks = [v for v in lists["rank"] if v is not None]
        agg["rank"] = min(ranks) if ranks else 0
        result[kw] = agg
    return result


def keywords(rows):
    totals = _aggregate_by_keyword(rows)
    coverage = Counter()
    missing = defaultdict(set)
    for row in rows:
        key = row["keyword"]
        coverage[key] += 1
        for column, value in row.items():
            if value is None:
                missing[key].add(column)
    results = []
    for key in sorted(totals):
        data = totals[key]
        # Unknown inputs invalidate sums for that field, including partial series.
        for column in missing[key]:
            data[column] = None
        clicks, shows = data["clicks"], data["impressions"]
        results.append(
            {
                "关键词": key,
                "有记录日数": coverage[key],
                "展现量": shows,
                "点击量": clicks,
                "点击率": round(clicks / shows, 6)
                if shows and clicks is not None
                else None,
                "最佳排名": data["rank"],
            }
        )
    return results
