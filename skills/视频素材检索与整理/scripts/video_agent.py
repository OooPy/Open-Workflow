"""Search a user-supplied media log without opening media files."""

import argparse
import json
from datetime import date, datetime
from pathlib import Path

TEXT_FIELDS = (
    "filename",
    "description",
    "meaning",
    "special_meaning",
    "transcript",
    "location",
)
SUMMARY_FIELDS = ("id", "time", "filename", "description", "in_ms", "out_ms")


def catalog_search(records, query, since=None, until=None, limit=20):
    terms = query.casefold().split()
    found = []
    for row in records:
        date = row.get("time", "")[:10]
        if since and date < since or (until and date > until):
            continue
        text = "\n".join(
            str(row.get(k, ""))
            for k in (
                "filename",
                "description",
                "meaning",
                "special_meaning",
                "transcript",
                "location",
            )
        )
        score = sum(t in text.casefold() for t in terms)
        if terms and score == 0:
            continue
        found.append((score, row))
    found.sort(
        key=lambda item: (-item[0], item[1].get("time", ""), item[1].get("id", ""))
    )
    return {
        "method": "文字候选召回；须回看真实片段",
        "matched": len(found),
        "items": [r for _, r in found[:limit]],
    }


def day(value):
    if value is not None and (
        not isinstance(value, str) or date.fromisoformat(value).isoformat() != value
    ):
        raise ValueError("日期须为 YYYY-MM-DD")
    return value


def search(records, query="", since=None, until=None, limit=20, include_text=False):
    if not isinstance(records, list):
        raise TypeError("索引根节点须为数组")
    day(since)
    day(until)
    if since and until and since > until:
        raise ValueError("起始日期不能晚于结束日期")
    if type(limit) is not int or limit < 1:
        raise ValueError("返回条数须为正整数")
    seen = set()
    for i, row in enumerate(records, 1):
        if not isinstance(row, dict):
            raise TypeError(f"第 {i} 条须为对象")
        for field in ("id", "time", "filename"):
            if not isinstance(row.get(field), str) or not row[field].strip():
                raise ValueError(f"第 {i} 条缺少 {field}")
        if row["id"].strip() in seen:
            raise ValueError(f"第 {i} 条片段编号重复")
        seen.add(row["id"].strip())
        stamp = row["time"]
        day(stamp[:10])
        if len(stamp) > 10:
            if stamp[10] != "T":
                raise ValueError(f"第 {i} 条时间须为 ISO 本地时间")
            datetime.fromisoformat(stamp.removesuffix("Z"))
        if not all(isinstance(row.get(k, ""), str) for k in TEXT_FIELDS):
            raise ValueError(f"第 {i} 条文字字段类型错误")
        if "in_ms" in row or "out_ms" in row:
            start, end = row.get("in_ms"), row.get("out_ms")
            if type(start) is not int or type(end) is not int or not 0 <= start < end:
                raise ValueError(f"第 {i} 条时间区间错误")
    # Avoid giving a repeated search term extra weight.
    query = " ".join(dict.fromkeys(query.casefold().split()))
    result = catalog_search(records, query, since, until, limit)
    keep = SUMMARY_FIELDS + TEXT_FIELDS if include_text else SUMMARY_FIELDS
    result["items"] = [{k: r[k] for k in keep if k in r} for r in result["items"]]
    return result


def emit(report, output):
    text = json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False)
    if output is not None:
        with output.open("x", encoding="utf-8") as stream:
            stream.write(text + "\n")
    print(text)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("catalog", type=Path)
    parser.add_argument("--query", default="", help="空格分隔，任一词命中")
    parser.add_argument("--since")
    parser.add_argument("--until")
    parser.add_argument("--limit", type=int, default=20)
    parser.add_argument(
        "--include-text", action="store_true", help="在输出中包含台词、地点与备注"
    )
    parser.add_argument("--out", type=Path, help="保存到新文件")
    args = parser.parse_args()
    try:
        records = json.loads(args.catalog.read_text(encoding="utf-8-sig"))
        emit(
            search(
                records,
                args.query,
                args.since,
                args.until,
                args.limit,
                args.include_text,
            ),
            args.out,
        )
    except (ValueError, OSError, TypeError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
