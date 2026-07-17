#!/usr/bin/env python3
"""日报编排器：协调「下载本地 → 同步飞书」的多步流水线。

这是 daily_stats 编排框架的精简开源版，保留核心模式：
1. **阶段编排**：把复杂流程拆成独立阶段（download-local / sync-feishu），每步可单独跑。
2. **幂等跳过**：用 state_ledger 记录已完成步骤，重跑时自动跳过。
3. **dry-run 优先**：整个流水线默认 dry-run，``--apply`` 才真写飞书。

与原生产版（数千行，含京东/得物/淘宝 9 张表的专属下载命令）的区别：
- 本版只保留编排骨架，平台下载命令由用户在 ``config/steps.yaml`` 自行配置。
- 去掉了业务专属的 modules.yaml、Gmail 邮件源、京准通等耦合。

用法：
    python run_daily.py --date 2026-07-17 --dry-run           # 全流程 dry-run
    python run_daily.py --date 2026-07-17 --apply             # 全流程真写
    python run_daily.py --date 2026-07-17 --run-stage sync    # 只跑同步阶段
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from datetime import datetime
from pathlib import Path
from typing import Any

_SCRIPT_DIR = Path(__file__).resolve().parent
_WORKFLOW_DIR = _SCRIPT_DIR.parent
STATE_FILE = _WORKFLOW_DIR / "state" / "ledger.json"


def load_ledger() -> dict[str, Any]:
    if STATE_FILE.exists():
        return json.loads(STATE_FILE.read_text(encoding="utf-8"))
    return {}


def save_ledger(ledger: dict[str, Any]) -> None:
    STATE_FILE.parent.mkdir(parents=True, exist_ok=True)
    tmp = STATE_FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps(ledger, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(STATE_FILE)


def stage_done_key(date: str, stage: str) -> str:
    return f"{date}::{stage}"


def is_done(ledger: dict[str, Any], date: str, stage: str) -> bool:
    return ledger.get(stage_done_key(date, stage), {}).get("status") == "done"


def mark_done(ledger: dict[str, Any], date: str, stage: str, result: dict[str, Any]) -> None:
    ledger[stage_done_key(date, stage)] = {
        "status": "done",
        "finished_at": datetime.now().isoformat(timespec="seconds"),
        "result": result,
    }
    save_ledger(ledger)


def run_download_local(date: str, *, dry_run: bool, steps_yaml: Path) -> dict[str, Any]:
    """阶段 1：下载本地。

    按 steps.yaml 配置依次跑用户自定义的下载命令（如调平台脚本把数据落到本地 DuckDB）。
    开源版不内置任何平台命令——用户在 steps.yaml 的 download_local 列表里填自己的命令。
    """
    if not steps_yaml.exists():
        print("[download-local] 无 steps.yaml，跳过下载阶段（请自行准备本地数据）")
        return {"status": "skipped", "reason": "no steps.yaml"}
    import yaml

    steps = yaml.safe_load(steps_yaml.read_text(encoding="utf-8")).get("download_local", [])
    if not steps:
        print("[download-local] steps.yaml 无 download_local 配置，跳过")
        return {"status": "skipped"}
    results = []
    for step in steps:
        name = step.get("name", step["command"])
        cmd = step["command"].replace("{date}", date)
        if dry_run:
            print(f"  [dry-run] {name}: {cmd}")
            results.append({"name": name, "status": "dry_run"})
            continue
        print(f"  [run] {name}: {cmd}")
        completed = subprocess.run(cmd, shell=True, capture_output=True, text=True)
        ok = completed.returncode == 0
        results.append({"name": name, "status": "ok" if ok else "fail",
                        "returncode": completed.returncode})
        if not ok:
            print(f"    ❌ 失败：{completed.stderr[:200]}")
            return {"status": "fail", "step": name, "results": results}
    return {"status": "done", "results": results}


def run_sync_feishu(date: str, *, dry_run: bool, config: Path) -> dict[str, Any]:
    """阶段 2：同步飞书电子表格长期库（调 sync_to_feishu_sheets.py）。"""
    cmd = [sys.executable, str(_SCRIPT_DIR / "sync_to_feishu_sheets.py"),
           "--date", date, "--config", str(config)]
    if not dry_run:
        cmd.append("--apply")
    label = "dry-run" if dry_run else "apply"
    print(f"  [{label}] {' '.join(cmd)}")
    completed = subprocess.run(cmd, capture_output=True, text=True)
    print(completed.stdout)
    if completed.returncode != 0:
        print(f"    ❌ 同步失败：{completed.stderr[:300]}")
    return {"status": "done" if completed.returncode == 0 else "fail", "label": label}


def main() -> int:
    parser = argparse.ArgumentParser(description="日报编排器：下载本地 → 同步飞书（默认 dry-run）")
    parser.add_argument("--date", required=True, help="业务日期 YYYY-MM-DD")
    parser.add_argument("--apply", action="store_true", help="全流程真实写入（默认 dry-run）")
    parser.add_argument("--dry-run", action="store_true", help="显式 dry-run（与 --apply 互斥）")
    parser.add_argument("--run-stage", choices=["download", "sync", "all"], default="all",
                        help="只跑指定阶段（默认 all）")
    parser.add_argument("--config", default=str(_WORKFLOW_DIR / "config" / "tables.yaml"))
    parser.add_argument("--steps", default=str(_WORKFLOW_DIR / "config" / "steps.yaml"),
                        help="下载阶段命令配置（开源版由用户自定义）")
    parser.add_argument("--reset", action="store_true", help="忽略 state_ledger，强制重跑")
    args = parser.parse_args()

    if args.apply and args.dry_run:
        parser.error("--apply 与 --dry-run 不能同时使用")
    dry_run = not args.apply
    ledger = load_ledger()
    print(f"日报编排 date={args.date} dry_run={dry_run} stage={args.run_stage}")

    if args.run_stage in ("download", "all"):
        key = stage_done_key(args.date, "download")
        if not args.reset and is_done(ledger, args.date, "download"):
            print(f"[download] 已完成（{ledger[key]['finished_at']}），跳过。--reset 可强制重跑")
        else:
            result = run_download_local(args.date, dry_run=dry_run, steps_yaml=Path(args.steps))
            if result["status"] == "done":
                mark_done(ledger, args.date, "download", result)
            elif result["status"] == "fail":
                return 1

    if args.run_stage in ("sync", "all"):
        key = stage_done_key(args.date, "sync")
        if not args.reset and is_done(ledger, args.date, "sync"):
            print(f"[sync] 已完成（{ledger[key]['finished_at']}），跳过。--reset 可强制重跑")
        else:
            result = run_sync_feishu(args.date, dry_run=dry_run, config=Path(args.config))
            if result["status"] == "done":
                mark_done(ledger, args.date, "sync", result)
            else:
                return 1

    print("编排完成。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
