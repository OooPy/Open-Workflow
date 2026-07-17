"""飞书电子表格读写（纯能力，零业务依赖）。

封装飞书电子表格（Sheets）的单元格读写、批量操作、注释管理。
调用底层 ``lark_cli.run_lark_json``，不直接拼 HTTP。

外部写审批由调用方按需注入 ``write_guard`` 回调（``set_write_guard``），
本模块默认不拦写。

环境变量约定：``${VAR}`` 形式的占位由 ``resolve_env_ref`` 解析为 ``os.environ``；
开源版依赖 ``python-dotenv`` 在程序入口加载 ``.env``。
"""

from __future__ import annotations

import json
import os
import re
import time
from typing import Any, Callable

from .lark_cli import run_lark_json

SHEETS_BULK_ROW_THRESHOLD = 500
SHEETS_BULK_BATCH_ROWS = 500
SHEETS_BULK_BATCH_MAX_ROWS = 1000

# 可注入的写审批回调。调用方 set_write_guard 注入治理闸；
# None 表示不拦写，由调用方自理。
_WRITE_GUARD: Callable[..., None] | None = None


def set_write_guard(guard: Callable[..., None] | None) -> None:
    """注入外部写审批回调（由调用方在启动时按需调用）。"""
    global _WRITE_GUARD
    _WRITE_GUARD = guard


def _check_write(provider: str, target: str, action: str) -> None:
    if _WRITE_GUARD is not None:
        _WRITE_GUARD(provider=provider, target=target, action=action)


def resolve_env_ref(value: str) -> str:
    """解析 ``${VAR}`` 占位为环境变量值；非占位原样返回。

    开源版只读 ``os.environ``（由 python-dotenv 在入口加载 ``.env``）。
    缺值时抛 RuntimeError，避免静默用空串。
    """
    text = str(value or "").strip()
    match = re.fullmatch(r"\$\{([A-Z0-9_]+)\}", text)
    if match:
        key = match.group(1)
        resolved = os.environ.get(key, "").strip()
        if not resolved:
            raise RuntimeError(f"缺少环境变量 {key}")
        return resolved
    return text


def col_name(col: int) -> str:
    """把 0-based 列序号转成飞书列字母（col=0 → "A", col=1 → "B"）。

    全模块行/列坐标统一 0-based：``row_from=0``/``col_from=0`` 对应 A1 单元格。
    传 1 会读到 B2，注意别按 1-based 误用。
    """
    letters = ""
    current = col + 1
    while current:
        current, remainder = divmod(current - 1, 26)
        letters = chr(65 + remainder) + letters
    return letters


def parse_json_output(text: str) -> dict[str, Any]:
    start = text.find("{")
    end = text.rfind("}")
    if start < 0 or end < start:
        raise RuntimeError(f"飞书统一工具未返回 JSON: {text[:300]}")
    return json.loads(text[start : end + 1])


def run_lark(args: list[str]) -> dict[str, Any]:
    return run_lark_json(args)


def _sheets_batch_rows(batch_rows: int = SHEETS_BULK_BATCH_ROWS) -> int:
    if batch_rows < 1:
        raise ValueError("飞书电子表格批量行数必须大于 0")
    if batch_rows > SHEETS_BULK_BATCH_MAX_ROWS:
        raise ValueError(f"飞书电子表格单次批量行数不能超过 {SHEETS_BULK_BATCH_MAX_ROWS}")
    return batch_rows


def _read_values_chunk(
    spreadsheet_token: str,
    sheet_id: str,
    row_from: int,
    row_to: int,
    col_from: int,
    col_to: int,
    *,
    render_option: str,
) -> list[list[Any]]:
    cell_range = f"{col_name(col_from)}{row_from + 1}:{col_name(col_to)}{row_to + 1}"
    payload = run_lark(
        [
            "sheets",
            "+read",
            "--as",
            "user",
            "--spreadsheet-token",
            spreadsheet_token,
            "--sheet-id",
            sheet_id,
            "--range",
            cell_range,
            "--value-render-option",
            render_option,
        ]
    )
    return payload.get("data", {}).get("valueRange", {}).get("values", []) or []


