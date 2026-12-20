"""生成三张高度不同的详情样例图。"""

import argparse
from pathlib import Path

from PIL import Image


def create(dest: Path):
    dest.mkdir(parents=True, exist_ok=False)
    for name, height, fill in [("1", 400, "red"), ("10", 300, "blue"), ("2", 700, "green")]:
        Image.new("RGB", (400, height), fill).save(dest / f"{name}.png")


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("folder", type=Path)
    create(p.parse_args().folder)
