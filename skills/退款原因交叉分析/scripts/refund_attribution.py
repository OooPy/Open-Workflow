"""Cross-check reason codes against local feedback without exporting free text."""

import argparse
import csv
import json
from collections import Counter
from pathlib import Path

KEYWORD_GROUPS: dict[str, list[str]] = {}
CHANNELS = ("标签", "反馈", "评价", "商品属性")


def count_keyword_groups(text: str) -> dict[str, int]:
    lowered = str(text)
    return {
        group: 1
        for group, kws in KEYWORD_GROUPS.items()
        if any(kw in lowered for kw in kws)
    }


def words(values):
    if (
        not isinstance(values, list)
        or not values
        or any(not isinstance(w, str) or not w.strip() for w in values)
    ):
        raise ValueError("每组词和主观标签均须使用非空字符串列表")
    return list(dict.fromkeys(word.strip() for word in values))


def configure(path, category):
    try:
        settings = json.loads(path.read_text(encoding="utf-8-sig"))[category]
        groups = settings["词组"]
        threshold = settings["预警比例"]
        subjective = words(settings["主观标签"])
    except (KeyError, TypeError, json.JSONDecodeError):
        raise ValueError("请核实词典 JSON、类目与配置字段") from None
    if type(threshold) not in (float, int) or not 0 < threshold <= 1:
        raise ValueError("预警比例须大于零且不超过一")
    if not isinstance(groups, dict) or not groups or not all(k.strip() for k in groups):
        raise ValueError("至少提供一个命名词组")
    definitions = {k: words(v) for k, v in groups.items()}
    KEYWORD_GROUPS.clear()
    KEYWORD_GROUPS.update(definitions)
    return set(subjective), threshold


def load_cases(path, shop, item, category):
    cases = {}
    with path.open(encoding="utf-8-sig", newline="") as file:
        table = csv.DictReader(file, strict=True)
        fields = table.fieldnames or []
        identity = ("店铺", "货号", "类目", "案例")
        if len(set(fields)) != len(fields) or not {*identity, *CHANNELS} <= set(fields):
            raise ValueError("检查店铺、货号、类目、案例、标签、反馈、评价、商品属性列")
        for index, row in enumerate(table, 2):
            if None in row or None in row.values():
                raise ValueError(f"第 {index} 条记录列数不符")
            keys = tuple(row[key].strip() for key in identity)
            if not all(keys):
                raise ValueError(f"第 {index} 条记录缺少身份字段")
            if keys[:3] != (shop, item, category):
                continue
            if keys[3] in cases:
                raise ValueError(f"第 {index} 条记录的案例重复，请先合并同一案例的证据")
            cases[keys[3]] = {k: row[k].strip() for k in CHANNELS}
    if not cases:
        raise ValueError("未找到该范围的记录，检查数据覆盖")
    return cases.values()


def report(cases, subjective, threshold):
    totals = Counter()
    by_group = {group: Counter() for group in KEYWORD_GROUPS}
    for row in cases:
        totals["总数"] += 1
        for channel in CHANNELS:
            if row[channel]:
                totals[channel] += 1
        generic = row["标签"] in subjective
        totals["主观"] += generic
        external = bool(row["反馈"] or row["评价"])
        if generic and external:
            totals["可交叉"] += 1
        matched = {ch: Counter(count_keyword_groups(row[ch])) for ch in CHANNELS}
        for group, counts in by_group.items():
            for ch in CHANNELS:
                counts[ch] += matched[ch][group]
            evidence = matched["反馈"][group] or matched["评价"][group]
            counts["反馈或评价"] += evidence
            counts["主观标签下命中"] += generic and evidence
            counts["双渠道印证"] += matched["反馈"][group] and matched["评价"][group]
            counts["属性同现"] += evidence and matched["商品属性"][group]
            counts["标签同现"] += evidence and matched["标签"][group]

    ratio = totals["主观"] / totals["标签"] if totals["标签"] else None
    metrics = (
        *CHANNELS,
        "反馈或评价",
        "主观标签下命中",
        "双渠道印证",
        "属性同现",
        "标签同现",
    )
    return {
        "总案例": totals["总数"],
        "有效覆盖": {ch: totals[ch] for ch in CHANNELS},
        "主观标签数": totals["主观"],
        "主观标签且有反馈或评价": totals["可交叉"],
        "主观标签占比": round(ratio, 6) if ratio is not None else None,
        "预警比例": threshold,
        "主观标签占比达到预警": ratio >= threshold if ratio is not None else None,
        "词组命中案例": {
            group: {metric: counts[metric] for metric in metrics}
            for group, counts in by_group.items()
        },
        "备注": "命中仅表示出现该词，不能判断否定、情绪或因果。无覆盖时不据零次命中下结论。",
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("cases", type=Path, help="每案例一行的本地 CSV")
    parser.add_argument(
        "--rules", type=Path, required=True, help="按类目配置词组的 JSON"
    )
    parser.add_argument("--shop", required=True, help="店铺别名")
    parser.add_argument("--item", required=True, help="完整货号")
    parser.add_argument("--category", required=True, help="类目名")
    args = parser.parse_args()
    try:
        subjective, threshold = configure(args.rules, args.category)
        cases = load_cases(args.cases, args.shop, args.item, args.category)
        result = report(cases, subjective, threshold)
    except (OSError, UnicodeError, csv.Error):
        parser.error("无法读取数据或配置，请检查格式与 UTF-8 编码")
    except ValueError as exc:
        parser.error(str(exc))
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
