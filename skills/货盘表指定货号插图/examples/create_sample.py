"""新建虚构货盘工作簿与原图。"""

import argparse
from pathlib import Path

from openpyxl import Workbook
from openpyxl.drawing.image import Image as SheetImage
from PIL import Image, ImageDraw


def create(dest: Path):
    dest.mkdir(parents=True, exist_ok=False)
    folder = dest / "图片"
    folder.mkdir()
    image = Image.new("RGB", (300, 180), "white")
    ImageDraw.Draw(image).ellipse((22, 22, 277, 157), fill="green")
    file = folder / "A01.png"
    image.save(file)
    book = Workbook()
    sheet = book.active
    sheet.title = "货盘"
    for pair in [
        ("货号", "图"),
        ("A01", None),
        ("A01", None),
        ("A010", None),
        ("B02", None),
        ("A01", "保留"),
    ]:
        sheet.append(pair)
    picture = SheetImage(str(file))
    picture.width, picture.height = 40, 24
    sheet.add_image(picture, "B3")
    sheet.row_dimensions[3].height = 35
    book.save(dest / "货盘.xlsx")
    book.close()


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("folder", type=Path)
    create(p.parse_args().folder)
