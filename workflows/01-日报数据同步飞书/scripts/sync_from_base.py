#!/usr/bin/env python3
"""飞书多维表 → 多维表 append_only 同步（源表增量 → 目标表追加）。

适用场景：源表是「当日操作库」（运营每天往里写），目标表是「全量历史库」
（只增不改，按时间倒序把新数据插到表头下方）。两个表都是飞书多维表格（Bitable）。

与 ``sync_to_feishu_sheets.py`` 的区别：
- 本脚本：多维表 → 多维表（两端都是 Bitable，append_only，新数据插表头下）
- sync_to_feishu_sheets.py：多维表/本地库 → 电子表格（Sheets）

核心安全模式（同主脚本）：
1. dry-run 默认（``--apply`` 才真写）
2. append_only：同唯一键记录已存在则跳过，不覆盖
3. field_id 锚点对齐（源表字段改名/换序不影响写入）

配置复用 ``config/tables.yaml``，``source_type: base_to_base`` 的表走本脚本。

用法：
    python sync_from_base.py --config ../config/tables.yaml          # dry-run
    python sync_from_base.py --config ../config/tables.yaml --apply  # 真写
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path
from typing import Any

_SCRIPT_DIR = Path(__file__).resolve().parent
_REPO_ROOT = _SCRIPT_DIR.parents[2]
_PACKAGES_DIR = _REPO_ROOT / "packages"
if str(_PACKAGES_DIR) not in sys.path:
    sys.path.insert(0, str(_PACKAGES_DIR))

try:
    from dotenv import load_dotenv

    for env_path in (_SCRIPT_DIR.parent / "config" / ".env", _REPO_ROOT / ".env"):
        if env_path.exists():
            load_dotenv(env_path, override=False)
except ImportError:
    pass

import yaml  # noqa: E402

from feishu_sync_engine import FeishuReader, run_lark_json  # noqa: E402

REGISTRY_PATH = _SCRIPT_DIR.parent / "config" / "field_registry.json"


def load_config(config_path: Path) -> dict[str, Any]:
    with config_path.open(encoding="utf-8") as fh:
        raw = yaml.safe_load(fh)
    return _resolve_env_in_dict(raw)


def _resolve_env_in_dict(obj: Any) -> Any:
    from feishu_sync_engine import resolve_env_ref

    if isinstance(obj, str):
        try:
            return resolve_env_ref(obj)
        except RuntimeError:
            return obj
    if isinstance(obj, dict):
        return {k: _resolve_env_in_dict(v) for k, v in obj.items()}
    if isinstance(obj, list):
        return [_resolve_env_in_dict(v) for v in obj]
    return obj


def read_source_records(reader: FeishuReader, source: dict[str, Any]) -> list[dict[str, Any]]:
    """从源多维表读全量记录（按源表字段 field_id 组织）。"""
    return reader.list_bitable_records(
        base_token=source["base_token"],
        table_id=source["table_id"],
        view_id=source.get("view_id") or None,
    )


def read_existing_keys(
    reader: FeishuReader, target: dict[str, Any], unique_key: list[str],
) -> set[tuple[str, ...]]:
    """读目标表已有记录的唯一键集合，用于 append_only 跳过判断。"""
    if not unique_key:
        return set()
    existing = reader.list_bitable_records(
        base_token=target["base_token"], table_id=target["table_id"],
    )
    keys: set[tuple[str, ...]] = set()
    for rec in existing:
        key = tuple(str(rec.get(k, "")) for k in unique_key)
        if any(k for k in key):
            keys.add(key)
    return keys


def batch_create_records(
    target: dict[str, Any], records: list[dict[str, Any]], *, apply: bool,
) -> int:
    """批量创建记录到目标多维表（lark-cli base +record-batch-create）。

    返回成功创建的条数。apply=False 时只打印不写。
    """
    if not records:
        return 0
    label = "[dry-run] 将创建" if not apply else "已创建"
    print(f"  {label} {len(records)} 条到目标表 {target['table_id']}")
    if not apply:
        return 0
    # lark-cli base +record-batch-create，payload 由调用方组织
    import json
    fields_payload = [{"fields": rec} for rec in records]
    tmp = _SCRIPT_DIR / ".batch_create_payload.json"
    tmp.write_text(json.dumps(fields_payload, ensure_ascii=False), encoding="utf-8")
    try:
        result = run_lark_json([
            "base", "+record-batch-create",
            "--app", target["base_token"],
            "--table", target["table_id"],
            "--data", f"@{tmp.name}",
        ])
    finally:
        tmp.unlink(missing_ok=True)
    return len(result.get("data", {}).get("records", []))


def sync_one(
    reader: FeishuReader, table_key: str, table_cfg: dict[str, Any], *, apply: bool,
) -> dict[str, Any]:
    """同步单张表：读源 → 去重 → 批量创建到目标。"""
    print(f"\n=== [{table_key}] base_to_base ===")
    source, target = table_cfg["source"], table_cfg["target"]
    unique_key = table_cfg.get("unique_key", [])

    # 1. 读源记录
    source_records = read_source_records(reader, source)
    print(f"  源记录：{len(source_records)} 条")

    # 2. 读目标已有键，去重（append_only）
    existing_keys = read_existing_keys(reader, target, unique_key)
    new_records: list[dict[str, Any]] = []
    skipped = 0
    for rec in source_records:
        key = tuple(str(rec.get(k, "")) for k in unique_key) if unique_key else ()
        if unique_key and key in existing_keys:
            skipped += 1
            continue
        new_records.append(rec)
    print(f"  去重后新增：{len(new_records)} 条（跳过已存在 {skipped} 条）")
    if not new_records:
        return {"table_key": table_key, "new": 0, "skipped": skipped, "status": "up_to_date"}

    # 3. 批量创建
    created = batch_create_records(target, new_records, apply=apply)
    return {"table_key": table_key, "new": len(new_records), "created": created,
            "skipped": skipped, "status": "written" if apply else "dry_run_ok"}


def main() -> int:
    parser = argparse.ArgumentParser(description="多维表 → 多维表 append_only 同步（默认 dry-run）")
    parser.add_argument("--config", default=str(_SCRIPT_DIR.parent / "config" / "tables.yaml"))
    parser.add_argument("--apply", action="store_true", help="真实写入（默认 dry-run）")
    parser.add_argument("--dry-run", action="store_true", help="显式 dry-run（与 --apply 互斥）")
    parser.add_argument("--table-key", default="", help="只同步指定 table_key（逗号分隔）")
    args = parser.parse_args()

    if args.apply and args.dry_run:
        parser.error("--apply 与 --dry-run 不能同时使用")
    apply = args.apply
    config_path = Path(args.config)
    if not config_path.exists():
        parser.error(f"配置不存在：{config_path}（请复制 tables.example.yaml 为 tables.yaml）")

    config = load_config(config_path)
    selected = {k.strip() for k in args.table_key.split(",") if k.strip()}
    tables = {k: v for k, v in config.get("tables", {}).items()
              if v.get("source_type") == "base_to_base" and (not selected or k in selected)}

    if not tables:
        print("没有 source_type=base_to_base 的表配置，无事可做。")
        print("提示：本脚本只处理 base_to_base 模式；bitable/local_duckdb→sheets 请用 sync_to_feishu_sheets.py")
        return 0

    print(f"模式：{'DRY-RUN' if not apply else '⚠️ APPLY 真写'}")
    reader = FeishuReader()
    results = []
    for table_key, table_cfg in tables.items():
        try:
            results.append(sync_one(reader, table_key, table_cfg, apply=apply))
        except Exception as exc:
            print(f"  ❌ [{table_key}] 失败：{exc}")
            results.append({"table_key": table_key, "status": "error", "error": str(exc)})

    print("\n=== 汇总 ===")
    for r in results:
        print(f"  {r['table_key']}: {r.get('status')} (new={r.get('new', 0)})")
    return 0 if all(r.get("status") != "error" for r in results) else 1


if __name__ == "__main__":
    sys.exit(main())
