import json
import runpy
from pathlib import Path

import pytest
from PIL import Image

BASE = Path(__file__).resolve().parents[1]
api = runpy.run_path(str(BASE / "scripts/stitch_detail_pages.py"))


def test_natural_order_and_continuity(tmp_path):
    folder = tmp_path / "details"
    runpy.run_path(str(BASE / "examples/create_sample.py"))["create"](folder)
    out = tmp_path / "ready"
    report = api["build"](folder, out, 400, 500)
    assert report == json.loads((out / "manifest.json").read_text(encoding="utf-8"))
    assert [i["name"] for i in report["sources"]] == ["1.png", "2.png", "10.png"]
    assert [i["height"] for i in report["outputs"]] == [500, 500, 400]
    with Image.open(out / "0001.jpg") as first, Image.open(out / "0003.jpg") as last:
        assert first.getpixel((12, 20))[0] > 230
        assert first.getpixel((12, 450))[1] > 110 and last.getpixel((12, 20))[1] > 110
        assert last.getpixel((12, 300))[2] > 230
    with pytest.raises(FileExistsError):
        api["build"](folder, out, 400, 500)


def test_alpha_and_exact_slice(tmp_path):
    Image.new("RGBA", (10, 20), (0, 0, 0, 0)).save(tmp_path / "a.png")
    layout = api["plan"](tmp_path, 20, 20)
    pieces = list(api["slices"](tmp_path, layout))
    assert len(pieces) == 2 and pieces[1].getpixel((0, 0)) == (255, 255, 255)


def test_changed_input(tmp_path):
    file = tmp_path / "a.png"
    Image.new("RGB", (2, 3), "black").save(file)
    layout = api["plan"](tmp_path, 6, 9)
    Image.new("RGB", (2, 3), "red").save(file)
    with pytest.raises(ValueError):
        list(api["slices"](tmp_path, layout))


@pytest.mark.parametrize("size", [(0, 8), (2, -3), (8192, 8192), (40, 80)])
def test_invalid_and_empty(tmp_path, size):
    with pytest.raises(ValueError):
        api["plan"](tmp_path, *size)
