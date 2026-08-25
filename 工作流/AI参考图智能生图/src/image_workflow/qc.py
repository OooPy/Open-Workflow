"""Mechanical image checks; semantic review remains a human responsibility."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import re

from PIL import Image, UnidentifiedImageError

from .errors import ConfigError
from .io_utils import sha256_file


_RATIO = re.compile(r"^(\d+(?:\.\d+)?):(\d+(?:\.\d+)?)$")
_FORMATS = {"PNG", "JPEG", "WEBP"}
_SUFFIX_FORMATS = {
    ".png": "PNG",
    ".jpg": "JPEG",
    ".jpeg": "JPEG",
    ".webp": "WEBP",
}


@dataclass(frozen=True)
class ImageInspection:
    path: Path
    file_hash: str
    width: int
    height: int
    image_format: str


def expected_ratio(value: str) -> float:
    match = _RATIO.fullmatch(value.strip())
    if not match:
        raise ConfigError(f"不支持的 aspect_ratio：{value}，请使用例如 1:1、4:5、3:2")
    numerator, denominator = (float(part) for part in match.groups())
    if numerator <= 0 or denominator <= 0:
        raise ConfigError(f"aspect_ratio 必须大于 0：{value}")
    return numerator / denominator


def inspect_image(path: Path, aspect_ratio: str, tolerance: float) -> ImageInspection:
    if not path.is_file():
        raise ConfigError(f"图片不存在：{path}")
    try:
        with Image.open(path) as image:
            image.verify()
        with Image.open(path) as image:
            width, height = image.size
            image_format = (image.format or "").upper()
    except (UnidentifiedImageError, OSError) as exc:
        raise ConfigError(f"不是可读取的图片：{path}") from exc
    if image_format not in _FORMATS:
        raise ConfigError(f"图片格式必须是 PNG/JPEG/WebP：{path}")
    expected_format = _SUFFIX_FORMATS.get(path.suffix.lower())
    if expected_format != image_format:
        raise ConfigError(
            f"图片扩展名与实际格式不一致：{path.name} 实际为 {image_format}"
        )
    if width <= 0 or height <= 0:
        raise ConfigError(f"图片尺寸无效：{path}")
    expected = expected_ratio(aspect_ratio)
    actual = width / height
    relative_error = abs(actual - expected) / expected
    if relative_error > tolerance:
        raise ConfigError(
            f"图片画幅不符：{path.name} 实际 {width}:{height}，期望 {aspect_ratio}，"
            f"允许误差 {tolerance:.0%}"
        )
    return ImageInspection(
        path=path.resolve(),
        file_hash=sha256_file(path),
        width=width,
        height=height,
        image_format=image_format,
    )
