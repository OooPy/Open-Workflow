"""Read one local table at a time, retaining the original row numbers."""

from dataclasses import dataclass
from pathlib import Path
from typing import Any

from openpyxl import load_workbook

EMPTY_OR_ERROR = {
    "",
    "#REF!",
    "#DIV/0!",
    "#N/A",
    "#VALUE!",
    "#NUM!",
    "#NAME?",
    "#NULL!",
}
SPU = ("SPU", "SPUID", "商品编码")
CATEGORY = ("三级类目", "类目")


def normalized_header(value):
    return value.strip().casefold() if isinstance(value, str) else ""


def has_saved_value(value: Any) -> bool:
    return value is not None and (
        not isinstance(value, str) or value.strip() not in EMPTY_OR_ERROR
    )


def _positions(headers: tuple, aliases: tuple[str, ...]) -> list[int]:
    names = {normalized_header(alias) for alias in aliases}
    return [
        index
        for index, header in enumerate(headers)
        if normalized_header(header) in names
    ]


def _column(positions: list[int], headers: tuple, field: str, location: str) -> int:
    if len(positions) != 1:
        found = ", ".join(
            f"{headers[index]!r}（列 {index + 1}）" for index in positions
        )
        raise ValueError(f"{location} 无法唯一识别{field}列：{found or '未找到'}")
    return positions[0]


@dataclass(frozen=True)
class SourceRow:
    sheet: str
    row_number: int
    fields: dict[str, Any]

    @property
    def location(self):
        return f"{self.sheet} 第 {self.row_number} 行"


def _identifier(value, location):
    if not has_saved_value(value):
        raise ValueError(f"{location} 缺少商品编码")
    if type(value) is int and 0 <= value < 10**15:
        return str(value)
    if isinstance(value, str):
        return value.strip()
    raise ValueError(f"{location} 请用文本保存商品编码")


def read_rows(file: Path, field: str, sheet: str | None = None):
    names = {"price": ("报价", "基准价", "普惠价"), "cost": ("采购成本", "成本")}[field]
    if file.suffix.lower() != ".xlsx":
        raise ValueError("需要 XLSX 工作簿")
    book = load_workbook(file, read_only=True, data_only=True)
    try:
        if sheet is None and len(book.sheetnames) != 1:
            raise ValueError("多个工作表，请指定工作表名称")
        if sheet is not None and sheet not in book.sheetnames:
            raise ValueError("指定的工作表不存在")
        table = book[sheet] if sheet else book.worksheets[0]
        columns = {}
        groups = {}
        for index, row in enumerate(table.iter_rows(values_only=True), 1):
            here = f"{table.title} 第 {index} 行"
            if not columns:
                ids = _positions(row, SPU)
                if not ids:
                    if index >= 30:
                        break
                    continue
                columns["id"] = _column(ids, row, "SPU", here)
                columns[field] = _column(_positions(row, names), row, names[0], here)
                cats = _positions(row, CATEGORY)
                if cats:
                    columns["category"] = _column(cats, row, "类目", here)
                continue
            if all(v is None or v == "" for v in row):
                continue
            item = {
                k: row[col] if col < len(row) else None for k, col in columns.items()
            }
            key = _identifier(item.pop("id"), here)
            if normalized_header(key) in {v.casefold() for v in SPU}:
                raise ValueError(f"{here} 表头重复")
            category = item.get("category")
            item["category"] = (
                str(category).strip() if has_saved_value(category) else None
            )
            groups.setdefault(key, []).append(SourceRow(table.title, index, item))
        if not columns or not groups:
            raise ValueError("找不到有数据的表头，请检查前 30 行及 SPU 列")
        return groups
    finally:
        book.close()