def values_from_sheet(
    spreadsheet_token: str,
    sheet_id: str,
    row_from: int,
    row_to: int,
    col_from: int,
    col_to: int,
    *,
    render_option: str = "ToString",
) -> list[list[Any]]:
    """读飞书电子表格指定矩形区的值（lark-cli ``--as user`` 用户级身份）。

    坐标统一 **0-based**：``row_from=0``/``col_from=0`` 对应 A1。
    要读第 1 行表头就传 ``row_from=0``；传 ``1`` 会跳过首行从第 2 行起读。

    - ``render_option="ToString"``(默认)：公式列返回计算后的值；
      传 ``"Formula"`` 返回公式字面量(如 ``SUM(A1:A3)``)。
    - 大范围(> ``SHEETS_BULK_ROW_THRESHOLD`` 行)自动分批读取。
    - 返回二维列表 ``list[list[value]]``，空单元格为 ``None``。
    """
    spreadsheet_token = resolve_env_ref(spreadsheet_token)
    row_count = row_to - row_from + 1
    if row_count <= 0:
        return []
    if row_count <= SHEETS_BULK_ROW_THRESHOLD:
        return _read_values_chunk(
            spreadsheet_token,
            sheet_id,
            row_from,
            row_to,
            col_from,
            col_to,
            render_option=render_option,
        )
    values: list[list[Any]] = []
    batch_rows = _sheets_batch_rows()
    for start in range(row_from, row_to + 1, batch_rows):
        end = min(row_to, start + batch_rows - 1)
        values.extend(
            _read_values_chunk(
                spreadsheet_token,
                sheet_id,
                start,
                end,
                col_from,
                col_to,
                render_option=render_option,
            )
        )
    return values


def read_range_data(
    spreadsheet_token: str,
    sheet_id: str,
    row_from: int,
    row_to: int,
    col_from: int,
    col_to: int,
) -> dict[str, Any]:
    """读矩形区的值 + 公式，返回逐单元格记录。坐标 **0-based**(A1=0,0)。"""
    values = values_from_sheet(spreadsheet_token, sheet_id, row_from, row_to, col_from, col_to)
    formulas = values_from_sheet(
        spreadsheet_token, sheet_id, row_from, row_to, col_from, col_to, render_option="Formula"
    )
    range_data: list[dict[str, Any]] = []
    for row_offset in range(max(len(values), len(formulas))):
        row_values = values[row_offset] if row_offset < len(values) else []
        row_formulas = formulas[row_offset] if row_offset < len(formulas) else []
        width = max(len(row_values), len(row_formulas))
        for col_offset in range(width):
            value = row_values[col_offset] if col_offset < len(row_values) else ""
            formula = row_formulas[col_offset] if col_offset < len(row_formulas) else ""
            if value in (None, "") and formula in (None, ""):
                continue
            cell: dict[str, Any] = {
                "row_from": row_from + row_offset,
                "row_to": row_from + row_offset,
                "col_from": col_from + col_offset,
                "col_to": col_from + col_offset,
                "cell_text": "" if value is None else str(value),
                "original_cell_value": "" if value is None else str(value),
            }
            if isinstance(formula, str) and formula.startswith("="):
                cell["formula"] = formula
            range_data.append(cell)
    return {"range_data": range_data}


def normalize_write_value(value: Any) -> Any:
    text = str(value or "")
    formula_match = re.fullmatch(r'="(.*)"', text, flags=re.S)
    if formula_match:
        return formula_match.group(1).replace('""', '"')
    if re.fullmatch(r"\d{16,}", text):
        return text
    if re.fullmatch(r"-?\d+(?:\.\d+)?", text):
        if "." in text:
            return float(text)
        return int(text)
    return text


