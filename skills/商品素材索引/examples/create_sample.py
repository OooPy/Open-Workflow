"""生成只含虚构商品的本地示例。"""

import argparse
from pathlib import Path

from PIL import Image


def create(root: Path):
    root.mkdir(parents=True, exist_ok=False)
    for sku, color, kind, fill in [
        ("A01", "蓝色", "白底图", "skyblue"),
        ("A01", "蓝色", "详情图", "blue"),
        ("A01", "蓝色加厚", "白底图", "navy"),
        ("A010", "米色", "白底图", "beige"),
    ]:
        path = root / sku / color / kind / "01.png"
        path.parent.mkdir(parents=True)
        Image.new("RGB", (48, 72), fill).save(path)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("root", type=Path)
    create(p.parse_args().root)
