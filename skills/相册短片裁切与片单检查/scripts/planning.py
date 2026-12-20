"""Validate a 30 fps shot list and suggest 9:16 crops from annotated regions."""

import argparse
import json
import math
from pathlib import Path

FPS = 30


def cover_crop(width, height, regions):
    aspect = 9 / 16
    cw, ch = (
        (aspect * height / width, 1)
        if width / height > aspect
        else (1, width / height / aspect)
    )
    if regions:
        left = min(r["x"] for r in regions)
        right = max(r["x"] + r["width"] for r in regions)
        top = min(r["y"] for r in regions)
        bottom = max(r["y"] + r["height"] for r in regions)
        cx, cy = ((left + right) / 2, (top + bottom) / 2)
    else:
        cx = cy = 0.5
    x, y = (max(0, min(1 - cw, cx - cw / 2)), max(0, min(1 - ch, cy - ch / 2)))
    crop = {"x": x, "y": y, "width": cw, "height": ch}
    safe = bool(regions) and all(
        r["x"] >= x - 1e-06
        and r["y"] >= y - 1e-06
        and (r["x"] + r["width"] <= x + cw + 1e-06)
        and (r["y"] + r["height"] <= y + ch + 1e-06)
        for r in regions
    )
    return (crop, safe)


def require(condition, why):
    if not condition:
        raise ValueError(why)


def frames(value, name, minimum=0):
    require(
        type(value) is int and value >= minimum,
        f"{name} 必须是大于等于 {minimum} 的整数",
    )
    return value


def index_by_id(records, label):
    require(isinstance(records, list) and records, f"须提供{label}数组")
    index = {}
    for item in records:
        require(isinstance(item, dict), f"{label}条目应为对象")
        key = item.get("id")
        require(
            isinstance(key, str) and key.strip() and key == key.strip(),
            f"{label}编号无效",
        )
        require(key not in index, f"{label}编号重复：{key}")
        index[key] = item
    return index


def suggest(asset):
    w = frames(asset.get("width"), "画幅宽度", 1)
    h = frames(asset.get("height"), "画幅高度", 1)
    regions = asset.get("regions", [])
    require(isinstance(regions, list), "保护区域应为数组")
    for r in regions:
        require(isinstance(r, dict), "保护区域应为对象")
        for key in ("x", "y", "width", "height"):
            v = r.get(key)
            require(
                type(v) in (int, float) and 0 <= v <= 1 and math.isfinite(v),
                "保护区域坐标须在 0 到 1 内",
            )
        require(
            r["width"] > 0
            and r["height"] > 0
            and r["x"] + r["width"] <= 1
            and r["y"] + r["height"] <= 1,
            "保护区域无效或越界",
        )
    crop, safe = cover_crop(w, h, regions)
    return {
        "crop": crop,
        "review": None if safe else ("主体超框" if regions else "未标注主体"),
    }


def check(document):
    require(isinstance(document, dict), "输入应为对象")
    assets = index_by_id(document.get("assets"), "素材")
    clips = index_by_id(document.get("clips"), "镜头")
    expected = frames(document.get("total_frames"), "total_frames", 1)
    constraints = {}
    for key in ("must_include", "exclude"):
        ids = document.get(key, [])
        require(
            isinstance(ids, list)
            and all(isinstance(i, str) and i in assets for i in ids),
            f"{key} 含未知素材",
        )
        constraints[key] = set(ids)
    require(not constraints["must_include"] & constraints["exclude"], "必用与禁用冲突")
    missing = constraints["must_include"].copy()
    rows = []
    cursor = 0
    previous_body = 0
    for cid, clip in clips.items():
        aid = clip.get("asset")
        require(isinstance(aid, str) and aid in assets, f"{cid} 素材缺失")
        require(aid not in constraints["exclude"], f"{cid} 使用了禁用素材")
        missing.discard(aid)
        asset = assets[aid]
        start = frames(clip.get("start"), "start")
        end = frames(clip.get("end"), "end")
        length = end - start
        overlap = frames(clip.get("overlap", 0), "overlap")
        require(
            length > overlap and (overlap == 0 or overlap < previous_body),
            f"{cid} 时长不足以容纳转场",
        )
        require(start == cursor - overlap, f"{cid} 与上一镜有空隙或未声明重叠")
        source_in = frames(clip.get("source_in", 0), "source_in")
        require(asset.get("kind") in ("image", "video"), f"{aid} 素材类型无效")
        if asset["kind"] == "video":
            duration = frames(asset.get("source_frames"), "source_frames", 1)
            require(source_in + length <= duration, f"{cid} 视频区间超出源片")
        else:
            require(source_in == 0, "静态图片不能偏移源片入点")
        rows.append(
            {"id": cid, "asset": aid, "duration_frames": length, **suggest(asset)}
        )
        cursor = end
        previous_body = length - overlap
    require(not missing, f"遗漏必用素材：{sorted(missing)}")
    require(cursor == expected, "总时长与末镜结束帧不一致")
    review = [r["id"] for r in rows if r["review"]]
    return {
        "status": "review" if review else "ok",
        "total_frames": cursor,
        "seconds": cursor / FPS,
        "review_ids": review,
        "shots": rows,
    }


def emit(report, output):
    text = json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False)
    if output is not None:
        with output.open("x", encoding="utf-8") as stream:
            stream.write(text + "\n")
    print(text)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("plan", type=Path)
    parser.add_argument("--out", type=Path)
    parser.add_argument(
        "--strict", action="store_true", help="有待复核镜头时返回状态 1"
    )
    args = parser.parse_args()
    try:
        result = check(json.loads(args.plan.read_text(encoding="utf-8-sig")))
        emit(result, args.out)
    except (OSError, ValueError, OverflowError) as exc:
        parser.error(str(exc))
    if args.strict and result["review_ids"]:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
