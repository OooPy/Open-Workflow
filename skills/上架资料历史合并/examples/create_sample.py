"""创建两个合成的本地数据表。"""
import argparse
from pathlib import Path

from openpyxl import Workbook
from openpyxl.worksheet.table import Table


def create_sample(directory: Path):
    directory.mkdir(parents=True, exist_ok=False)
    for name, table, rows in (
        ("历史", "HistoryData", [["DEMO-A", "浅色", 1]]),
        ("批次", "ListingData", [["DEMO-A", "深色", 2], ["DEMO-B", "浅色", "=1+2"]]),
    ):
        workbook = Workbook()
        sheet = workbook.active
        sheet.title = name
        sheet.append(["货号", "颜色", "数量"])
        for row in rows:
            sheet.append(row)
        sheet.add_table(Table(displayName=table, ref=f"A1:C{sheet.max_row}"))
        workbook.save(directory / f"{name}.xlsx")
        workbook.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path, help="新的样例目录")
    create_sample(parser.parse_args().directory)
