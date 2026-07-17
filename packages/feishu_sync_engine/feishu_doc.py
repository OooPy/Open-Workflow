"""飞书云文档(docx/wiki)读写能力 —— 块树/文字/图片/内嵌表格 + 块写入(纯能力,零业务依赖)。

补齐 ``feishu_sheet.py``(Sheets)和 ``feishu_sync.py``(Bitable)之外的第三类:
云文档读写。覆盖实测验证的内容:

读取:
- 文字/标题/列表/代码块 → 拍平为可读 Markdown(``extract_text``)
- 图片块(block_type=27)→ 列举 + 下载落盘(``extract_images``/``download_image``)
- 内嵌电子表格(block_type=30)→ 自动发现 + 复用 ``values_from_sheet`` 读单元格

写入(2026-07-10 新增):
- ``create_document_blocks`` → 在文档末尾(或指定父块下)追加块
- ``make_text_block`` / ``make_heading_block`` / ``make_bullet_block`` /
  ``make_divider_block`` → 构建常用块结构,无需手拼 JSON

调用路径统一走 ``lark_cli.run_lark_api_json``(lark-cli 子进程,``--as user``,
凭证由 lark-cli profile 管理),与 feishu-tool CLI 同源,不引入 tenant token 机制
—— 文档/图片读写是 user 授权场景更通用。

已知限制(实测踩坑,见各函数 docstring):
- 直接粘贴成「嵌入对象」的 Excel 读不到(飞书 API 90215 not found sheetId),
  ``read_embedded_sheet`` 捕获后归入不可读列表,不中断。
- wiki URL/裸 wiki token 必须经 ``resolve_doc_token`` 转 obj_token,
  否则 /docx/v1/documents blocks API 报错。
- 含中文的 POST body 由 ``lark_cli.run_lark_api_json`` 自动走 ``--data @file``
  绕 Windows cmd.exe GBK 编码坑,调用方无需关心。

任务溯源:飞书云文档读取能力固化(2026-07-09);块写入能力(2026-07-10)。
"""

from __future__ import annotations

import base64
import re
from pathlib import Path
from typing import Any, Callable

from .lark_cli import parse_json_output, run_lark_api_json

# ───────────────────────────── 写闸(模块独立注入) ─────────────────────────────
# 沿用 feishu_sheet.py / feishu_sync.py 的 _WRITE_GUARD 模式:默认不拦,
# 调用方调 set_doc_write_guard 注入自定义审批闸。

_WRITE_GUARD: Callable[..., None] | None = None


def set_doc_write_guard(guard: Callable[..., None] | None) -> None:
    """注入外部写审批回调(由业务侧 adapter 在启动时调用)。

    用别名 ``set_doc_write_guard`` 避免与 ``feishu_sheet.set_write_guard`` 的
    ``__init__`` 导出名冲突(两个模块的 guard 状态各自独立)。
    """
    global _WRITE_GUARD
    _WRITE_GUARD = guard


def _check_write(provider: str, target: str, action: str) -> None:
    if _WRITE_GUARD is not None:
        _WRITE_GUARD(provider=provider, target=target, action=action)


# ───────────────────────────── token 解析 ─────────────────────────────


