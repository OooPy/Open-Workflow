import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

from docx import Document
from office_io import fill, main, preview
from openpyxl import Workbook


def test_text_columns(tmp_path):
    path = tmp_path / "items.tsv"
    path.write_text("款号\t件数\n001\t1\n002\t2\n", encoding="utf-8-sig")
    seen = preview(path, 1, None, ["款号", "说明"])
    assert seen["row_count"] == 2
    assert seen["missing"] == ["说明"]
    assert seen["preview_rows"] == [{"款号": "001", "件数": "1"}]
    with pytest.raises(ValueError):
        preview(path, 1, "工作表", [])


def test_workbook(tmp_path):
    path = tmp_path / "sample.xlsx"
    book = Workbook()
    tab = book.create_sheet("报价")
    tab.append(["货号", "金额"])
    tab.append(["010", 0])
    book.save(path)
    book.close()
    result = preview(path, 2, "报价", ["货号", "金额"])
    assert not result["missing"]
    assert result["preview_rows"] == [{"货号": "010", "金额": 0}]
    with pytest.raises(ValueError):
        preview(path, 2, "缺失", [])


def test_docx_replacement_copy(tmp_path):
    template = tmp_path / "word.docx"
    book = Document()
    para = book.add_paragraph("名称 ")
    para.add_run("{{物").bold = True
    para.add_run("品}}")
    book.add_table(rows=1, cols=1).cell(0, 0).text = "{{数量}} 盒"
    book.save(template)
    original = template.read_bytes()
    result = preview(template, 2, None, [])
    assert result["table_count"] == 1 and result["paragraph_count"] == 1
    output = tmp_path / "output.docx"
    report = fill(template, {"物品": "玻璃珠", "数量": 0}, output)
    assert report["changed"] == 2
    assert template.read_bytes() == original
    new = Document(output)
    assert new.paragraphs[0].text == "名称 玻璃珠"
    assert new.tables[0].cell(0, 0).text == "0 盒"
    with pytest.raises(FileExistsError):
        fill(template, {"物品": "画笔", "数量": 5}, output)
    with pytest.raises(FileExistsError):
        fill(template, {"物品": "画笔", "数量": 5}, template)


@pytest.mark.parametrize(
    "mapping", [{}, {"其他": "文字"}, {"物品": None}, {"物品": "{{数量}}"}]
)
def test_incomplete_mapping(tmp_path, mapping):
    source = tmp_path / "note.docx"
    doc = Document()
    doc.add_paragraph("{{物品}}")
    doc.save(source)
    with pytest.raises(ValueError):
        fill(source, mapping, tmp_path / "new.docx")
    assert not (tmp_path / "new.docx").exists()


def test_preview_field_check(tmp_path, capsys):
    source = tmp_path / "note.csv"
    source.write_text("名称,规格\n帐篷,双人\n", encoding="utf-8")
    assert main(["preview", str(source), "--require", "名称", "数量"]) == 1
    assert json.loads(capsys.readouterr().out)["missing"] == ["数量"]


def test_plain_text_does_not_replace(tmp_path):
    p = tmp_path / "a.docx"
    b = Document()
    b.add_paragraph("颜色 {{颜色}}")
    b.save(p)
    out = tmp_path / "b.docx"
    fill(p, {"颜色": "青"}, out)
    assert Document(out).paragraphs[0].text == "颜色 青"


def test_reject_ambiguous_columns(tmp_path):
    path = tmp_path / "bad.csv"
    path.write_text("名称,名称\nx,y\n", encoding="utf8")
    with pytest.raises(ValueError, match="重复"):
        preview(path, 1, None, [])
