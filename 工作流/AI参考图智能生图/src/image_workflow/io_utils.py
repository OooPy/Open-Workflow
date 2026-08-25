"""Small deterministic I/O helpers."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

from .errors import ConflictError


def canonical_json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def payload_hash(value: Any) -> str:
    return hashlib.sha256(canonical_json(value).encode("utf-8")).hexdigest()


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def safe_write_text(path: Path, content: str) -> None:
    """Create a text file, or accept an identical existing file without overwriting."""
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        if not path.is_file() or path.read_text(encoding="utf-8") != content:
            raise ConflictError(f"现有文件与本次内容冲突，拒绝覆盖：{path}")
        return
    path.write_text(content, encoding="utf-8")


def safe_write_json(path: Path, value: Any) -> None:
    safe_write_text(path, json.dumps(value, ensure_ascii=False, indent=2) + "\n")
