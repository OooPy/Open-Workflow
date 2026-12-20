"""从本地万相台分页快照补齐单个账户的操作台账。"""

from __future__ import annotations

import argparse
import csv
import json
import re
import unicodedata
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from tempfile import TemporaryDirectory

TZ = timezone(timedelta(hours=8))


def identifier(text: str, label: str) -> str:
    match = re.search(label + r'id\s*:\s*["“”]?(\d+)', text, re.I)  # noqa: FURB167
    return match.group(1) if match else ""


def _pause_action(action, module, plain, plan, products):
    if (
        module in {"商品相关", "单元相关"}
        and "暂停推广" in plain
        and "取消暂停" not in plain
    ):
        action = "pause_promotion" if plan and products else "unknown"
    if module == "计划相关" and not plan and "暂停" in plain:
        return "unknown"
    if action in {"pause_promotion", "pause_plan"} and re.search(
        r"取消暂停|暂停.*(?:改为|变更为|调整为|→)(?:正在推广|推广中|开启)", plain
    ):
        return "unknown"
    return action


def as_local(timestamp: str) -> datetime:
    value = datetime.fromisoformat(timestamp)
    return value.replace(tzinfo=TZ) if value.tzinfo is None else value.astimezone(TZ)


FIELDS = (
    "scene",
    "operation",
    "time",
    "source",
    "module",
    "type",
    "plan",
    "unit",
    "products",
    "before",
    "after",
    "action",
    "detail",
)
HEADERS = (
    "场景",
    "操作编号",
    "北京时间",
    "来源",
    "模块",
    "操作类型",
    "计划",
    "单元",
    "商品",
    "变动前",
    "变动后",
    "动作标记",
    "详情",
)


def label(value):
    if not isinstance(value, str) or not value.strip():
        raise ValueError("必要字段缺失或不是文本")
    return value.strip()


def parse_row(row, scene, start, end):
    raw = label(row["time"])
    if not re.match(r"^\d{4}-\d{2}-\d{2}[ T]\d{2}:\d{2}:\d{2}", raw):
        raise ValueError("操作时间至少精确到秒")
    observed = as_local(raw.replace("Z", "+00:00"))
    if not start <= observed.date() <= end:
        raise ValueError("操作日期不在本次北京时间范围内")
    module = label(row["module"])
    detail = label(row["detail"])
    plain = unicodedata.normalize("NFKC", detail)
    numbers = {}
    for name in ["操作", "计划", "单元"]:
        values = set(re.findall(name + r'id\s*:\s*["“”]?(\d+)', plain, re.IGNORECASE))
        if len(values) > 1:
            raise ValueError("一行出现多个操作、计划或单元编号，请拆分核实")
        numbers[name] = identifier(plain, name)
    products = sorted(
        set(re.findall(r'商品id\s*:\s*["“”]?(\d+)', plain, re.IGNORECASE))
    )
    if not isinstance(row.get("before", ""), str) or not isinstance(
        row.get("after", ""), str
    ):
        raise TypeError("调整前后的值须保留为原始文本")
    kind = label(row["type"])
    action = (
        "pause_plan"
        if module == "计划相关" and kind == "暂停计划" and numbers["计划"]
        else "other"
    )
    action = _pause_action(action, module, plain, numbers["计划"], products)
    if "取消暂停" in plain or "恢复推广" in plain:
        action = "other"
    return {
        "scene": scene,
        "operation": numbers["操作"],
        "time": observed.isoformat(),
        "source": label(row["source"]),
        "module": module,
        "type": kind,
        "plan": numbers["计划"],
        "unit": numbers["单元"],
        "products": ",".join(products),
        "before": row.get("before", ""),
        "after": row.get("after", ""),
        "action": action,
        "detail": detail,
    }


def collect(snapshot):
    start = date.fromisoformat(snapshot["start"])
    end = date.fromisoformat(snapshot["end"])
    names = snapshot["scenes"]
    groups = snapshot["groups"]
    if (
        start > end
        or not isinstance(names, list)
        or not names
        or not isinstance(groups, dict)
        or len(names) != len(set(names))
        or set(names) != set(groups)
        or any(label(n) != n for n in names)
    ):
        raise ValueError("核对日期范围、场景清单及已采场景")
    rows = []
    for scene in names:
        group = groups[scene]
        pages = group["pages"]
        total = group["total"]
        if type(total) is not int or total < 0 or not isinstance(pages, list):
            raise ValueError("缺少有效的场景总数和分页")
        if total == 0:
            if pages or group.get("empty_confirmed") is not True:
                raise ValueError("零行场景须有已核实的空态")
            continue
        if (
            group.get("empty_confirmed")
            or not pages
            or pages[-1].get("last") is not True
        ):
            raise ValueError("未核实最后一页")
        count = 0
        previous = set()
        for index, page in enumerate(pages, 1):
            data = page["rows"]
            if (
                type(page["number"]) is not int
                or page["number"] != index
                or not isinstance(data, list)
                or not data
                or (index < len(pages) and page.get("last"))
            ):
                raise ValueError("页号不连续、分页内容为空或末页标记错误")
            parsed = [parse_row(row, scene, start, end) for row in data]
            proof = tuple(sorted(tuple(r[k] for k in FIELDS) for r in parsed))
            if proof in previous:
                raise ValueError("重复页面，请重新核实翻页状态")
            previous.add(proof)
            rows.extend(parsed)
            count += len(parsed)
        if count != total:
            raise ValueError("场景总数与分页行数不一致")
    return rows


