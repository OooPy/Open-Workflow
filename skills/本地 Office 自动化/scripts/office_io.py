"""Preview local tables and fill plain-text placeholders in a new Word document."""

import argparse
import csv
import json
import re
from datetime import date, time
from io import BytesIO
from pathlib import Path
from zipfile import BadZipFile


def _document_class():
    from docx import Document

    return Document


def _mammoth_module():
    import mammoth

    return mammoth


def _pandas_module():
    import pandas as pd

    return pd


def preview_xlsx(file_path: Path, rows: int, sheet_name: str | None) -> dict:
    pd = _pandas_module()
    excel_file = pd.ExcelFile(file_path)
    selected_sheet = sheet_name or excel_file.sheet_names[0]
    frame = pd.read_excel(file_path, sheet_name=selected_sheet, dtype=object)
    frame = frame.where(frame.notna(), None)
    return {
        "kind": "xlsx",
        "file": str(file_path),
        "sheet_names": excel_file.sheet_names,
        "sheet": selected_sheet,
        "row_count": len(frame),
        "column_count": len(frame.columns),
        "columns": list(frame.columns),
        "preview_rows": frame.head(rows).to_dict(orient="records"),
    }


def preview_xls_or_text(file_path: Path, rows: int, sheet_name: str | None) -> dict:
    pd = _pandas_module()
    suffix = file_path.suffix.lower()
    if suffix == ".xls":
        excel_file = pd.ExcelFile(file_path)
        selected_sheet = sheet_name or excel_file.sheet_names[0]
        frame = pd.read_excel(file_path, sheet_name=selected_sheet, dtype=object)
        sheet_names = excel_file.sheet_names
    elif suffix == ".tsv":
        frame = pd.read_csv(file_path, sep="\t", dtype=object)
        selected_sheet = "tsv"
        sheet_names = [selected_sheet]
    else:
        frame = pd.read_csv(file_path, dtype=object)
        selected_sheet = "csv"
        sheet_names = [selected_sheet]
    frame = frame.where(frame.notna(), None)
    return {
        "kind": suffix.lstrip("."),
        "file": str(file_path),
        "sheet_names": sheet_names,
        "sheet": selected_sheet,
        "row_count": len(frame),
        "column_count": len(frame.columns),
        "columns": list(frame.columns),
        "preview_rows": frame.head(rows).to_dict(orient="records"),
    }


def preview_docx(file_path: Path, rows: int, include_html: bool) -> dict:
    document = _document_class()(str(file_path))
    paragraphs = [
        paragraph.text.strip()
        for paragraph in document.paragraphs
        if paragraph.text and paragraph.text.strip()
    ]
    tables = []
    for index, table in enumerate(document.tables, start=1):
        preview_rows = []
        for row in table.rows[:rows]:
            preview_rows.append([cell.text.strip() for cell in row.cells])
        column_count = len(table.rows[0].cells) if table.rows else 0
        tables.append(
            {
                "table_index": index,
                "row_count": len(table.rows),
                "column_count": column_count,
                "preview_rows": preview_rows,
            }
        )
    result = {
        "kind": "docx",
        "file": str(file_path),
        "paragraph_count": len(paragraphs),
        "paragraph_preview": paragraphs[:rows],
        "table_count": len(tables),
        "table_preview": tables[:rows],
    }
    if include_html:
        with file_path.open("rb") as handle:
            result["html"] = _mammoth_module().convert_to_html(handle).value
    return result


def _headers(path, sheet):
    if path.suffix.lower() in {".csv", ".tsv"}:
        if sheet is not None:
            raise ValueError("文本表格不能指定工作表")
        delimiter = "\t" if path.suffix.lower() == ".tsv" else ","
        with path.open("r", encoding="utf-8-sig", newline="") as handle:
            rows = csv.reader(handle, delimiter=delimiter, strict=True)
            headers = next(rows, [])
            for row in rows:
                if row and len(row) != len(headers):
                    raise ValueError(f"第 {rows.line_num} 行与表头列数不同")
    else:
        first = _pandas_module().read_excel(
            path, sheet_name=sheet or 0, header=None, nrows=1, keep_default_na=False
        )
        headers = [] if first.empty else list(first.iloc[0])
    if not headers or any(not str(h).strip() for h in headers):
        raise ValueError("首行需要完整的字段名")
    if len({str(h).strip() for h in headers}) != len(headers):
        raise ValueError("表头存在重复字段")


