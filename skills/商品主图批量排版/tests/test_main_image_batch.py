import runpy
import subprocess
import sys
from pathlib import Path

import pytest
from PIL import Image

BASE = Path(__file__).resolve().parents[1]
script = BASE / "scripts/jd_main_image.py"
batch = runpy.run_path(str(script))["batch"]
cards = runpy.run_path(str(BASE / "examples/sample.py"))["make_cards"]


def test_preview_and_logo_with_custom_size(tmp_path):
    src, out = tmp_path / "素材", tmp_path / "排版"
    cards(src)
    logo = src / "mark.png"
    original = (src / "sky.png").read_bytes()
    result = batch(src, "scene", logo)
    assert result["selected"] == 1 and result["written"] == 0
    assert [v["edge"] for v in result["images"]] == ["white", "scene"]
    subprocess.run(
        [
            sys.executable,
            "-I",
            "-B",
            str(script),
            str(src),
            "--filter",
            "scene",
            "--logo",
            str(logo),
            "--out",
            str(out),
            "--size",
            "360",
            "400",
        ],
        check=True,
    )
    with Image.open(out / "frame-001.jpg") as photo:
        assert photo.size == (360, 400)
        r, g, b = photo.getpixel((24, 24))
        assert r > g and b > g
    assert (src / "sky.png").read_bytes() == original


def test_transparent_background_and_readback(tmp_path):
    Image.new("RGBA", (100, 100)).save(tmp_path / "item.png")
    out = tmp_path / "batch"
    assert batch(tmp_path, "white", out=out)["written"] == 1
    with Image.open(out / "frame-001.jpg") as photo:
        assert min(photo.getpixel((0, 0))) > 250
    with pytest.raises(FileExistsError):
        batch(tmp_path, out=out)


def test_corrupt_excluded_before_write(tmp_path):
    cards(tmp_path / "cards")
    (tmp_path / "cards" / "wrong.jpg").write_bytes(b"broken")
    with pytest.raises(OSError):
        batch(tmp_path / "cards", out=tmp_path / "batch")
    assert not (tmp_path / "batch").exists()


def test_oversized_logo(tmp_path):
    logo = tmp_path / "logo.png"
    Image.new("RGB", (1200, 20)).save(logo)
    with pytest.raises(ValueError, match="标志"):
        batch(tmp_path, logo_path=logo)


def test_no_empty_output(tmp_path):
    Image.new("RGB", (60, 60), "white").save(tmp_path / "paper.png")
    with pytest.raises(ValueError, match="没有"):
        batch(tmp_path, "scene", out=tmp_path / "batch")
    assert not (tmp_path / "batch").exists()
