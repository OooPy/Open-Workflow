"""Minimal, values-only OOXML for the listing exchange. No macros or formula execution."""

import io
import os
import posixpath
import re
import zipfile
from datetime import datetime, timedelta, timezone
from xml.etree import ElementTree as ET
from xml.sax.saxutils import escape, quoteattr

NS = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
REL = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
PKG = "http://schemas.openxmlformats.org/package/2006/relationships"
N = "{" + NS + "}"
TAB = "款式信息"
HEIGHT = "鞋底厚度/后跟高/鞋跟高度"


def column(index):
    letters = ""
    while index:
        index, rem = divmod(index - 1, 26)
        letters = chr(rem + 65) + letters
    return letters


def rich_text(node):
    return "".join(t.text or "" for t in node.iter(N + "t"))


def rows(path, tab):
    """Stream a sheet, including saved formula values. Never open URLs in cells."""
    with zipfile.ZipFile(path) as book:
        refs = {
            link.get("Id"): link.get("Target")
            for link in ET.fromstring(book.read("xl/_rels/workbook.xml.rels"))
        }
        sheets = ET.fromstring(book.read("xl/workbook.xml")).find(N + "sheets")
        ref = next((s.get(f"{{{REL}}}id") for s in sheets if s.get("name") == tab), None)
        if ref not in refs:
            raise ValueError(f"{path} 缺少工作表 {tab}")
        target = posixpath.normpath(posixpath.join("xl", refs[ref])).lstrip("/")
        strings = []
        if "xl/sharedStrings.xml" in book.namelist():
            with book.open("xl/sharedStrings.xml") as source:
                for _, item in ET.iterparse(source):
                    if item.tag == N + "si":
                        strings.append(rich_text(item))
                        item.clear()
        with book.open(target) as source:
            for _, row in ET.iterparse(source):
                if row.tag != N + "row":
                    continue
                cells = {}
                for c in row.iterfind(N + "c"):
                    key = c.get("r").rstrip("0123456789")
                    kind = c.get("t")
                    value = c.findtext(N + "v", "")
                    if kind == "s" and value:
                        value = strings[int(value)]
                    elif kind == "inlineStr":
                        value = rich_text(c)
                    elif kind == "e":
                        value = ""
                    if value.strip():
                        cells[key] = value.strip()
                row.clear()
                if cells:
                    yield cells


def header(text):
    return re.sub(r"\s+", "", text).replace("(", "（").replace(")", "）")


def records(path, tab, needed, select=None):
    data = rows(path, tab)
    fields = {k: header(v) for k, v in next(data, {}).items()}
    missing = set(needed) - set(fields.values())
    if missing:
        raise ValueError(f"{path} 的 {tab} 缺少字段 {sorted(missing)}")
    selected = None
    if select:
        field, codes = select
        choices = [k for k, name in fields.items() if name == field]
        if len(choices) != 1:
            raise ValueError(f"{tab} 找不到唯一的 {field} 列")
        selected = choices[0]
    for raw in data:
        if selected and raw.get(selected, "").upper() not in codes:
            continue
        item = {}
        for k, name in fields.items():
            if k in raw:
                item.setdefault(name, raw[k])
        yield item


def styles():
    colors = ["4472C4", "FFF258", "BACEFD", "E0E5EB", "E6F2FF", "FFF0CC", "FFFFFF"]
    fills = "".join(
        f'<fill><patternFill patternType="solid"><fgColor rgb="FF{c}"/>'
        '<bgColor indexed="64"/></patternFill></fill>'
        for c in colors
    )
    formats = ['<xf numFmtId="0" fontId="0" fillId="0" borderId="0" xfId="0"/>']
    for i in range(len(colors)):
        font = 2 if i == 0 else 1 if i < 3 else 0
        formats.append(
            f'<xf numFmtId="0" fontId="{font}" fillId="{i + 2}" borderId="0" xfId="0" '
            'applyFill="1" applyFont="1" applyAlignment="1">'
            '<alignment horizontal="center" vertical="center" wrapText="1"/></xf>'
        )
    return (
        f'<styleSheet xmlns="{NS}"><fonts count="3">'
        '<font><sz val="11"/><name val="Microsoft YaHei"/></font>'
        '<font><b/><sz val="10"/><name val="Microsoft YaHei"/></font>'
        '<font><b/><sz val="11"/><color rgb="FFFFFFFF"/><name val="Microsoft YaHei"/></font>'
        '</fonts><fills count="9"><fill><patternFill patternType="none"/></fill>'
        f'<fill><patternFill patternType="gray125"/></fill>{fills}</fills>'
        '<borders count="1"><border><left/><right/><top/><bottom/><diagonal/></border></borders>'
        '<cellStyleXfs count="1"><xf numFmtId="0" fontId="0" '
        'fillId="0" borderId="0"/></cellStyleXfs>'
        f'<cellXfs count="8">{"".join(formats)}</cellXfs>'
        '<cellStyles count="1"><cellStyle name="Normal" xfId="0" builtinId="0"/></cellStyles>'
        "</styleSheet>"
    )


