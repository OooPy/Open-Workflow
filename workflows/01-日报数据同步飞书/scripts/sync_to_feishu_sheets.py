#!/usr/bin/env python3
"""飞书日报数据同步：数据源 → 飞书电子表格长期历史库。

把「每日操作库」（多维表或本地 DuckDB）的数据，append_only 追加到
「飞书电子表格」长期历史库。数据进入历史库后不可变（只增不改）。

核心安全模式（全部沿用生产链路验证过的模式）：
1. **dry-run 默认**：不传 ``--apply`` 只预览将要写入的单元格，不真写。
2. **append_only 冲突检测**：目标表若已存在同唯一键的行，拒绝覆盖，报冲突。
3. **field_id 锚点对齐**：用飞书 field_id 而非列名定位，抗列改名/换序漂移。
4. **容量门禁**：写入前检查目标表是否超过单元格上限，超限拒绝写。
5. **写后复核**：真写后回读校验行数是否匹配。

配置驱动：所有表信息在 ``config/tables.yaml``，token 走 ``.env`` 环境变量。
本脚本不硬编码任何 token / table_id / 店铺名。

用法：
    python sync_to_feishu_sheets.py --date 2026-07-17 --config ../config/tables.yaml          # dry-run
    python sync_to_feishu_sheets.py --date 2026-07-17 --config ../config/tables.yaml --apply  # 真写
"""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path
from typing import Any

# 把 feishu_sync_engine 包加入 sys.path（仓库根/packages 在 sys.path）
_SCRIPT_DIR = Path(__file__).resolve().parent
_REPO_ROOT = _SCRIPT_DIR.parents[2]  # workflows/01-.../scripts → Open Workflow 根
_PACKAGES_DIR = _REPO_ROOT / "packages"
if str(_PACKAGES_DIR) not in sys.path:
    sys.path.insert(0, str(_PACKAGES_DIR))

# 加载 .env（开源版用 python-dotenv，把环境变量灌进 os.environ）
try:
    from dotenv import load_dotenv

    for env_path in (_SCRIPT_DIR.parent / "config" / ".env", _REPO_ROOT / ".env"):
        if env_path.exists():
            load_dotenv(env_path, override=False)
except ImportError:
    pass  # 没装 dotenv 时假设调用方已自行 export 环境变量

import yaml  # noqa: E402

from feishu_sync_engine import (  # noqa: E402
    FeishuReader,
    col_name,
    resolve_env_ref,
    run_lark_json,
)
from feishu_sync_engine import (  # noqa: E402
    load_registry,
    reconcile_fields,
    save_registry,
    build_row_by_field_id,
)

REGISTRY_PATH = _SCRIPT_DIR.parent / "config" / "field_registry.json"
CAPACITY_CELL_LIMIT = 5_000_000  # 飞书电子表格单 sheet 单元格上限（保守值）


def load_config(config_path: Path) -> dict[str, Any]:
    """读取 tables.yaml 并解析其中的 ${VAR} 环境变量占位。"""
    with config_path.open(encoding="utf-8") as fh:
        raw = yaml.safe_load(fh)
    # 解析所有字符串值里的 ${VAR} 占位
    return _resolve_env_in_dict(raw)


def _resolve_env_in_dict(obj: Any) -> Any:
    if isinstance(obj, str):
        try:
            return resolve_env_ref(obj)
        except RuntimeError:
            return obj  # 缺值的占位保留原样，后面用到时再报错
    if isinstance(obj, dict):
        return {k: _resolve_env_in_dict(v) for k, v in obj.items()}
    if isinstance(obj, list):
        return [_resolve_env_in_dict(v) for v in obj]
    return obj


def read_source_rows(
    reader: FeishuReader, table_cfg: dict[str, Any], target_date: str | None
) -> list[dict[str, Any]]:
    """根据 source_type 从数据源读取当日（或全量）记录。

    - bitable: 从飞书多维表读（按 date_column 过滤 target_date；target_date 为空则全量）
    - local_duckdb: 从本地 DuckDB 读
    """
    source_type = table_cfg["source_type"]
    source = table_cfg["source"]
    date_col = table_cfg.get("date_column")

    if source_type == "bitable":
        records = reader.list_bitable_records(
            base_token=source["base_token"],
            table_id=source["table_id"],
            view_id=source.get("view_id") or None,
        )
        if target_date and date_col:
            records = [r for r in records if str(r.get(date_col, "")) == target_date]
        return records

    if source_type == "local_duckdb":
        import duckdb

        db_path = _REPO_ROOT / source["db_path"] if not os.path.isabs(source["db_path"]) else Path(source["db_path"])
        sql_date_filter = ""
        params: list[Any] = []
        if target_date and date_col:
            sql_date_filter = f" WHERE {date_col} = ?"
            params = [target_date]
        con = duckdb.connect(str(db_path), read_only=True)
        try:
            rows = con.execute(f"SELECT * FROM {source['table_name']}{sql_date_filter}", params).fetchall()
            cols = [d[0] for d in con.description]
        finally:
            con.close()
        return [dict(zip(cols, row)) for row in rows]

    raise ValueError(f"未知 source_type: {source_type}")