def reconcile(snapshot, ledger=None):
    account = label(snapshot["account"])
    rows = collect(snapshot)
    stored = {}
    if ledger is not None:
        if ledger["account"] != account or not isinstance(ledger["items"], list):
            raise ValueError("核对历史台账格式与账户别名")
        for old in ledger["items"]:
            if set(old) != set(FIELDS) or not all(
                isinstance(x, str) for x in old.values()
            ):
                raise ValueError("历史台账字段异常")
            pair = (label(old["scene"]), label(old["operation"]))
            if pair in stored:
                raise ValueError("历史台账已含重复编号")
            stored[pair] = old
    prior = set(stored)
    added = []
    review = []
    duplicates = 0
    for row in rows:
        if not row["operation"] or row["action"] == "unknown":
            review.append(row)
            continue
        pair = (row["scene"], row["operation"])
        if pair in stored:
            if stored[pair] != row:
                raise ValueError("同场景同操作编号的内容冲突，未合并")
            duplicates += 1
            continue
        stored[pair] = row
        added.append(row)
    combined = sorted(
        stored.values(), key=lambda r: (r["time"], r["scene"], r["operation"])
    )
    return {
        "ledger": {"account": account, "items": combined},
        "added": added,
        "review": review,
        "summary": {
            "observed": len(rows),
            "previous": len(prior),
            "added": len(added),
            "duplicates": duplicates,
            "review": len(review),
            "total": len(combined),
        },
    }


def display(value):
    if value.lstrip().startswith(("=", "+", "-", "@")) or value.startswith(
        ("\t", "\r", "\n")
    ):
        return "'" + value
    return value


def save_new(result, folder):
    if folder.exists() or folder.is_symlink() or not folder.parent.is_dir():
        raise ValueError("输出须为现有父目录下的新目录")
    with TemporaryDirectory(dir=folder.parent) as temp:
        stage = Path(temp) / "result"
        stage.mkdir()
        data = stage / "ledger.json"
        data.write_text(
            json.dumps(result["ledger"], ensure_ascii=False, indent=2), encoding="utf-8"
        )
        if json.loads(data.read_text(encoding="utf-8")) != result["ledger"]:
            raise ValueError("台账回读失败")
        for name, rows in [
            ("台账", result["ledger"]["items"]),
            ("新增", result["added"]),
            ("待核", result["review"]),
        ]:
            path = stage / (name + ".csv")
            with path.open("x", encoding="utf-8-sig", newline="") as stream:
                writer = csv.writer(stream)
                writer.writerow(HEADERS)
                writer.writerows([display(r[field]) for field in FIELDS] for r in rows)
            with path.open(encoding="utf-8-sig", newline="") as stream:
                if sum(1 for _ in csv.reader(stream)) != len(rows) + 1:
                    raise ValueError("结果行数回读失败")
        if folder.exists() or folder.is_symlink():
            raise FileExistsError
        stage.rename(folder)


def unique_pairs(pairs):
    if len(dict(pairs)) != len(pairs):
        raise ValueError("JSON 含重复字段")
    return dict(pairs)


def read(path):
    return json.loads(
        path.read_text(encoding="utf-8-sig"), object_pairs_hook=unique_pairs
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    argspec = parser.add_mutually_exclusive_group(required=True)
    argspec.add_argument("--demo", action="store_true", help="虚构的分页快照")
    argspec.add_argument("--snapshot", type=Path, help="本地分页快照 JSON")
    parser.add_argument("--ledger", type=Path, help="已有同账户 ledger.json")
    parser.add_argument("--output", type=Path, help="新建结果目录，省略仅预览")
    args = parser.parse_args()
    if args.demo and args.ledger:
        parser.error("演示不接受自有台账")
    sample = Path(__file__).resolve().parents[1] / "examples"
    try:
        snapshot = read(sample / "snapshot.json" if args.demo else args.snapshot)
        ledger = read(args.ledger) if args.ledger else None
        result = reconcile(snapshot, ledger)
        if args.output:
            save_new(result, args.output)
    except (KeyError, TypeError, AttributeError, OverflowError):
        parser.error("分页快照或台账字段不完整，请对照示例")
    except OSError:
        parser.error("请检查文件权限和路径，已有目录不会覆盖")
    except ValueError as exc:
        parser.error(str(exc))
    print(
        json.dumps(
            {**result["summary"], "written": bool(args.output)},
            ensure_ascii=False,
            indent=2,
        )
    )
    return 1 if result["review"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
