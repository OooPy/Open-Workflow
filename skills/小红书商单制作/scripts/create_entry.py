"""检查商单内容并按日期、商家、主题建立本地工作目录。"""

import argparse
import json
import re
from datetime import date
from pathlib import Path


def component(value):
    value = re.sub(r'[\\/:*?"<>|\x00-\x1f]', "_", value).strip().strip(".")
    if not value:
        raise ValueError("商家和主题不能为空")
    return value


def create(root, bf=None, topic=None, day=None, revision_of=None):
    root = Path(root).resolve()
    if revision_of:
        parent = Path(revision_of).resolve()
        if not parent.is_relative_to(root) or not parent.is_dir():
            raise ValueError("修订必须指向归档根目录内已有条目")
        if not re.fullmatch(r"第\d+条_.+", parent.name):
            raise ValueError("修订必须指向第几条目录，不能指向交付或其他修订")
        prefix, suffix, start = "修订", "", 2
    else:
        day = date.fromisoformat(day) if day else date.today()  # noqa: DTZ011 - 按建档人的本地日历
        parent = root / day.isoformat() / ("BF_" + component(bf or ""))
        prefix, suffix, start = "第", "条_" + component(topic or ""), 1
    parent.mkdir(parents=True, exist_ok=True)
    pattern = r"^修订(\d+)$" if revision_of else r"^第(\d+)条_"
    numbers = [
        int(m.group(1)) for p in parent.iterdir() if (m := re.match(pattern, p.name))
    ]
    number = max([start - 1] + numbers) + 1
    dest = parent / f"{prefix}{number:02d}{suffix}"
    # mkdir is exclusive: a concurrent collision fails without changing old files.
    dest.mkdir()
    for folder in ("交付", "工作文件", "校验"):
        (dest / folder).mkdir()
    info = {
        "bf": bf,
        "topic": topic,
        "created_date": date.today().isoformat(),  # noqa: DTZ011 - 记录本地建档日
        "revision_of": str(parent) if revision_of else None,
        "status": "待制作",
    }
    (dest / "工作文件" / "条目信息.json").write_text(
        json.dumps(info, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    return dest


def field(value, label):
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{label} 需要非空文本")
    return value.strip()


def array(value, label, *, optional=False):
    if not isinstance(value, list) or (not optional and not value):
        raise ValueError(f"{label} 需要列表")
    return value


def prepare(brief):
    """Validate first so invalid content leaves no half-built archive."""
    shop = field(brief["shop"], "商家")
    topic = field(brief["topic"], "主题")
    title = field(brief["title"], "拟用标题")
    body = field(brief["body"], "拟用正文")
    caption = title + "\n\n" + body + "\n"
    required = [
        field(s, "必写词") for s in array(brief["required"], "必写词", optional=True)
    ]
    forbidden = [
        field(s, "禁写词") for s in array(brief["forbidden"], "禁写词", optional=True)
    ]
    if any(s not in caption for s in required):
        raise ValueError("文案缺少必写项")
    if any(s in caption for s in forbidden):
        raise ValueError("文案包含禁写项")
    outline = [f"# {topic}", "", f"商家　{shop}", "", "## 每日安排"]
    for n, row in enumerate(array(brief["days"], "行程"), 1):
        stops = [field(s, "行程节点") for s in array(row, "行程节点")]
        outline.append(f"- 第 {n} 天　" + " → ".join(stops))
    outline.extend(["", "## 图片槽位"])
    tasks = []
    for i, page in enumerate(array(brief["pages"], "页面"), 1):
        heading = field(page["heading"], "页面标题")
        outline.extend(["", f"### 第 {i} 页　{heading}"])
        for j, slot in enumerate(array(page["slots"], "槽位"), 1):
            kind = slot["kind"]
            if kind not in ("实拍", "AI示意", "留空"):
                raise ValueError("图片类型须为 实拍、AI示意 或 留空")
            subject = field(slot["subject"], "画面内容")
            note = field(slot["note"], "拍摄要求、提示词或留空说明")
            label = f"P{i:02d}_S{j:02d}"
            outline.append(f"- {label}　{kind}　{subject}　{note}")
            tasks.append(
                {
                    "id": label,
                    "kind": kind,
                    "subject": subject,
                    "note": note,
                    "file": "",
                    "source_or_prompt": "",
                    "verified": False,
                }
            )
    outline.extend(["", "## 待核实"])
    for claim in array(brief["verify"], "待核实项", optional=True):
        outline.append("- [ ] " + field(claim, "待核实项"))
    return caption, "\n".join(outline) + "\n", tasks


def save_entry(root, brief, day=None, revision_of=None):
    text, outline, tasks = prepare(brief)
    if revision_of:
        if day:
            raise ValueError("修订沿用原日期")
        previous = Path(revision_of).resolve()
        if not previous.is_relative_to(Path(root).resolve()):
            raise ValueError("修订目录须位于归档根目录内")
        if previous.parent.name != "BF_" + component(brief["shop"]):
            raise ValueError("商家不一致，请新建条目")
    else:
        day = date.fromisoformat(day) if day else date.today()  # noqa: DTZ011 - 与建档日期一致
        root = Path(root).resolve()
        folder = root / day.isoformat() / ("BF_" + component(brief["shop"]))
        if folder.resolve() != folder:
            raise ValueError("归档目录不能指向链接")
        day = day.isoformat()
    dest = create(root, brief["shop"], brief["topic"], day, revision_of)
    work = dest / "工作文件"
    (work / "需求.json").write_text(
        json.dumps(brief, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    (work / "执行单.md").write_text(outline, encoding="utf-8")
    (work / "待审文案.txt").write_text(text, encoding="utf-8")
    (dest / "校验" / "图片来源待核对.json").write_text(
        json.dumps(tasks, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    return dest


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("brief", type=Path, help="商单 JSON")
    parser.add_argument("--root", type=Path, help="归档目录。不提供时只预览")
    parser.add_argument("--date", help="首次制作日期，格式 YYYY-MM-DD")
    parser.add_argument("--revision-of", type=Path, help="已有条目目录，修订从 02 起")
    args = parser.parse_args()
    try:
        brief = json.loads(args.brief.read_text(encoding="utf-8-sig"))
        if not args.root:
            if args.date or args.revision_of:
                parser.error("建档参数需要同时提供 --root")
            _, outline, tasks = prepare(brief)
            print(outline)
            print(f"共 {len(tasks)} 个图片槽位，仅预览")
        else:
            print(save_entry(args.root, brief, args.date, args.revision_of))
    except (KeyError, ValueError, TypeError, OSError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
