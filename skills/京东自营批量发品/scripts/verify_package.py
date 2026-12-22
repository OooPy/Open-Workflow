"""只读检查京东自营鞋类批量发品 ZIP 的工作簿和图片。"""

import argparse
from collections import defaultdict
from hashlib import file_digest
from io import BytesIO
from pathlib import Path
import re
import stat
import sys
from xml.etree.ElementTree import ParseError
from zipfile import BadZipFile, ZipFile

from openpyxl import load_workbook
from openpyxl.utils.cell import column_index_from_string
from PIL import Image


IMAGE_ROOT = "批量发品图片文件夹"
SHARED_ROLES = frozenset({"主图", "长图", "搜索主图", "商品详情"})
FORMATS = {".jpg": "JPEG", ".jpeg": "JPEG", ".png": "PNG"}
INVALID_NAME = re.compile(r'[<>:"/\\|?*\x00-\x1f]')


def component(value):
    if (
        not isinstance(value, str) or not value or value != value.strip()
        or value in {".", ".."} or value.endswith(".") or INVALID_NAME.search(value)
    ):
        raise ValueError("货号与 SKU 目录键必须为有效的原始文本。")
    return value


def file_members(archive, limit):
    files = {}
    folders = set()
    names = set()
    size = 0
    for item in archive.infolist():
        parts = tuple(component(name) for name in item.filename.rstrip("/").split("/"))
        path_key = tuple(part.casefold() for part in parts)
        if path_key in names or stat.S_ISLNK(item.external_attr >> 16):
            raise ValueError("ZIP 中有同名条目或符号链接。")
        names.add(path_key)
        if item.is_dir():
            folders.add(parts)
        else:
            size += item.file_size
            files[parts] = item
    if size > limit:
        raise ValueError("原文件总量超出本批配置的体积限制。")
    parents = {parts[:i] for parts in files for i in range(1, len(parts))}
    if folders - parents or parents.intersection(files):
        raise ValueError("ZIP 中有空目录或文件与目录重名。")
    return files


def workbook_rows(data, sheet_name, first_data_row, spu_column, sku_column):
    workbook = load_workbook(BytesIO(data), read_only=True, data_only=True)
    try:
        if sheet_name not in workbook.sheetnames:
            raise ValueError("找不到所选工作表。")
        sheet = workbook[sheet_name]
        rows = defaultdict(set)
        identities = set()
        for row_number, values in enumerate(sheet.iter_rows(
            min_row=first_data_row, values_only=True,
        ), first_data_row):
            if all(value is None or value == "" for value in values):
                continue
            try:
                style = component(values[spu_column - 1])
                sku = component(values[sku_column - 1])
            except (IndexError, ValueError):
                raise ValueError(f"工作表第 {row_number} 行货号或 SKU 目录键缺失或无效。") from None
            identity = style.casefold(), sku.casefold()
            if identity in identities or sku in SHARED_ROLES:
                raise ValueError(f"工作表第 {row_number} 行 SKU 重复或与图片目录名称冲突。")
            identities.add(identity)
            rows[style].add(sku)
        if not rows:
            raise ValueError("所选工作表没有可核对的商品行。")
        return rows
    finally:
        workbook.close()


def verify_photo(archive, member, suffix, role):
    required_format = FORMATS.get(suffix)
    if not required_format or not 0 < member.file_size < 3_000_000:
        raise ValueError(f"图片格式或单张体积不符：{member.filename}")
    with Image.open(BytesIO(archive.read(member))) as image:
        width, height = image.size
        acceptable_size = 480 <= width <= 1500 and 480 <= height <= 1500
        if role == "商品详情":
            acceptable_size = width >= 480 and 0 < height <= 1500
        elif role == "长图":
            acceptable_size &= width * 4 == height * 3
        else:
            acceptable_size &= width == height
        if image.format != required_format or not acceptable_size:
            raise ValueError(f"图片类型、尺寸或比例不符：{member.filename}")
        image.load()
        if role == "透图":
            alpha = image.convert("RGBA").getchannel("A").getextrema()
            if required_format != "PNG" or alpha[0] != 0 or alpha[1] == 0:
                raise ValueError(f"SKU 透图需要真实透明背景和非透明内容：{member.filename}")


def verify_package(zip_path, sheet, first_row, spu_column="A", sku_column="B", max_bytes=500_000_000):
    spu_index = column_index_from_string(spu_column)
    sku_index = column_index_from_string(sku_column)
    if first_row < 1 or spu_index == sku_index or max_bytes <= 0:
        raise ValueError("首行、列或最大体积参数不合法。")
    if zip_path.stat().st_size > max_bytes:
        raise ValueError("ZIP 超出本批配置的体积限制。")
    with ZipFile(zip_path) as archive:
        files = file_members(archive, max_bytes)
        workbook_paths = [
            path for path in files
            if len(path) == 1 and path[0].lower().endswith(".xlsx")
        ]
        if len(workbook_paths) != 1:
            raise ValueError("ZIP 根目录须有且仅有一份 XLSX。")
        workbook_member = files.pop(workbook_paths[0])
        bindings = workbook_rows(archive.read(workbook_member), sheet, first_row, spu_index, sku_index)
        image_groups = defaultdict(dict)
        shared_paths = {
            (IMAGE_ROOT, style, role) for style in bindings for role in SHARED_ROLES
        }
        sku_paths = {
            (IMAGE_ROOT, style, sku, "透图")
            for style, skus in bindings.items() for sku in skus
        }
        allowed = shared_paths | sku_paths
        for path, member in files.items():
            if path[:-1] not in allowed:
                raise ValueError(f"有未绑定到工作表的目录或文件：{member.filename}")
            file_name = Path(path[-1])
            if not re.fullmatch(r"[1-9][0-9]{0,2}", file_name.stem):
                raise ValueError(f"图片名称须为无前导零的数字：{member.filename}")
            number = int(file_name.stem)
            if number in image_groups[path[:-1]]:
                raise ValueError(f"同一角色存在重复图片序号：{member.filename}")
            image_groups[path[:-1]][number] = member, file_name.suffix.lower()
        for prefix in sorted(allowed):
            role = prefix[-1]
            images = image_groups[prefix]
            if role in {"主图", "长图"}:
                numbers_ok = set(images) == {1, 2, 3, 4, 5}
            elif role == "商品详情":
                numbers_ok = 1 <= len(images) <= 50
            else:
                numbers_ok = set(images) == {1}
            if not numbers_ok:
                raise ValueError(f"图片数量或序号不符：{'/'.join(prefix)}")
            for member, suffix in images.values():
                verify_photo(archive, member, suffix, role)
    with zip_path.open("rb") as stream:
        digest = file_digest(stream, "sha256").hexdigest()
    return len(bindings), sum(map(len, bindings.values())), digest


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("zip_path", type=Path)
    parser.add_argument("--sheet", required=True, help="模板中含商品行的工作表名称")
    parser.add_argument("--first-data-row", type=int, required=True)
    parser.add_argument("--spu-column", default="A")
    parser.add_argument("--sku-column", default="B")
    parser.add_argument("--max-bytes", type=int, default=500_000_000)
    args = parser.parse_args(argv)
    try:
        products, skus, digest = verify_package(
            args.zip_path, args.sheet, args.first_data_row,
            args.spu_column, args.sku_column, args.max_bytes,
        )
    except (ValueError, OSError, BadZipFile, ParseError, Image.DecompressionBombError) as error:
        print(f"本地检查失败。{error}", file=sys.stderr)
        return 2
    print(f"本地检查通过，{products} 个货号，{skus} 个 SKU，ZIP SHA-256 {digest}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
