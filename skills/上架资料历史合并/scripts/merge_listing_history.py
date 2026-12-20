#!/usr/bin/env python3
"""CLI for formula-free dated-listing-to-history workbook merges."""

from __future__ import annotations

import argparse
import json
import sys
from importlib import import_module
from pathlib import Path

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

_core = import_module("history_merge_core")
MergeValidationError = _core.MergeValidationError
apply_plan = _core.apply_plan
create_plan = _core.create_plan


def _write_json(path: Path, payload: dict[str, object]) -> None:
    if path.suffix.lower() != ".json" or path.exists():
        raise MergeValidationError("请指定尚不存在的 .json 计划文件")
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("x", encoding="utf-8") as handle:
        json.dump(payload, handle, ensure_ascii=False, indent=2)


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    plan = commands.add_parser("plan", help="只读生成合并预览")
    plan.add_argument("--target", required=True, help="全历史 .xlsx")
    plan.add_argument("--source", action="append", required=True, help="带日期源表；按传入顺序追加")
    plan.add_argument("--target-sheet", default="历史", help="全历史工作表名称")
    plan.add_argument("--source-sheet", default="批次", help="带日期源表工作表名称")
    plan.add_argument("--target-table", default="HistoryData", help="全历史表名")
    plan.add_argument("--source-table", default="ListingData", help="带日期源表名")
    plan.add_argument("--plan", required=True, help="输出计划 JSON")
    apply = commands.add_parser("apply", help="按未漂移计划执行合并")
    apply.add_argument("--plan", required=True, help="plan 命令生成的 JSON")
    apply.add_argument(
        "--confirm-merge", action="store_true", help="确认按预览内容追加，必填"
    )
    apply.add_argument("--allow-existing-rows", action="store_true", help="明确允许追加完整重复行")
    apply.add_argument("--backup-dir", help="写入前备份目录；默认是全历史同级的备份目录")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    try:
        if args.command == "plan":
            payload = create_plan(
                target_path=args.target,
                source_paths=args.source,
                target_sheet=args.target_sheet,
                source_sheet=args.source_sheet,
                target_table=args.target_table,
                source_table=args.source_table,
            )
            _write_json(Path(args.plan), payload)
        else:
            payload = apply_plan(
                args.plan,
                confirm_merge=args.confirm_merge,
                allow_existing_rows=args.allow_existing_rows,
                backup_dir=args.backup_dir,
            )
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    except (MergeValidationError, OSError, ValueError, KeyError) as exc:
        print(
            json.dumps({"status": "blocked", "reason": str(exc)}, ensure_ascii=False),
            file=sys.stderr,
        )
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
