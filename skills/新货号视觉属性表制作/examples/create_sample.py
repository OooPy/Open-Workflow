"""生成一个视觉表、一个图片索引和两张纯色样图。"""
import argparse
from pathlib import Path

from openpyxl import Workbook
from PIL import Image


def create_sample(directory: Path):
    directory.mkdir(parents=True, exist_ok=False)
    images = directory / "images"
    images.mkdir()
    Image.new("RGB", (300, 300), "orange").save(images / "front.jpg")
    Image.new("RGBA", (240, 240), (20, 100, 200, 170)).save(images / "back.png")

    visual = Workbook()
    visual.active.title = "样品"
    visual.active.append(["货号", "图片1", "图片2", "图片3", "图片4", "图片5", "备注"])
    for code in ("DEMO-A", "DEMO-B", "DEMO-C"):
        visual.active.append([code])
    visual.save(directory / "视觉表.xlsx")
    visual.close()

    index = Workbook()
    index.active.title = "素材"
    index.active.append(["货号", "目录", "文件名"])
    index.active.append(["DEMO-A", "images", "front.jpg,front.jpg,back.png"])
    index.active.append(["DEMO-B", "images", "missing.jpg"])
    index.save(directory / "索引.xlsx")
    index.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path, help="新的样例目录")
    create_sample(parser.parse_args().directory)