def resolve_doc_token(doc_id_or_url: str) -> tuple[str, str]:
    """把文档 URL/裸 token 解析为 (doc_token, doc_type)。

    支持三种输入:
    - docx URL: ``https://xxx.feishu.cn/docx/{token}`` → (token, "docx")
    - wiki URL/裸 wiki token: ``https://xxx.feishu.cn/wiki/{token}`` 或裸 token
      → 调 ``/wiki/v2/spaces/get_node?token=`` 拿 obj_token + obj_type
    - 裸 docx token → 直接返回(假定 docx)

    wiki 节点必须转 obj_token,否则 blocks API 会报 token 类型不符。
    """
    text = str(doc_id_or_url or "").strip()
    if not text:
        raise ValueError("resolve_doc_token 收到空输入")

    # 从 URL 提取 token
    docx_match = re.search(r"/docx/([A-Za-z0-9]+)", text)
    wiki_match = re.search(r"/wiki/([A-Za-z0-9]+)", text)

    if docx_match:
        return docx_match.group(1), "docx"

    wiki_token = wiki_match.group(1) if wiki_match else text
    # 走 wiki 节点解析(裸 token 也走这里,让 API 判类型)
    payload = run_lark_api_json(
        "GET",
        "/wiki/v2/spaces/get_node",
        params={"token": wiki_token},
        as_identity="user",
    )
    data = payload.get("data") or payload
    node = data.get("node") or {}
    obj_token = str(node.get("obj_token") or "").strip()
    obj_type = str(node.get("obj_type") or "").strip()
    if not obj_token:
        raise RuntimeError(f"wiki 节点解析失败,未拿到 obj_token: {payload}")
    return obj_token, obj_type or "docx"


# ───────────────────────────── 块树读取 ─────────────────────────────


def read_document_blocks(doc_token: str) -> list[dict[str, Any]]:
    """读取文档全部块,自动分页。

    GET /docx/v1/documents/{doc_token}/blocks?page_size=500&document_revision_id=-1
    document_revision_id=-1 表示最新版本。返回原始块列表(含 block_type/children/
    text/heading/image/sheet 等各类型字段),顺序为文档出现顺序。
    """
    blocks: list[dict[str, Any]] = []
    page_token: str | None = None
    while True:
        params: dict[str, Any] = {
            "page_size": 500,
            "document_revision_id": -1,
        }
        if page_token:
            params["page_token"] = page_token
        payload = run_lark_api_json(
            "GET",
            f"/docx/v1/documents/{doc_token}/blocks",
            params=params,
            as_identity="user",
        )
        data = payload.get("data") or payload
        items = data.get("items") or []
        blocks.extend(items)
        page_token = data.get("page_token") or ""
        has_more = data.get("has_more")
        if not has_more or not page_token:
            break
    return blocks


# ───────────────────────────── 文字提取 ─────────────────────────────

# block_type → Markdown 渲染。None=跳过, str=模板(含 {content})。
# 参考: 飞书 docx block_type 定义
#   1=page 2=text 3-11=heading1-9 12=bullet 13=ordered list 14=code
#   15=quote 17=todo 19=callout 22=divider 27=image 30=sheet
_HEADING_LEVELS = {3: 1, 4: 2, 5: 3, 6: 4, 7: 5, 8: 6, 9: 7, 10: 8, 11: 9}


def _block_text(block: dict[str, Any]) -> str:
    """从块的 text/heading/list 元素里拼出纯文本内容。"""
    for key in (
        "text",
        "heading1",
        "heading2",
        "heading3",
        "heading4",
        "heading5",
        "heading6",
        "heading7",
        "heading8",
        "heading9",
    ):
        section = block.get(key)
        if not isinstance(section, dict):
            continue
        elements = section.get("elements") or []
        parts: list[str] = []
        for el in elements:
            run = el.get("text_run")
            if run and run.get("content"):
                parts.append(run["content"])
            elif el.get("content"):  # heading 块有时直接用 content
                parts.append(el["content"])
        return "".join(parts)
    # ordered/bullet list 块
    for lk in ("bullet", "ordered"):
        section = block.get(lk)
        if isinstance(section, dict):
            return _block_text(section)  # 递归取 text
    return ""