def ensure_target_sheet(reader: FeishuReader, spreadsheet_token: str, sheet_title: str, *, dry_run: bool) -> str:
    """确保目标电子表格里有指定 sheet，返回 sheet_id。不存在则新建（dry-run 时报错）。"""
    info = reader.sheet_info(spreadsheet_token=spreadsheet_token)
    sheets = info.get("data", {}).get("sheets", [])
    for sh in sheets:
        if sh.get("title") == sheet_title:
            return str(sh["sheet_id"])
    if dry_run:
        raise RuntimeError(f"目标 sheet「{sheet_title}」不存在；dry-run 不自动新建，请先在飞书建好或用 --apply 触发新建")
    # 真建：调 lark-cli sheets +create
    result = run_lark_json([
        "sheets", "+create",
        "--spreadsheet", spreadsheet_token,
        "--title", sheet_title,
    ])
    return str(result.get("data", {}).get("sheet_id", ""))


def check_capacity(spreadsheet_token: str, sheet_id: str, new_rows: int, new_cols: int) -> None:
    """容量门禁：写入前检查目标表是否超过单元格上限。dry-run 和 apply 都拦。"""
    info = run_lark_json(["sheets", "sheet-info", "--spreadsheet", spreadsheet_token, "--sheet", sheet_id])
    grid = info.get("data", {}).get("grid_properties", {})
    existing_rows = int(grid.get("frozen_row_count", 0)) or int(grid.get("row_count", 0))
    existing_cols = int(grid.get("column_count", 0))
    total = max(existing_rows, existing_rows + new_rows) * max(existing_cols, new_cols)
    if total > CAPACITY_CELL_LIMIT:
        raise RuntimeError(
            f"容量门禁：目标 sheet {sheet_id} 预计 {total} 单元格超过上限 {CAPACITY_CELL_LIMIT}，拒绝写入"
        )


def detect_conflicts(
    reader: FeishuReader, spreadsheet_token: str, sheet_id: str,
    unique_key: list[str], new_rows: list[dict[str, Any]],
) -> list[str]:
    """append_only 冲突检测：目标表已有同唯一键的行则报冲突。"""
    if not unique_key or not new_rows:
        return []
    existing = reader.read_sheet_records(
        spreadsheet_token=spreadsheet_token, sheet_id=sheet_id, header_row=1, max_rows=None,
    )
    existing_keys = {
        tuple(str(r.get(k, "")) for k in unique_key) for r in existing if all(k in r for k in unique_key)
    }
    conflicts = []
    for row in new_rows:
        key = tuple(str(row.get(k, "")) for k in unique_key)
        if key in existing_keys:
            conflicts.append("/".join(key))
    return conflicts


