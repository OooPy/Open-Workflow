"""为指定完整货号预览补图，Windows 桌面 Excel 可另存带链接的副本。"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import tempfile
from contextlib import contextmanager
from io import BytesIO
from pathlib import Path
from urllib.parse import unquote, urlsplit

from openpyxl import load_workbook
from PIL import Image, ImageOps

THUMBNAIL_PIXELS = 96
THUMBNAIL_MAX_BYTES = 15 * 1024
_JPEG_QUALITIES = (78, 70, 62, 54, 46, 38)
EXTENSIONS = {".png", ".jpg", ".jpeg", ".webp"}
MAX_BOOK_BYTES = 50 * 1024 * 1024


def make_thumbnail(source: Path, output: Path) -> Path:
    """生成白底等比缩略图，限制单图体积。"""
    source = Path(source)
    output = Path(output)
    with Image.open(source) as opened:
        opened.load()
        rgba = opened.convert("RGBA")

    flattened = Image.new("RGBA", rgba.size, "white")
    flattened.alpha_composite(rgba)
    contained = ImageOps.contain(
        flattened.convert("RGB"),
        (THUMBNAIL_PIXELS, THUMBNAIL_PIXELS),
        method=Image.Resampling.LANCZOS,
    )
    canvas = Image.new("RGB", (THUMBNAIL_PIXELS, THUMBNAIL_PIXELS), "white")
    position = (
        (THUMBNAIL_PIXELS - contained.width) // 2,
        (THUMBNAIL_PIXELS - contained.height) // 2,
    )
    canvas.paste(contained, position)

    output.parent.mkdir(parents=True, exist_ok=True)
    for quality in _JPEG_QUALITIES:
        canvas.save(output, format="JPEG", optimize=True, quality=quality)
        if output.stat().st_size <= THUMBNAIL_MAX_BYTES:
            return output
    raise RuntimeError("缩略图无法压缩到 15KiB 以内")


def digest(path: Path):
    with path.open("rb") as stream:
        h = hashlib.sha256()
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def column(ws, title):
    matches = [c.column for c in ws[1] if str(c.value).strip() == title]
    if len(matches) != 1:
        raise ValueError(f"首行列名须存在且唯一，待核列为 {title}")
    return matches[0]


def text(value):
    return "" if value is None else str(value).strip()


def available_images(folder: Path):
    files = {}
    for f in sorted(folder.iterdir()):
        if f.suffix.lower() in EXTENSIONS and f.is_file() and not f.is_symlink():
            files.setdefault(f.stem, []).append(f)
    return files


def choose_image(sku, files):
    choices = files.get(sku, [])
    if not choices:
        return {"status": "missing_image"}
    if len(choices) > 1:
        return {"status": "ambiguous_image"}
    path = choices[0]
    try:
        with Image.open(path) as im:
            im.load()
        return {"status": "ready", "image": path.name, "image_sha256": digest(path)}
    except (OSError, ValueError, Image.DecompressionBombError):
        return {"status": "invalid_image"}


def preview(
    source: Path, folder: Path, skus: list[str], sheet="货盘", sku_title="货号", image_title="图"
):
    if source.suffix.lower() != ".xlsx" or source.stat().st_size > MAX_BOOK_BYTES:
        raise ValueError("只处理不超过 50 MiB 的 xlsx 文件")
    if not skus or not all(sku.strip() for sku in skus):
        raise ValueError("必须指定完整货号")
    if sku_title == image_title:
        raise ValueError("请分别指定货号列与图列")
    requested = list(dict.fromkeys(s.strip() for s in skus))
    files = available_images(folder)
    payload = source.read_bytes()
    wb = load_workbook(BytesIO(payload), data_only=False)
    try:
        if sheet not in wb.sheetnames:
            raise ValueError("工作表不存在")
        ws = wb[sheet]
        code_col = column(ws, sku_title)
        picture_col = column(ws, image_title)
        anchors = {
            (image.anchor._from.row + 1, image.anchor._from.col + 1)
            for image in ws._images
            if hasattr(image.anchor, "_from")
        }
        seen = set()
        images = {}
        rows = []
        for row in range(2, ws.max_row + 1):
            code = ws.cell(row, code_col)
            sku = text(code.value)
            if code.data_type == "f" or sku not in requested:
                continue
            seen.add(sku)
            target = ws.cell(row, picture_col)
            info = {"row": row, "sku": sku}
            if (row, picture_col) in anchors or target.value is not None or target.hyperlink:
                info["status"] = "occupied"
            elif target.coordinate in ws.merged_cells or code.coordinate in ws.merged_cells:
                info["status"] = "merged"
            else:
                if sku not in images:
                    images[sku] = choose_image(sku, files)
                info.update(images[sku])
            rows.append(info)
        return {
            "book_sha256": hashlib.sha256(payload).hexdigest(),
            "sheet": sheet,
            "sku_col": code_col,
            "image_col": picture_col,
            "rows": rows,
            "not_found": [s for s in requested if s not in seen],
        }
    finally:
        wb.close()


@contextmanager
def excel_book(path, read_only):
    """Use a separate Excel instance. Never attach to the user's open session."""
    if os.name != "nt":
        raise RuntimeError("写入需要 Windows 桌面 Excel 和 pywin32")
    try:
        import pythoncom
        from win32com.client import DispatchEx
    except ImportError as exc:
        raise RuntimeError("请先安装 pywin32 并确认有桌面 Excel") from exc
    pythoncom.CoInitialize()
    try:
        app = DispatchEx("Excel.Application")
        try:
            app.Visible = False
            app.DisplayAlerts = False
            app.EnableEvents = False
            app.AskToUpdateLinks = False
            app.AutomationSecurity = 3
            book = app.Workbooks.Open(
                str(path),
                UpdateLinks=0,
                ReadOnly=read_only,
                IgnoreReadOnlyRecommended=True,
                AddToMru=False,
            )
            try:
                if not read_only and book.ReadOnly:
                    raise RuntimeError("工作副本被锁定或只读")
                yield book
            finally:
                book.Close(SaveChanges=False)
        finally:
            app.Quit()
    finally:
        pythoncom.CoUninitialize()


