"""field_mapping 模块单测：四类场景（改名/换序/增字段/删字段）+ 注册表读写。

这些单测零外部依赖（不调飞书、不需要网络），用来验证字段对齐逻辑正确。
跑法：``pytest tests/`` （需先 pip install pytest 并把 packages/ 加入 sys.path，见 conftest.py）
"""

from __future__ import annotations

import json

from feishu_sync_engine import field_mapping as fm
from feishu_sync_engine.field_mapping import FieldEntry


def _entry(field_id: str, name: str, deleted: bool = False) -> FieldEntry:
    return FieldEntry(field_id=field_id, column_name=name, deleted_in_source=deleted)


# ===========================================================================
# 场景一：改名
# ===========================================================================


def test_rename_updates_column_name_and_records_header_rewrite():
    registry = [_entry("fldA", "访客数"), _entry("fldB", "成交金额")]
    base = [{"field_id": "fldA", "name": "访客数"}, {"field_id": "fldB", "name": "销售额"}]

    result = fm.reconcile_fields("demo_daily", base, registry)

    assert result.table_key == "demo_daily"
    assert result.added_columns == []
    assert (1, "成交金额", "销售额") in result.header_rewrites
    assert len(result.header_rewrites) == 1
    assert result.updated_registry[1].column_name == "销售额"
    assert result.updated_registry[0].column_name == "访客数"
    assert result.target_headers == ["访客数", "销售额"]
    assert result.field_id_to_col_index == {"fldA": 0, "fldB": 1}
    assert result.deleted_field_ids == []


def test_rename_when_field_reappears_clears_deleted_flag():
    """删除后又重新出现的字段应撤销 deleted_in_source。"""
    registry = [_entry("fldA", "访客数", deleted=True)]
    base = [{"field_id": "fldA", "name": "访客数"}]

    result = fm.reconcile_fields("demo_daily", base, registry)

    assert result.updated_registry[0].deleted_in_source is False
    assert result.deleted_field_ids == []


# ===========================================================================
# 场景二：换序（视图顺序变化，注册表列顺序不变）
# ===========================================================================


def test_reorder_keeps_registry_column_order_stable():
    registry = [_entry("fldA", "访客数"), _entry("fldB", "成交金额")]
    base = [{"field_id": "fldB", "name": "成交金额"}, {"field_id": "fldA", "name": "访客数"}]

    result = fm.reconcile_fields("demo_daily", base, registry)

    assert result.target_headers == ["访客数", "成交金额"]
    assert result.header_rewrites == []
    assert result.added_columns == []
    assert result.deleted_field_ids == []
    assert result.field_id_to_col_index == {"fldA": 0, "fldB": 1}


# ===========================================================================
# 场景三：增字段
# ===========================================================================


def test_new_field_appended_to_end():
    registry = [_entry("fldA", "访客数")]
    base = [{"field_id": "fldA", "name": "访客数"}, {"field_id": "fldNEW", "name": "加购数"}]

    result = fm.reconcile_fields("demo_daily", base, registry)

    assert len(result.added_columns) == 1
    added = result.added_columns[0]
    assert added.field_id == "fldNEW"
    assert added.column_name == "加购数"
    assert added.col_index == 1
    assert result.updated_registry[-1].field_id == "fldNEW"
    assert result.target_headers == ["访客数", "加购数"]
    assert result.header_rewrites == []


# ===========================================================================
# 场景四：删字段（源端删除，保留列，标记 deleted_in_source）
# ===========================================================================


def test_deleted_field_keeps_column_and_marks_deleted():
    registry = [_entry("fldA", "访客数"), _entry("fldB", "成交金额")]
    base = [{"field_id": "fldA", "name": "访客数"}]  # fldB 源端已删

    result = fm.reconcile_fields("demo_daily", base, registry)

    assert len(result.updated_registry) == 2
    assert result.target_headers == ["访客数", "成交金额"]
    assert result.updated_registry[1].deleted_in_source is True
    assert result.deleted_field_ids == ["fldB"]
    assert result.added_columns == []
    assert result.header_rewrites == []