def extract_text(blocks: list[dict[str, Any]]) -> str:  # noqa: C901 - 块类型渲染分支多，已知技术债
    """把块列表拍平为可读 Markdown 字符串。

    标题用 ``#`` 层级,列表用 ``-``/``1.``,代码用围栏,图片/表格用占位标记。
    page 块(block_type=1)跳过(它是文档根容器)。
    """
    lines: list[str] = []
    for b in blocks:
        bt = b.get("block_type")
        if bt == 1:  # page 根容器
            continue
        if bt in _HEADING_LEVELS:
            level = _HEADING_LEVELS[bt]
            content = _block_text(b)
            if content.strip():
                lines.append(f"{'#' * level} {content.strip()}")
        elif bt == 2:  # text
            content = _block_text(b)
            if content.strip():
                lines.append(content.strip())
        elif bt in (12, 13, 15):  # bullet / ordered / quote
            content = _block_text(b)
            if content.strip():
                prefix = "- " if bt == 12 else ("1. " if bt == 13 else "> ")
                lines.append(f"{prefix}{content.strip()}")
        elif bt == 14:  # code
            content = _block_text(b)
            if content.strip():
                lines.append(f"```\n{content}\n```")
        elif bt == 17:  # todo
            content = _block_text(b)
            done = (b.get("todo") or {}).get("style", {})
            check = "[x]" if done.get("done") else "[ ]"
            if content.strip():
                lines.append(f"- {check} {content.strip()}")
        elif bt == 22:  # divider
            lines.append("---")
        elif bt == 27:  # image
            img = b.get("image") or {}
            media = img.get("token", "")
            lines.append(f"[图片: {media}]")
        elif bt == 30:  # 内嵌电子表格
            sheet = b.get("sheet") or {}
            token = sheet.get("token", "")
            lines.append(f"[内嵌表格: {token}]")
        elif bt == 31:  # 文档原生表格
            lines.append("[文档表格]")
        # 其它类型(43=白板 24/25=grid 等)暂不渲染文字
    return "\n\n".join(lines)


# ───────────────────────────── 图片 ─────────────────────────────


