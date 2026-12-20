"""Create two simple test cards and a corner mark in an unused directory."""

import argparse
from pathlib import Path

from PIL import Image, ImageDraw


def make_cards(folder):
    folder.mkdir()
    for name, bg in [("paper", "white"), ("sky", "#388196")]:
        image = Image.new("RGB", (600, 400), bg)
        draw = ImageDraw.Draw(image)
        draw.rounded_rectangle((230, 110, 370, 300), 18, fill="#ffbb4b")
        draw.rectangle((240, 130, 360, 140), fill="#ffffff")
        image.save(folder / f"{name}.png")
    mark = Image.new("RGBA", (48, 48))
    ImageDraw.Draw(mark).ellipse((4, 4, 44, 44), fill="#812d58")
    mark.save(folder / "mark.png")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    make_cards(parser.parse_args().folder)
