"""Archive complete local Bitable record exports without calling the cloud."""

from __future__ import annotations

import argparse
import json
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any

import duckdb


def _raw_record(record: dict[str, Any]) -> str:
    return json.dumps(record, ensure_ascii=False, sort_keys=True, allow_nan=False)


def _to_bool(value: Any) -> bool | None:
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)) and value in (0, 1):
        return bool(value)
    if isinstance(value, list) and len(value) == 1:
        return _to_bool(value[0])
    text = str(value).strip().lower()
    if text in {"true", "1", "yes", "y", "是"}:
        return True
    if text in {"false", "0", "no", "n", "否"}:
        return False
    return None


def _to_number(value: Any) -> Decimal:
    if isinstance(value, (bool, list, dict)):
        raise RuntimeError("数字字段无法按明确精度归档")  # noqa: TRY004 - 统一报告字段转换失败
    text = str(value).strip().replace(",", "")
    try:
        number = Decimal(text)
    except InvalidOperation as exc:
        raise RuntimeError("数字字段无法按明确精度归档") from exc
    if not number.is_finite():
        raise RuntimeError("数字字段包含非有限数值")
    return number


def unique(pairs):
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise ValueError("JSON 键重复")
    return obj


def exact_float(text):
    value = float(text)
    if not Decimal(text).is_finite() or Decimal(str(value)) != Decimal(text):
        raise ValueError("数字超出精度")
    return value


def parse_item(row, numbers, checks):
    if not isinstance(row, dict) or not isinstance(row.get("fields"), dict):
        raise TypeError("记录需要 fields")
    key = row.get("record_id")
    if not isinstance(key, str) or not key.strip() or key != key.strip():
        raise ValueError("记录标识错误")
    for name in (*numbers, *checks):
        value = row["fields"].get(name)
        if value is None or value == "":
            continue
        if name in numbers:
            _to_number(value)
        if name in checks and _to_bool(value) is None:
            raise ValueError("复选框无效")
    return key, _raw_record(row)


def load_pages(paths, numbers=(), checks=()):
    by_id = {}
    total = None
    repeats = 0
    for i, path in enumerate(paths):
        page = json.loads(
            path.read_text(encoding="utf-8-sig"),
            object_pairs_hook=unique,
            parse_float=exact_float,
        )
        if isinstance(page, dict):
            if page.get("code", 0) != 0:
                raise ValueError("接口返回错误")
            page = page.get("data", page)
        if isinstance(page, list):
            page = {"items": page}
        if not isinstance(page, dict) or not isinstance(page.get("items"), list):
            raise TypeError("快照结构错误")
        if "has_more" in page and page["has_more"] is not (i + 1 < len(paths)):
            raise ValueError("缺页或顺序不符")
        if "total" in page:
            if (
                type(page["total"]) is not int
                or total is not None
                and total != page["total"]
            ):
                raise ValueError("总数不一致")
            total = page["total"]
        for row in page["items"]:
            key, payload = parse_item(row, numbers, checks)
            if key in by_id:
                if by_id[key] != payload:
                    raise ValueError("同批记录冲突")
                repeats += 1
            by_id[key] = payload
    if not by_id or total is not None and len(by_id) != total:
        raise ValueError("空批次或记录总数不符")
    return by_id, repeats


def lookup(con, source):
    return dict(
        con.execute(
            "SELECT record_id,payload FROM bitable_archive WHERE source_name=?",
            [source],
        ).fetchall()
    )


def compare(records, old):
    return {
        "unique": len(records),
        "new": len(records.keys() - old.keys()),
        "unchanged": sum(old[k] == records[k] for k in old.keys() & records.keys()),
        "conflicts": sum(old[k] != records[k] for k in old.keys() & records.keys()),
    }


def verify(con, source, records):
    stored = lookup(con, source)
    if any(stored.get(k) != v for k, v in records.items()):
        raise RuntimeError("archive readback mismatch")


def archive(path, source, records, apply=False):
    if not source.strip() or not records:
        raise ValueError("缺少别名或记录")
    if not apply and not path.exists():
        return compare(records, {})
    with duckdb.connect(str(path), read_only=not apply) as con:
        if apply:
            con.execute("BEGIN")
            con.execute(
                "CREATE TABLE IF NOT EXISTS bitable_archive "
                "(source_name VARCHAR, record_id VARCHAR, payload VARCHAR NOT NULL, "
                "PRIMARY KEY(source_name,record_id))"
            )
        old = lookup(con, source)
        result = compare(records, old)
        if not apply:
            return result
        if result["conflicts"]:
            con.execute("ROLLBACK")
            return result
        if result["new"]:
            con.executemany(
                "INSERT INTO bitable_archive VALUES (?,?,?)",
                [(source, k, v) for k, v in records.items() if k not in old],
            )
        verify(con, source, records)
        con.execute("COMMIT")
    with duckdb.connect(str(path), read_only=True) as con:
        verify(con, source, records)
    return {**result, "verified": len(records)}


def query(path, source, field=None, equals=None):
    if (field is None) != (equals is None):
        raise ValueError
    with duckdb.connect(str(path), read_only=True) as con:
        rows = [json.loads(v) for _, v in sorted(lookup(con, source).items())]
    return [
        r
        for r in rows
        if field is None or field in r["fields"] and str(r["fields"][field]) == equals
    ]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="action", required=True)
    for action in ("plan", "apply", "query"):
        p = sub.add_parser(action)
        p.add_argument("--db", type=Path, required=True)
        p.add_argument("--source", required=True)
        if action == "query":
            p.add_argument("--field")
            p.add_argument("--equals")
            p.add_argument("--output", type=Path)
        else:
            p.add_argument("--input", nargs="+", type=Path, required=True)
            p.add_argument("--number", action="append", default=[])
            p.add_argument("--checkbox", action="append", default=[])
    a = parser.parse_args()
    try:
        if a.action == "query":
            records = query(a.db, a.source, a.field, a.equals)
            if a.output:
                with a.output.open("x", encoding="utf-8") as stream:
                    json.dump(records, stream, ensure_ascii=False, indent=2)
            result = {"matched": len(records)}
        else:
            batch, repeats = load_pages(a.input, a.number, a.checkbox)
            result = archive(a.db, a.source, batch, a.action == "apply")
            result["duplicates"] = repeats
        print(json.dumps(result))
        return int(result.get("conflicts", 0) > 0)
    except (ValueError, TypeError, RuntimeError, OSError, duckdb.Error, OverflowError):
        parser.error(
            "请检查分页、类型、记录标识、数据库及输出文件。写入结果不明时先用 plan 或 query 回读。"
        )


if __name__ == "__main__":
    raise SystemExit(main())
