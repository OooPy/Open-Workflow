#!/usr/bin/env python3
"""Merge dated listing workbooks into a formula-free history table.

The command deliberately separates plan and apply so a dated workbook cannot be
written into history after either the source or target has changed.
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import uuid
from collections.abc import Iterable
from copy import copy
from datetime import date, datetime, time
from pathlib import Path
from typing import Any

from openpyxl import load_workbook
from openpyxl.utils import get_column_letter, range_boundaries

PLAN_SCHEMA = "listing-history-merge-plan"
PLAN_VERSION = 1
ERROR_PREFIX = "#"


class MergeValidationError(RuntimeError):
    """The requested merge does not satisfy the formula-free history contract."""


class ReplayProtectionError(MergeValidationError):
    """A source row already exists in history and needs an explicit override."""


def _resolved(path: str | Path) -> Path:
    candidate = Path(path).expanduser()
    if not candidate.exists():
        raise MergeValidationError(f"文件不存在：{candidate}")
    if candidate.suffix.lower() != ".xlsx":
        raise MergeValidationError(f"只支持 .xlsx 文件：{candidate}")
    return candidate.resolve()


def sha256(path: str | Path) -> str:
    digest = hashlib.sha256()
    with Path(path).open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest().upper()


def _assert_unlocked(path: Path) -> None:
    lock = path.with_name(f"~${path.name}")
    if lock.exists():
        raise MergeValidationError(f"检测到 Office 锁文件，请关闭后重试：{lock}")
    try:
        with path.open("r+b"):
            pass
    except OSError as exc:
        raise MergeValidationError(f"无法取得工作簿读写访问：{path} ({exc})") from exc


def _formula_origin(cell: Any) -> bool:
    return cell.data_type == "f"


def _is_error(value: Any) -> bool:
    return isinstance(value, str) and value.startswith(ERROR_PREFIX)


def to_static_value(value: Any, *, formula_origin: bool) -> Any:
    """Return a safe static representation of a source cell.

    A normal cached formula result becomes a scalar value.  Missing or error
    formula results become blank instead of carrying Excel errors into history.
    """

    if formula_origin and (value is None or _is_error(value)):
        return None
    return value


def count_formulas(workbook: Any) -> int:
    return sum(
        1
        for worksheet in workbook.worksheets
        for row in worksheet.iter_rows()
        for cell in row
        if _formula_origin(cell)
    )


def _external_link_count(workbook: Any) -> int:
    return len(getattr(workbook, "_external_links", []) or [])


def _get_table(workbook: Any, sheet_name: str, table_name: str) -> tuple[Any, Any]:
    if sheet_name not in workbook.sheetnames:
        raise MergeValidationError(f"找不到工作表“{sheet_name}”")
    worksheet = workbook[sheet_name]
    if table_name not in worksheet.tables:
        raise MergeValidationError(f"工作表“{sheet_name}”找不到表“{table_name}”")
    table = worksheet.tables[table_name]
    if table.headerRowCount != 1 or table.totalsRowCount or table.totalsRowShown:
        raise MergeValidationError("仅支持一行表头且无汇总行的表")
    return worksheet, table


def _headers(worksheet: Any, table: Any) -> list[str]:
    min_column, min_row, max_column, _ = range_boundaries(table.ref)
    cells = [worksheet.cell(min_row, col) for col in range(min_column, max_column + 1)]
    if any(c.data_type != "s" or not c.value.strip() for c in cells):
        raise MergeValidationError("表头必须是非空文本")
    headers = [c.value for c in cells]
    if len({name.strip().casefold() for name in headers}) != len(headers):
        raise MergeValidationError("表头不能重复")
    return headers


def _table_row_bounds(table: Any) -> tuple[int, int, int, int]:
    min_column, min_row, max_column, max_row = range_boundaries(table.ref)
    return min_column, min_row + 1, max_column, max_row


def _is_blank_row(values: Iterable[Any]) -> bool:
    return all(value is None or value == "" for value in values)


def _json_value(value: Any) -> Any:
    if isinstance(value, (datetime, date, time)):
        return value.isoformat()
    if isinstance(value, bytes):
        return value.hex()
    return value


def _row_signature(values: Iterable[Any]) -> str:
    normalized = [_json_value(value) for value in values]
    return json.dumps(normalized, ensure_ascii=False, separators=(",", ":"), default=str)


def _read_source_rows(
    source_path: Path,
    *,
    sheet_name: str,
    table_name: str,
    expected_headers: list[str],
) -> tuple[list[list[Any]], dict[str, Any]]:
    formula_book = load_workbook(source_path, data_only=False, keep_links=False)
    values_book = load_workbook(source_path, data_only=True, keep_links=False)
    try:
        formula_sheet, formula_table = _get_table(formula_book, sheet_name, table_name)
        values_sheet, values_table = _get_table(values_book, sheet_name, table_name)
        source_headers = _headers(formula_sheet, formula_table)
        if source_headers != expected_headers:
            raise MergeValidationError(f"源表表头与全历史不一致：{source_path}")
        if values_table.ref != formula_table.ref:
            raise MergeValidationError(f"源表结构在读取期间发生变化：{source_path}")

        min_column, first_row, max_column, last_row = _table_row_bounds(formula_table)
        rows: list[list[Any]] = []
        formula_cells = 0
        formula_error_blanks = 0
        missing_cache_blanks = 0
        for row_index in range(first_row, last_row + 1):
            row: list[Any] = []
            for column_index in range(min_column, max_column + 1):
                formula_cell = formula_sheet.cell(row_index, column_index)
                cached_value = values_sheet.cell(row_index, column_index).value
                formula_origin = _formula_origin(formula_cell)
                formula_cells += int(formula_origin)
                static_value = to_static_value(cached_value, formula_origin=formula_origin)
                formula_error_blanks += int(
                    formula_origin and static_value is None and cached_value is not None
                )
                missing_cache_blanks += int(formula_origin and cached_value is None)
                row.append(static_value)
            if not _is_blank_row(row):
                rows.append(row)
        return rows, {
            "path": str(source_path),
            "sha256": sha256(source_path),
            "rows": len(rows),
            "formula_cells": formula_cells,
            "formula_error_blanks": formula_error_blanks,
            "missing_cache_blanks": missing_cache_blanks,
        }
    finally:
        formula_book.close()
        values_book.close()


def _read_target_state(
    target_path: Path,
    *,
    sheet_name: str,
    table_name: str,
) -> tuple[list[str], list[list[Any]], dict[str, Any]]:
    formula_book = load_workbook(target_path, data_only=False, keep_links=True)
    values_book = load_workbook(target_path, data_only=True, keep_links=False)
    try:
        formula_sheet, formula_table = _get_table(formula_book, sheet_name, table_name)
        values_sheet, values_table = _get_table(values_book, sheet_name, table_name)
        if formula_table.ref != values_table.ref:
            raise MergeValidationError(f"全历史结构在读取期间发生变化：{target_path}")
        if any(c.calculatedColumnFormula is not None for c in formula_table.tableColumns):
            raise MergeValidationError("全历史含计算列，不能保证静态归档")
        headers = _headers(formula_sheet, formula_table)
        min_column, first_row, max_column, last_row = _table_row_bounds(values_table)
        rows = [
            [values_sheet.cell(row, column).value for column in range(min_column, max_column + 1)]
            for row in range(first_row, last_row + 1)
        ]
        return (
            headers,
            rows,
            {
                "path": str(target_path),
                "sha256": sha256(target_path),
                "rows": len(rows),
                "formula_cells": count_formulas(formula_book),
                "external_links": _external_link_count(formula_book),
            },
        )
    finally:
        formula_book.close()
        values_book.close()


def create_plan(
    *,
    target_path: str | Path,
    source_paths: list[str | Path],
    target_sheet: str,
    source_sheet: str,
    target_table: str,
    source_table: str,
) -> dict[str, Any]:
    target = _resolved(target_path)
    sources = [_resolved(path) for path in source_paths]
    if not sources:
        raise MergeValidationError("至少提供一份带日期的源表")
    if target in sources:
        raise MergeValidationError("全历史表不能同时作为源表")
    if len(set(sources)) != len(sources):
        raise MergeValidationError("源表重复传入，请保留一次并按需要顺序排列")
    _assert_unlocked(target)
    for source in sources:
        _assert_unlocked(source)

    headers, existing_rows, target_summary = _read_target_state(
        target, sheet_name=target_sheet, table_name=target_table
    )
    source_rows: list[list[Any]] = []
    source_summaries: list[dict[str, Any]] = []
    for source in sources:
        rows, summary = _read_source_rows(
            source,
            sheet_name=source_sheet,
            table_name=source_table,
            expected_headers=headers,
        )
        source_rows.extend(rows)
        source_summaries.append(summary)

    existing_signatures = {_row_signature(row) for row in existing_rows}
    signatures = [_row_signature(row) for row in source_rows]
    existing_row_matches = sum(sig in existing_signatures for sig in signatures)
    blocked_reasons: list[str] = []
    if target_summary["formula_cells"]:
        blocked_reasons.append(
            f"全历史含 {target_summary['formula_cells']} 个公式，不能保证输出无函数"
        )
    if target_summary["external_links"]:
        blocked_reasons.append(
            f"全历史含 {target_summary['external_links']} 个外部链接，不能保证静态归档"
        )
    if not source_rows:
        blocked_reasons.append("所有源表都没有可追加的数据行")
    return {
        "schema": PLAN_SCHEMA,
        "version": PLAN_VERSION,
        "created_at": datetime.now().astimezone().isoformat(),
        "target": {
            **target_summary,
            "sheet": target_sheet,
            "table": target_table,
            "headers": headers,
        },
        "source_sheet": source_sheet,
        "source_table": source_table,
        "source_summaries": source_summaries,
        "append_rows": len(source_rows),
        "existing_row_matches": existing_row_matches,
        "batch_duplicates": len(signatures) - len(set(signatures)),
        "formula_policy": "源表公式只写缓存静态值；无缓存或错误缓存写为空白",
        "blocked_reasons": blocked_reasons,
    }


def _load_plan(plan_path: str | Path) -> dict[str, Any]:
    path = Path(plan_path)
    try:
        plan = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise MergeValidationError(f"无法读取合并计划：{path} ({exc})") from exc
    if plan.get("schema") != PLAN_SCHEMA or plan.get("version") != PLAN_VERSION:
        raise MergeValidationError("合并计划格式不受支持，请重新执行 plan")
    return plan


def _assert_plan_inputs_unchanged(plan: dict[str, Any]) -> tuple[Path, list[Path]]:
    target = _resolved(plan["target"]["path"])
    sources = [_resolved(summary["path"]) for summary in plan["source_summaries"]]
    _assert_unlocked(target)
    for source in sources:
        _assert_unlocked(source)
    if sha256(target) != plan["target"]["sha256"]:
        raise MergeValidationError("全历史表已在预览后变化，请重新执行 plan")
    for source, summary in zip(sources, plan["source_summaries"], strict=True):
        if sha256(source) != summary["sha256"]:
            raise MergeValidationError(f"源表已在预览后变化，请重新执行 plan：{source}")
    return target, sources


def _copy_template_style(
    worksheet: Any,
    template_row: int,
    target_row: int,
    min_column: int,
    max_column: int,
) -> None:
    for column in range(min_column, max_column + 1):
        source_cell = worksheet.cell(template_row, column)
        target_cell = worksheet.cell(target_row, column)
        target_cell._style = copy(source_cell._style)
        target_cell.number_format = source_cell.number_format
        target_cell.font = copy(source_cell.font)
        target_cell.fill = copy(source_cell.fill)
        target_cell.border = copy(source_cell.border)
        target_cell.alignment = copy(source_cell.alignment)
        target_cell.protection = copy(source_cell.protection)
        target_cell.hyperlink = None
        target_cell.comment = None
    worksheet.row_dimensions[target_row].height = worksheet.row_dimensions[template_row].height


def _append_static_rows(
    workcopy: Path, plan: dict[str, Any], rows: list[list[Any]]
) -> tuple[int, int]:
    workbook = load_workbook(workcopy, data_only=False, keep_links=True)
    try:
        target = plan["target"]
        worksheet, table = _get_table(workbook, target["sheet"], target["table"])
        if _headers(worksheet, table) != target["headers"]:
            raise MergeValidationError("工作副本表头不再匹配预览计划")
        min_column, first_row, max_column, last_row = _table_row_bounds(table)
        old_rows = max(0, last_row - first_row + 1)
        first_append_row = last_row + 1
        template_row = last_row if old_rows else first_row - 1
        for index, values in enumerate(rows):
            target_row = first_append_row + index
            for col in range(min_column, max_column + 1):
                cell = worksheet.cell(target_row, col)
                if cell.value is not None or cell.comment or cell.hyperlink:
                    raise MergeValidationError(f"追加区域已有内容，停止写入 {cell.coordinate}")
            _copy_template_style(worksheet, template_row, target_row, min_column, max_column)
            for offset, value in enumerate(values):
                cell = worksheet.cell(target_row, min_column + offset)
                cell.value = value
                if isinstance(value, str) and value.startswith("="):
                    cell.data_type = "s"
        new_last_row = last_row + len(rows)
        new_ref = (
            f"{get_column_letter(min_column)}{first_row - 1}:"
            f"{get_column_letter(max_column)}{new_last_row}"
        )
        table.ref = new_ref
        if table.autoFilter is not None:
            table.autoFilter.ref = new_ref
        if count_formulas(workbook):
            raise MergeValidationError("工作副本出现公式，已停止替换")
        if _external_link_count(workbook):
            raise MergeValidationError("工作副本出现外部链接，已停止替换")
        workbook.save(workcopy)
        return old_rows, old_rows + len(rows)
    finally:
        workbook.close()


def _verify_output(path: Path, plan: dict[str, Any], expected_rows: list[list[Any]]) -> None:
    formula_book = load_workbook(path, data_only=False, keep_links=True)
    values_book = load_workbook(path, data_only=True, keep_links=False)
    try:
        if count_formulas(formula_book):
            raise MergeValidationError("回读发现公式")
        if _external_link_count(formula_book):
            raise MergeValidationError("回读发现外部链接")
        target = plan["target"]
        formula_sheet, formula_table = _get_table(formula_book, target["sheet"], target["table"])
        values_sheet, values_table = _get_table(values_book, target["sheet"], target["table"])
        if _headers(formula_sheet, formula_table) != target["headers"]:
            raise MergeValidationError("回读表头不一致")
        _, first_row, min_unused, last_row = _table_row_bounds(values_table)
        del min_unused
        actual_rows = max(0, last_row - first_row + 1)
        expected_total = target["rows"] + len(expected_rows)
        if actual_rows != expected_total:
            raise MergeValidationError(f"回读行数不一致：期望 {expected_total}，实际 {actual_rows}")
        min_column, _, max_column, _ = _table_row_bounds(values_table)
        append_start = first_row + target["rows"]
        actual_appended = [
            [values_sheet.cell(row, column).value for column in range(min_column, max_column + 1)]
            for row in range(append_start, last_row + 1)
        ]
        if [_row_signature(row) for row in actual_appended] != [
            _row_signature(row) for row in expected_rows
        ]:
            raise MergeValidationError("回读新增数据与源表静态值不一致")
    finally:
        formula_book.close()
        values_book.close()


def _backup_path(target: Path, backup_dir: str | Path | None) -> Path:
    destination = Path(backup_dir) if backup_dir else target.parent / "备份"
    destination.mkdir(parents=True, exist_ok=True)
    timestamp = datetime.now().astimezone().strftime("%Y%m%d-%H%M%S-%f")
    return destination / f"{target.stem}_写入前备份_{timestamp}{target.suffix}"


def apply_plan(
    plan_path: str | Path,
    *,
    confirm_merge: bool = False,
    allow_existing_rows: bool = False,
    backup_dir: str | Path | None = None,
) -> dict[str, Any]:
    if not confirm_merge:
        raise MergeValidationError("核对计划后请指定 --confirm-merge")
    plan = _load_plan(plan_path)
    target, sources = _assert_plan_inputs_unchanged(plan)
    current = create_plan(
        target_path=target,
        source_paths=sources,
        target_sheet=plan["target"]["sheet"],
        source_sheet=plan["source_sheet"],
        target_table=plan["target"]["table"],
        source_table=plan["source_table"],
    )
    current["created_at"] = plan["created_at"]
    if current != plan:
        raise MergeValidationError("计划与当前预览不一致，请重新执行 plan")
    if plan["blocked_reasons"]:
        raise MergeValidationError("计划被阻断：" + "；".join(plan["blocked_reasons"]))
    if (plan["existing_row_matches"] or plan["batch_duplicates"]) and not allow_existing_rows:
        raise ReplayProtectionError(
            f"检测到 {plan['existing_row_matches']} 条完整行已在历史中，"
            f"批次内另有 {plan['batch_duplicates']} 条重复。"
            "确认确需重复追加后，使用 --allow-existing-rows"
        )
    rows: list[list[Any]] = []
    for source in sources:
        source_rows, _ = _read_source_rows(
            source,
            sheet_name=plan["source_sheet"],
            table_name=plan["source_table"],
            expected_headers=plan["target"]["headers"],
        )
        rows.extend(source_rows)
    if len(rows) != plan["append_rows"]:
        raise MergeValidationError("源表行数在预览后发生漂移，请重新执行 plan")

    backup = _backup_path(target, backup_dir)
    shutil.copy2(target, backup)
    workcopy = target.with_name(f".{target.stem}.history-merge-{uuid.uuid4().hex}{target.suffix}")
    shutil.copy2(target, workcopy)
    replaced = False
    try:
        old_rows, new_rows = _append_static_rows(workcopy, plan, rows)
        _verify_output(workcopy, plan, rows)
        _assert_plan_inputs_unchanged(plan)
        os.replace(workcopy, target)
        replaced = True
        _verify_output(target, plan, rows)
        return {
            "status": "applied",
            "target_path": str(target),
            "target_sha256": sha256(target),
            "backup_path": str(backup),
            "old_rows": old_rows,
            "appended_rows": len(rows),
            "new_rows": new_rows,
            "formula_cells": 0,
            "external_links": 0,
            "source_summaries": plan["source_summaries"],
        }
    except Exception as exc:
        if replaced:
            rollback = target.with_name(
                f".{target.stem}.history-rollback-{uuid.uuid4().hex}{target.suffix}"
            )
            shutil.copy2(backup, rollback)
            os.replace(rollback, target)
            raise MergeValidationError(f"替换后回读失败，已从备份回滚：{exc}") from exc
        raise
    finally:
        if workcopy.exists():
            workcopy.unlink()


if __name__ == "__main__":
    import runpy

    runpy.run_path(str(Path(__file__).with_name("merge_listing_history.py")), run_name="__main__")