def pack(tabs):
    """Assemble plain worksheets and one shared style sheet."""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr(
            "_rels/.rels",
            f'<Relationships xmlns="{PKG}"><Relationship '
            f'Id="rId1" Type="{REL}/officeDocument" Target="xl/workbook.xml"/></Relationships>',
        )
        archive.writestr("xl/styles.xml", styles())
        links = [f'<Relationship Id="style" Type="{REL}/styles" Target="styles.xml"/>']
        sheets = []
        types = {"workbook.xml": "sheet.main", "styles.xml": "styles"}
        for i, (name, content) in enumerate(tabs.items(), 1):
            part = f"worksheets/sheet{i}.xml"
            archive.writestr("xl/" + part, content)
            types[part] = "worksheet"
            links.append(f'<Relationship Id="rId{i}" Type="{REL}/worksheet" Target="{part}"/>')
            sheets.append(f'<sheet name={quoteattr(name)} sheetId="{i}" r:id="rId{i}"/>')
        archive.writestr(
            "xl/workbook.xml",
            f'<workbook xmlns="{NS}" xmlns:r="{REL}"><sheets>{"".join(sheets)}</sheets></workbook>',
        )
        archive.writestr(
            "xl/_rels/workbook.xml.rels",
            f'<Relationships xmlns="{PKG}">{"".join(links)}</Relationships>',
        )
        overrides = "".join(
            f'<Override PartName="/xl/{file}" ContentType="application/'
            f'vnd.openxmlformats-officedocument.spreadsheetml.{kind}+xml"/>'
            for file, kind in types.items()
        )
        archive.writestr(
            "[Content_Types].xml",
            '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
            '<Default Extension="rels" '
            'ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
            f'<Default Extension="xml" ContentType="application/xml"/>{overrides}</Types>',
        )
    return buf.getvalue()


def cell(ref, value, style):
    if value is None or value == "":
        return f'<c r="{ref}" s="{style}"/>'
    if isinstance(value, (float, int)):
        return f'<c r="{ref}" s="{style}"><v>{value}</v></c>'
    return f'<c r="{ref}" s="{style}" t="inlineStr"><is><t>{escape(str(value))}</t></is></c>'


def make(headers, results):
    widths = {
        "货号": 21,
        "淘宝标题": 70,
        "导购标题": 36,
        "适用人群": 24,
        "帮面/鞋面材质": 25,
        "类目": 19,
        HEIGHT: 24,
        "图片": 9,
    }
    cols = "".join(
        f'<col min="{i}" max="{i}" width="{widths.get(h, max(13, len(h) * 2 + 5))}" '
        'customWidth="1"/>'
        for i, h in enumerate(headers, 1)
    )
    key = {"货号", "状态", "图片"}
    visual = {"类目", "靴款品名", "鞋跟/跟底款式", "鞋头款式", "筒高", "闭合方式", "功能"}
    body = []
    for n, result in enumerate([None] + results, 1):
        cells = []
        for i, h in enumerate(headers, 1):
            if result is None:
                value, style = h, 1 if h in key else 2 if h in visual else 3
            else:
                value = result["values"].get(h)
                if h in result["pending"]:
                    style = 6
                elif value is None or value == "":
                    style = 4
                else:
                    style = 5 if h in visual or h == "货号" else 7
            cells.append(cell(f"{column(i)}{n}", value, style))
        body.append(f'<row r="{n}" ht="36" customHeight="1">{"".join(cells)}</row>')
    last = f"{column(len(headers))}{len(body)}"
    sheet = (
        f'<worksheet xmlns="{NS}"><dimension ref="A1:{last}"/><sheetViews>'
        '<sheetView workbookViewId="0"><pane xSplit="4" ySplit="1" topLeftCell="E2" '
        'activePane="bottomRight" state="frozen"/></sheetView></sheetViews>'
        f"<cols>{cols}</cols><sheetData>{''.join(body)}</sheetData>"
        f'<autoFilter ref="A1:{last}"/></worksheet>'
    )
    return pack({TAB: sheet})


def verify(source, headers, results):
    with zipfile.ZipFile(source) as book:
        if book.testzip() or any(
            re.search(r"media/|drawings/|externalLinks/|connections|vbaProject", k)
            for k in book.namelist()
        ):
            raise ValueError("工作簿损坏或包含非纯值内容")
        sheets = ET.fromstring(book.read("xl/workbook.xml")).find(N + "sheets")
        if [s.get("name") for s in sheets] != [TAB]:
            raise ValueError("工作表范围不符")
        sheet = ET.fromstring(book.read("xl/worksheets/sheet1.xml"))
        if sheet.findall(".//" + N + "f") or sheet.findall(".//" + N + 'c[@t="e"]'):
            raise ValueError("存在公式或错误单元格")
    actual = list(rows(source, TAB))
    expected = [dict(enumerate(headers, 1))]
    expected += [
        {
            i: str(r["values"][h])
            for i, h in enumerate(headers, 1)
            if r["values"].get(h) not in (None, "")
        }
        for r in results
    ]
    if actual != [{column(k): v for k, v in row.items()} for row in expected]:
        raise ValueError("输出内容与逐款计划不一致")


def save(output, headers, results):
    content = make(headers, results)
    verify(io.BytesIO(content), headers, results)
    day = datetime.now(tz=timezone(timedelta(hours=8))).date()
    folder = output / "淘宝" / day.isoformat()
    folder.mkdir(parents=True, exist_ok=True)
    # Reserve a new directory exclusively. Same-day retries compare verified cell contents.
    for number in range(1, 10000):
        name = f"第{number:03d}批"
        batch = folder / name
        target = batch / f"淘宝上架资料_款式信息_{day:%Y%m%d}_{name}.xlsx"
        if batch.exists():
            if target.is_file():
                try:
                    verify(target, headers, results)
                except (ValueError, KeyError, zipfile.BadZipFile, ET.ParseError):
                    continue
                return target, "reused"
            continue
        batch.mkdir()
        temp = batch / ".writing.tmp"
        with temp.open("xb") as stream:
            stream.write(content)
        verify(temp, headers, results)
        if target.exists():
            raise FileExistsError(target)
        os.rename(temp, target)
        verify(target, headers, results)
        return target, "verified"
    raise ValueError("当日批次号已用尽")
