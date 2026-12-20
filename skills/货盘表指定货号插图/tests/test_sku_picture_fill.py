import runpy
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace

import pytest
from openpyxl import load_workbook
from PIL import Image

BASE = Path(__file__).resolve().parents[1]
api = runpy.run_path(str(BASE / "scripts/images.py"))


@pytest.fixture
def demo(tmp_path):
    folder = tmp_path / "demo"
    runpy.run_path(str(BASE / "examples/create_sample.py"))["create"](folder)
    return folder / "货盘.xlsx", folder / "图片"


def test_exact_existing_missing_and_duplicates(demo):
    file, images = demo
    result = api["preview"](file, images, ["A01", "B02", "A0", "A01"])
    assert [(r["row"], r["status"]) for r in result["rows"]] == [
        (2, "ready"),
        (3, "occupied"),
        (5, "missing_image"),
        (6, "occupied"),
    ]
    assert result["not_found"] == ["A0"]
    assert api["digest"](file) == result["book_sha256"]


def test_unreadable_or_ambiguous(demo):
    file, images = demo
    (images / "A01.jpg").write_bytes(b"broken")
    (images / "B02.jpg").write_bytes(b"broken")
    report = api["preview"](file, images, ["A01", "B02"])
    assert report["rows"][0]["status"] == "ambiguous_image"
    assert report["rows"][2]["status"] == "invalid_image"


def test_merged_and_formula(demo):
    file, images = demo
    book = load_workbook(file)
    book.active["B2"] = '=""'
    book.active.merge_cells("B5:C5")
    book.save(file)
    book.close()
    report = api["preview"](file, images, ["A01", "B02"])
    assert report["rows"][0]["status"] == "occupied"
    assert report["rows"][2]["status"] == "merged"


def test_headers_and_no_clobber(demo):
    file, images = demo
    with pytest.raises(ValueError):
        api["preview"](file, images, ["A01"], sku_title="不存在")
    plan = api["preview"](file, images, ["A01"])
    with pytest.raises(FileExistsError):
        api["save_copy"](file, images, plan, file)
    assert api["digest"](file) == plan["book_sha256"]


def test_thumbnail_and_links(demo, tmp_path):
    _, images = demo
    file = images / "A01.png"
    thumb = api["make_thumbnail"](file, tmp_path / "thumb.jpg")
    with Image.open(thumb) as pic:
        assert pic.size == (96, 96)
        assert min(pic.getpixel((1, 1))) > 230
    assert thumb.stat().st_size <= 15 * 1024
    assert api["check_link"](file.as_uri(), images, file)
    assert api["check_link"]("A01.png", images, file)
    assert not api["check_link"]("B02.png", images, file)


@pytest.mark.parametrize("bad_link", [False, True])
def test_excel_round_trip_simulation(demo, tmp_path, monkeypatch, bad_link):
    file, images = demo
    plan = api["preview"](file, images, ["A01"])
    calls = []
    cell = SimpleNamespace(
        Value2=None,
        HasFormula=False,
        MergeCells=False,
        Hyperlinks=SimpleNamespace(Count=0),
        EntireRow=SimpleNamespace(Hidden=False, RowHeight=20),
        EntireColumn=SimpleNamespace(Hidden=False, ColumnWidth=10),
        Width=96,
        Height=80,
        Top=12,
        Left=18,
    )

    class Shapes:
        Count = 0

        def AddPicture(self, thumb, linked, embedded, *geometry):
            assert Path(thumb).is_file() and not linked and embedded
            self.Count = 1
            self.picture = SimpleNamespace(TopLeftCell=SimpleNamespace(Row=2, Column=2), Type=13)
            return self.picture

        def Item(self, index):
            assert index == 1
            return self.picture

    def link(Anchor, Address):
        Anchor.Hyperlink = SimpleNamespace(Address="other.png" if bad_link else Address)

    ws = SimpleNamespace(
        Shapes=Shapes(),
        Hyperlinks=SimpleNamespace(Add=link),
        Cells=lambda r, c: cell if c == 2 else SimpleNamespace(Value2="A01"),
    )

    @contextmanager
    def fake_book(_, read_only):
        calls.append(read_only)
        yield SimpleNamespace(
            Worksheets=SimpleNamespace(Item=lambda _: ws), Save=lambda: calls.append("save")
        )

    run = api["write_and_verify"]
    monkeypatch.setitem(run.__globals__, "excel_book", fake_book)
    if bad_link:
        with pytest.raises(RuntimeError, match="回读"):
            run(file, plan, images, tmp_path)
    else:
        run(file, plan, images, tmp_path)
    assert calls == [False, "save", True]