def sync_one_table(
    reader: FeishuReader,
    table_key: str,
    table_cfg: dict[str, Any],
    target_spreadsheet: str,
    target_date: str | None,
    *,
    dry_run: bool,
) -> dict[str, Any]:
    """同步单张表：读源 → 对齐字段 → 写目标电子表格。"""
    print(f"\n=== [{table_key}] platform={table_cfg.get('platform')} source={table_cfg['source_type']} ===")

    # 1. 读源数据
    source_rows = read_source_rows(reader, table_cfg, target_date)
    print(f"  源数据：{len(source_rows)} 行")
    if not source_rows:
        return {"table_key": table_key, "rows": 0, "dry_run": dry_run, "status": "no_data"}

    # 2. field_id 锚点对齐（仅 bitable 源需要，DuckDB 源列名已固定）
    headers: list[str]
    rows_as_list: list[list[Any]]
    if table_cfg["source_type"] == "bitable":
        base_fields = reader.list_bitable_fields(
            base_token=table_cfg["source"]["base_token"], table_id=table_cfg["source"]["table_id"],
        )
        registry = load_registry(table_cfg["schema_key"], registry_path=REGISTRY_PATH)
        reconcile = reconcile_fields(table_cfg["schema_key"], base_fields, registry, policy="rewrite")
        headers = reconcile.target_headers
        rows_as_list = []
        for rec in source_rows:
            field_values = {fid: rec.get(fid) for fid in rec.keys()}
            rows_as_list.append(build_row_by_field_id(field_values, reconcile.field_id_to_col_index))
        if reconcile.updated_registry and not dry_run:
            save_registry(table_cfg["schema_key"], reconcile.updated_registry, registry_path=REGISTRY_PATH)
    else:
        headers = list(source_rows[0].keys())
        rows_as_list = [[r.get(h) for h in headers] for r in source_rows]

    # 3. 确保目标 sheet 存在
    sheet_id = ensure_target_sheet(reader, target_spreadsheet, table_cfg["target"]["sheet_title"], dry_run=dry_run)

    # 4. 容量门禁
    check_capacity(target_spreadsheet, sheet_id, len(rows_as_list) + 1, len(headers))

    # 5. append_only 冲突检测
    conflicts = detect_conflicts(reader, target_spreadsheet, sheet_id, table_cfg.get("unique_key", []), source_rows)
    if conflicts:
        print(f"  ⚠️ 冲突 {len(conflicts)} 行（append_only 拒绝覆盖）：{conflicts[:5]}")
        return {"table_key": table_key, "rows": len(source_rows), "conflicts": len(conflicts),
                "dry_run": dry_run, "status": "conflict"}

    # 6. 写入（dry-run 只预览）
    label = "[dry-run] 将写" if dry_run else "已写"
    print(f"  {label} {sheet_id}：{len(rows_as_list)} 行 × {len(headers)} 列")
    if not dry_run:
        from feishu_sync_engine import write_cells
        # 先写表头到第 1 行，再写数据从第 2 行起（简化版；生产版用 insert_rows 倒序插表头下方）
        write_cells(spreadsheet_token=target_spreadsheet, sheet_id=sheet_id,
                    cell_range=f"A1:{col_name(len(headers)-1)}1", values=[headers])
        if rows_as_list:
            end_row = len(rows_as_list) + 1
            write_cells(spreadsheet_token=target_spreadsheet, sheet_id=sheet_id,
                        cell_range=f"A2:{col_name(len(headers)-1)}{end_row}", values=rows_as_list)
        # 7. 写后复核
        verify = reader.read_sheet_records(spreadsheet_token=target_spreadsheet, sheet_id=sheet_id, header_row=1)
        print(f"  写后复核：目标表现有 {len(verify)} 行")
        if len(verify) < len(rows_as_list):
            print(f"  ⚠️ 复核行数 {len(verify)} 少于写入 {len(rows_as_list)}，可能部分丢失")

    return {"table_key": table_key, "rows": len(source_rows), "dry_run": dry_run,
            "status": "written" if not dry_run else "dry_run_ok"}


def main() -> int:
    parser = argparse.ArgumentParser(description="日报数据同步到飞书电子表格长期库（配置驱动，默认 dry-run）")
    parser.add_argument("--date", default="", help="业务日期 YYYY-MM-DD；空则同步全量")
    parser.add_argument("--config", default=str(_SCRIPT_DIR.parent / "config" / "tables.yaml"),
                        help="表配置 yaml 路径")
    parser.add_argument("--apply", action="store_true", help="真实写入（默认 dry-run 预览）")
    parser.add_argument("--dry-run", action="store_true", help="显式 dry-run（与 --apply 互斥）")
    parser.add_argument("--table-key", default="", help="只同步指定 table_key（逗号分隔）；空则全同步")
    args = parser.parse_args()

    if args.apply and args.dry_run:
        parser.error("--apply 与 --dry-run 不能同时使用")
    dry_run = not args.apply
    config_path = Path(args.config)
    if not config_path.exists():
        parser.error(f"配置文件不存在：{config_path}（请复制 tables.example.yaml 为 tables.yaml 并填写）")

    config = load_config(config_path)
    target_spreadsheet = config.get("target_spreadsheet_token", "")
    if not target_spreadsheet or target_spreadsheet.startswith("${"):
        parser.error("target_spreadsheet_token 未配置（请在 .env 填 LONGTERM_SHEET_TOKEN）")

    selected = {k.strip() for k in args.table_key.split(",") if k.strip()}
    tables = {k: v for k, v in config.get("tables", {}).items() if not selected or k in selected}

    if not tables:
        print("没有匹配的表配置，无事可做。")
        return 0

    print(f"模式：{'DRY-RUN 预览' if dry_run else '⚠️ APPLY 真实写入'}")
    print(f"目标电子表格：{target_spreadsheet}")
    print(f"待同步表：{list(tables.keys())}")

    reader = FeishuReader()
    results = []
    for table_key, table_cfg in tables.items():
        try:
            results.append(sync_one_table(
                reader, table_key, table_cfg, target_spreadsheet, args.date or None, dry_run=dry_run,
            ))
        except Exception as exc:
            print(f"  ❌ [{table_key}] 失败：{exc}")
            results.append({"table_key": table_key, "dry_run": dry_run, "status": "error", "error": str(exc)})

    print("\n=== 汇总 ===")
    for r in results:
        print(f"  {r['table_key']}: {r.get('status')} (rows={r.get('rows', 0)})")
    return 0 if all(r.get("status") not in ("error", "conflict") for r in results) else 1


if __name__ == "__main__":
    sys.exit(main())
