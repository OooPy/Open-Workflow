"""Generate a local Taobao listing from exact style codes."""

import argparse
import json
import re
import sys
import zipfile
from datetime import date, timedelta
from pathlib import Path
from xml.etree.ElementTree import ParseError

from rules import Rules, units
from workbook import header, records, save

DEFAULT = Path.home() / ".config" / "taobao-listing" / "settings.json"


def codes(inputs):
    parts = re.split(r"[\s\\,，;；、]+", " ".join(inputs).strip())
    result = list(dict.fromkeys(x.upper() for x in parts if x))
    if not result or any(not re.fullmatch(r"[A-Z0-9][A-Z0-9._+-]*", x) for x in result):
        raise ValueError("仅传完整货号，多个货号可用空格、逗号或反斜杠分隔")
    return result


def config_from(path):
    config = json.loads(path.read_text(encoding="utf-8-sig"))
    for key in ("template", "vip_dir", "output", "brand", "purchases", "seasons"):
        if not config.get(key):
            raise ValueError(f"配置缺少 {key}")
    for key in ("template", "vip_dir", "output"):
        config[key] = path.parent / config[key]
    for source in config["purchases"] + ([config["status"]] if config.get("status") else []):
        source["file"] = path.parent / source["file"]
    return config


def lookup(paths, ids, visual):
    result = {}
    conflicts = set()
    for source in paths:
        key = header(source["key"])
        fields = [key, "主款式", "鞋头款式", "跟型"] if visual else [key, "跟高（cm）", "ERP材质"]
        records_in_sheet = records(source["file"], source["sheet"], fields, (key, ids))
        for row in records_in_sheet:
            sku = row[key].upper()
            if not visual:
                row = {
                    k: row.get(k, "")
                    for k in (
                        "品类",
                        "ERP材质",
                        "网页材质",
                        "内里材质",
                        "鞋垫材质",
                        "鞋底材质",
                        "跟高（cm）",
                    )
                }
            if sku in result and row != result[sku]:
                conflicts.add(sku)
            result[sku] = row
    return result, conflicts


def states(source, ids):
    by_sku = {}
    if source:
        for d in records(
            source["file"], source["sheet"], ["货号", "统计日期", "商品状态"], ("货号", ids)
        ):
            raw = d.get("统计日期", "")
            if not raw or not d.get("商品状态"):
                continue
            day = (
                date(1899, 12, 30) + timedelta(days=int(raw))
                if raw.isdigit()
                else date.fromisoformat(raw[:10])
            )
            sku = d["货号"].upper()
            if sku not in by_sku or day > by_sku[sku][0]:
                by_sku[sku] = day, [d["商品状态"]]
            elif day == by_sku[sku][0]:
                by_sku[sku][1].append(d["商品状态"])
    return by_sku


def find_visual(cfg, wanted, report):
    files = sorted(
        p
        for p in cfg["vip_dir"].iterdir()
        if p.suffix.lower() in (".xlsx", ".xlsm") and not p.name.startswith(("~$", "."))
    )
    if not files:
        raise ValueError("唯品会目录没有可读数据文件，请检查资料源")
    vip, ambiguous = lookup(
        [{"file": p, "sheet": "商品属性", "key": "款号"} for p in files], set(wanted), True
    )
    for sku in wanted:
        if sku not in vip:
            report["missing_vip"].append(sku)
        elif sku in ambiguous:
            report["blocked"][sku] = "唯品会同款记录冲突"
    ids = set(vip) - ambiguous
    return vip, ids


def run(cfg, inputs, write=False):
    wanted = codes(inputs)
    report = {
        "requested": wanted,
        "missing_vip": [],
        "blocked": {},
        "items": [],
        "status": "no_output",
        "file": None,
    }
    vip, ids = find_visual(cfg, wanted, report)
    if not ids:
        return report
    purchases, duplicates = lookup(cfg["purchases"], ids, False)
    rules = Rules(cfg)
    try:
        current = states(cfg.get("status"), ids)
    except (OSError, KeyError, ParseError, zipfile.BadZipFile, ValueError) as exc:
        current = {}
        report["state_warning"] = f"状态来源不可用，状态留空。{exc}"
    planned = []
    for sku in wanted:
        if sku not in ids:
            continue
        if sku in duplicates or sku not in purchases:
            report["blocked"][sku] = "采购记录冲突" if sku in duplicates else "缺采购资料"
            continue
        day, statuses = current.get(sku, (None, [""]))
        try:
            row = rules.build(sku, vip[sku], purchases[sku], statuses[0])
        except ValueError as exc:
            report["blocked"][sku] = str(exc)
            continue
        if len(set(statuses)) > 1:
            row["warnings"].append("同日状态不唯一，按最新日期首条取值")
        if cfg.get("status") and not day:
            row["warnings"].append("缺少状态记录，状态留空")
        data = row["values"]
        if units(data["淘宝标题"]) > 60 or len(data["导购标题"]) > 15:
            raise ValueError(f"{sku} 标题长度异常")
        planned.append(row)
        report["items"].append(
            {
                "sku": sku,
                "category": data["类目"],
                "title": data["淘宝标题"],
                "bytes": units(data["淘宝标题"]),
                "guide": data["导购标题"],
                "status_day": str(day) if day else None,
                "pending": row["pending"],
                "warnings": row["warnings"],
            }
        )
    if planned:
        report["status"] = "preview"
        if write:
            path, report["status"] = save(cfg["output"], rules.headers, planned)
            report["file"] = str(path)
    return report


def main():
    parser = argparse.ArgumentParser(description="按货号查唯品会资料，生成淘宝纯值款式信息")
    parser.add_argument("codes", nargs="+", help="完整货号，按输入顺序去重")
    parser.add_argument("--config", type=Path, default=DEFAULT, help="本机配置文件")
    parser.add_argument("--write", action="store_true", help="保存到配置的淘宝日期批次目录")
    args = parser.parse_args()
    try:
        report = run(config_from(args.config.resolve()), args.codes, args.write)
    except (
        ValueError,
        OSError,
        KeyError,
        ParseError,
        zipfile.BadZipFile,
        TypeError,
        IndexError,
    ) as exc:
        print(json.dumps({"status": "error", "reason": str(exc)}, ensure_ascii=False))
        return 1
    if report["missing_vip"]:
        report["message"] = "缺唯品会资料：" + "、".join(report["missing_vip"])
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
