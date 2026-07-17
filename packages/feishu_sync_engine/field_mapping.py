"""field_id 锚点字段映射模块。

把长期库同步链路的字段对齐锚点从「字段中文名」改为稳定的飞书 ``field_id``，
解决多维表格改名/换序/增删字段导致的同义列裂列、行错列、静默丢列。

口径：电子表格列顺序由注册表锚定（不跟随多维表格视图顺序）；
列名跟随刷成多维表格最新名（policy="rewrite"）。

本模块只做纯函数，不直接调飞书 API：``base_fields``（多维表格当前字段）
由调用方（同步脚本）传入，便于单测。飞书读写留在各同步脚本，复用其既有 CLI 封装。

注册表 JSON 结构（``field_registry.json``，由 task-110 bootstrap 生成）::

    {
      "schema_version": 1,
      "tables": {
        "jd_shop_daily": [
          {"field_id": "fldXXX", "column_name": "时间", "deleted_in_source": false}
        ]
      }
    }
"""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, replace
from pathlib import Path
from typing import Any

# 注册表文件默认位置：与本模块同目录的 field_registry.json。
REGISTRY_PATH = Path(__file__).resolve().parent / "field_registry.json"
# 注册表结构版本；schema 不兼容升级时 +1，bootstrap 需重建。
REGISTRY_SCHEMA_VERSION = 1


@dataclass
class FieldEntry:
    """注册表中的一条字段映射：飞书 field_id ↔ 电子表格列名。

    注册表 entries 的顺序即电子表格列顺序（稳定锚点，不跟随多维表格视图顺序）。
    """

    field_id: str
    column_name: str
    deleted_in_source: bool = False


@dataclass
class AddedColumn:
    """reconcile 发现的新增列信息。"""

    field_id: str
    column_name: str
    col_index: int


@dataclass
class ReconcileResult:
    """``reconcile_fields`` 的返回结构。

    ``updated_registry`` 是更新后的完整注册表（改名/新增/删除已落实），
    供调用方决定何时落盘（``save_registry``）；reconcile 本身不写文件。
    """

    table_key: str
    target_headers: list[str]
    header_rewrites: list[tuple[int, str, str]]
    added_columns: list[AddedColumn]
    deleted_field_ids: list[str]
    field_id_to_col_index: dict[str, int]
    updated_registry: list[FieldEntry]


# ---------------------------------------------------------------------------
# 注册表读写
# ---------------------------------------------------------------------------


def _resolve_registry_path(registry_path: str | Path | None) -> Path:
    return Path(registry_path).expanduser() if registry_path else REGISTRY_PATH


def load_registry(table_key: str, *, registry_path: str | Path | None = None) -> list[FieldEntry]:
    """读取指定表的字段注册表（注册表顺序即列顺序）。

    注册表文件不存在时返回空列表（首次运行或 bootstrap 未跑）。
    """
    path = _resolve_registry_path(registry_path)
    if not path.exists():
        return []
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        # 损坏的注册表不应让同步静默崩掉：交给调用方按空注册表重建。
        return []
    tables = data.get("tables") or {}
    entries_raw = tables.get(table_key) or []
    entries: list[FieldEntry] = []
    for item in entries_raw:
        if not isinstance(item, dict):
            continue
        field_id = str(item.get("field_id") or "").strip()
        if not field_id:
            continue
        column_name = str(item.get("column_name") or "").strip()
        deleted = bool(item.get("deleted_in_source", False))
        entries.append(FieldEntry(field_id, column_name, deleted))
    return entries