def anchored(ws, row, col):
    result = []
    for pos in range(1, int(ws.Shapes.Count) + 1):
        shape = ws.Shapes.Item(pos)
        corner = shape.TopLeftCell
        if (corner.Row, corner.Column) == (row, col):
            result.append(shape)
    return result


def check_link(address: str, root: Path, expected: Path):
    if not address:
        return False
    if address.lower().startswith("file:"):
        u = urlsplit(address)
        raw = unquote(u.path)
        if u.netloc:
            raw = "//" + u.netloc + raw
        elif len(raw) > 2 and raw[0] == "/" and raw[2] == ":":
            raw = raw[1:]
    else:
        raw = address
    return (root / raw).resolve() == expected.resolve() and expected.is_file()


def write_and_verify(path: Path, plan: dict, folder: Path, thumbs: Path):
    ready = [r for r in plan["rows"] if r["status"] == "ready"]
    col = plan["image_col"]
    with excel_book(path, False) as book:
        ws = book.Worksheets.Item(plan["sheet"])
        for item in ready:
            row = item["row"]
            cell = ws.Cells(row, col)
            if text(ws.Cells(row, plan["sku_col"]).Value2) != item["sku"]:
                raise RuntimeError(f"第 {row} 行货号变化")
            if (
                cell.Value2 is not None
                or cell.HasFormula
                or cell.MergeCells
                or cell.Hyperlinks.Count
                or cell.EntireRow.Hidden
                or cell.EntireColumn.Hidden
                or anchored(ws, row, col)
            ):
                raise RuntimeError(f"第 {row} 行目标被占用、隐藏或合并")
            original = folder / item["image"]
            if digest(original) != item["image_sha256"]:
                raise RuntimeError("原图在预览后发生变化")
            thumb = make_thumbnail(original, thumbs / f"thumb-{row}.jpg")
            cell.EntireRow.RowHeight = max(float(cell.EntireRow.RowHeight), 72.0)
            cell.EntireColumn.ColumnWidth = max(float(cell.EntireColumn.ColumnWidth), 14.0)
            side = min(68.0, float(cell.Width) - 2, float(cell.Height) - 2)
            shape = ws.Shapes.AddPicture(
                str(thumb),
                False,
                True,
                float(cell.Left) + (float(cell.Width) - side) / 2,
                float(cell.Top) + (float(cell.Height) - side) / 2,
                side,
                side,
            )
            shape.Placement = 1
            shape.AlternativeText = f"SKU {item['sku']}"
            ws.Hyperlinks.Add(Anchor=shape, Address=str(original))
        book.Save()
    if path.stat().st_size > MAX_BOOK_BYTES:
        raise RuntimeError("新工作簿超过 50 MiB")
    with excel_book(path, True) as book:
        ws = book.Worksheets.Item(plan["sheet"])
        for item in ready:
            row = item["row"]
            shapes = anchored(ws, row, col)
            original = folder / item["image"]
            if (
                text(ws.Cells(row, plan["sku_col"]).Value2) != item["sku"]
                or len(shapes) != 1
                or int(shapes[0].Type) != 13
                or shapes[0].AlternativeText != f"SKU {item['sku']}"
                or not check_link(str(shapes[0].Hyperlink.Address), path.parent, original)
                or digest(original) != item["image_sha256"]
            ):
                raise RuntimeError(f"第 {row} 行插图或原图链接回读不一致")


