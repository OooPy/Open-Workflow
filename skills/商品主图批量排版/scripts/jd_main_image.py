"""Preview a batch of local product images. Write new JPEGs only with --out."""

import argparse
import json
from io import BytesIO
from pathlib import Path

from PIL import Image, ImageOps

EDGE_SAMPLE_STEP = 4
WHITE_THRESHOLD = 240
WHITE_RATIO_THRESHOLD = 0.9
CANVAS_SIZE = (1000, 1000)
BG_COLOR = (255, 255, 255)
LOGO_LEFT = LOGO_TOP = 0
FORMATS = {".png", ".jpg", ".jpeg", ".webp", ".tif", ".tiff"}


def is_white_background(image_path):
    img = Image.open(image_path).convert("RGB")
    w, h = img.size
    pixels = img.load()
    white_count = 0
    total_count = 0
    for x in range(0, w, EDGE_SAMPLE_STEP):
        r, g, b = pixels[x, 0]
        total_count += 1
        if r >= WHITE_THRESHOLD and g >= WHITE_THRESHOLD and (b >= WHITE_THRESHOLD):
            white_count += 1
        r, g, b = pixels[x, h - 1]
        total_count += 1
        if r >= WHITE_THRESHOLD and g >= WHITE_THRESHOLD and (b >= WHITE_THRESHOLD):
            white_count += 1
    for y in range(0, h, EDGE_SAMPLE_STEP):
        r, g, b = pixels[0, y]
        total_count += 1
        if r >= WHITE_THRESHOLD and g >= WHITE_THRESHOLD and (b >= WHITE_THRESHOLD):
            white_count += 1
        r, g, b = pixels[w - 1, y]
        total_count += 1
        if r >= WHITE_THRESHOLD and g >= WHITE_THRESHOLD and (b >= WHITE_THRESHOLD):
            white_count += 1
    ratio = white_count / total_count if total_count > 0 else 0
    return ratio >= WHITE_RATIO_THRESHOLD


def process_image(src_path, logo, output_path):
    product_img = Image.open(src_path).convert("RGBA")
    canvas = Image.new("RGBA", CANVAS_SIZE, BG_COLOR + (255,))
    pw, ph = product_img.size
    cw, ch = CANVAS_SIZE
    scale = max(cw / pw, ch / ph)
    new_w, new_h = (int(pw * scale), int(ph * scale))
    resized = product_img.resize((new_w, new_h), Image.Resampling.LANCZOS)
    canvas.paste(resized, ((cw - new_w) // 2, (ch - new_h) // 2), resized)
    canvas.paste(logo, (LOGO_LEFT, LOGO_TOP), logo)
    canvas.convert("RGB").save(output_path, "JPEG", quality=95)


def read_image(path, *, decoration=False):
    with Image.open(path) as image:
        if getattr(image, "n_frames", 1) != 1:
            raise ValueError(f"仅接受静态图片：{path.name}")
        oriented = ImageOps.exif_transpose(image).convert("RGBA")
    if decoration:
        return oriented
    oriented = Image.alpha_composite(
        Image.new("RGBA", oriented.size, "white"), oriented
    )
    w, h = oriented.size
    cw, ch = CANVAS_SIZE
    # Keep a bounded working image even with long panoramas.
    if max(w * ch / (h * cw), h * cw / (w * ch)) > 6:
        raise ValueError(f"图片长宽比不适合当前画布：{path.name}")
    buffer = BytesIO()
    oriented.convert("RGB").save(buffer, format="PNG")
    buffer.seek(0)
    return buffer


def batch(folder, kind="all", logo_path=None, out=None):
    if kind not in {"all", "white", "scene"} or not folder.is_dir():
        raise ValueError("请选择有效目录和筛选类型")
    if out is not None and out.exists():
        raise FileExistsError("输出目录已存在，请选择新目录")
    if logo_path is None:
        logo = Image.new("RGBA", (1, 1))
    else:
        logo = read_image(logo_path, decoration=True)
        if logo.width > CANVAS_SIZE[0] or logo.height > CANVAS_SIZE[1]:
            raise ValueError("标志大于画布，请先缩小")
    images = []
    chosen = []
    for path in sorted(folder.iterdir(), key=lambda f: f.name):
        if (
            path.is_symlink()
            or not path.is_file()
            or path.name.startswith(".")
            or path.suffix.lower() not in FORMATS
            or (logo_path and path.samefile(logo_path))
        ):
            continue
        with read_image(path) as data:
            category = "white" if is_white_background(data) else "scene"
        row = {"file": path.name, "edge": category}
        if kind in ("all", category):
            dest = f"frame-{len(chosen) + 1:03d}.jpg"
            chosen.append((path, dest))
            row["target"] = dest
        images.append(row)
    if out is not None:
        if not chosen:
            raise ValueError("没有符合条件的图片，未创建目录")
        out.mkdir()
        for src, name in chosen:
            with read_image(src) as data:
                process_image(data, logo, out / name)
            with Image.open(out / name) as check:
                check.load()
                if check.size != CANVAS_SIZE or check.format != "JPEG":
                    raise ValueError(f"输出回读失败：{name}")
    return {
        "size": CANVAS_SIZE,
        "images": images,
        "selected": len(chosen),
        "written": len(chosen) if out is not None else 0,
    }


def main():
    global CANVAS_SIZE
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    parser.add_argument(
        "--size", nargs=2, type=int, default=CANVAS_SIZE, metavar=("WIDTH", "HEIGHT")
    )
    parser.add_argument("--filter", choices=("all", "white", "scene"), default="all")
    parser.add_argument("--logo", type=Path, help="以原尺寸叠在左上角")
    parser.add_argument("--out", type=Path, help="导出至新目录，否则只显示预览")
    args = parser.parse_args()
    if not all(1 <= x <= 4096 for x in args.size):
        parser.error("画布边长应为 1 到 4096 像素")
    CANVAS_SIZE = tuple(args.size)
    try:
        print(
            json.dumps(
                batch(args.folder, args.filter, args.logo, args.out),
                ensure_ascii=False,
                indent=2,
            )
        )
    except (OSError, ValueError, Image.DecompressionBombError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
