"""Preview list membership changes without updating any remote list."""

import argparse
import json
import re
from pathlib import Path


def sku_ids(text: str, *, label: str = "名单") -> list[str]:
    values = [value for value in re.split("[,，\\s]+", text.strip()) if value]
    if not values or any(re.fullmatch("[0-9]+", value) is None for value in values):
        raise ValueError(f"{label}需为非空的纯数字 SKU 文本，以逗号或空白分隔")
    return list(dict.fromkeys(values))


def build_plan(
    before_text: str | None, incoming_text: str, mode: str
) -> dict[str, object]:
    if mode not in {"append", "replace"}:
        raise ValueError("模式须明确为追加（append）或全量覆盖（replace）")
    before = sku_ids(before_text, label="原名单快照") if before_text is not None else []
    incoming = sku_ids(incoming_text, label="本次名单")
    save_ids = (
        list(dict.fromkeys(before + incoming)) if mode == "append" else incoming.copy()
    )
    before_set, save_set = (set(before), set(save_ids))
    added = [sku for sku in save_ids if sku not in before_set]
    removed = [sku for sku in before if sku not in save_set]
    retained = [sku for sku in save_ids if sku in before_set]
    return {
        "mode": mode,
        "before_ids": before,
        "incoming_ids": incoming,
        "save_ids": save_ids,
        "save_text": ",".join(save_ids),
        "added": added,
        "removed": removed,
        "retained": retained,
        "counts": {
            "before": len(before),
            "incoming": len(incoming),
            "save": len(save_ids),
            "added": len(added),
            "removed": len(removed),
            "retained": len(retained),
        },
        "save_required": bool(added or removed),
    }


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="逐项比较两份数字 SKU 名单。在本机输出 JSON。"
    )
    original = parser.add_mutually_exclusive_group(required=True)
    original.add_argument("--before", type=Path, help="当前名单，UTF-8 纯文本")
    original.add_argument("--empty", action="store_true", help="已核实当前名单为空")
    parser.add_argument(
        "--incoming", required=True, type=Path, help="新名单，UTF-8 纯文本"
    )
    parser.add_argument("--mode", required=True, choices=["append", "replace"])
    args = parser.parse_args(argv)
    try:
        prior = None if args.empty else args.before.read_text(encoding="utf-8-sig")
        incoming = args.incoming.read_text(encoding="utf-8-sig")
        plan = build_plan(prior, incoming, args.mode)
        for label, raw in [("before", prior or ""), ("incoming", incoming)]:
            entries = re.findall(r"[^,，\s]+", raw)
            plan[label + "_duplicates"] = len(entries) - plan["counts"][label]
    except (ValueError, OSError) as err:
        parser.error(str(err))
    print(json.dumps(plan, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
