"""飞书读取封装（Sheets + Bitable + wiki）— 通用，零业务依赖。

``FeishuReader`` 类封装电子表格/多维表格/wiki 的读取、URL 解析、分页、重试。
调用底层 ``.lark_cli.run_lark_capture``，token 通过参数或 ``${VAR}``` 占位传入。

环境变量约定：``${VAR}`` 占位由 ``resolve_env_ref`` 解析为 ``os.environ``；
开源版依赖 ``python-dotenv`` 在程序入口加载 ``.env``。
"""

from __future__ import annotations

import json
import os
import re
import time
from dataclasses import dataclass
from typing import Any, Iterable
from urllib.parse import parse_qs, urlparse

from .lark_cli import run_lark_capture

SHEET_READ_BATCH_ROWS = 200
BITABLE_PAGE_LIMIT = 200
RETRYABLE_HINTS = (
    "rate limit",
    "temporar",
    "timeout",
    "connection reset",
    "429",
    # 飞书大表首次全量读取时，后端需异步生成数据快照，
    # 首个请求返回 90235 "Data not ready"。重试即可成功。
    "data not ready",
    "90235",
)


@dataclass(slots=True, frozen=True)
class SheetTarget:
    spreadsheet_token: str
    sheet_id: str | None = None
    title: str = ""
    row_count: int | None = None
    column_count: int | None = None


@dataclass(slots=True, frozen=True)
class BaseTarget:
    base_token: str
    table_id: str | None = None
    view_id: str | None = None
    title: str = ""


def resolve_env_ref(value: str | None) -> str:
    """解析 ``${VAR}`` 占位为环境变量值；非占位原样返回。缺值抛错。"""
    text = str(value or "").strip()
    match = re.fullmatch(r"\$\{([A-Z0-9_]+)\}", text)
    if not match:
        return text
    key = match.group(1)
    resolved = os.environ.get(key, "").strip()
    if not resolved:
        raise RuntimeError(f"缺少环境变量 {key}")
    return resolved


def parse_json_output(text: str) -> Any:
    decoder = json.JSONDecoder()
    for index, char in enumerate(text):
        if char not in "{[":
            continue
        try:
            payload, _ = decoder.raw_decode(text[index:])
        except json.JSONDecodeError:
            continue
        return payload
    preview = text[:300].replace("\n", "\\n")
    raise RuntimeError(f"飞书统一工具未返回可解析 JSON: {preview}")


def col_name(index: int) -> str:
    if index < 0:
        raise ValueError("列索引不能小于 0")
    letters = ""
    current = index + 1
    while current:
        current, remainder = divmod(current - 1, 26)
        letters = chr(65 + remainder) + letters
    return letters


def _row_has_text(row: Iterable[Any]) -> bool:
    return any(str(cell or "").strip() for cell in row)


def _trim_table(values: list[list[Any]]) -> list[list[Any]]:
    rows = [list(row) for row in values]
    while rows and not _row_has_text(rows[-1]):
        rows.pop()
    if not rows:
        return []
    width = 0
    for row in rows:
        last_non_empty = 0
        for index, cell in enumerate(row, start=1):
            if str(cell or "").strip():
                last_non_empty = index
        width = max(width, last_non_empty)
    if width == 0:
        return []
    normalized: list[list[Any]] = []
    for row in rows:
        padded = row[:width] + [""] * max(0, width - len(row))
        normalized.append(padded[:width])
    return normalized


def _dedupe_headers(headers: list[Any]) -> list[str]:
    used: dict[str, int] = {}
    result: list[str] = []
    for index, raw in enumerate(headers, start=1):
        base = str(raw or "").strip() or f"__col_{index}"
        count = used.get(base, 0)
        used[base] = count + 1
        result.append(base if count == 0 else f"{base}_{count + 1}")
    return result