def save_copy(source: Path, folder: Path, plan: dict, output: Path):
    if output.exists() or output.is_symlink() or output.suffix.lower() != ".xlsx":
        raise FileExistsError("请提供未被占用的新 xlsx 路径")
    if source.with_name("~$" + source.name).exists():
        raise RuntimeError("源工作簿正在使用，请先关闭")
    if not any(r["status"] == "ready" for r in plan["rows"]):
        raise ValueError("没有可补图行")
    if os.name != "nt":
        raise RuntimeError("另存副本仅支持 Windows 桌面 Excel")
    # Keep working and final files in one directory so relative image links stay valid.
    with tempfile.TemporaryDirectory(dir=output.parent) as tmp:
        with tempfile.NamedTemporaryFile(dir=output.parent, suffix=".xlsx", delete=False) as work:
            path = Path(work.name)
        try:
            shutil.copyfile(source, path)
            if digest(path) != plan["book_sha256"]:
                raise RuntimeError("工作簿在预览后发生变化")
            write_and_verify(path, plan, folder.resolve(), Path(tmp))
            if digest(source) != plan["book_sha256"]:
                raise RuntimeError("原表发生变化")
            path.rename(output)
        finally:
            if path.exists():
                path.unlink()


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("book", type=Path)
    p.add_argument("images", type=Path)
    p.add_argument("--sku", required=True, action="append", help="完整货号，可重复")
    p.add_argument("--sheet", default="货盘")
    p.add_argument("--sku-header", default="货号")
    p.add_argument("--image-header", default="图")
    p.add_argument("--out", type=Path, help="Windows 新建副本，省略仅预览")
    args = p.parse_args()
    try:
        data = preview(
            args.book, args.images, args.sku, args.sheet, args.sku_header, args.image_header
        )
        if args.out:
            save_copy(args.book, args.images, data, args.out)
            data["verified_rows"] = [r["row"] for r in data["rows"] if r["status"] == "ready"]
        print(json.dumps(data, ensure_ascii=False, indent=2))
    except (ValueError, OSError, RuntimeError) as exc:
        p.error(str(exc))


if __name__ == "__main__":
    main()