def preview(path, rows, sheet, required):
    if not 1 <= rows <= 100:
        raise ValueError("预览行数须在 1 至 100 之间")
    suffix = path.suffix.lower()
    if suffix == ".docx":
        if sheet or required:
            raise ValueError("Word 预览不支持工作表或列名选项")
        return preview_docx(path, rows, False)
    if suffix not in {".xlsx", ".xls", ".csv", ".tsv"}:
        raise ValueError("请提供 Excel、CSV、TSV 或 DOCX")
    _headers(path, sheet)
    reader = preview_xlsx if suffix == ".xlsx" else preview_xls_or_text
    result = reader(path, rows, sheet)
    result["columns"] = [str(h) for h in result["columns"]]
    result["preview_rows"] = [
        {str(k): v for k, v in row.items()} for row in result["preview_rows"]
    ]
    result["missing"] = [k for k in required if k not in result["columns"]]
    return result


FIELD = re.compile(r"\{\{([^{}\n]+)\}\}")


def apply_text_mapping(text, mapping):
    return FIELD.sub(lambda match: mapping[match[1]], text)


def replace_paragraph(paragraph, mapping: dict[str, str]) -> bool:
    original = paragraph.text
    updated = apply_text_mapping(original, mapping)
    if updated == original:
        return False
    for run in paragraph.runs:
        run.text = apply_text_mapping(run.text, mapping)
    if paragraph.text != updated:
        paragraph.text = updated
    return True


def _paragraphs(block):
    yield from block.paragraphs
    for table in block.tables:
        for row in table.rows:
            for cell in row.cells:
                yield from _paragraphs(cell)


def fill(template, mapping, output):
    if template.suffix.lower() != ".docx" or output.suffix.lower() != ".docx":
        raise ValueError("模板和输出文件均需为 DOCX")
    if output.exists():
        raise FileExistsError("指定输出已存在，请改用新文件名")
    if (
        not isinstance(mapping, dict)
        or not mapping
        or any(
            not isinstance(v, (str, int, float)) or "{{" in str(v) or "}}" in str(v)
            for v in mapping.values()
        )
    ):
        raise ValueError("请提供非空 JSON 对象，值为文字或数字且不能包含其他占位符")
    document = _document_class()(template)
    blocks = list(_paragraphs(document))
    keys = {k for p in blocks for k in FIELD.findall(p.text)}
    if keys != mapping.keys():
        raise ValueError(
            f"缺少字段 {sorted(keys - mapping.keys())}，未使用字段 {sorted(mapping.keys() - keys)}"
        )
    for p in blocks:
        if FIELD.search(p.text) and p._p.xpath(
            ".//w:drawing|.//w:hyperlink|.//w:fldChar|.//w:object|.//w:pict"
        ):
            raise ValueError("请将占位符移到不含图片、链接和域的纯文本段落")
    values = {k: str(v) for k, v in mapping.items()}
    changed = sum(replace_paragraph(p, values) for p in blocks if FIELD.search(p.text))
    buf = BytesIO()
    document.save(buf)
    payload = buf.getvalue()
    saved = _document_class()(BytesIO(payload))
    if [p.text for p in _paragraphs(saved)] != [p.text for p in blocks]:
        raise ValueError("输出内容核对失败")
    with output.open("xb") as file:
        file.write(payload)
    if output.read_bytes() != payload:
        raise OSError("输出与预览不符")
    return {"changed": changed, "fields": sorted(keys), "output": str(output)}


def _serialized(value):
    if isinstance(value, (date, time)):
        return value.isoformat()
    return str(value)


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="本地预览表格与文档，按字段生成 Word 副本"
    )
    subs = parser.add_subparsers(dest="action", required=True)
    view = subs.add_parser("preview", help="读取前几行和列名")
    view.add_argument("path", type=Path)
    view.add_argument("--sheet")
    view.add_argument("--rows", type=int, default=5)
    view.add_argument("--require", nargs="+", default=[])
    create = subs.add_parser("fill", help="填充正文和表格中的双花括号字段")
    create.add_argument("path", type=Path)
    create.add_argument("mapping", type=Path)
    create.add_argument("output", type=Path)
    opts = parser.parse_args(argv)
    try:
        if opts.action == "preview":
            result = preview(opts.path, opts.rows, opts.sheet, opts.require)
        else:
            fields = json.loads(opts.mapping.read_text(encoding="utf-8-sig"))
            result = fill(opts.path, fields, opts.output)
        print(
            json.dumps(
                result,
                ensure_ascii=False,
                indent=2,
                default=_serialized,
                allow_nan=False,
            )
        )
        return int(bool(result.get("missing")))
    except (OSError, ValueError, csv.Error, BadZipFile) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    raise SystemExit(main())
