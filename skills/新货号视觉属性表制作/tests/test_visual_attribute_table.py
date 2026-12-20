import importlib.util
import json
from pathlib import Path

import pytest
from openpyxl import Workbook, load_workbook
from openpyxl.drawing.image import Image as SheetImage

ROOT = Path(__file__).parents[1]


def load_module(name, file):
    spec = importlib.util.spec_from_file_location(name, ROOT / file)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


tool = load_module("visual_table", "scripts/build_visual_attribute_table.py")
sample = load_module("sample_visual", "examples/create_sample.py")


@pytest.fixture()
def batch(tmp_path):
    directory = tmp_path / "sample"
    sample.create_sample(directory)
    return directory


def run_tool(directory, *extra, visual="视觉表.xlsx"):
    args = tool.build_argparser().parse_args(
        ["--visual-table", str(directory / visual), "--index-table", str(directory / "索引.xlsx"), *extra]
    )
    return tool.run(args)


def test_preview_and_save_new_copy(batch):
    output = batch / "result.xlsx"
    before = (batch / "视觉表.xlsx").read_bytes()
    preview = run_tool(batch, "--output", str(output))
    assert preview["status"] == "preview"
    assert preview["total_rows"] == 3
    assert preview["ok_count"] == 1
    assert preview["skip_reasons"] == {"货号不在索引表": 1, "文件缺失或无法解码": 1}
    assert preview["plans"][0]["duplicates"] == 1
    assert preview["plans"][1]["missing"] == ["missing.jpg"]
    assert not output.exists()
    result = run_tool(batch, "--execute", "--output", str(output))
    assert result["status"] == "verified"
    assert result["image_count"] == 2
    assert (batch / "视觉表.xlsx").read_bytes() == before
    book = load_workbook(output)
    assert all((img.width, img.height) == (120, 120) for img in book.active._images)
    assert sorted(img.anchor._from.col for img in book.active._images) == [1, 2]
    assert book.active["B3"].value is None
    book.close()
    with pytest.raises(ValueError, match="尚不存在"):
        run_tool(batch, "--execute", "--output", str(output))


def test_rebuild_replaces_only_selected_anchors(batch):
    first = batch / "first.xlsx"
    second = batch / "second.xlsx"
    run_tool(batch, "--execute", "--output", str(first))
    book = load_workbook(first)
    book.active.add_image(SheetImage(str(batch / "images/front.jpg")), "G2")
    book.save(first)
    book.close()
    (batch / "images/back.png").unlink()
    run_tool(batch, "--execute", "--output", str(second), visual=first.name)
    result = load_workbook(second)
    assert sorted(img.anchor._from.col for img in result.active._images) == [1, 6]
    assert result.active["C2"].value is None
    result.close()


def test_custom_fields_and_column_fallback(batch):
    output = batch / "copy.xlsx"
    visual = Workbook()
    visual.active.title = "自定义"
    visual.active.append(["测试"])
    visual.active.append(["主视", "编码", "背面", "备注"])
    visual.active.append([None, "DEMO-A", None, "保留"])
    visual.save(batch / "视觉表.xlsx")
    visual.close()
    index = Workbook()
    index.active.append(["品号", "首选", "备用", "位置"])
    index.active.append(["DEMO-A", "broken.jpg", "front.png，copy.jpg，back.jpg", "images"])
    index.save(batch / "索引.xlsx")
    index.close()
    (batch / "images/broken.jpg").write_bytes(b"broken")
    (batch / "images/copy.jpg").write_bytes((batch / "images/front.jpg").read_bytes())
    report = run_tool(
        batch, "--visual-header", "2", "--sheets", "自定义", "--sku-field", "编码",
        "--index-sku-field", "品号", "--folder-field", "位置", "--name-fields", "首选,备用",
        "--image-fields", "主视,背面", "--execute", "--output", str(output),
    )
    assert report["plans"][0]["images"] == ["images/front.jpg", "images/back.png"]
    assert report["plans"][0]["duplicates"] == 1
    assert report["plans"][0]["missing"] == ["broken.jpg"]
    book = load_workbook(output)
    assert sorted(img.anchor._from.col for img in book.active._images) == [0, 2]
    assert book.active["D3"].value == "保留"
    book.close()


@pytest.mark.parametrize("entry", ["../escape", "images/../other"])
def test_image_root_cannot_be_escaped(batch, entry):
    book = load_workbook(batch / "索引.xlsx")
    book.active["B2"] = entry
    book.save(batch / "索引.xlsx")
    book.close()
    with pytest.raises(ValueError, match="相对路径"):
        run_tool(batch)


def test_reject_ambiguous_or_used_columns(batch):
    with pytest.raises(ValueError, match="重复"):
        run_tool(batch, "--image-fields", "图片1,图片1")
    with pytest.raises(ValueError, match="缺失"):
        run_tool(batch, "--sku-field", "无此列")
    book = load_workbook(batch / "视觉表.xlsx")
    book.active["B2"] = "保留"
    book.save(batch / "视觉表.xlsx")
    book.close()
    with pytest.raises(ValueError, match="可替换"):
        run_tool(batch)


def test_no_matching_image_creates_no_copy(batch, capsys):
    output = batch / "copy.xlsx"
    code = tool.main([
        "--visual-table", str(batch / "视觉表.xlsx"), "--index-table", str(batch / "索引.xlsx"),
        "--image-root", str(batch / "images"), "--execute", "--output", str(output),
    ])
    assert code == 1
    assert json.loads(capsys.readouterr().out)["status"] == "no_images"
    assert not output.exists()


def test_documented_cli_on_sample(tmp_path):
    import subprocess
    import sys

    def run(*args):
        return subprocess.run(
            [sys.executable, "-B", "-X", "utf8", *args],
            cwd=tmp_path,
            encoding="utf-8", errors="replace", capture_output=True, check=True,
        ).stdout

    run(str(ROOT / "examples/create_sample.py"), "output/demo")
    command = [
        str(ROOT / "scripts/build_visual_attribute_table.py"),
        "--visual-table", "output/demo/视觉表.xlsx",
        "--index-table", "output/demo/索引.xlsx",
    ]
    preview = json.loads(run(*command))
    assert preview["total_rows"] == 3 and preview["skip_count"] == 2
    output = "output/demo/看图副本.xlsx"
    report = json.loads(run(*command, "--execute", "--output", output))
    assert report["status"] == "verified" and report["image_count"] == 2
    assert (tmp_path / output).is_file()
