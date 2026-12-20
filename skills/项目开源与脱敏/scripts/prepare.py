"""Prepare a new local review directory from an explicit list of text files."""

from __future__ import annotations

import argparse
import json
import re
import tempfile
from pathlib import Path

EXTENSIONS = {
    ".py",
    ".md",
    ".txt",
    ".json",
    ".yml",
    ".yaml",
    ".toml",
    ".js",
    ".mjs",
    ".ts",
    ".css",
    ".html",
}
LIMIT = 2 * 1024 * 1024
CHECKS = {
    "疑似凭据": r"""(?i)(?:password|secret|api[_-]?key|cookie|token)["']?\s*[:=]\s*\S|bearer\s+\S+|-----BEGIN .*PRIVATE KEY|gh[pousr]_|sk-[\w-]{12}""",
    "内部标识": r"(?i)\b(?:tbl|ou_|cli_)[a-z0-9]{10,}",
    "个人目录或共享路径": r"(?i)\b[a-z]:[\\/]|/(?:Users|home|mnt|Volumes)/|\\\\[\w.-]+\\",
    "联系信息": r"[\w.+-]+@[\w.-]+\.\w+",
    "长编号": r"\d{11,}",
    "内网地址": r"\b(?:10|192\.168|172\.(?:1[6-9]|2\d|3[01]))\.[0-9.]+",
    "带身份的链接": r"(?i)https?://[^/\s]+@",
}


def load_plan(path: Path) -> tuple[list[str], dict[str, str]]:
    plan = json.loads(path.read_text(encoding="utf-8-sig"))
    if not isinstance(plan, dict) or set(plan) - {"files", "replace"}:
        raise ValueError
    files = plan.get("files")
    mapping = plan.get("replace", {})
    if not isinstance(files, list) or not files or not all(isinstance(s, str) for s in files):
        raise ValueError
    if len({s.casefold() for s in files}) != len(files):
        raise ValueError
    if not isinstance(mapping, dict) or not all(
        k.strip() and isinstance(v, str) and re.fullmatch(r"<[A-Z][A-Z0-9_]*>", v)
        for k, v in mapping.items()
    ):
        raise ValueError
    return files, mapping


def read_source(root: Path, name: str) -> str:
    parts = name.split("/")
    file = root
    for part in parts:
        if (
            not part
            or part.startswith(".")
            or part != part.strip(" .")
            or "\\" in part
            or ":" in part
            or not part.isprintable()
            or re.fullmatch(r"(?i)(?:con|prn|aux|nul|com\d|lpt\d)(?:\..*)?", part)
        ):
            raise ValueError
        file = file / part
        if file.is_symlink() or getattr(file, "is_junction", lambda: False)():
            raise ValueError
    if (
        not file.resolve(strict=True).is_relative_to(root)
        or not file.is_file()
        or file.suffix.lower() not in EXTENSIONS
        or file.stat().st_size > LIMIT
        or re.search(
            r"(?i)(?:^|[._-])(?:secrets?|credentials?|cookies?|private|local)(?:[._-]|$)", file.name
        )
    ):
        raise ValueError
    text = file.read_text(encoding="utf-8-sig")
    if "\0" in text:
        raise ValueError
    return text


def prepare(source: Path, plan: Path, out: Path | None = None) -> dict:
    root = source.resolve(strict=True)
    if not root.is_dir() or plan.resolve().is_relative_to(root):
        raise ValueError
    files, mapping = load_plan(plan)
    pending = {}
    issues = []
    for index, name in enumerate(files, 1):
        try:
            text = read_source(root, name)
        except (ValueError, OSError, RuntimeError):
            issues.append({"file": index, "reason": "路径、大小或文件类型不允许"})
            continue
        for key in sorted(mapping, key=len, reverse=True):
            text = text.replace(key, mapping[key])
        for line_no, line in enumerate([name, *text.splitlines()]):
            for reason, pattern in CHECKS.items():
                if re.search(pattern, line):
                    issues.append({"file": index, "line": line_no, "reason": reason})
        pending[name] = text
    written = 0
    if out is not None and not issues:
        dest = out.resolve()
        if dest.is_relative_to(root) or out.is_symlink() or not dest.parent.is_dir():
            raise ValueError
        if dest.exists():
            raise FileExistsError
        with tempfile.TemporaryDirectory(dir=dest.parent) as tmp:
            staging = Path(tmp) / "review"
            staging.mkdir(mode=0o700)
            for name, text in pending.items():
                target = staging / name
                target.parent.mkdir(parents=True, exist_ok=True)
                with target.open("x", encoding="utf-8", newline="\n") as stream:
                    stream.write(text)
                if target.read_text(encoding="utf-8") != text:
                    raise OSError
                written += 1
            if dest.exists() or dest.is_symlink():
                raise FileExistsError
            staging.rename(dest)
    return {"ok": not issues, "files": len(files), "issues": issues, "written": written}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("plan", type=Path)
    parser.add_argument("--out", type=Path, help="全新的本地审阅目录，省略时只检查")
    args = parser.parse_args()
    try:
        result = prepare(args.source, args.plan, args.out)
    except (ValueError, OSError, RuntimeError):
        result = {"ok": False, "reason": "检查源文件、清单与输出路径，已存在的目录不能覆盖"}
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if result["ok"] else 2


if __name__ == "__main__":
    raise SystemExit(main())
