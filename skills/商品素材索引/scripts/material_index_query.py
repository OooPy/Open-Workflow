"""按货号及颜色检索本地素材目录，生成仅含相对路径的索引。"""

from __future__ import annotations

import argparse
import json
import re
from collections import defaultdict
from pathlib import Path

IMAGES = {".jpg", ".jpeg", ".png", ".webp", ".tif", ".tiff"}
VIDEOS = {".mp4", ".mov", ".m4v", ".webm"}


def _parse_names(cell) -> list[str]:
    """解析可含中英文分隔符或换行的名称清单。"""
    if not cell:
        return []
    return [
        value.strip().replace("\\", "/")
        for value in re.split(r"[,，;；\r\n]+", str(cell))
        if value.strip()
    ]


def _match_color(label: str, color_cn: str) -> bool:
    """仅在用户启用颜色包含匹配时调用。"""
    return color_cn in label


def children(folder: Path):
    for item in sorted(folder.iterdir(), key=lambda f: (f.name.casefold(), f.name)):
        if (
            item.name.startswith(".")
            or item.is_symlink()
            or getattr(item, "is_junction", lambda: False)()
        ):
            continue
        if item.resolve().parent != folder.resolve():
            continue
        yield item


def catalog(
    root: Path, skus: list[str], required: list[str], color: str | None = None, contains=False
):
    root = root.resolve(strict=True)
    if (
        not root.is_dir()
        or not skus
        or not required
        or any(
            not s.strip() or s.startswith(".") or "/" in s or "\\" in s for s in [*skus, *required]
        )
    ):
        raise ValueError("需指定目录、完整货号和素材类别")
    if contains and not color:
        raise ValueError("包含匹配需同时提供颜色")
    sku_dirs = {d.name: d for d in children(root) if d.is_dir()}
    records = []
    missing = []
    for sku in dict.fromkeys(skus):
        if sku not in sku_dirs:
            missing.append({"sku": sku, "reason": "缺货号目录"})
            continue
        colors = [
            d
            for d in children(sku_dirs[sku])
            if d.is_dir()
            and (not color or (_match_color(d.name, color) if contains else d.name == color))
        ]
        if not colors:
            missing.append({"sku": sku, "color": color, "reason": "缺颜色目录"})
        for folder in colors:
            found = defaultdict(list)
            for kind in children(folder):
                if not kind.is_dir():
                    continue
                for file in children(kind):
                    ext = file.suffix.lower()
                    if ext not in IMAGES | VIDEOS or not file.is_file() or file.stat().st_size == 0:
                        continue
                    found[kind.name].append(
                        {
                            "path": file.relative_to(root).as_posix(),
                            "media": "video" if ext in VIDEOS else "image",
                        }
                    )
            records.append({"sku": sku, "color": folder.name, "materials": dict(found)})
            absent = [k for k in required if not found.get(k)]
            if absent:
                missing.append(
                    {"sku": sku, "color": folder.name, "reason": "缺素材", "kinds": absent}
                )
    return {"records": records, "missing": missing}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path, help="素材根目录")
    parser.add_argument("--sku", action="append", required=True, help="完整货号，可重复")
    parser.add_argument("--color", help="颜色目录名，默认所有颜色")
    parser.add_argument("--contains", action="store_true", help="颜色使用包含匹配")
    parser.add_argument("--required", default="白底图,详情图,视频", help="必需素材类别，用逗号分隔")
    parser.add_argument("--out", type=Path, help="新建 JSON 文件，省略时仅预览")
    args = parser.parse_args()
    try:
        data = catalog(
            args.root,
            args.sku,
            list(dict.fromkeys(_parse_names(args.required))),
            args.color,
            args.contains,
        )
        report = json.dumps(data, ensure_ascii=False, indent=2)
        if args.out:
            if args.out.suffix.lower() != ".json":
                raise ValueError("仅支持新建 JSON")
            with args.out.open("x", encoding="utf-8") as stream:
                stream.write(report + "\n")
        print(report)
    except (ValueError, OSError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