def test_already_deleted_field_not_double_reported():
    registry = [_entry("fldA", "访客数"), _entry("fldB", "成交金额", deleted=True)]
    base = [{"field_id": "fldA", "name": "访客数"}]

    result = fm.reconcile_fields("demo_daily", base, registry)

    assert result.deleted_field_ids == []
    assert result.updated_registry[1].deleted_in_source is True


# ===========================================================================
# 组合场景：四类同时发生
# ===========================================================================


def test_combined_rename_reorder_add_delete():
    registry = [
        _entry("fldA", "访客数"),
        _entry("fldB", "旧金额"),
        _entry("fldC", "加购数"),
        _entry("fldD", "转化率"),
    ]
    base = [
        {"field_id": "fldD", "name": "转化率"},
        {"field_id": "fldA", "name": "访客数"},
        {"field_id": "fldB", "name": "成交金额"},
        {"field_id": "fldNEW", "name": "新指标"},
    ]

    result = fm.reconcile_fields("demo_daily", base, registry)

    assert result.target_headers == ["访客数", "成交金额", "加购数", "转化率", "新指标"]
    assert (1, "旧金额", "成交金额") in result.header_rewrites
    assert [a.field_id for a in result.added_columns] == ["fldNEW"]
    assert result.deleted_field_ids == ["fldC"]
    assert result.updated_registry[2].deleted_in_source is True
    assert result.field_id_to_col_index["fldD"] == 3
    assert result.field_id_to_col_index["fldNEW"] == 4


# ===========================================================================
# 注册表读写
# ===========================================================================


def test_load_registry_returns_empty_when_file_missing(tmp_path):
    assert fm.load_registry("demo_daily", registry_path=tmp_path / "missing.json") == []


def test_load_registry_returns_empty_on_corrupt_json(tmp_path):
    path = tmp_path / "registry.json"
    path.write_text("{ not valid json", encoding="utf-8")
    assert fm.load_registry("demo_daily", registry_path=path) == []


def test_save_then_load_roundtrip(tmp_path):
    path = tmp_path / "registry.json"
    original = [FieldEntry("fldA", "访客数", False), FieldEntry("fldB", "金额", True)]
    fm.save_registry("demo_daily", original, registry_path=path)

    loaded = fm.load_registry("demo_daily", registry_path=path)
    assert loaded == original


def test_save_registry_preserves_other_tables(tmp_path):
    path = tmp_path / "registry.json"
    fm.save_registry("demo_a", [FieldEntry("fldA", "访客数")], registry_path=path)
    fm.save_registry("demo_b", [FieldEntry("fldB1", "日期")], registry_path=path)

    data = json.loads(path.read_text(encoding="utf-8"))
    assert set(data["tables"].keys()) == {"demo_a", "demo_b"}


# ===========================================================================
# build_row_by_field_id
# ===========================================================================


def test_build_row_maps_values_and_fills_missing_with_none():
    record = {"fldA": 100, "fldC": "x"}
    assert fm.build_row_by_field_id(record, ["fldA", "fldB", "fldC"]) == [100, None, "x"]


def test_build_row_aligns_to_reconciled_columns():
    """端到端：reconcile 列顺序 + build_row 取值，值落到正确列。"""
    registry = [_entry("fldA", "访客数"), _entry("fldB", "金额")]
    base = [{"field_id": "fldB", "name": "金额"}, {"field_id": "fldA", "name": "访客数"}]
    result = fm.reconcile_fields("demo_daily", base, registry)

    record = {"fldA": 42, "fldB": 99}
    ordered_ids = list(result.field_id_to_col_index.keys())
    row = fm.build_row_by_field_id(record, ordered_ids)

    assert result.target_headers == ["访客数", "金额"]
    assert row == [42, 99]


# ===========================================================================
# policy 守卫
# ===========================================================================


def test_unsupported_policy_raises():
    import pytest

    with pytest.raises(ValueError, match="unsupported reconcile policy"):
        fm.reconcile_fields("demo_daily", [], [], policy="unknown")
