"""创建三张虚构的商品测试图片。"""

import argparse
from pathlib import Path

from PIL import Image, ImageDraw


def create(root: Path):
    root.mkdir(parents=True, exist_ok=False)
    image = Image.new("RGB", (640, 640), "white")
    draw = ImageDraw.Draw(image)
    draw.rounded_rectangle((135, 100, 506, 551), radius=50, fill="steelblue")
    draw.ellipse((245, 145, 395, 208), fill="white")
    image.save(root / "提袋.png")
    image.save(root / "相似图.png")
    Image.new("RGB", (140, 120), "tan").save(root / "待复核.png")


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("folder", type=Path)
    create(p.parse_args().folder)
