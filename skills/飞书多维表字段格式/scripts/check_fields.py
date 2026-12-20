"""Check a local draft of Feishu Base record values without calling an API."""

from __future__ import annotations

import argparse
import json
import math
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlsplit


def milliseconds(value: str) -> int:
    dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if dt.tzinfo is None:
        raise ValueError
    delta = dt.astimezone(timezone.utc) - datetime(1970, 1, 1, tzinfo=timezone.utc)
    return delta // datetime.resolution // 1000


def label(v):
    return isinstance(v, str) and bool(v.strip())


def references(v, key):
    return isinstance(v, list) and all(
        isinstance(item, dict) and set(item) == {key} and label(item[key]) for item in v
    )


def link(v):
    if (
        not isinstance(v, dict)
        or not label(v.get("link"))
        or not isinstance(v.get("text", ""), str)
        or set(v) - {"link", "text"}
    ):
        return False
    try:
        url = urlsplit(v["link"])
        return url.scheme in {"http", "https"} and bool(url.hostname) and not url.username
    except ValueError:
        return False


CHECK = {
    1: ("文本", lambda v: isinstance(v, str)),
    2: ("有限数字", lambda v: type(v) is int or type(v) is float and math.isfinite(v)),
    3: ("单个选项名称", label),
    4: (
        "不重复的选项数组",
        lambda v: isinstance(v, list) and all(map(label, v)) and len(v) == len(set(v)),
    ),
    5: ("整数毫秒，请排查秒时间戳", lambda v: type(v) is int and not 10**9 <= abs(v) < 10**10),
    7: ("布尔值", lambda v: type(v) is bool),
    11: ("人员对象数组", lambda v: references(v, "id")),
    13: ("电话文本", label),
    15: ("含 link 的超链接对象", link),
    17: ("已上传的附件对象数组", lambda v: references(v, "file_token")),
    18: ("关联记录标识数组", lambda v: isinstance(v, list) and all(map(label, v))),
}
CHECK[21] = CHECK[18]


def problem(meta, value):
    kind = meta["type"]
    if kind in {19, 20, 1001, 1002, 1003, 1004, 1005}:
        return "计算或系统字段，新增记录时请省略"
    if kind not in CHECK:
        return "此类型需要人工核实"
    expected, predicate = CHECK[kind]
    if not predicate(value):
        return "请使用" + expected
    if kind in {3, 4}:
        options = (meta.get("property") or {}).get("options")
        if options is not None:
            allowed = {o["name"] for o in options}
            if set([value] if kind == 3 else value) - allowed:
                return "包含清单外的选项，请复核"
    return None


def check(doc):
    fields = {}
    if not isinstance(doc["schema"], list) or not doc["schema"]:
        raise ValueError
    for meta in doc["schema"]:
        name = meta["field_name"]
        if not label(name) or name in fields or type(meta["type"]) is not int:
            raise ValueError
        fields[name] = meta
    records = doc["records"]
    if not isinstance(records, list) or not records:
        raise ValueError
    issues = []
    valid = 0
    for idx, record in enumerate(records, 1):
        row = record["fields"]
        if not isinstance(row, dict) or not row:
            raise ValueError
        start = len(issues)
        for name, v in row.items():
            reason = problem(fields[name], v) if name in fields else "字段不在清单中"
            if reason:
                issues.append({"row": idx, "field": name, "reason": reason})
        valid += int(len(issues) == start)
    return {"valid": valid, "total": len(records), "issues": issues}


def unique(pairs):
    if len(dict(pairs)) != len(pairs):
        raise ValueError
    return dict(pairs)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    options = parser.add_mutually_exclusive_group(required=True)
    options.add_argument("input", type=Path, nargs="?")
    options.add_argument("--date", help="带时区的 ISO 时间")
    args = parser.parse_args()
    try:
        if args.date is not None:
            print(milliseconds(args.date))
            return 0
        data = json.loads(args.input.read_text(encoding="utf-8-sig"), object_pairs_hook=unique)
        result = check(data)
    except (OSError, ValueError, TypeError, KeyError, AttributeError, OverflowError):
        parser.error("核对 UTF-8 JSON、重复字段、记录结构或时区")
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return int(bool(result["issues"]))


if __name__ == "__main__":
    raise SystemExit(main())
