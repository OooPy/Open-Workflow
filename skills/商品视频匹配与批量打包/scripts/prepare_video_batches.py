"""按货号筛选商品视频，复制入选素材，逐包核对内容。"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import math
import os
import re
import shutil
import subprocess
import time
import zipfile
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

MAX_BATCH = 200
MAX_PER_PRODUCT = 3
MARKER = ".prepare_video_batches.json"
ORIENTATION_ORDER = {"portrait": 0, "square": 1, "landscape": 2}
DETAIL_FIELDS = {
    "product_id": "商品ID",
    "sku": "货号",
    "rows": "原始行号",
    "sequence": "编号",
    "color": "颜色",
    "origin": "来源",
    "source": "原路径",
    "filename": "文件名",
    "duration": "时长秒",
    "width": "显示宽度",
    "height": "显示高度",
    "orientation": "方向",
    "sha256": "SHA256",
    "batch": "批次",
}


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def _json_bytes(value: object) -> bytes:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, indent=2).encode(
        "utf-8"
    )


def _write_json(path: Path, value: object) -> None:
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_bytes(_json_bytes(value))
    delays = (0.1, 0.25, 0.5, 1)
    for attempt in range(len(delays) + 1):
        try:
            os.replace(temporary, path)
            return
        except PermissionError:
            if attempt == len(delays):
                raise
            time.sleep(delays[attempt])


def _finite_number(value: object, label: str) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"无法核实{label}: {value}") from exc
    if not math.isfinite(number):
        raise ValueError(f"无法核实{label}: {value}")
    return number


def parse_video_info(info: dict) -> dict:
    """使用有效视频流和旋转后尺寸，不把缺失参数当作零或合格。"""
    streams = [
        stream
        for stream in info.get("streams", [])
        if stream.get("codec_type") == "video"
        and not stream.get("disposition", {}).get("attached_pic")
    ]
    if not streams:
        raise ValueError("缺少可核实的视频流")
    stream = streams[0]
    duration_value = stream.get("duration")
    if duration_value in (None, "", "N/A"):
        duration_value = info.get("format", {}).get("duration")
    duration = _finite_number(duration_value, "时长")
    width = int(_finite_number(stream.get("width"), "宽度"))
    height = int(_finite_number(stream.get("height"), "高度"))
    rotation = stream.get("tags", {}).get("rotate", 0)
    for side_data in stream.get("side_data_list", []):
        if "rotation" in side_data:
            rotation = side_data["rotation"]
    rotation = _finite_number(rotation, "旋转角度") % 360
    if rotation % 90:
        raise ValueError("非直角旋转画面需人工核验")
    if rotation in (90, 270):
        width, height = height, width
    if duration < 5:
        raise ValueError(f"时长不足5秒: {duration:g}")
    if min(width, height) < 720:
        raise ValueError(f"显示短边不足720像素: {width}x{height}")
    orientation = (
        "portrait" if height > width else "landscape" if width > height else "square"
    )
    return {
        "duration": duration,
        "width": width,
        "height": height,
        "orientation": orientation,
    }


def probe_file(path: Path, ffprobe: str) -> dict:
    result = subprocess.run(
        [
            ffprobe,
            "-v",
            "error",
            "-show_streams",
            "-show_format",
            "-of",
            "json",
            str(path),
        ],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=45,
        check=False,
    )
    if result.returncode:
        raise ValueError(f"ffprobe失败: {result.stderr.strip()[:500]}")
    return json.loads(result.stdout)


def _normalize_requests(requests: dict, *, by_sku: bool = False) -> list[dict]:
    unique: dict[tuple[str, str], dict] = {}
    product_skus: dict[str, str] = {}
    sku_spellings: dict[str, str] = {}
    for row in requests.get("rows", []):
        product_id = str(row.get("product_id", ""))
        sku = str(row.get("sku", ""))
        if not (by_sku and product_id == "") and not re.fullmatch(
            r"[0-9]+", product_id
        ):
            raise ValueError(f"商品ID无效: 第{row.get('row')}行")
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]*", sku):
            raise ValueError(f"货号无法安全命名: 第{row.get('row')}行")
        if re.fullmatch(r"(?i)(?:con|prn|aux|nul|lpt[0-9]|com[0-9])", sku):
            raise ValueError("请更换系统保留名称")
        if by_sku and sku_spellings.setdefault(sku.casefold(), sku) != sku:
            raise ValueError(f"同一货号出现大小写冲突: {sku}")
        if product_id and product_skus.setdefault(product_id, sku) != sku:
            raise ValueError(f"同一商品ID对应不同货号: {product_id}")
        key = (product_id, sku)
        if key not in unique:
            unique[key] = {"product_id": product_id, "sku": sku, "rows": []}
        unique[key]["rows"].append(row.get("row"))
    if not unique:
        raise ValueError("没有有效的商品请求")
    return list(unique.values())


def _initialize_output(output: Path, signature: str) -> None:
    output.mkdir(parents=True, exist_ok=True)
    marker = output / MARKER
    if marker.exists():
        prior = json.loads(marker.read_text(encoding="utf-8"))
        if prior.get("signature") != signature:
            raise ValueError("已有输出绑定了不同输入，请使用新的日期批次目录")
        return
    if any(output.iterdir()):
        raise ValueError("输出目录已有未知内容，不覆盖；请使用空目录")
    with marker.open("x", encoding="utf-8") as handle:
        json.dump({"version": 1, "signature": signature}, handle)


def _source_key(path: Path) -> str:
    return os.path.normcase(str(path.absolute()))


def _inspect_file(path: Path, ffprobe: str, prior: dict | None) -> dict:
    try:
        if not path.is_absolute():
            raise ValueError("候选素材必须使用绝对路径")
        if path.suffix.lower() != ".mp4":
            raise ValueError("不是MP4，保留待核，不自动转码")
        stat = path.stat()
        signature = [stat.st_size, stat.st_mtime_ns]
        if prior and prior.get("signature") == signature and prior.get("valid"):
            return prior
        metadata = parse_video_info(probe_file(path, ffprobe))
        after = path.stat()
        if signature != [after.st_size, after.st_mtime_ns]:
            raise ValueError("校验期间原文件发生变化")
        return {**metadata, "signature": signature, "valid": True}
    except (OSError, ValueError, TypeError, subprocess.SubprocessError) as exc:
        return {"valid": False, "reason": str(exc)}


def inspect_candidates(
    candidates: dict, output: Path, ffprobe: str, workers: int
) -> dict:
    cache_path = output / "探测缓存.json"
    cache = (
        json.loads(cache_path.read_text(encoding="utf-8"))
        if cache_path.exists()
        else {}
    )
    paths = {
        _source_key(Path(item["path"])): Path(item["path"])
        for items in candidates.values()
        for item in items
    }
    inspected = {}
    with ThreadPoolExecutor(max_workers=workers) as executor:
        futures = {
            executor.submit(_inspect_file, path, ffprobe, cache.get(key)): key
            for key, path in paths.items()
        }
        for completed, future in enumerate(as_completed(futures), 1):
            key = futures[future]
            inspected[key] = future.result()
            cache[key] = inspected[key]
            if completed % 50 == 0:
                _write_json(cache_path, cache)
                print(f"已检查候选视频 {completed}/{len(paths)}", flush=True)
    _write_json(cache_path, cache)
    return inspected


def _pick_videos(
    items: list[dict], inspected: dict, limit: int = MAX_PER_PRODUCT
) -> list[dict]:
    remaining = []
    seen_paths = set()
    for candidate in items:
        key = _source_key(Path(candidate["path"]))
        metadata = inspected[key]
        if metadata["valid"] and key not in seen_paths:
            remaining.append({**candidate, **metadata})
            seen_paths.add(key)
    chosen, used_hashes, used_colors = [], set(), set()
    while len(chosen) < limit and remaining:

        def preference(item: dict) -> tuple:
            color = item.get("color", "")
            diversity = 2 if color and color in used_colors else 0 if color else 1
            return (
                ORIENTATION_ORDER[item["orientation"]],
                diversity,
                -min(item["width"], item["height"]),
                item["path"],
            )

        selected = min(remaining, key=preference)
        remaining.remove(selected)
        path = Path(selected["path"])
        metadata = inspected[_source_key(path)]
        if not metadata.get("sha256"):
            try:
                before = path.stat()
                if metadata["signature"] != [before.st_size, before.st_mtime_ns]:
                    raise ValueError("筛选期间原文件发生变化")
                metadata["sha256"] = sha256_file(path)
                after = path.stat()
                if metadata["signature"] != [after.st_size, after.st_mtime_ns]:
                    raise ValueError("哈希校验期间原文件发生变化")
            except (OSError, ValueError) as exc:
                metadata.update(valid=False, reason=str(exc))
                continue
        selected["sha256"] = metadata["sha256"]
        if selected["sha256"] in used_hashes:
            continue
        chosen.append(selected)
        used_hashes.add(selected["sha256"])
        if selected.get("color"):
            used_colors.add(selected["color"])
    return chosen


def _save_inspection_cache(output: Path, inspected: dict) -> None:
    cache_path = output / "探测缓存.json"
    cache = json.loads(cache_path.read_text(encoding="utf-8"))
    cache.update(inspected)
    _write_json(cache_path, cache)


def build_plan(
    products: list[dict], candidates: dict, inspected: dict, *, by_sku: bool = False
) -> tuple[list, list, list]:
    items, missing, rejected = [], [], []
    selected_by_sku = {}
    for product in products:
        sku = product["sku"]
        first_occurrence = sku not in selected_by_sku
        if first_occurrence:
            selected_by_sku[sku] = _pick_videos(
                candidates.get(sku, []), inspected, 1 if by_sku else MAX_PER_PRODUCT
            )
            for candidate in candidates.get(sku, []):
                metadata = inspected[_source_key(Path(candidate["path"]))]
                if not metadata["valid"]:
                    rejected.append(
                        {"sku": sku, **candidate, "reason": metadata["reason"]}
                    )
        selected = selected_by_sku[sku]
        if not selected:
            reason = (
                "未找到候选视频" if not candidates.get(sku) else "候选视频均未通过校验"
            )
            missing.append({**product, "reason": reason})
        if by_sku and not first_occurrence:
            continue
        for sequence, source in enumerate(selected, 1):
            batch = f"第{len(items) // MAX_BATCH + 1:03d}批"
            filename = (
                f"{sku}.mp4"
                if by_sku
                else f"{product['product_id']}-{sku}-{sequence}.mp4"
            )
            items.append(
                {
                    **(
                        {"sku": sku, "size_bytes": source["signature"][0]}
                        if by_sku
                        else {**product, "sequence": sequence}
                    ),
                    "color": source.get("color", ""),
                    "origin": source.get("origin", ""),
                    "source": source["path"],
                    "filename": filename,
                    "batch": batch,
                    **{
                        key: source[key]
                        for key in (
                            "duration",
                            "width",
                            "height",
                            "orientation",
                            "sha256",
                        )
                    },
                }
            )
    return items, missing, rejected


def _copy_verified(item: dict, output: Path) -> None:
    destination = output / item["batch"] / item["filename"]
    destination.parent.mkdir(exist_ok=True)
    if destination.exists():
        if sha256_file(destination) != item["sha256"]:
            raise ValueError(f"已有目标文件哈希不匹配，不覆盖: {destination}")
        return
    staging = output / ".work" / f"{item['batch']}_{item['filename']}.partial"
    shutil.copyfile(item["source"], staging)
    if sha256_file(staging) != item["sha256"]:
        raise ValueError(f"复制后哈希不匹配: {item['source']}")
    if destination.exists():
        raise ValueError(f"复制期间目标文件出现，不覆盖: {destination}")
    staging.rename(destination)


def _verify_zip(path: Path, expected: dict[str, str]) -> None:
    with zipfile.ZipFile(path) as archive:
        if sorted(archive.namelist()) != sorted(expected):
            raise ValueError(f"ZIP文件名或数量不匹配: {path}")
        for filename, expected_hash in expected.items():
            digest = hashlib.sha256()
            with archive.open(filename) as handle:
                for block in iter(lambda: handle.read(1024 * 1024), b""):
                    digest.update(block)
            # ZipExtFile完整读到末尾时也核验每个条目的CRC。
            if digest.hexdigest() != expected_hash:
                raise ValueError(f"ZIP内容哈希不匹配: {path}: {filename}")


def package_batches(items: list[dict], output: Path) -> list[dict]:
    grouped: dict[str, list[dict]] = {}
    for item in items:
        grouped.setdefault(item["batch"], []).append(item)
    (output / ".work").mkdir(exist_ok=True)
    for batch, batch_items in grouped.items():
        directory = output / batch
        expected = {item["filename"] for item in batch_items}
        if directory.exists() and any(
            path.name not in expected for path in directory.iterdir()
        ):
            raise ValueError(f"批次文件夹含未知文件，不覆盖: {directory}")
    with ThreadPoolExecutor(max_workers=4) as executor:
        copy_futures = [executor.submit(_copy_verified, item, output) for item in items]
        try:
            for completed, future in enumerate(as_completed(copy_futures), 1):
                future.result()
                if completed % 50 == 0 or completed == len(items):
                    _write_json(
                        output / "进度.json", {"copied": completed, "total": len(items)}
                    )
                    print(f"已复制并校验视频 {completed}/{len(items)}", flush=True)
        except BaseException:
            for future in copy_futures:
                future.cancel()
            raise

    def package_one_batch(batch: str, batch_items: list[dict]) -> dict:
        archive_path = output / f"主图视频_{batch}_{len(batch_items)}个.zip"
        expected = {item["filename"]: item["sha256"] for item in batch_items}
        if archive_path.exists():
            _verify_zip(archive_path, expected)
        else:
            staging = output / ".work" / (archive_path.name + ".partial")
            with zipfile.ZipFile(
                staging, "w", compression=zipfile.ZIP_STORED
            ) as archive:
                for item in batch_items:
                    archive.write(
                        output / batch / item["filename"], arcname=item["filename"]
                    )
            _verify_zip(staging, expected)
            if archive_path.exists():
                raise ValueError(f"打包期间ZIP出现，不覆盖: {archive_path}")
            staging.rename(archive_path)
        print(f"已验证压缩包 {archive_path.name}", flush=True)
        return {"folder": batch, "zip": archive_path.name, "count": len(batch_items)}

    with ThreadPoolExecutor(max_workers=2) as executor:
        zip_futures = [
            executor.submit(package_one_batch, batch, batch_items)
            for batch, batch_items in grouped.items()
        ]
        try:
            # 按输入批次顺序收集结果，与各ZIP实际完成顺序无关。
            return [future.result() for future in zip_futures]
        except BaseException:
            for future in zip_futures:
                future.cancel()
            raise


def _write_csv(path: Path, rows: list[dict], fields: dict[str, str]) -> None:
    temporary = path.with_name(path.name + ".tmp")
    with temporary.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(fields.values()))
        writer.writeheader()
        for row in rows:
            values = {}
            for key, label in fields.items():
                value = row.get(key, "")
                value = ",".join(map(str, value)) if isinstance(value, list) else value
                if isinstance(value, str) and value.lstrip().startswith(
                    ("=", "+", "-", "@")
                ):
                    value = "'" + value
                values[label] = value
            writer.writerow(values)
    os.replace(temporary, path)


def prepare_batches(
    requests: dict,
    candidates: dict,
    output: Path,
    ffprobe: str = "ffprobe",
    workers: int = 6,
    *,
    by_sku: bool = False,
) -> dict:
    if not 1 <= workers <= 16:
        raise ValueError("workers须为1至16")
    products = _normalize_requests(requests, by_sku=by_sku)
    requested_skus = {product["sku"] for product in products}
    candidates = {
        sku: value for sku, value in candidates.items() if sku in requested_skus
    }
    inputs = [requests, candidates, "sku"] if by_sku else [requests, candidates]
    signature = hashlib.sha256(_json_bytes(inputs)).hexdigest()
    output = Path(output).absolute()
    _initialize_output(output, signature)
    if any(
        p.is_symlink() or getattr(p, "is_junction", lambda: False)()
        for p in output.rglob("*")
    ):
        raise ValueError("输出内含链接，请指定独立空目录")
    inspected = inspect_candidates(candidates, output, ffprobe, workers)
    items, missing, rejected = build_plan(
        products, candidates, inspected, by_sku=by_sku
    )
    _save_inspection_cache(output, inspected)
    manifest = {"signature": signature, "items": items, "missing": missing}
    if by_sku:
        videos = {item["sku"]: item for item in items}
        mappings = []
        for product in products:
            item = videos.get(product["sku"])
            mappings.append(
                {
                    **product,
                    "filename": item["filename"] if item else "",
                    "batch": item["batch"] if item else "",
                }
            )
        manifest.update(naming="sku", product_mapping=mappings)
    plan_path = output / "整理清单.json"
    if plan_path.exists():
        prior = json.loads(plan_path.read_text(encoding="utf-8"))
        if prior != manifest:
            raise ValueError("输入素材状态改变，已有整理计划不匹配；请使用新输出目录")
    _write_json(plan_path, manifest)
    batches = package_batches(items, output)
    if by_sku:
        mapping_fields = {
            key: DETAIL_FIELDS[key]
            for key in (
                "product_id",
                "sku",
                "rows",
                "filename",
                "batch",
            )
        }
        _write_csv(output / "商品编码对应表.csv", mappings, mapping_fields)
    detail_fields = (
        {
            **{
                key: label
                for key, label in DETAIL_FIELDS.items()
                if key not in {"product_id", "rows", "sequence"}
            },
            "size_bytes": "字节数",
        }
        if by_sku
        else DETAIL_FIELDS
    )
    _write_csv(output / "整理明细.csv", items, detail_fields)
    _write_csv(
        output / "缺失商品.csv",
        missing,
        {"product_id": "商品ID", "sku": "货号", "rows": "原始行号", "reason": "原因"},
    )
    _write_csv(
        output / "未通过视频参数.csv",
        rejected,
        {
            "sku": "货号",
            "path": "原路径",
            "origin": "来源",
            "color": "颜色",
            "reason": "原因",
        },
    )
    product_count = sum(bool(product["product_id"]) for product in products)
    missing_product_count = sum(bool(product["product_id"]) for product in missing)
    summary = {
        "status": "complete_with_gaps" if missing else "complete",
        "source_workbook": requests.get("source_workbook", ""),
        "input_rows": len(requests["rows"]),
        "unique_products": product_count,
        "unique_skus": len(requested_skus),
        "duplicate_rows": len(requests["rows"]) - len(products),
        "products_with_video": product_count - missing_product_count,
        "missing_products": missing_product_count,
        "videos": len(items),
        "portrait_videos": sum(item["orientation"] == "portrait" for item in items),
        "rejected_candidates": len(rejected),
        "batches": batches,
        "checks": {
            "copy_sha256": True,
            "zip_crc_and_names": True,
            "zip_content_sha256": True,
            "max_batch": MAX_BATCH,
        },
        "platform_uploaded": False,
    }
    if by_sku:
        summary.update(naming="sku", missing_skus=len(requested_skus - videos.keys()))
    _write_json(output / "整理总结.json", summary)
    return summary


def candidate_paths(data: dict, directory: Path) -> dict:
    """Candidates are relative to the list that names them."""
    if not isinstance(data, dict):
        raise TypeError("候选清单必须按货号分组")
    resolved = {}
    for sku, files in data.items():
        if not isinstance(files, list):
            raise TypeError("每个货号应提供一个候选列表")
        rows = []
        for item in files:
            if (
                not isinstance(item, dict)
                or not isinstance(item.get("path"), str)
                or not item["path"].strip()
            ):
                raise ValueError("候选视频需要 path")
            path = Path(item["path"]).expanduser()
            if not path.is_absolute():
                path = directory / path
            rows.append(
                {
                    "path": str(path.resolve()),
                    "color": str(item.get("color", "")),
                    "origin": str(item.get("origin", "")),
                }
            )
        resolved[sku] = rows
    return resolved


def discover(media: Path, requests: dict, *, by_sku: bool = False) -> dict:
    """Only inspect immediate SKU subdirectories and exact names in the root."""
    if not media.is_dir():
        raise ValueError("素材目录不存在")
    media = media.resolve()
    products = _normalize_requests(requests, by_sku=by_sku)
    paths = {}
    for sku in dict.fromkeys(prod["sku"] for prod in products):
        folder = media / sku
        items = [media / f"{sku}.mp4"]
        if folder.is_dir() and folder.resolve().is_relative_to(media):
            items.extend(sorted(folder.iterdir()))
        paths[sku] = [
            {"path": str(p.resolve()), "origin": "本地目录"}
            for p in items
            if p.suffix.lower() == ".mp4"
            and p.is_file()
            and p.resolve().is_relative_to(media)
        ]
    return paths


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--requests", type=Path, required=True, help="商品及货号 JSON")
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--candidates", type=Path, help="逐货号列出的候选文件 JSON")
    group.add_argument("--media", type=Path, help="按货号命名的文件或子目录所在目录")
    parser.add_argument(
        "--output", type=Path, required=True, help="新输出目录，或相同输入的历史结果"
    )
    parser.add_argument("--ffprobe", default="ffprobe")
    parser.add_argument("--workers", type=int, default=6)
    parser.add_argument("--by-sku", action="store_true", help="每个货号只打包一个视频")
    args = parser.parse_args()
    try:
        if not shutil.which(args.ffprobe):
            raise ValueError("未找到 ffprobe，请安装 FFmpeg 或设置 --ffprobe")
        requests = json.loads(args.requests.read_text(encoding="utf-8-sig"))
        if (
            not isinstance(requests, dict)
            or not isinstance(requests.get("rows"), list)
            or not all(isinstance(row, dict) for row in requests["rows"])
        ):
            raise ValueError("商品请求须包含 rows 对象列表")
        if args.candidates:
            candidates = candidate_paths(
                json.loads(args.candidates.read_text(encoding="utf-8-sig")),
                args.candidates.parent,
            )
        else:
            candidates = discover(args.media, requests, by_sku=args.by_sku)
        if any(
            Path(item["path"]).resolve().is_relative_to(args.output.resolve())
            for values in candidates.values()
            for item in values
        ):
            raise ValueError("请分开存放视频源文件与打包结果")
        summary = prepare_batches(
            requests,
            candidates,
            args.output,
            args.ffprobe,
            args.workers,
            by_sku=args.by_sku,
        )
    except (OSError, TypeError, ValueError, zipfile.BadZipFile) as exc:
        parser.error(str(exc))
    print(json.dumps(summary, ensure_ascii=False, indent=2), flush=True)
    if summary["status"] == "complete_with_gaps":
        raise SystemExit(1)


if __name__ == "__main__":
    main()
