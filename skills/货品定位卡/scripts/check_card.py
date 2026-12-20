"""检查单款定位卡的证据链，按状态区分可复核的观察和待验证内容。"""

import argparse
import json
from collections import Counter
from pathlib import Path


def required(row, field, where):
    value = row.get(field) if isinstance(row, dict) else None
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{where} 的 {field} 应为非空文本")
    return value.strip()


def check(card):
    name = required(card, "款名", "定位卡")
    version = required(card, "版本", "定位卡")
    evidence, entries = card.get("证据"), card.get("条目")
    if not isinstance(evidence, list) or not isinstance(entries, list):
        raise TypeError("证据和条目都应为列表")

    observations = {}
    for index, row in enumerate(evidence, 1):
        where = f"证据 {index}"
        ref = required(row, "编号", where)
        if ref in observations:
            raise ValueError(f"{where} 的编号 {ref} 重复")
        observations[ref] = (required(row, "来源", where), required(row, "观察", where))

    topics = Counter()
    statuses = Counter()
    lines = [f"{name} · {version}"]
    for index, row in enumerate(entries, 1):
        where = f"条目 {index}"
        topic = required(row, "主题", where)
        status = required(row, "状态", where)
        if status not in ("事实", "推断", "假设", "缺资料"):
            raise ValueError(f"{where} 状态只能是事实、推断、假设或缺资料")
        topics[topic] += 1
        statuses[status] += 1

        refs = row.get("引用", [])
        if not isinstance(refs, list) or any(
            not isinstance(ref, str) or ref not in observations for ref in refs
        ):
            raise ValueError(f"{where} 引用应为已有证据编号的列表")
        if len(set(refs)) != len(refs):
            raise ValueError(f"{where} 引用重复")
        if status == "缺资料":
            if row.get("结论") or refs:
                raise ValueError(f"{where} 缺资料时应留空结论和引用")
            detail = "待补 " + required(row, "待补资料", where)
        else:
            detail = required(row, "结论", where)
            if status == "事实":
                if len(refs) != 1 or detail != observations[refs[0]][1]:
                    raise ValueError(f"{where} 事实必须原样引用一条观察")
            elif status == "推断":
                if not refs:
                    raise ValueError(f"{where} 推断需要引用证据")
                detail += "。依据 " + required(row, "理由", where)
            else:
                detail += "。验证 " + required(row, "验证办法", where)

        sources = "、".join(f"{ref} {observations[ref][0]}" for ref in refs)
        lines.append(f"[{status}] {topic}  {detail}" + (f"（{sources}）" if sources else ""))

    for topic in ("核心人群", "核心场景"):
        if topics[topic] != 1:
            raise ValueError(f"{topic} 必须有且只有一条，无法判断时标为缺资料")
    for topic in ("次级人群", "次级场景"):
        if topics[topic] > 2:
            raise ValueError(f"{topic} 最多两条")
    counts = "，".join(f"{state} {statuses[state]}" for state in ("事实", "推断", "假设", "缺资料"))
    lines.append(f"结构检查通过，{counts}。仍需人工核对原始资料。")
    return "\n".join(lines)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("card", type=Path, help="UTF-8 定位卡 JSON 文件")
    args = parser.parse_args()
    try:
        print(check(json.loads(args.card.read_text(encoding="utf-8-sig"))))
    except (OSError, TypeError, ValueError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
