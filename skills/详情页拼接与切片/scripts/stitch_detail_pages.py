"""自然排序详情图，按指定宽度等比拼接并输出有限高的 JPEG 切片。"""

from __future__ import annotations

import argparse
import hashlib
import io
import json
import math
import re
import tempfile
from pathlib import Path

from PIL import Image, ImageOps

MAX_DETAIL_BYTES = 1024 * 1024
IMAGE_EXTS = {".jpg", ".jpeg", ".png", ".webp", ".tiff", ".tif"}
MAX_PIXELS = 40_000_000


def natural_key(path: Path) -> tuple:
    parts = re.split(r"(\d+)", path.stem)
    key = []
    for part in parts:
        key.append(int(part) if part.isdigit() else part.lower())
    return tuple(key)


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _encode_detail_jpeg(image: Image.Image) -> tuple[bytes, int]:
    """在单片容量内选择最高 JPEG 质量。"""
    for quality in range(100, 0, -1):
        buffer = io.BytesIO()
        image.save(buffer, "JPEG", quality=quality, subsampling=0, optimize=True)
        payload = buffer.getvalue()
        if len(payload) < MAX_DETAIL_BYTES:
            return payload, quality
    raise ValueError("详情切片即使最低 JPEG quality 仍超出大小限制")


def dimensions(image):
    if image.width * image.height > MAX_PIXELS or getattr(image, "n_frames", 1) != 1:
        raise ValueError("仅处理 4000 万像素内的单帧图片")
    return image.size[::-1] if image.getexif().get(274) in {5, 6, 7, 8} else image.size


def plan(root: Path, width=790, height=1500):
    if not (1 <= width <= 8192 and 1 <= height <= 8192 and width * height <= MAX_PIXELS):
        raise ValueError("单边需为 1 到 8192，单片不得超过 4000 万像素")
    entries = []
    top = 0
    files = [
        p
        for p in root.iterdir()
        if p.is_file()
        and not p.is_symlink()
        and p.suffix.lower() in IMAGE_EXTS
        and not p.name.startswith(".")
    ]
    for path in sorted(files, key=lambda p: (natural_key(p), p.name)):
        with Image.open(path) as src:
            w, h = dimensions(src)
            src.load()
        scaled = max(1, round(h * width / w))
        if scaled * width > MAX_PIXELS:
            raise ValueError("缩放后的单张图太大，请降低宽度")
        entries.append(
            {
                "name": path.name,
                "scaled_height": scaled,
                "start": top,
                "end": top + scaled,
                "sha256": _sha256(path),
            }
        )
        top += scaled
    if not entries:
        raise ValueError("没有可用的单帧详情图")
    return {
        "width": width,
        "height_limit": height,
        "total_height": top,
        "count": math.ceil(top / height),
        "sources": entries,
    }


def slices(root: Path, layout: dict):
    width, limit = layout["width"], layout["height_limit"]
    canvas = Image.new("RGB", (width, limit), "white")
    used = 0
    for entry in layout["sources"]:
        path = root / entry["name"]
        if path.is_symlink() or _sha256(path) != entry["sha256"]:
            raise ValueError("源文件发生变化，请重新预览")
        with Image.open(path) as src:
            dimensions(src)
            image = ImageOps.exif_transpose(src).convert("RGBA")
        flat = Image.new("RGB", image.size, "white")
        flat.paste(image, mask=image.getchannel("A"))
        scaled = flat.resize((width, entry["scaled_height"]), Image.Resampling.LANCZOS)
        offset = 0
        while offset < scaled.height:
            take = min(limit - used, scaled.height - offset)
            canvas.paste(scaled.crop((0, offset, width, offset + take)), (0, used))
            used += take
            offset += take
            if used == limit:
                yield canvas.copy()
                used = 0
    if used:
        yield canvas.crop((0, 0, width, used))


def build(root: Path, output: Path, width=790, height=1500):
    layout = plan(root, width, height)
    if output.exists() or output.is_symlink() or output.resolve().is_relative_to(root.resolve()):
        raise FileExistsError("请提供源目录外的新输出目录")
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=output.parent) as tmp:
        staging = Path(tmp) / "slices"
        staging.mkdir()
        written = []
        for number, image in enumerate(slices(root, layout), 1):
            data, quality = _encode_detail_jpeg(image)
            file = staging / f"{number:04}.jpg"
            file.write_bytes(data)
            with Image.open(file) as check:
                check.load()
                if check.size != image.size or file.stat().st_size >= MAX_DETAIL_BYTES:
                    raise ValueError("切片回读失败")
            written.append(
                {
                    "name": file.name,
                    "height": image.height,
                    "quality": quality,
                    "bytes": len(data),
                    "sha256": _sha256(file),
                }
            )
        if (
            sum(i["height"] for i in written) != layout["total_height"]
            or len(written) != layout["count"]
        ):
            raise ValueError("输出高度或片数不匹配")
        result = {**layout, "outputs": written}
        (staging / "manifest.json").write_text(
            json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        if output.exists() or output.is_symlink():
            raise FileExistsError("输出位置已占用")
        staging.rename(output)
    return result


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("source", type=Path)
    p.add_argument("--width", type=int, default=790)
    p.add_argument("--height", type=int, default=1500, help="切片高度上限")
    p.add_argument("--out", type=Path, help="指定新的输出目录，省略时只预览")
    a = p.parse_args()
    try:
        report = (
            build(a.source, a.out, a.width, a.height)
            if a.out
            else plan(a.source, a.width, a.height)
        )
        print(json.dumps(report, ensure_ascii=False, indent=2))
    except (OSError, ValueError, Image.DecompressionBombError) as exc:
        p.error(str(exc))


if __name__ == "__main__":
    main()
