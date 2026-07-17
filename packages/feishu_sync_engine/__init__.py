"""飞书同步引擎 —— 可复用的飞书读写能力包。

本包提供飞书平台的通用能力，不含任何业务表 ID 绑定
（app_token / table_id / sheet_id 由调用方作为参数或配置传入）。

子模块：
- ``lark_cli``      : lark-cli 子进程封装（命令构建/执行/JSON解析/重试/profile）
- ``auth_guard``    : 双栈鉴权统一预检（lark-cli + feishu-tool）
- ``feishu_sheet``  : 电子表格（Sheets）单元格读写/批量/注释
- ``feishu_sync``   : 多维表格（Bitable）通用 CRUD + FeishuClient
- ``feishu_doc``    : 云文档（docx/wiki）块树/文字/图片/内嵌表格读写
- ``feishu_reader`` : 高层读取封装类 ``FeishuReader``
- ``field_mapping`` : field_id 锚点字段映射（纯函数，解决列改名/换序漂移）

写操作的「外部写入审批」由调用方注入（``set_write_guard`` 回调），
本包默认不拦写。

依赖：见 ``requirements.txt``（requests / pandas / duckdb / openpyxl）。
运行时另需 npm 工具 ``lark-cli``（``@larksuite/cli``），见 docs/飞书环境准备.md。
"""

from __future__ import annotations

from importlib import import_module
from typing import Any

# 延迟 import：避免预加载副作用，只在访问符号时才 import 对应子模块。
_EXPORTS = {
    # lark_cli.py
    "run_lark": ".lark_cli",
    "run_lark_json": ".lark_cli",
    "run_lark_json_safe": ".lark_cli",
    "run_lark_api_json": ".lark_cli",
    "run_lark_capture": ".lark_cli",
    "resolve_lark_cli": ".lark_cli",
    "resolve_feishu_tool_path": ".lark_cli",
    "default_tool_path": ".lark_cli",
    "parse_json_output": ".lark_cli",
    "load_json_arg": ".lark_cli",
    "enforce_base_batch_payload_limit": ".lark_cli",
    # auth_guard.py
    "ensure_lark_auth_ready": ".auth_guard",
    "ensure_feishu_tool_auth_ready": ".auth_guard",
    "ensure_feishu_auth_ready": ".auth_guard",
    "check_lark_auth": ".auth_guard",
    "check_feishu_tool_auth": ".auth_guard",
    "check_feishu_auth_all": ".auth_guard",
    "AuthExpiredError": ".auth_guard",
    # feishu_sheet.py
    "values_from_sheet": ".feishu_sheet",
    "read_range_data": ".feishu_sheet",
    "write_cells": ".feishu_sheet",
    "set_cell_comment": ".feishu_sheet",
    "set_cell_comments": ".feishu_sheet",
    "get_cell_comment": ".feishu_sheet",
    "col_name": ".feishu_sheet",
    "normalize_write_value": ".feishu_sheet",
    "resolve_env_ref": ".feishu_sheet",
    "set_write_guard": ".feishu_sheet",
    # feishu_sync.py
    "FeishuClient": ".feishu_sync",
    "FeishuSync": ".feishu_sync",
    "FeishuCredentials": ".feishu_sync",
    "get_tenant_access_token": ".feishu_sync",
    "feishu_auth_headers": ".feishu_sync",
    "feishu_get_json": ".feishu_sync",
    "feishu_post_json": ".feishu_sync",
    # feishu_doc.py
    "resolve_doc_token": ".feishu_doc",
    "read_document_blocks": ".feishu_doc",
    "extract_text": ".feishu_doc",
    "extract_images": ".feishu_doc",
    "download_image": ".feishu_doc",
    "extract_embedded_sheets": ".feishu_doc",
    "read_embedded_sheet": ".feishu_doc",
    "read_document_all": ".feishu_doc",
    "create_document_blocks": ".feishu_doc",
    "make_text_block": ".feishu_doc",
    "make_heading_block": ".feishu_doc",
    "make_bullet_block": ".feishu_doc",
    "make_ordered_block": ".feishu_doc",
    "make_divider_block": ".feishu_doc",
    "set_doc_write_guard": ".feishu_doc",
    # feishu_reader.py
    "FeishuReader": ".feishu_reader",
    "SheetTarget": ".feishu_reader",
    "BaseTarget": ".feishu_reader",
    # field_mapping.py
    "FieldEntry": ".field_mapping",
    "AddedColumn": ".field_mapping",
    "ReconcileResult": ".field_mapping",
    "load_registry": ".field_mapping",
    "save_registry": ".field_mapping",
    "reconcile_fields": ".field_mapping",
    "build_row_by_field_id": ".field_mapping",
}

__all__ = sorted(_EXPORTS)


def __getattr__(name: str) -> Any:
    module_name = _EXPORTS.get(name)
    if module_name is None:
        raise AttributeError(name)
    value = getattr(import_module(module_name, __name__), name)
    globals()[name] = value
    return value
