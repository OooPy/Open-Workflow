"""离线生成成片时间轴和拍摄顺序，核算固定机位拍摄用时。"""

import argparse
import json
from pathlib import Path


def text(row, field, where):
    value = row.get(field) if isinstance(row, dict) else None
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{where} 的 {field} 应为非空文本")
    return value.strip()


def number(row, field, where, minimum=0):
    value = row.get(field)
    if isinstance(value, bool) or not isinstance(value, int) or value < minimum:
        raise ValueError(f"{where} 的 {field} 应为不小于 {minimum} 的整数")
    return value


def rows(plan, field):
    values = plan.get(field)
    if not isinstance(values, list) or not values:
        raise ValueError(f"{field} 至少需要一项")
    return values


def seconds(milliseconds):
    whole, part = divmod(milliseconds, 1000)
    return f"{whole}.{part:03d}".rstrip("0").rstrip(".") + " 秒"


def schedule(plan):
    title = text(plan, "片名", "计划")
    message = text(plan, "表达", "计划")
    mode = text(plan, "声音状态", "计划")
    if mode not in ("预估", "已复听"):
        raise ValueError("声音状态只接受预估或已复听")
    source = text(plan, "音源片段", "计划")
    target = number(plan, "目标毫秒", "计划", 1)
    budget = number(plan, "现场预算秒", "计划", 1) * 1000
    trial = text(plan, "试拍镜号", "计划")
    setups = {}
    for setup in rows(plan, "机位"):
        name = text(setup, "名称", "机位")
        if name in setups:
            raise ValueError(f"重复机位 {name}")
        setups[name] = (number(setup, "布置秒", name), text(setup, "构图与光线", name))

    timeline = [f"{title} · {message}", f"声音（{mode}）{source}", "成片顺序"]
    groups = {}
    seen = set()
    elapsed = 0
    on_site = 0
    for shot in rows(plan, "分镜"):
        code = text(shot, "镜号", "分镜")
        if code in seen:
            raise ValueError(f"重复镜号 {code}")
        seen.add(code)
        name = text(shot, "机位", code)
        if name not in setups:
            raise ValueError(f"{code} 的机位 {name} 未登记")
        duration = number(shot, "成片毫秒", code, 1)
        takes = number(shot, "拍摄条数", code, 1)
        head = number(shot, "前留秒", code)
        tail = number(shot, "后留秒", code)
        review = number(shot, "复位与回看秒", code)
        purpose = text(shot, "用意", code)
        action = text(shot, "动作起止", code)
        scale = text(shot, "景别", code)
        sound = text(shot, "声音提示", code)
        check = text(shot, "验收", code)
        fallback = text(shot, "备选", code)
        timeline.append(f"{seconds(elapsed)} → {seconds(elapsed + duration)}  {code}  {purpose} / {sound}")
        elapsed += duration

        per_take = duration + (head + tail) * 1000
        on_site += per_take * takes + review * 1000
        groups.setdefault(name, {})[code] = (
            f"{scale}  {action}，每条 {seconds(per_take)} × {takes}，前留 {head} 秒，后留 {tail} 秒"
            f"\n    验收 {check}。备选 {fallback}。"
        )

    if trial not in seen:
        raise ValueError("试拍镜号未出现在分镜中")
    if elapsed != target:
        raise ValueError(f"成片合计 {elapsed} 毫秒，与目标 {target} 毫秒不符")
    timeline.append(f"成片共 {seconds(elapsed)}，现场先试拍 {trial}")
    for name, shots in sorted(groups.items(), key=lambda item: trial not in item[1]):
        setup_seconds, framing = setups[name]
        on_site += setup_seconds * 1000
        timeline.append(f"{name}（布置 {setup_seconds} 秒）{framing}")
        for code in sorted(shots, key=lambda item: item != trial):
            timeline.append(f"  {code}  {shots[code]}")
    timeline.append(f"现场预计 {seconds(on_site)}，预算 {seconds(budget)}")
    return "\n".join(timeline), max(0, on_site - budget)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("plan", type=Path, help="UTF-8 分镜 JSON 文件")
    args = parser.parse_args()
    try:
        report, overrun = schedule(json.loads(args.plan.read_text(encoding="utf-8-sig")))
    except (OSError, ValueError) as exc:
        parser.error(str(exc))
    print(report)
    if overrun:
        parser.exit(1, f"现场超预算 {seconds(overrun)}，请调整拍法或拍摄条数。\n")


if __name__ == "__main__":
    main()
