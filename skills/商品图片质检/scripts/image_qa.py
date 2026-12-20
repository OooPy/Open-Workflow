"""检查商品图的尺寸、四角白度、主体边界与近似重复。"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from PIL import Image, ImageChops, ImageOps, ImageStat

EXTS = {".jpg", ".jpeg", ".webp", ".png", ".tif", ".tiff"}


def read_image(path: Path):
    with Image.open(path) as src:
        rgba = ImageOps.exif_transpose(src).convert("RGBA")
    canvas = Image.new("RGBA", rgba.size, "white")
    canvas.alpha_composite(rgba)
    return canvas.convert("RGB"), rgba.getchannel("A").getextrema()[0] < 255


def compute_dhash(img_path: Path, hash_size: int = 16) -> int:
    image, _ = read_image(img_path)
    small = image.convert("L").resize((hash_size + 1, hash_size), Image.Resampling.LANCZOS)
    return sum(
        1 << (y * hash_size + x)
        for y in range(hash_size)
        for x in range(hash_size)
        if small.getpixel((x + 1, y)) > small.getpixel((x, y))
    )


def hamming_distance(h1: int, h2: int) -> int:
    return bin(h1 ^ h2).count("1")  # noqa: FURB161 - 保留指纹比对的逐位定义


def find_duplicates(img_paths: list[Path], threshold: int = 4) -> list[tuple[Path, Path, int]]:
    hashes = []
    for p in img_paths:
        hashes.append((p, compute_dhash(p)))
    dupes = []
    for i in range(len(hashes)):
        for j in range(i + 1, len(hashes)):
            dist = hamming_distance(hashes[i][1], hashes[j][1])
            if dist <= threshold:
                dupes.append((hashes[i][0], hashes[j][0], dist))
    return dupes


def inspect(path: Path, min_side: int, white: int):
    image, alpha = read_image(path)
    w, h = image.size
    k = max(1, min(w // 8, h // 8, 24))
    corners = {}
    for name, x, y in [
        ("左上", 0, 0),
        ("右上", w - k, 0),
        ("左下", 0, h - k),
        ("右下", w - k, h - k),
    ]:
        patch = image.crop((x, y, x + k, y + k))
        corners[name] = round(min(ImageStat.Stat(patch).mean), 1)
    low = ImageChops.darker(
        ImageChops.darker(image.getchannel("R"), image.getchannel("G")), image.getchannel("B")
    )
    bbox = low.point(lambda v: 255 if v < white else 0).getbbox()
    alerts = []
    if min(w, h) < min_side:
        alerts.append("短边不足")
    if alpha:
        alerts.append("含透明像素，已按白底合成检查")
    if min(corners.values()) < white:
        alerts.append("四角疑似非白底")
    if not bbox:
        alerts.append("未识别到主体")
    elif bbox[0] == 0 or bbox[1] == 0 or bbox[2] == w or bbox[3] == h:
        alerts.append("疑似贴边，请核对裁切")
    return {
        "name": path.name,
        "width": w,
        "height": h,
        "corner_min_rgb": corners,
        "bbox": bbox,
        "alerts": alerts,
    }


def inspect_folder(root: Path, min_side=600, white=240, distance=4):
    if not root.is_dir() or min_side <= 0 or not 1 <= white <= 255 or not 0 <= distance <= 256:
        raise ValueError("请核对目录、短边、白度和距离范围")
    reports = []
    valid = []
    for path in sorted(root.iterdir()):
        if not path.is_file() or path.is_symlink() or path.suffix.lower() not in EXTS:
            continue
        try:
            row = inspect(path, min_side, white)
        except (OSError, ValueError, Image.DecompressionBombError):
            row = {"name": path.name, "alerts": ["无法解码或尺寸超过安全限制"]}
        else:
            valid.append(path)
        reports.append(row)
    if not reports:
        raise ValueError("未发现可检查的图像文件")
    pairs = [
        {"left": a.name, "right": b.name, "distance": d}
        for a, b, d in find_duplicates(valid, distance)
    ]
    return {
        "checked": len(reports),
        "readable": len(valid),
        "images": reports,
        "similar_pairs": pairs,
    }


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("folder", type=Path)
    p.add_argument("--min-side", type=int, default=600, help="最小短边像素")
    p.add_argument("--white", type=int, default=240, help="白底判断下限，1 到 255")
    p.add_argument("--distance", type=int, default=4, help="近似重复最大位差，0 到 256")
    p.add_argument("--out", type=Path, help="保存到新的 JSON 文件")
    args = p.parse_args()
    try:
        data = inspect_folder(args.folder, args.min_side, args.white, args.distance)
        result = json.dumps(data, ensure_ascii=False, indent=2)
        if args.out:
            if args.out.suffix.lower() != ".json":
                raise ValueError("报告请选 .json 文件")
            with args.out.open("x", encoding="utf-8") as stream:
                stream.write(result + "\n")
        print(result)
    except (ValueError, OSError, Image.DecompressionBombError) as exc:
        p.error(str(exc))


if __name__ == "__main__":
    main()
