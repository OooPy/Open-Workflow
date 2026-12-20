"""核对本地导出文件的 SHA-256。"""

import hashlib
from pathlib import Path


def parse_sales_source_evidence(output: str) -> tuple[Path, str]:
    values: dict[str, str] = {}
    for line in output.splitlines():
        key, separator, value = line.strip().partition("=")
        if separator and key in {"source_file", "source_sha256"}:
            values[key] = value.strip()
    source_value = values.get("source_file", "")
    if not source_value:
        raise ValueError("销售导出成功但未返回 source_file")
    source_path = Path(source_value).resolve(strict=True)
    if not source_path.is_file():
        raise ValueError(f"销售导出 source_file 不是物理文件: {source_path}")
    actual_sha256 = hashlib.sha256(source_path.read_bytes()).hexdigest()
    reported_sha256 = values.get("source_sha256", "")
    if reported_sha256 and reported_sha256.lower() != actual_sha256:
        raise ValueError(
            f"销售导出 source_sha256 不匹配: reported={reported_sha256} actual={actual_sha256}"
        )
    return (source_path, actual_sha256)