def extract_images(blocks: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """筛出图片块(block_type=27),返回元数据列表。

    每项: ``{block_id, media_id, width, height, align}``。
    media_id 即 block.image.token,供 ``download_image`` 使用。
    """
    images: list[dict[str, Any]] = []
    for b in blocks:
        if b.get("block_type") != 27:
            continue
        img = b.get("image") or {}
        images.append(
            {
                "block_id": b.get("block_id", ""),
                "media_id": img.get("token", ""),
                "width": img.get("width"),
                "height": img.get("height"),
                "align": img.get("align"),
            }
        )
    return images


def download_image(media_id: str, dest_dir: str | Path) -> Path:
    """下载图片资源到本地,返回 PNG/JPG 路径。

    走 feishu-tool ``get_feishu_image_resource``(返回 ``{"base64": "..."}``),
    解码后落盘。文件名用 media_id,扩展名默认 .png(飞书图片资源统一 PNG)。

    调用前预检 feishu-tool user 鉴权（auth_guard）：refresh_token 过期时友好报错，
    不会任务跑到一半才因 token 失效崩溃。
    """
    media_id = str(media_id or "").strip()
    if not media_id:
        raise ValueError("download_image 收到空 media_id")
    dest = Path(dest_dir)
    dest.mkdir(parents=True, exist_ok=True)

    # 预检 feishu-tool 鉴权（refresh_token 过期时友好报错，不等到中途崩溃）
    from .auth_guard import ensure_feishu_tool_auth_ready

    ensure_feishu_tool_auth_ready()

    # feishu-tool CLI(与 get_feishu_image_resource 同源,返回 {"base64":"..."})。
    # Windows 下 Python subprocess 不继承 shell 的 PATH,需显式解析可执行文件路径。
    import shutil
    import subprocess

    tool = shutil.which("feishu-tool") or shutil.which("feishu-tool.cmd")
    if not tool:
        raise RuntimeError("未找到 feishu-tool,请确认 npm install -g feishu-mcp 已装且在 PATH")
    result = subprocess.run(
        [tool, "get_feishu_image_resource", json_dumps({"mediaId": media_id})],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=60,
    )
    out = result.stdout.strip()
    payload = parse_json_output(out) if out else {}
    b64 = payload.get("base64")
    if not b64:
        raise RuntimeError(f"图片下载失败 media_id={media_id}: {out[:200]}")
    img_path = dest / f"{media_id}.png"
    img_path.write_bytes(base64.b64decode(b64))
    return img_path


# ───────────────────────────── 内嵌电子表格 ─────────────────────────────

# block_type=30 的 sheet.token 格式: "{spreadsheetToken}_{sheetId}"
# 用最后一个下划线切分(sheetId 不含下划线,spreadsheetToken 可能含)
_SHEET_TOKEN_RE = re.compile(r"^(.+)_(\w+)$")


def extract_embedded_sheets(blocks: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """筛出内嵌电子表格块(block_type=30),解析出 spreadsheet_token + sheet_id。

    每项: ``{block_id, spreadsheet_token, sheet_id, raw_token, position}``。
    position 是该块在 blocks 列表中的序号(用于定位上下文)。
    解析不了的 token 原样保留在 raw_token,sheet_id 为空。
    """
    sheets: list[dict[str, Any]] = []
    for idx, b in enumerate(blocks):
        if b.get("block_type") != 30:
            continue
        sheet = b.get("sheet") or {}
        raw_token = str(sheet.get("token") or "")
        match = _SHEET_TOKEN_RE.match(raw_token)
        if match:
            spreadsheet_token, sheet_id = match.group(1), match.group(2)
        else:
            spreadsheet_token, sheet_id = raw_token, ""
        sheets.append(
            {
                "block_id": b.get("block_id", ""),
                "spreadsheet_token": spreadsheet_token,
                "sheet_id": sheet_id,
                "raw_token": raw_token,
                "position": idx,
            }
        )
    return sheets


def _sheet_grid_size(spreadsheet_token: str, sheet_id: str) -> tuple[int, int]:
    """从 sheet 元数据拿行列数。返回 (row_count, column_count)。"""
    payload = run_lark_api_json(
        "GET",
        f"/sheets/v3/spreadsheets/{spreadsheet_token}/sheets/{sheet_id}",
        as_identity="user",
    )
    data = payload.get("data") or payload
    sheet = data.get("sheet") or {}
    grid = sheet.get("grid_properties") or {}
    return int(grid.get("row_count", 50)), int(grid.get("column_count", 20))


def read_embedded_sheet(spreadsheet_token: str, sheet_id: str) -> dict[str, Any]:
    """读取一个内嵌 sheet 的全部单元格。

    先用 ``_sheet_grid_size`` 拿行列数,再走 ``values_from_sheet`` 读。
    返回 ``{ok: bool, sheet_id, rows: list[list], error?: str}``。

    容错:飞书 90215 "not found sheetId"(直接粘贴的 Excel 嵌入对象读不到)
    → ok=False, error 记录原因,不抛异常。
    """
    # 延迟 import 避免循环
    from .feishu_sheet import values_from_sheet

    try:
        row_count, col_count = _sheet_grid_size(spreadsheet_token, sheet_id)
    except Exception as e:
        # grid 元数据也拿不到,多半是嵌入对象
        msg = str(e)
        if "90215" in msg or "not found" in msg.lower():
            return {
                "ok": False,
                "sheet_id": sheet_id,
                "rows": [],
                "error": "嵌入对象不可读(90215): 直接粘贴的Excel未落地为飞书原生单元格",
            }
        return {"ok": False, "sheet_id": sheet_id, "rows": [], "error": msg[:200]}

    try:
        rows = values_from_sheet(
            spreadsheet_token,
            sheet_id,
            0,
            max(row_count - 1, 0),
            0,
            max(col_count - 1, 0),
            render_option="ToString",
        )
        return {"ok": True, "sheet_id": sheet_id, "rows": rows}
    except Exception as e:
        msg = str(e)
        if "90215" in msg or "not found" in msg.lower():
            return {
                "ok": False,
                "sheet_id": sheet_id,
                "rows": [],
                "error": "嵌入对象不可读(90215): 直接粘贴的Excel未落地为飞书原生单元格",
            }
        return {"ok": False, "sheet_id": sheet_id, "rows": [], "error": msg[:200]}


# ───────────────────────────── 顶层编排 ─────────────────────────────


def read_document_all(
    doc_id_or_url: str,
    *,
    download_images_dir: str | Path | None = None,
) -> dict[str, Any]:
    """一步提取文档全部内容。

    参数:
        doc_id_or_url: docx URL / wiki URL / 裸 token
        download_images_dir: 给定则把所有图片下载到此目录;None 则只列元数据不下载

    返回结构::

        {
          "doc_token": str,           # 解析后的 obj_token
          "doc_type": str,            # "docx" / "wiki" / ...
          "title": str,               # 文档标题(从 doc info 拿)
          "text": str,                # 拍平的 Markdown 文字
          "images": [                 # 图片元数据(download_images_dir 给定时追加 local_path)
            {"block_id","media_id","width","height","align","local_path"?}
          ],
          "embedded_sheets": [        # 内嵌电子表格
            {"block_id","spreadsheet_token","sheet_id","position",
             "data":{"ok","sheet_id","rows","error?"}}
          ],
          "unreadable": [             # 读不到的内容汇总,让 Boss 知道缺什么
            {"type":"sheet"/"image","ref":"...","error":"..."}
          ],
        }
    """
    unreadable: list[dict[str, str]] = []

    doc_token, doc_type = resolve_doc_token(doc_id_or_url)

    # 文档标题
    title = ""
    try:
        info = run_lark_api_json(
            "GET",
            f"/docx/v1/documents/{doc_token}",
            as_identity="user",
        )
        title = ((info.get("data") or {}).get("document") or {}).get("title", "")
    except Exception:
        pass  # 标题拿不到不阻断

    blocks = read_document_blocks(doc_token)
    text = extract_text(blocks)

    # 图片
    images = extract_images(blocks)
    if download_images_dir:
        for img in images:
            try:
                img["local_path"] = str(download_image(img["media_id"], download_images_dir))
            except Exception as e:
                img["local_path"] = ""
                unreadable.append(
                    {
                        "type": "image",
                        "ref": img["media_id"],
                        "error": str(e)[:200],
                    }
                )

    # 内嵌表格
    embedded = extract_embedded_sheets(blocks)
    for item in embedded:
        if not item["sheet_id"]:
            item["data"] = {"ok": False, "rows": [], "error": "token 格式无法解析 sheet_id"}
            unreadable.append(
                {
                    "type": "sheet",
                    "ref": item["raw_token"],
                    "error": "token 格式无法解析 sheet_id",
                }
            )
            continue
        result = read_embedded_sheet(item["spreadsheet_token"], item["sheet_id"])
        item["data"] = result
        if not result["ok"]:
            unreadable.append(
                {
                    "type": "sheet",
                    "ref": f"{item['spreadsheet_token']}_{item['sheet_id']}",
                    "error": result.get("error", "未知错误"),
                }
            )

    return {
        "doc_token": doc_token,
        "doc_type": doc_type,
        "title": title,
        "text": text,
        "images": images,
        "embedded_sheets": embedded,
        "unreadable": unreadable,
    }


# ───────────────────────────── 辅助 ─────────────────────────────


def json_dumps(obj: Any) -> str:
    """ensure_ascii=False 的 json.dumps,供 CLI 参数传递。"""
    import json

    return json.dumps(obj, ensure_ascii=False)


# ───────────────────────────── 块写入 ─────────────────────────────
# 飞书 docx block_type 定义(与读取侧 _HEADING_LEVELS 对齐):
#   2=text 3-11=heading1-9 12=bullet 13=ordered 14=code 15=quote
#   17=todo 22=divider 27=image 30=sheet
# 写入端点: POST /docx/v1/documents/{doc_token}/blocks/{block_id}/children
# body: {"children": [...], "index": -1}  # index=-1 追加到末尾

# heading level → block_type(读取侧 _HEADING_LEVELS 的逆映射)
_HEADING_BLOCK_TYPES = {1: 3, 2: 4, 3: 5, 4: 6, 5: 7, 6: 8, 7: 9, 8: 10, 9: 11}


def make_text_block(content: str) -> dict[str, Any]:
    """构建正文块(block_type=2)。"""
    return {
        "block_type": 2,
        "text": {
            "elements": [{"text_run": {"content": content}}],
            "style": {},
        },
    }


def make_heading_block(content: str, level: int = 3) -> dict[str, Any]:
    """构建标题块(block_type=3-11,对应 heading1-9)。

    level=3 → 三级标题(heading3, block_type=5),沉淀结论库的可搜索锚点。
    """
    if level not in _HEADING_BLOCK_TYPES:
        raise ValueError(f"heading level 必须在 1-9,收到 {level}")
    block_type = _HEADING_BLOCK_TYPES[level]
    key = f"heading{level}"
    return {
        "block_type": block_type,
        key: {
            "elements": [{"text_run": {"content": content}}],
            "style": {},
        },
    }


def make_bullet_block(content: str) -> dict[str, Any]:
    """构建无序列表块(block_type=12)。"""
    return {
        "block_type": 12,
        "bullet": {
            "elements": [{"text_run": {"content": content}}],
            "style": {},
        },
    }


def make_ordered_block(content: str) -> dict[str, Any]:
    """构建有序列表块(block_type=13)。"""
    return {
        "block_type": 13,
        "ordered": {
            "elements": [{"text_run": {"content": content}}],
            "style": {},
        },
    }


def make_divider_block() -> dict[str, Any]:
    """构建分隔线块(block_type=22)。"""
    return {"block_type": 22, "divider": {}}


def _root_block_id(doc_token: str) -> str:
    """获取文档根 page 块的 block_id(block_type=1)。

    写入新块时需要指定父块;根 page 块是整个文档的容器,
    parent_block_id=None 时默认追加到根块下(=文档末尾)。
    """
    blocks = read_document_blocks(doc_token)
    for b in blocks:
        if b.get("block_type") == 1:
            return str(b.get("block_id") or "")
    raise RuntimeError(f"文档 {doc_token} 未找到根 page 块(block_type=1)")


def create_document_blocks(
    doc_id_or_url: str,
    children: list[dict[str, Any]],
    *,
    parent_block_id: str | None = None,
    index: int = -1,
) -> dict[str, Any]:
    """在文档指定父块下创建子块(追加内容)。

    POST /docx/v1/documents/{doc_token}/blocks/{block_id}/children
    body: {"children": [...], "index": -1}  # index=-1 追加到末尾

    - ``parent_block_id=None`` 时取文档根 page 块(先 GET blocks 拿 block_type=1 的 block_id)。
    - ``children`` 里每个块需含 block_type + 对应类型字段(text/heading3/bullet 等),
      用 ``make_text_block`` / ``make_heading_block`` 等辅助函数构建。
    - 含中文 body 由 ``run_lark_api_json`` 自动走 ``--data @file`` 绕 cmd.exe GBK 坑,
      调用方无需关心。

    返回飞书 API 完整 payload(``data.children`` 含已创建的块及服务端分配的 block_id)。
    """
    doc_token, _ = resolve_doc_token(doc_id_or_url)
    parent = parent_block_id or _root_block_id(doc_token)
    _check_write("feishu_doc", f"{doc_token}:{parent}", "create_blocks")
    payload = run_lark_api_json(
        "POST",
        f"/docx/v1/documents/{doc_token}/blocks/{parent}/children",
        params={"document_revision_id": -1},
        data={"children": children, "index": index},
        as_identity="user",
    )
    if payload.get("code", 0) != 0:
        raise RuntimeError(f"飞书 docx 写块失败: {payload}")
    return payload
