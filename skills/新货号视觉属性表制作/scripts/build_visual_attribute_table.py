"""按货号从本地素材索引选图，将缩略图嵌入指定工作表的新副本。"""

from __future__ import annotations

import argparse
import hashlib
import io
import json
import sys
from collections import Counter
from pathlib import Path
from zipfile import BadZipFile

import openpyxl
from openpyxl.drawing.image import Image as OpenPyxlImage
from openpyxl.utils import get_column_letter
from PIL import Image as PILImage

IMG_DISPLAY_W = 120
MAX_IMAGES = 5


def clear_images_in_range(ws, row: int, col_start: int, col_end: int) -> int:
    """删除某行 col_start..col_end 范围内的旧图片，避免重跑时叠图。返回删除数。"""
    removed = 0
    keep = []
    for img in ws._images:
        anc = getattr(img, "anchor", None)
        fr = getattr(anc, "_from", None)
        if fr is None:
            keep.append(img)
            continue
        # openpyxl anchor 的 row/col 是 0-based
        if fr.row == row - 1 and (col_start - 1) <= fr.col <= (col_end - 1):
            removed += 1
        else:
            keep.append(img)
    ws._images = keep
    return removed


def _make_thumbnail(fp: str, size: int = IMG_DISPLAY_W) -> io.BytesIO:
    """读原图缩成 size×size 缩略图，返回 JPEG 内存字节流。

    openpyxl 嵌图时把图片字节原样塞进 xlsx，不会压缩——直接嵌 4500×4500 原图
    会让 xlsx 体积爆炸(数百 MB~GB)。这里先缩到展示尺寸(120px)再嵌，
    单张缩略图几 KB，整表体积正常。白底图缩略后用白底 JPEG（透明 PNG 补白底）。
    """
    im = PILImage.open(fp)
    # 透明 PNG 转白底 JPEG；非 RGBA 直接用
    if im.mode in ("RGBA", "LA", "P"):
        bg = PILImage.new("RGB", im.size, (255, 255, 255))
        if im.mode == "P":
            im = im.convert("RGBA")
        bg.paste(im, mask=im.split()[-1] if im.mode in ("RGBA", "LA") else None)
        im = bg
    elif im.mode != "RGB":
        im = im.convert("RGB")
    im = im.resize((size, size), PILImage.LANCZOS)
    buf = io.BytesIO()
    im.save(buf, format="JPEG", quality=85)
    buf.seek(0)
    return buf


def _names(text: str) -> list[str]:
    return [s.strip() for s in text.replace("，", ",").split(",") if s.strip()]


def _text(value) -> str:
    return "" if value is None else str(value).strip()


def _columns(ws, header: int, fields: list[str]) -> list[int]:
    if header < 1 or header > ws.max_row:
        raise ValueError(f"{ws.title} 的表头行无效")
    if any(not name for name in fields) or len(set(fields)) != len(fields):
        raise ValueError("所选字段不能为空或重复")
    titles = [_text(c.value) for c in next(ws.iter_rows(min_row=header, max_row=header))]
    result = []
    for name in fields:
        if titles.count(name) != 1:
            raise ValueError(f"{ws.title} 的字段 {name} 缺失或重名")
        result.append(titles.index(name) + 1)
    return result


def load_index_whitebg(args) -> dict:
    names = _names(args.name_fields)
    if not names:
        raise ValueError("至少指定一列图片文件名")
    book = openpyxl.load_workbook(args.index_table, read_only=True)
    try:
        ws = book[args.index_sheet] if args.index_sheet else book.active
        fields = [args.index_sku_field, args.folder_field, *names]
        cols = _columns(ws, args.index_header, fields)
        index = {}
        for row in ws.iter_rows(min_row=args.index_header + 1):
            cells = [row[c - 1] for c in cols]
            if any(cell.data_type in ("e", "f") for cell in cells):
                raise ValueError("索引字段请使用静态文本，不能含有公式或错误值")
            sku, folder, *groups = [_text(c.value) for c in cells]
            if not sku:
                continue
            if sku in index:
                raise ValueError(f"索引中货号重复 {sku}")
            index[sku] = folder, [_names(group) for group in groups if group]
        return index
    finally:
        book.close()