def _split_contiguous_spans(cells: dict[int, Any]) -> list[tuple[int, list[Any]]]:
    spans: list[tuple[int, list[Any]]] = []
    current_start: int | None = None
    current_values: list[Any] = []
    previous_col: int | None = None
    for col in sorted(cells):
        if current_start is None or previous_col is None or col != previous_col + 1:
            if current_start is not None:
                spans.append((current_start, current_values))
            current_start = col
            current_values = []
        current_values.append(normalize_write_value(cells[col]))
        previous_col = col
    if current_start is not None:
        spans.append((current_start, current_values))
    return spans


def _write_values_range(
    spreadsheet_token: str,
    sheet_id: str,
    row: int,
    col: int,
    values: list[list[Any]],
) -> None:
    width = max((len(item) for item in values), default=0)
    if not values or width == 0:
        return
    end_row = row + len(values) - 1
    end_col = col + width - 1
    run_lark(
        [
            "sheets",
            "+write",
            "--as",
            "user",
            "--spreadsheet-token",
            spreadsheet_token,
            "--sheet-id",
            sheet_id,
            "--range",
            f"{col_name(col)}{row + 1}:{col_name(end_col)}{end_row + 1}",
            "--values",
            json.dumps(values, ensure_ascii=False),
        ]
    )


def _write_cells_bulk(
    spreadsheet_token: str,
    sheet_id: str,
    items: list[tuple[int, int, Any]],
    *,
    batch_rows: int = SHEETS_BULK_BATCH_ROWS,
    batch_sleep: float = 0.2,
) -> int:
    by_row: dict[int, dict[int, Any]] = {}
    for row, col, value in items:
        by_row.setdefault(row, {})[col] = value
    spans: list[tuple[int, int, list[Any]]] = []
    for row in sorted(by_row):
        for start_col, values in _split_contiguous_spans(by_row[row]):
            spans.append((row, start_col, values))

    written = 0
    max_rows = _sheets_batch_rows(batch_rows)
    index = 0
    while index < len(spans):
        start_row, start_col, first_values = spans[index]
        width = len(first_values)
        rows = [first_values]
        next_index = index + 1
        while next_index < len(spans) and len(rows) < max_rows:
            row, col, values = spans[next_index]
            if row != start_row + len(rows) or col != start_col or len(values) != width:
                break
            rows.append(values)
            next_index += 1
        _write_values_range(spreadsheet_token, sheet_id, start_row, start_col, rows)
        written += sum(len(row_values) for row_values in rows)
        if batch_sleep and next_index < len(spans):
            time.sleep(batch_sleep)
        index = next_index
    return written


def write_cells(
    spreadsheet_token: str,
    sheet_id: str,
    items: list[tuple[int, int, Any]],
    *,
    batch_rows: int = SHEETS_BULK_BATCH_ROWS,
    batch_sleep: float = 0.2,
) -> int:
    spreadsheet_token = resolve_env_ref(spreadsheet_token)
    _check_write("feishu_sheet", f"{spreadsheet_token}:{sheet_id}", "write_cells")
    if (
        len({row for row, _col, _value in items}) > SHEETS_BULK_ROW_THRESHOLD
        or len(items) > SHEETS_BULK_ROW_THRESHOLD
    ):
        return _write_cells_bulk(
            spreadsheet_token, sheet_id, items, batch_rows=batch_rows, batch_sleep=batch_sleep
        )
    written = 0
    for row, col, value in items:
        run_lark(
            [
                "sheets",
                "+write",
                "--as",
                "user",
                "--spreadsheet-token",
                spreadsheet_token,
                "--sheet-id",
                sheet_id,
                "--range",
                f"{col_name(col)}{row + 1}",
                "--values",
                json.dumps([[normalize_write_value(value)]], ensure_ascii=False),
            ]
        )
        written += 1
        if batch_sleep:
            time.sleep(batch_sleep)
    return written


