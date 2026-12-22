"""在独立进程调用对应平台已公开的报表解析工具。"""

import csv
from datetime import datetime
from importlib import import_module
from itertools import chain, islice
import json
from pathlib import Path
import shutil
import sys
from tempfile import TemporaryDirectory
from zipfile import ZipFile

from openpyxl import load_workbook


SKILLS = Path(__file__).resolve().parents[2] / "skills"
PARSERS = {
    "taobao": ("淘宝生意参谋报表处理", "sycm_reports"),
    "jd": ("京东商智报表处理", "jd_reports"),
}


def unpack_single_table(path, scratch):
    if path.suffix != ".zip":
        return path
    with ZipFile(path) as archive:
        entries = [
            entry for entry in archive.infolist()
            if not entry.is_dir() and Path(entry.filename).suffix.lower() in {".csv", ".xls", ".xlsx"}
        ]
        if len(entries) != 1 or entries[0].file_size > 100 * 1024 * 1024:
            raise ValueError("压缩包应包含一张不超过 100 MiB 的报表。")
        entry = entries[0]
        target = scratch / ("报表" + Path(entry.filename).suffix.lower())
        with archive.open(entry) as stream, target.open("wb") as output:
            shutil.copyfileobj(stream, output)
        return target


def xls_values(path):
    import xlrd

    book = xlrd.open_workbook(str(path), on_demand=True)
    try:
        sheet = book.sheet_by_index(0)
        for index in range(sheet.nrows):
            yield [
                xlrd.xldate_as_datetime(cell.value, book.datemode)
                if cell.ctype == xlrd.XL_CELL_DATE else cell.value
                for cell in sheet.row(index)
            ]
    finally:
        book.release_resources()


def table_records(lines, report_io, spu_export_day):
    if spu_export_day is None:
        return list(report_io._records(lines)), False
    lines = iter(lines)
    preview = list(islice(lines, 10))
    for index, line in enumerate(preview):
        fields = {report_io.normalized(value) for value in line}
        if (
            fields.intersection({"spu", "spuid", "商品spu"})
            and fields.intersection({"成交金额", "支付金额", "成交金额(元)"})
            and fields.intersection({"成交单量", "支付单量", "成交订单数"})
            and not fields.intersection(report_io.DATE)
        ):
            def dated_rows():
                yield [*line, "日期"]
                for cells in chain(preview[index + 1 :], lines):
                    if any(report_io.text(value) for value in cells):
                        if any(report_io.text(value) for value in cells[len(line) :]):
                            raise ValueError("SPU 数据行超出表头范围。")
                        padded = [*cells[: len(line)], *([None] * max(0, len(line) - len(cells)))]
                        yield [*padded, spu_export_day]

            return list(report_io._records(dated_rows())), True
    return list(report_io._records(chain(preview, lines))), False


def read_table(path, report_io, prefer_data_sheet, spu_export_day):
    if path.suffix == ".xls":
        return table_records(xls_values(path), report_io, spu_export_day)
    if path.suffix == ".csv":
        for encoding in ("utf-8-sig", "gb18030"):
            try:
                with path.open(encoding=encoding, newline="") as stream:
                    return table_records(csv.reader(stream, strict=True), report_io, spu_export_day)
            except UnicodeDecodeError:
                if encoding == "gb18030":
                    raise
    with path.open("rb") as stream:
        workbook = load_workbook(stream, read_only=True, data_only=True)
        try:
            sheet = (
                workbook["data"] if prefer_data_sheet and "data" in workbook.sheetnames
                else workbook.worksheets[0]
            )
            return table_records(sheet.values, report_io, spu_export_day)
        finally:
            workbook.close()


def verify_file(platform, kind, raw, day, shop, result):
    skill, parser = PARSERS[platform]
    sys.path.insert(0, str(SKILLS / skill / "scripts"))
    report_io = import_module("report_io")
    process = import_module(parser).process
    with TemporaryDirectory(dir=raw.parent) as location:
        scratch = Path(location)
        rows, export_date_only = read_table(
            unpack_single_table(raw, scratch), report_io,
            prefer_data_sheet=platform == "taobao" and kind in {"shop", "flow"},
            spu_export_day=day if platform == "jd" and kind == "spu" else None,
        )
        for row in rows:
            for field, value in row.items():
                if report_io.normalized(field) in report_io.DATE and isinstance(value, datetime):
                    row[field] = value.date().isoformat()
        in_file = any("shop" in row for row in report_io.project(rows, {"shop": report_io.SHOP}))
        source = scratch / "报表.json"
        source.write_text(json.dumps(rows, ensure_ascii=False, default=str), encoding="utf-8")
        result_data = process(kind, [source], shop=shop if in_file else None, start=day, end=day)
        if export_date_only:
            result_data["日期来源"] = "京东商智单日导出任务"
        result.write_text(
            json.dumps(result_data, ensure_ascii=False, indent=2, default=str), encoding="utf-8",
        )


if __name__ == "__main__":
    try:
        _, platform, kind, raw, day, shop, result = sys.argv
        verify_file(platform, kind, Path(raw), day, shop, Path(result))
    except (OSError, ValueError, csv.Error) as exc:
        print(f"文件校验失败。{exc}", file=sys.stderr)
        raise SystemExit(2) from None
    except Exception as exc:
        print(f"无法读取报表 ({type(exc).__name__})。请检查原件格式。", file=sys.stderr)
        raise SystemExit(2) from None
