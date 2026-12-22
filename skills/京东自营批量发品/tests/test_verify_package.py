from hashlib import file_digest
from io import BytesIO
from pathlib import Path
import sys
from zipfile import ZipFile

from openpyxl import Workbook
from PIL import Image
import pytest


sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from verify_package import main, verify_package  # noqa: E402


def image_bytes(size, transparent=False):
    mode = "RGBA" if transparent else "RGB"
    color = (24, 40, 65, 255) if transparent else (24, 40, 65)
    image = Image.new(mode, size, color)
    if transparent:
        image.putpixel((0, 0), (0, 0, 0, 0))
    data = BytesIO()
    image.save(data, format="PNG")
    return data.getvalue()


def example_zip(path, *, transparent=True, omit_sku=False, add_member=None, duplicate=False):
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "样例资料"
    sheet.append(["样例货号", "样例 SKU"])
    sheet.append(["DEMO-A", "DEMO-A-01"])
    if duplicate:
        sheet.append(["DEMO-A", "demo-a-01"])
    xlsx = BytesIO()
    workbook.save(xlsx)
    base = "批量发品图片文件夹/DEMO-A"
    with ZipFile(path, "w") as archive:
        archive.writestr("demo.xlsx", xlsx.getvalue())
        for role, size in (("主图", (480, 480)), ("长图", (480, 640))):
            photo = image_bytes(size)
            for number in range(1, 6):
                archive.writestr(f"{base}/{role}/{number}.png", photo)
        archive.writestr(f"{base}/搜索主图/1.png", image_bytes((480, 480)))
        archive.writestr(f"{base}/商品详情/601.png", image_bytes((480, 650)))
        if not omit_sku:
            archive.writestr(
                f"{base}/DEMO-A-01/透图/1.png",
                image_bytes((480, 480), transparent=transparent),
            )
        if add_member:
            archive.writestr(add_member, b"fixture")
    return path


def test_valid_zip_uses_workbook_sku_and_does_not_modify_input(tmp_path, capsys):
    path = example_zip(tmp_path / "demo.zip")
    with path.open("rb") as stream:
        expected_digest = file_digest(stream, "sha256").hexdigest()
    assert verify_package(path, "样例资料", 2) == (1, 1, expected_digest)
    assert main([str(path), "--sheet", "样例资料", "--first-data-row", "2"]) == 0
    assert expected_digest in capsys.readouterr().out


@pytest.mark.parametrize(
    ("options", "expected"),
    [
        ({"transparent": False}, "透明背景"),
        ({"omit_sku": True}, "图片数量"),
        ({"duplicate": True}, "SKU 重复"),
        ({"add_member": "../other.txt"}, "原始文本"),
        ({"add_member": "包外记录.txt"}, "未绑定"),
    ],
)
def test_rejects_incomplete_or_misbound_archive(tmp_path, options, expected):
    path = example_zip(tmp_path / "demo.zip", **options)
    with pytest.raises(ValueError, match=expected):
        verify_package(path, "样例资料", 2)
