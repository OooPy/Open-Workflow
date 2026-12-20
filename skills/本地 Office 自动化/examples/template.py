"""Create an example document at a user-supplied, previously unused path."""

import argparse
from pathlib import Path

from docx import Document

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="生成虚构的装箱单模板")
    parser.add_argument("output", type=Path)
    path = parser.parse_args().output
    if path.suffix.lower() != ".docx":
        parser.error("请指定新的 .docx 文件")
    doc = Document()
    doc.add_heading("装箱单", 0)
    doc.add_paragraph("请核对 {{品名}} 的件数。")
    table = doc.add_table(rows=1, cols=2)
    table.cell(0, 0).text = "{{品名}}"
    table.cell(0, 1).text = "{{数量}} 件"
    with path.open("xb") as stream:
        doc.save(stream)