def _relative_path(root: Path, value: str) -> Path:
    relative = Path(value)
    if relative.anchor or ".." in relative.parts:
        raise ValueError("图片目录和文件名必须是素材根目录内的相对路径")
    result = (root / relative).resolve()
    if not result.is_relative_to(root):
        raise ValueError("图片位置超出指定目录")
    return result


def _find_image(base: Path, name: str) -> Path | None:
    path = _relative_path(base, name)
    ext = path.suffix.lower()
    if ext not in {".png", ".jpg", ".jpeg"}:
        return None
    if path.is_file():
        return path
    for suffix in ((".jpg", ".jpeg") if ext == ".png" else (".png",)):
        alt = _relative_path(base, str(Path(name).with_suffix(suffix)))
        if alt.is_file():
            return alt
    return None


def plan_for_row(sku, index, root, limit):
    result = {"images": [], "missing": [], "duplicates": 0, "reason": ""}
    if sku not in index:
        result["reason"] = "货号不在索引表"
        return result, []
    folder, groups = index[sku]
    if not groups:
        result["reason"] = "索引无图片文件名"
        return result, []
    base = _relative_path(root, folder)
    if not base.is_dir():
        result["reason"] = "图片目录不存在"
        return result, []
    thumbs, seen = [], set()
    for names in groups:
        for name in names:
            path = _find_image(base, name)
            if path is None:
                result["missing"].append(name)
                continue
            try:
                image = _make_thumbnail(str(path))
            except (OSError, ValueError, PILImage.DecompressionBombError):
                result["missing"].append(name)
                continue
            fingerprint = hashlib.sha256(image.getbuffer()).digest()
            if fingerprint in seen:
                result["duplicates"] += 1
                continue
            seen.add(fingerprint)
            result["images"].append(path.relative_to(root).as_posix())
            thumbs.append(image)
            if len(thumbs) >= limit:
                break
        if thumbs:
            break
    if not thumbs:
        result["reason"] = "文件缺失或无法解码"
    return result, thumbs


def embed_images(ws, row, cols, thumbs):
    for col in cols:
        clear_images_in_range(ws, row, col, col)
        cell = ws.cell(row, col)
        if cell.value == "有图":
            cell.value = None
    for col, thumb in zip(cols, thumbs, strict=False):
        cell = ws.cell(row, col)
        cell.value = "有图"
        cell.number_format = ";;;"
        ws.add_image(OpenPyxlImage(thumb), cell.coordinate)
        dimension = ws.column_dimensions[get_column_letter(col)]
        dimension.width = max(dimension.width or 0, 18)
    ws.row_dimensions[row].height = max(ws.row_dimensions[row].height or 0, 90)


def _verify_output(output: Path, expected: dict):
    book = openpyxl.load_workbook(output)
    try:
        actual = Counter()
        for ws in book.worksheets:
            for img in ws._images:
                pos = getattr(img.anchor, "_from", None)
                if pos is None:
                    continue
                coord = (ws.title, pos.row + 1, pos.col + 1)
                if coord in expected:
                    actual[coord] += 1
                    if hashlib.sha256(img._data()).digest() != expected[coord]:
                        raise ValueError(f"回读发现图片内容不符 {coord}")
        for coord, digest in expected.items():
            if actual[coord] != int(digest is not None):
                raise ValueError(f"回读发现图片数量不符 {coord}")
    finally:
        book.close()


