import runpy
from pathlib import Path

import pytest
from PIL import Image

BASE = Path(__file__).resolve().parents[1]
api = runpy.run_path(str(BASE / "scripts/image_qa.py"))
inspect_folder = api["inspect_folder"]


def test_samples(tmp_path):
    folder = tmp_path / "素材"
    runpy.run_path(str(BASE / "examples/create_sample.py"))["create"](folder)
    (folder / "bad.jpg").write_bytes(b"invalid")
    result = inspect_folder(folder)
    assert result["checked"] == 4 and result["readable"] == 3
    rows = {r["name"]: r["alerts"] for r in result["images"]}
    assert not rows["提袋.png"]
    assert len(rows["待复核.png"]) == 3
    assert rows["bad.jpg"]
    assert len(result["similar_pairs"]) == 1 and result["similar_pairs"][0]["distance"] == 0


def test_alpha_and_empty(tmp_path):
    Image.new("RGBA", (16, 16), (0, 0, 0, 0)).save(tmp_path / "空.png")
    result = inspect_folder(tmp_path, min_side=16)
    row = result["images"][0]
    assert row["bbox"] is None and len(row["alerts"]) == 2
    assert min(row["corner_min_rgb"].values()) == 255


@pytest.mark.parametrize(
    "options", [{"distance": -1}, {"distance": 257}, {"min_side": 0}, {"white": 256}, {}]
)
def test_invalid_or_empty(tmp_path, options):
    with pytest.raises(ValueError):
        inspect_folder(tmp_path, **options)
