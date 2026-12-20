"""Build reviewable listing titles from verified product attributes."""

from __future__ import annotations

import argparse
import json
import re
from pathlib import Path
from typing import Any

MAX_UNITS = 60

YEAR_FIELDS: tuple[str, ...] = (
    "确认年份",
    "上市年份",
    "商品年份",
    "季年",
    "年份",
    "year_season",
    "launch_year",
)

_FOUR_DIGIT_YEAR_RE = re.compile("(?<!\\d)(20\\d{2})(?!\\d)")

_TWO_DIGIT_YEAR_RE = re.compile(
    "(?<!\\d)(\\d{2})(?=\\s*(?:年|SS|AW|FW|春|夏|秋|冬|款|$))", re.IGNORECASE
)


def display_units(text: str) -> int:
    return sum(2 if ord(ch) > 127 else 1 for ch in text)


def normalize_token(value: Any) -> str:
    return " ".join(str(value or "").split())


def parse_confirmed_year(value: Any) -> int | None:
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, int):
        if 2000 <= value <= 2099:
            return value
        if 20 <= value <= 99:
            return 2000 + value
        return None
    if isinstance(value, float):
        if value.is_integer():
            return parse_confirmed_year(int(value))
        return None
    text = normalize_token(value)
    if not text:
        return None
    four_matches = {int(m) for m in _FOUR_DIGIT_YEAR_RE.findall(text)}
    if len(four_matches) == 1:
        year = next(iter(four_matches))
        return year if 2000 <= year <= 2099 else None
    if len(four_matches) > 1:
        return None
    if text.isdigit():
        num = int(text)
        if 20 <= num <= 99:
            return 2000 + num
        return None
    two_matches = {int(m) for m in _TWO_DIGIT_YEAR_RE.findall(text)}
    if len(two_matches) == 1:
        yy = next(iter(two_matches))
        if 20 <= yy <= 99:
            return 2000 + yy
    return None


def resolve_title_year(
    row_values: dict[str, Any], *, target_year: int | str | None = None
) -> tuple[int | None, str, str]:
    row_years: dict[str, int] = {}
    invalid_fields: list[str] = []
    for field in YEAR_FIELDS:
        raw = row_values.get(field)
        if raw is None or normalize_token(raw) == "":
            continue
        parsed = parse_confirmed_year(raw)
        if parsed is None:
            invalid_fields.append(f"{field}={normalize_token(raw)}")
        else:
            row_years[field] = parsed
    if invalid_fields:
        return (
            None,
            "invalid_row_year",
            f"年份格式无法识别，待核（{', '.join(invalid_fields)}）",
        )
    distinct_years = set(row_years.values())
    if len(distinct_years) > 1:
        detail = ", ".join((f"{k}={v}" for k, v in row_years.items()))
        return (None, "conflict_row_year", f"商品年份字段冲突，待核（{detail}）")
    if len(distinct_years) == 1:
        field = next(iter(row_years))
        return (row_years[field], f"row:{field}", "")
    if target_year is not None and normalize_token(target_year) != "":
        parsed_batch = parse_confirmed_year(target_year)
        if parsed_batch is None:
            return (
                None,
                "invalid_batch_year",
                f"批次年份格式无法识别，待核（target_year={normalize_token(target_year)}）",
            )
        return (parsed_batch, "batch:target_year", "")
    return (None, "missing", "缺少确认年份，待核")


def compact_category_phrase(leaf: str) -> str:
    text = normalize_token(leaf)
    if not text:
        return ""
    return re.sub("[/／>＞\\s]+", "", text)


def join_title_tokens(tokens: list[str], max_units: int = MAX_UNITS) -> str:
    kept: list[str] = []
    for token in tokens:
        normalized = normalize_token(token)
        if not normalized or normalized in kept:
            continue
        candidate = "".join(kept + [normalized])
        if display_units(candidate) > max_units:
            break
        kept.append(normalized)
    return "".join(kept)


def build(row, *, year=None, limit=MAX_UNITS, use_year=True):
    if (
        not isinstance(row, dict)
        or not isinstance(row.get("货号"), str)
        or not row["货号"].strip()
    ):
        raise ValueError("每行必须提供文本货号")
    if type(limit) is not int or limit < 1:
        raise ValueError("长度上限必须为正整数")

    def result(state, title="", why="", unused=None):
        return {
            "货号": row["货号"],
            "状态": state,
            "标题": title,
            "单位": display_units(title),
            "说明": why,
            "未纳入": unused or [],
        }

    existing = row.get("已有标题")
    if existing is not None and not isinstance(existing, str):
        raise ValueError("已有标题必须为文本")
    if existing and existing.strip():
        return result(
            "保留",
            existing,
            "原有标题超出指定长度" if display_units(existing) > limit else "",
        )
    category = row.get("类目")
    if not isinstance(category, str) or not compact_category_phrase(category):
        return result("待核", why="缺少类目")
    prefix = ""
    if use_year:
        num, _, reason = resolve_title_year(row, target_year=year)
        if num is None:
            return result("待核", why=reason)
        prefix = f"{num % 100:02d}年"
    category = compact_category_phrase(category)
    attrs = row.get("属性", [])
    if not isinstance(attrs, list) or not all(isinstance(x, str) for x in attrs):
        raise ValueError("属性须为文本数组")
    parts = list(dict.fromkeys(normalize_token(x) for x in attrs))
    parts = [x for x in parts if x not in ("", category, prefix)]
    required = prefix + category
    if not parts or display_units(required + parts[0]) > limit:
        return result("待核", why="必留内容过长或缺少属性", unused=parts)
    title = join_title_tokens([prefix, category, *parts], limit)
    used = 0
    while used < len(parts) and required != title:
        required += parts[used]
        used += 1
    return result("生成", title, unused=parts[used:])


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("input", type=Path)
    p.add_argument("--limit", type=int, default=MAX_UNITS)
    group = p.add_mutually_exclusive_group()
    group.add_argument("--year")
    group.add_argument("--no-year", action="store_true")
    p.add_argument("--output", type=Path)
    args = p.parse_args()
    try:
        rows = json.loads(args.input.read_text(encoding="utf-8-sig"))
        if not isinstance(rows, list) or not rows:
            raise ValueError
        data = [
            build(r, year=args.year, limit=args.limit, use_year=not args.no_year)
            for r in rows
        ]
        summary = {
            k: sum(r["状态"] == k for r in data) for k in ["生成", "保留", "待核"]
        }
        output = json.dumps(
            {"汇总": summary, "商品": data}, ensure_ascii=False, indent=2
        )
        if args.output:
            with args.output.open("x", encoding="utf-8") as stream:
                stream.write(output)
            print(json.dumps(summary, ensure_ascii=False))
        else:
            print(output)
    except (OSError, ValueError):
        p.error("请检查商品字段、输入编码和长度参数，输出必须是新文件")


if __name__ == "__main__":
    main()
