import runpy
from pathlib import Path

import pytest

BASE = Path(__file__).resolve().parents[1]
api = runpy.run_path(str(BASE / "scripts/material_index_query.py"))
catalog = api["catalog"]


@pytest.fixture
def materials(tmp_path):
    root = tmp_path / "demo"
    runpy.run_path(str(BASE / "examples/create_sample.py"))["create"](root)
    return root


def test_exact_match_and_gaps(materials):
    data = catalog(materials, ["A01", "A01", "A0"], ["白底图", "详情图"], "蓝色")
    assert len(data["records"]) == 1
    assert data["missing"] == [{"sku": "A0", "reason": "缺货号目录"}]
    assert data["records"][0]["materials"]["白底图"] == [
        {"path": "A01/蓝色/白底图/01.png", "media": "image"}
    ]


def test_contains_color(materials):
    data = catalog(materials, ["A01"], ["详情图"], "蓝色", True)
    assert len(data["records"]) == 2 and data["missing"][0]["color"] == "蓝色加厚"
    assert api["_parse_names"]("白底图；详情图，视频\n") == ["白底图", "详情图", "视频"]


def test_video_and_empty_file(materials):
    folder = materials / "A01/蓝色/视频"
    folder.mkdir()
    (folder / "empty.mp4").touch()
    assert catalog(materials, ["A01"], ["视频"], "蓝色")["missing"]
    (folder / "clip.mov").write_bytes(b"example")
    data = catalog(materials, ["A01"], ["视频"], "蓝色")
    assert data["missing"] == []
    assert data["records"][0]["materials"]["视频"][0]["media"] == "video"


@pytest.mark.parametrize("bad", ["", "../A01", "A01/蓝色"])
def test_invalid_sku(materials, bad):
    with pytest.raises(ValueError):
        catalog(materials, [bad], ["白底图"])