def _coerce_sheet_info(info: dict[str, Any]) -> list[dict[str, Any]]:
    sheets = info.get("sheets") or info.get("sheet_list") or info.get("sheetList") or []
    # task-171: 飞书 meta 真实结构是 {sheets:{sheets:[...]}}(外层 dict, 内层 list)。
    # 直接 info.get('sheets') 拿到内嵌 dict → for 循环遍历 dict key 全 skip → 返回空
    # → _select_sheet 匹配不到 → 走 _read_sheet_table_without_info 兜底
    # → max_rows=None 时 row_limit=5000, 大表(如 SKU库存 50074 行)被截断。
    if isinstance(sheets, dict):
        sheets = sheets.get("sheets") or sheets.get("sheet_list") or sheets.get("sheetList") or []
    normalized: list[dict[str, Any]] = []
    for sheet in sheets:
        if not isinstance(sheet, dict):
            continue
        # 飞书 API 把 row_count/column_count 放在 grid_properties 嵌套字典里,
        # 不是顶层。直接 sheet.get("row_count") 永远返回 None → total_rows=0 → 走兜底。
        grid = sheet.get("grid_properties") or sheet.get("gridProperties") or {}
        normalized.append(
            {
                "sheet_id": str(sheet.get("sheet_id") or sheet.get("sheetId") or "").strip(),
                "title": str(sheet.get("title") or sheet.get("name") or "").strip(),
                "row_count": grid.get("row_count")
                or grid.get("rowCount")
                or sheet.get("row_count")
                or sheet.get("rowCount"),
                "column_count": grid.get("column_count")
                or grid.get("columnCount")
                or sheet.get("column_count")
                or sheet.get("columnCount"),
            }
        )
    return normalized


def _extract_text_atom(value: dict[str, Any]) -> str | None:
    for key in ("text", "name", "title", "link", "url", "email"):
        current = value.get(key)
        if isinstance(current, str) and current.strip():
            return current.strip()
    if isinstance(value.get("id"), str) and len(value) == 1:
        return str(value["id"]).strip()
    return None


def normalize_bitable_value(value: Any) -> Any:
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    if isinstance(value, list):
        normalized = [normalize_bitable_value(item) for item in value]
        atoms: list[str] = []
        for item in normalized:
            if isinstance(item, str):
                atoms.append(item)
                continue
            return normalized
        return atoms
    if isinstance(value, dict):
        atom = _extract_text_atom(value)
        if atom is not None:
            return atom
        return {key: normalize_bitable_value(item) for key, item in value.items()}
    return value