def set_cell_comment(
    spreadsheet_token: str,
    sheet_id: str,
    row: int,
    col: int,
    comment: str | None,
) -> int:
    """给单个单元格写批注/备注。坐标 **0-based**（A1=0,0）。

    - ``comment`` 为非空字符串 → 写入/覆盖该格批注，**不动单元格原值**（note 是增量字段）。
    - ``comment`` 为 ``None`` 或空串 → 清除该格已有批注。
    - 返回写入的单元格数（0 或 1）。
    """
    return set_cell_comments(spreadsheet_token, sheet_id, [(row, col, comment)])


def set_cell_comments(
    spreadsheet_token: str,
    sheet_id: str,
    items: list[tuple[int, int, str | None]],
) -> int:
    """批量给单元格写批注/备注。坐标 **0-based**（A1=0,0）。

    ``items`` 为稀疏三元组列表 ``[(row, col, comment), ...]``，与 :func:`write_cells`
    同构。``comment`` 为 ``None`` 或空串时清除该格批注。

    底层逐格调 lark-cli ``sheets +cells-set`` 的 ``note`` 增量字段——只改批注，不动
    单元格原值/公式/样式。备注是低频操作；将来高频需求可仿 ``_write_cells_bulk`` 优化。
    """
    spreadsheet_token = resolve_env_ref(spreadsheet_token)
    _check_write("feishu_sheet", f"{spreadsheet_token}:{sheet_id}", "set_cell_comments")
    written = 0
    for row, col, comment in items:
        cell_range = f"{col_name(col)}{row + 1}:{col_name(col)}{row + 1}"
        run_lark(
            [
                "sheets",
                "+cells-set",
                "--as",
                "user",
                "--spreadsheet-token",
                spreadsheet_token,
                "--sheet-id",
                sheet_id,
                "--range",
                cell_range,
                "--cells",
                json.dumps([[{"note": comment or None}]], ensure_ascii=False),
            ]
        )
        written += 1
        time.sleep(0.2)
    return written


def get_cell_comment(
    spreadsheet_token: str,
    sheet_id: str,
    row: int,
    col: int,
) -> str:
    """读单个单元格的批注/备注。坐标 **0-based**（A1=0,0）。

    返回批注文本；无批注返回 ``""``。底层调 lark-cli ``sheets +cells-get --include comment``。
    """
    spreadsheet_token = resolve_env_ref(spreadsheet_token)
    cell_range = f"{col_name(col)}{row + 1}:{col_name(col)}{row + 1}"
    payload = run_lark(
        [
            "sheets",
            "+cells-get",
            "--as",
            "user",
            "--spreadsheet-token",
            spreadsheet_token,
            "--sheet-id",
            sheet_id,
            "--range",
            cell_range,
            "--include",
            "comment",
        ]
    )
    return _extract_comment(payload)


def _extract_comment(payload: dict[str, Any]) -> str:
    """从 ``+cells-get --include comment`` 的返回里提取批注文本。

    ``+cells-get`` 走 ``get_cell_ranges`` tool，返回结构为
    ``ranges[n].cells[i][j]``（lark-sheets 文档），每个 cell 含 comment 信息。
    字段名未经实样本确认，按已知线索做防御性遍历：comment / note / noteContent。
    """
    data = payload.get("data") or payload
    ranges = data.get("ranges") or data.get("valueRange", {}).get("ranges") or []
    for block in ranges:
        cells = block.get("cells") or block.get("values") or []
        for row_cells in cells:
            if not isinstance(row_cells, list):
                continue
            for cell in row_cells:
                if not isinstance(cell, dict):
                    continue
                for key in ("comment", "note", "noteContent"):
                    value = cell.get(key)
                    if value is None:
                        continue
                    if isinstance(value, dict):
                        value = value.get("text") or value.get("content")
                    if value:
                        return str(value)
    return ""