def run(args):
    fields = _names(args.image_fields)
    if not 1 <= len(fields) <= MAX_IMAGES:
        raise ValueError("请选择一到五个图片字段")
    if args.execute and (
        not args.output or args.output.suffix.lower() != ".xlsx" or args.output.exists()
    ):
        raise ValueError("写出时须指定尚不存在的 .xlsx 副本路径")
    for path in (args.visual_table, args.index_table):
        if path.suffix.lower() != ".xlsx" or path.with_name("~$" + path.name).exists():
            raise ValueError("请使用已关闭的 .xlsx 文件")
    root = (args.image_root or args.index_table.parent).resolve(strict=True)
    if not root.is_dir():
        raise ValueError("素材根目录无效")
    index = load_index_whitebg(args)
    book = openpyxl.load_workbook(args.visual_table)
    plans, expected = [], {}
    try:
        sheets = _names(args.sheets) if args.sheets else [book.active.title]
        if not sheets or len(sheets) != len(set(sheets)):
            raise ValueError("工作表名不能为空或重复")
        for title in sheets:
            ws = book[title]
            sku_col, *cols = _columns(ws, args.visual_header, [args.sku_field, *fields])
            for row in range(args.visual_header + 1, ws.max_row + 1):
                sku_cell = ws.cell(row, sku_col)
                if sku_cell.data_type in ("f", "e"):
                    raise ValueError(f"{title} 第 {row} 行货号必须是静态值")
                sku = _text(sku_cell.value)
                if not sku:
                    continue
                plan, thumbs = plan_for_row(sku, index, root, len(cols))
                plans.append({"sheet": title, "row": row, "sku": sku, **plan})
                if not thumbs:
                    continue
                for i, col in enumerate(cols):
                    cell = ws.cell(row, col)
                    if cell.value not in (None, "有图") or cell.coordinate in ws.merged_cells:
                        raise ValueError(f"{title} 的图片位置 {cell.coordinate} 不是可替换的空位")
                    if args.execute:
                        expected[title, row, col] = (
                            hashlib.sha256(thumbs[i].getbuffer()).digest() if i < len(thumbs) else None
                        )
                if args.execute:
                    embed_images(ws, row, cols, thumbs)

        reasons = Counter(item["reason"] for item in plans if item["reason"])
        report = {
            "status": "preview",
            "total_rows": len(plans),
            "ok_count": len(plans) - reasons.total(),
            "skip_count": reasons.total(),
            "skip_reasons": dict(reasons),
            "image_count": sum(len(p["images"]) for p in plans),
            "plans": plans,
        }
        if args.execute:
            if not report["ok_count"]:
                report["status"] = "no_images"
            else:
                args.output.parent.mkdir(parents=True, exist_ok=True)
                with args.output.open("xb") as handle:
                    book.save(handle)
                _verify_output(args.output, expected)
                report.update(status="verified", output=str(args.output))
        return report
    finally:
        book.close()


def build_argparser():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--visual-table", type=Path, required=True, help="视觉表 .xlsx")
    ap.add_argument("--index-table", type=Path, required=True, help="图片索引 .xlsx")
    ap.add_argument("--image-root", type=Path, help="素材根目录，默认索引文件所在目录")
    ap.add_argument("--sheets", help="视觉表中的工作表名，用逗号分隔，默认活动表")
    ap.add_argument("--index-sheet", help="索引工作表名，默认活动表")
    ap.add_argument("--visual-header", type=int, default=1, help="视觉表表头行，默认 1")
    ap.add_argument("--index-header", type=int, default=1, help="索引表表头行，默认 1")
    ap.add_argument("--sku-field", default="货号", help="视觉表货号字段")
    ap.add_argument("--index-sku-field", default="货号", help="索引表货号字段")
    ap.add_argument("--folder-field", default="目录", help="图片相对目录字段")
    ap.add_argument("--name-fields", default="文件名", help="候选文件名字段，逗号分隔，按序回退")
    ap.add_argument("--image-fields", default="图片1,图片2,图片3,图片4,图片5", help="一到五个图片列名")
    ap.add_argument("--output", type=Path, help="另存文件路径")
    ap.add_argument("--execute", action="store_true", help="将预览结果另存为新工作簿")
    return ap


def main(argv=None):
    args = build_argparser().parse_args(argv)
    try:
        report = run(args)
    except (OSError, ValueError, KeyError, BadZipFile) as exc:
        print(json.dumps({"status": "blocked", "reason": str(exc)}, ensure_ascii=False), file=sys.stderr)
        return 2
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return int(report["status"] == "no_images")


if __name__ == "__main__":
    raise SystemExit(main())