class FeishuReader:
    def __init__(
        self,
        *,
        identity: str = "user",
        timeout_seconds: int = 60,
        retries: int = 2,
        retry_sleep_seconds: float = 1.0,
    ) -> None:
        self.identity = identity
        self.timeout_seconds = timeout_seconds
        self.retries = retries
        self.retry_sleep_seconds = retry_sleep_seconds

    def auth_status(self) -> dict[str, Any]:
        payload = self._run_lark(["auth", "status", "--json"])
        if not isinstance(payload, dict):
            raise RuntimeError("飞书统一工具 auth status 返回结构异常")
        # lark-cli auth status --json 的 tokenStatus 嵌在 identities.user.tokenStatus
        # （2026-07-13 spike 实证；旧版顶层兼容取法保留作 fallback）
        user_block = (payload.get("identities") or {}).get("user") or {}
        token_status = str(user_block.get("tokenStatus") or payload.get("tokenStatus") or "").strip()
        # needs_refresh：飞书统一工具会在下次真实 API 调用时自动刷新，不阻断
        if token_status and token_status not in ("valid", "needs_refresh"):
            raise RuntimeError(f"飞书统一工具登录态无效: {token_status}")
        return payload

    def resolve_sheet(self, token_or_url: str, *, sheet_id: str | None = None) -> SheetTarget:
        raw = resolve_env_ref(token_or_url)
        if self._looks_like_url(raw):
            requested_sheet = sheet_id or self._query_value(raw, "sheet")
            info = self.sheet_info(url=raw)
            data = info.get("data") or {}
            spreadsheet_token = str(
                data.get("spreadsheet_token") or data.get("spreadsheetToken") or ""
            ).strip()
            if not spreadsheet_token:
                parsed = urlparse(raw)
                wiki_match = re.search(r"/wiki/([^/?#]+)", parsed.path)
                if wiki_match:
                    payload = self._run_lark(
                        [
                            "wiki",
                            "spaces",
                            "get_node",
                            "--as",
                            self.identity,
                            "--params",
                            json.dumps({"token": wiki_match.group(1)}, ensure_ascii=False),
                            "--format",
                            "json",
                        ]
                    )
                    node = (payload.get("data") or {}).get("node") or {}
                    obj_type = str(node.get("obj_type") or "").strip()
                    if obj_type != "sheet":
                        raise RuntimeError(f"Wiki 节点不是电子表格，而是 {obj_type or 'unknown'}")
                    spreadsheet_token = str(node.get("obj_token") or "").strip()
                    if not spreadsheet_token:
                        raise RuntimeError("Wiki 节点未解析出 obj_token")
                    sheet_info = self.sheet_info(spreadsheet_token=spreadsheet_token)
                    sheets = _coerce_sheet_info(sheet_info.get("data") or {})
                    target = self._select_sheet(sheets, requested_sheet)
                    return SheetTarget(
                        spreadsheet_token=spreadsheet_token,
                        sheet_id=target.get("sheet_id") if target else requested_sheet,
                        title=target.get("title", "")
                        if target
                        else str(node.get("title") or "").strip(),
                        row_count=target.get("row_count") if target else None,
                        column_count=target.get("column_count") if target else None,
                    )
            if not spreadsheet_token:
                raise RuntimeError(f"无法从表格 URL 解析 spreadsheet_token: {raw}")
            sheets = _coerce_sheet_info(data)
            target = self._select_sheet(sheets, requested_sheet)
            return SheetTarget(
                spreadsheet_token=spreadsheet_token,
                sheet_id=target.get("sheet_id") if target else requested_sheet,
                title=target.get("title", "") if target else "",
                row_count=target.get("row_count") if target else None,
                column_count=target.get("column_count") if target else None,
            )
        return SheetTarget(spreadsheet_token=raw, sheet_id=sheet_id)

    def resolve_base(self, token_or_url: str, *, table_id: str | None = None) -> BaseTarget:
        raw = resolve_env_ref(token_or_url)
        if not self._looks_like_url(raw):
            return BaseTarget(base_token=raw, table_id=table_id)
        query_table = table_id or self._query_value(raw, "table")
        view_id = self._query_value(raw, "view")
        parsed = urlparse(raw)
        match = re.search(r"/base/([^/?#]+)", parsed.path)
        if match:
            return BaseTarget(base_token=match.group(1), table_id=query_table, view_id=view_id)
        wiki_match = re.search(r"/wiki/([^/?#]+)", parsed.path)
        if not wiki_match:
            raise RuntimeError(f"不支持的飞书 Base 链接: {raw}")
        payload = self._run_lark(
            [
                "wiki",
                "spaces",
                "get_node",
                "--as",
                self.identity,
                "--params",
                json.dumps({"token": wiki_match.group(1)}, ensure_ascii=False),
                "--format",
                "json",
            ]
        )
        node = (payload.get("data") or {}).get("node") or {}
        obj_type = str(node.get("obj_type") or "").strip()
        if obj_type != "bitable":
            raise RuntimeError(f"Wiki 节点不是多维表格，而是 {obj_type or 'unknown'}")
        base_token = str(node.get("obj_token") or "").strip()
        if not base_token:
            raise RuntimeError("Wiki 节点未解析出 obj_token")
        return BaseTarget(
            base_token=base_token,
            table_id=query_table,
            view_id=view_id,
            title=str(node.get("title") or "").strip(),
        )

    def sheet_info(
        self, *, spreadsheet_token: str | None = None, url: str | None = None
    ) -> dict[str, Any]:
        args = ["sheets", "+info", "--as", self.identity]
        if spreadsheet_token:
            args.extend(["--spreadsheet-token", resolve_env_ref(spreadsheet_token)])
        elif url:
            args.extend(["--url", resolve_env_ref(url)])
        else:
            raise ValueError("sheet_info 需要 spreadsheet_token 或 url")
        return self._run_lark(args)

    def read_sheet_values(
        self,
        *,
        spreadsheet_token: str,
        sheet_id: str,
        cell_range: str,
        value_render_option: str = "ToString",
    ) -> list[list[Any]]:
        payload = self._run_lark(
            [
                "sheets",
                "+read",
                "--as",
                self.identity,
                "--spreadsheet-token",
                resolve_env_ref(spreadsheet_token),
                "--sheet-id",
                sheet_id,
                "--range",
                cell_range,
                "--value-render-option",
                value_render_option,
            ]
        )
        data = payload.get("data") or {}
        values = data.get("values")
        if values is not None:
            return values
        value_range = data.get("valueRange") or {}
        return value_range.get("values") or []

    def read_sheet_records(
        self,
        *,
        spreadsheet_token: str,
        sheet_id: str,
        header_row: int = 1,
        max_rows: int | None = None,
        value_render_option: str = "UnformattedValue",
    ) -> list[dict[str, Any]]:
        rows = self.read_sheet_table(
            spreadsheet_token=spreadsheet_token,
            sheet_id=sheet_id,
            header_row=header_row,
            max_rows=max_rows,
            value_render_option=value_render_option,
        )
        if not rows:
            return []
        headers = _dedupe_headers(rows[0])
        records: list[dict[str, Any]] = []
        for row in rows[1:]:
            record = {
                headers[index]: row[index] if index < len(row) else ""
                for index in range(len(headers))
            }
            if not any(str(value or "").strip() for value in record.values()):
                continue
            records.append(record)
        return records

    def read_sheet_table(
        self,
        *,
        spreadsheet_token: str,
        sheet_id: str,
        header_row: int = 1,
        max_rows: int | None = None,
        value_render_option: str = "UnformattedValue",
    ) -> list[list[Any]]:
        info = self.sheet_info(spreadsheet_token=spreadsheet_token)
        data = info.get("data") or {}
        target = self._select_sheet(_coerce_sheet_info(data), sheet_id)
        if not target:
            return self._read_sheet_table_without_info(
                spreadsheet_token=spreadsheet_token,
                sheet_id=sheet_id,
                header_row=header_row,
                max_rows=max_rows,
                value_render_option=value_render_option,
            )
        total_rows = int(target.get("row_count") or 0)
        total_cols = int(target.get("column_count") or 0)
        if total_rows <= 0 or total_cols <= 0:
            return self._read_sheet_table_without_info(
                spreadsheet_token=spreadsheet_token,
                sheet_id=sheet_id,
                header_row=header_row,
                max_rows=max_rows,
                value_render_option=value_render_option,
            )
        # max_rows 表示"数据行数"(不含表头),这里把表头开销补上。
        # 例: header_row=2, max_rows=30 → 读到第 31 行(表头1行+汇总1行+数据30行)。
        if max_rows is None:
            row_limit = total_rows
        else:
            # 表头占 header_row 行(第1~header_row行),数据从 header_row+1 开始
            row_limit = min(total_rows, header_row + max_rows)
        values: list[list[Any]] = []
        for start_row in range(header_row, row_limit + 1, SHEET_READ_BATCH_ROWS):
            end_row = min(row_limit, start_row + SHEET_READ_BATCH_ROWS - 1)
            batch_range = f"{col_name(0)}{start_row}:{col_name(total_cols - 1)}{end_row}"
            values.extend(
                self.read_sheet_values(
                    spreadsheet_token=spreadsheet_token,
                    sheet_id=sheet_id,
                    cell_range=batch_range,
                    value_render_option=value_render_option,
                )
            )
        return _trim_table(values)

    def _read_sheet_table_without_info(
        self,
        *,
        spreadsheet_token: str,
        sheet_id: str,
        header_row: int,
        max_rows: int | None,
        fallback_col_limit: int = 80,
        value_render_option: str = "UnformattedValue",
    ) -> list[list[Any]]:
        row_limit = max_rows or 5000
        values: list[list[Any]] = []
        for start_row in range(header_row, row_limit + 1, SHEET_READ_BATCH_ROWS):
            end_row = min(row_limit, start_row + SHEET_READ_BATCH_ROWS - 1)
            batch_range = f"{col_name(0)}{start_row}:{col_name(fallback_col_limit - 1)}{end_row}"
            batch = self.read_sheet_values(
                spreadsheet_token=spreadsheet_token,
                sheet_id=sheet_id,
                cell_range=batch_range,
                value_render_option=value_render_option,
            )
            if not batch or not any(_row_has_text(row) for row in batch):
                break
            values.extend(batch)
        return _trim_table(values)

    def read_sheet_dataframe(
        self,
        *,
        spreadsheet_token: str,
        sheet_id: str,
        header_row: int = 1,
        max_rows: int | None = None,
        value_render_option: str = "UnformattedValue",
    ) -> Any:
        import pandas as pd

        rows = self.read_sheet_table(
            spreadsheet_token=spreadsheet_token,
            sheet_id=sheet_id,
            header_row=header_row,
            max_rows=max_rows,
            value_render_option=value_render_option,
        )
        if not rows:
            return pd.DataFrame()
        headers = _dedupe_headers(rows[0])
        body = rows[1:]
        if not body:
            return pd.DataFrame(columns=headers)
        padded_body = [row[: len(headers)] + [""] * max(0, len(headers) - len(row)) for row in body]
        return pd.DataFrame(padded_body, columns=headers)

    def list_bitable_fields(self, *, base_token: str, table_id: str) -> list[dict[str, Any]]:
        offset = 0
        fields: list[dict[str, Any]] = []
        while True:
            payload = self._run_lark(
                [
                    "base",
                    "+field-list",
                    "--as",
                    self.identity,
                    "--base-token",
                    resolve_env_ref(base_token),
                    "--table-id",
                    table_id,
                    "--offset",
                    str(offset),
                    "--limit",
                    str(BITABLE_PAGE_LIMIT),
                ]
            )
            data = payload.get("data") or {}
            batch = data.get("fields") or data.get("items") or []
            normalized_batch = [self._normalize_field(f) for f in batch]
            fields.extend(f for f in normalized_batch if f is not None)
            has_more = bool(data.get("has_more")) or offset + len(batch) < int(
                data.get("total") or len(batch)
            )
            if not batch or not has_more:
                break
            offset += len(batch)
        return fields

    def list_bitable_records(
        self,
        *,
        base_token: str,
        table_id: str,
        field_ids: list[str] | None = None,
        view_id: str | None = None,
        limit: int = BITABLE_PAGE_LIMIT,
    ) -> list[dict[str, Any]]:
        if limit < 1 or limit > BITABLE_PAGE_LIMIT:
            raise ValueError(f"limit 必须在 1-{BITABLE_PAGE_LIMIT} 之间")
        offset = 0
        records: list[dict[str, Any]] = []
        while True:
            args = [
                "base",
                "+record-list",
                "--as",
                self.identity,
                "--format",
                "json",
                "--base-token",
                resolve_env_ref(base_token),
                "--table-id",
                table_id,
                "--offset",
                str(offset),
                "--limit",
                str(limit),
            ]
            if view_id:
                args.extend(["--view-id", view_id])
            for field_id in field_ids or []:
                args.extend(["--field-id", field_id])
            payload = self._run_lark(args)
            data = payload.get("data") or {}
            field_names = [str(field).strip() for field in data.get("fields") or field_ids or []]
            rows = data.get("data") or []
            record_ids = data.get("record_id_list") or []
            records.extend(self._rows_to_records(field_names, rows, record_ids))
            if not data.get("has_more") or not rows:
                break
            offset += len(rows)
        return records

    def _normalize_field(self, field: dict[str, Any]) -> dict[str, Any] | None:
        name = str(field.get("field_name") or field.get("name") or "").strip()
        field_id = str(field.get("field_id") or field.get("id") or "").strip()
        if not name:
            # 飞书偶尔返回空名称的系统保留字段，跳过而非 crash
            import warnings

            warnings.warn(f"飞书字段缺少名称，已跳过: {field}", stacklevel=2)
            return None
        return {
            "field_id": field_id,
            "name": name,
            "type": field.get("type"),
            "ui_type": field.get("ui_type") or field.get("uiType"),
            "property": field.get("property") or field.get("style") or {},
        }

    def _rows_to_records(
        self,
        field_names: list[str],
        rows: list[list[Any]],
        record_ids: list[str],
    ) -> list[dict[str, Any]]:
        records: list[dict[str, Any]] = []
        for index, row in enumerate(rows):
            fields: dict[str, Any] = {}
            for column, field_name in enumerate(field_names):
                value = row[column] if column < len(row) else ""
                fields[field_name] = normalize_bitable_value(value)
            records.append(
                {
                    "record_id": record_ids[index] if index < len(record_ids) else "",
                    "fields": fields,
                }
            )
        return records

    def _run_lark(self, args: list[str]) -> dict[str, Any]:
        last_error = ""
        for attempt in range(self.retries + 1):
            try:
                result = run_lark_capture(args, timeout=self.timeout_seconds)
            except subprocess.TimeoutExpired:
                last_error = f"飞书统一工具命令超时: {' '.join(args)}"
                if attempt == self.retries:
                    raise RuntimeError(last_error) from None
                time.sleep(self.retry_sleep_seconds)
                continue
            output = "\n".join(part for part in [result.stdout, result.stderr] if part).strip()
            if not output:
                last_error = f"飞书统一工具无输出: {' '.join(args)}"
                if attempt == self.retries:
                    raise RuntimeError(last_error)
                time.sleep(self.retry_sleep_seconds)
                continue
            try:
                payload = parse_json_output(output)
            except RuntimeError as exc:
                last_error = str(exc)
                if attempt == self.retries:
                    raise
                time.sleep(self.retry_sleep_seconds)
                continue
            if isinstance(payload, dict) and payload.get("ok") is False:
                error = payload.get("error") or {}
                message = (
                    json.dumps(error, ensure_ascii=False)
                    if error
                    else json.dumps(payload, ensure_ascii=False)
                )
                last_error = message
                retryable = any(hint in message.lower() for hint in RETRYABLE_HINTS)
                if retryable and attempt < self.retries:
                    # task-171: 90235 "Data not ready" 是飞书大表首次访问生成快照,
                    # 需要更长等待时间(快照生成通常2-6秒), 用递增 sleep 避免短重试无效。
                    if "data not ready" in message.lower() or "90235" in message:
                        time.sleep(self.retry_sleep_seconds * (attempt + 2))
                    else:
                        time.sleep(self.retry_sleep_seconds)
                    continue
                raise RuntimeError(f"飞书统一工具调用失败: {message}")
            if result.returncode != 0 and isinstance(payload, dict):
                message = json.dumps(payload, ensure_ascii=False)
                retryable = any(hint in message.lower() for hint in RETRYABLE_HINTS)
                if retryable and attempt < self.retries:
                    if "data not ready" in message.lower() or "90235" in message:
                        time.sleep(self.retry_sleep_seconds * (attempt + 2))
                    else:
                        time.sleep(self.retry_sleep_seconds)
                    continue
                raise RuntimeError(f"飞书统一工具退出码 {result.returncode}: {message}")
            if not isinstance(payload, dict):
                raise RuntimeError(f"飞书统一工具返回结构异常: {payload}")
            return payload
        raise RuntimeError(last_error or "飞书统一工具调用失败")

    @staticmethod
    def _looks_like_url(value: str) -> bool:
        return value.startswith("http://") or value.startswith("https://")

    @staticmethod
    def _query_value(url: str, key: str) -> str | None:
        values = parse_qs(urlparse(url).query).get(key) or []
        return str(values[0]).strip() if values else None

    @staticmethod
    def _select_sheet(sheets: list[dict[str, Any]], sheet_id: str | None) -> dict[str, Any] | None:
        if sheet_id:
            for sheet in sheets:
                if sheet.get("sheet_id") == sheet_id:
                    return sheet
        return sheets[0] if sheets else None


__all__ = [
    "BITABLE_PAGE_LIMIT",
    "BaseTarget",
    "FeishuReader",
    "SHEET_READ_BATCH_ROWS",
    "SheetTarget",
    "col_name",
    "normalize_bitable_value",
    "parse_json_output",
    "resolve_env_ref",
]