def save_registry(
    table_key: str,
    registry: list[FieldEntry],
    *,
    registry_path: str | Path | None = None,
) -> Path:
    """把指定表的注册表写回 JSON（保留其它表与 schema_version）。

    原子写：先写临时文件再 replace，避免写一半被读到。中文不转义。
    """
    path = _resolve_registry_path(registry_path)
    if path.exists():
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            data = {}
    else:
        data = {}
    tables = data.setdefault("tables", {})
    tables[table_key] = [asdict(entry) for entry in registry]
    data["schema_version"] = REGISTRY_SCHEMA_VERSION

    path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = path.with_suffix(path.suffix + ".tmp")
    tmp_path.write_text(
        json.dumps(data, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    tmp_path.replace(path)
    return path


# ---------------------------------------------------------------------------
# 字段调和
# ---------------------------------------------------------------------------


def _extract_field_id(field_def: dict[str, Any]) -> str:
    """容错提取 field_id：飞书 field-list 多用 field_id，record-list 用 id。"""
    value = field_def.get("field_id") or field_def.get("id") or ""
    return str(value).strip()


def _extract_name(field_def: dict[str, Any]) -> str:
    """容错提取字段名：兼容 name / field_name 两种键。"""
    value = field_def.get("name")
    if value is None:
        value = field_def.get("field_name")
    return str(value or "").strip()


def reconcile_fields(
    table_key: str,
    base_fields: list[dict[str, Any]],
    registry: list[FieldEntry],
    *,
    policy: str = "rewrite",
) -> ReconcileResult:
    """把多维表格当前字段（base）与注册表调和，产出目标列布局。

    - ``base_fields``：多维表格当前字段 ``[{"field_id":..., "name":...}]``（视图顺序）。
      视图顺序只用于判断改名/增删，不决定列顺序——列顺序由注册表锚定。
    - ``registry``：该表当前注册表（注册表顺序 = 列顺序）。
    - ``policy="rewrite"``：改名时刷新电子表格列名为多维表格最新名，并记 header_rewrites。

    行为：
      - base 的 field_id 在注册表 → 列不变；若 base.name != 注册表列名 → 改名命中，
        policy=rewrite 时记 ``header_rewrites=[(col_index, old, new)]`` 并更新注册表列名。
      - base 的 field_id 不在注册表 → 新字段 → 追加到注册表/列末尾，记 added_columns。
      - 注册表中有、本轮 base 未出现的 field_id → 源端删字段 → 保留列、标
        ``deleted_in_source=true``、记 deleted_field_ids。
    """
    if policy != "rewrite":
        raise ValueError(f"unsupported reconcile policy: {policy!r}（当前仅支持 rewrite）")

    # 深拷贝注册表，避免污染调用方传入的对象；列顺序锚定 = 注册表顺序。
    updated: list[FieldEntry] = [replace(entry) for entry in registry]
    index_by_id: dict[str, int] = {entry.field_id: i for i, entry in enumerate(updated)}

    header_rewrites: list[tuple[int, str, str]] = []
    added_columns: list[AddedColumn] = []
    seen_ids: set[str] = set()

    for base_field in base_fields:
        field_id = _extract_field_id(base_field)
        if not field_id:
            continue
        name = _extract_name(base_field)
        seen_ids.add(field_id)

        if field_id in index_by_id:
            col_index = index_by_id[field_id]
            entry = updated[col_index]
            # 字段重新出现在源端 → 无条件撤销删除标记（无论是否改名）。
            entry.deleted_in_source = False
            # 改名命中：列位置不动，仅刷新列名（policy=rewrite）。
            if name and name != entry.column_name:
                header_rewrites.append((col_index, entry.column_name, name))
                entry.column_name = name
            continue

        # 新字段：追加到注册表/列末尾。
        col_index = len(updated)
        entry = FieldEntry(field_id=field_id, column_name=name)
        updated.append(entry)
        index_by_id[field_id] = col_index
        added_columns.append(AddedColumn(field_id, name, col_index))

    # 注册表中有、本轮 base 未出现 → 源端删字段：保留列，标删除。
    deleted_field_ids: list[str] = []
    for entry in updated:
        if entry.field_id not in seen_ids and not entry.deleted_in_source:
            entry.deleted_in_source = True
            deleted_field_ids.append(entry.field_id)

    target_headers = [entry.column_name for entry in updated]
    field_id_to_col_index = {entry.field_id: i for i, entry in enumerate(updated)}

    return ReconcileResult(
        table_key=table_key,
        target_headers=target_headers,
        header_rewrites=header_rewrites,
        added_columns=added_columns,
        deleted_field_ids=deleted_field_ids,
        field_id_to_col_index=field_id_to_col_index,
        updated_registry=updated,
    )


# ---------------------------------------------------------------------------
# 按 field_id 建行
# ---------------------------------------------------------------------------


def build_row_by_field_id(record_by_field_id: dict[str, Any], ordered_field_ids: list[str]) -> list:
    """按 field_id 顺序从一条多维表格记录取值，缺失写 None。

    ``ordered_field_ids`` 应与目标列顺序一致（即 reconcile 返回的注册表顺序），
    保证值落到正确列。
    """
    return [record_by_field_id.get(field_id) for field_id in ordered_field_ids]
