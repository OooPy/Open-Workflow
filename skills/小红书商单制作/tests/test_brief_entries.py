import json
import runpy
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
api = runpy.run_path(str(ROOT / "scripts/create_entry.py"))


@pytest.fixture
def brief():
    return json.loads((ROOT / "examples/brief.json").read_text(encoding="utf-8"))


def test_preflight(brief):
    text, outline, tasks = api["prepare"](brief)
    assert brief["required"][0] in text
    assert "P02_S01" in outline
    assert [t["kind"] for t in tasks] == ["实拍", "AI示意", "留空"]
    assert all(not t["verified"] for t in tasks)


def test_separate_revisions(tmp_path, brief):
    first = api["save_entry"](tmp_path, brief)
    original = first / "交付" / "留存.psd"
    original.write_text("original", encoding="utf-8")
    second = api["save_entry"](tmp_path, brief)
    revision = api["save_entry"](tmp_path, brief, revision_of=first)
    assert second.name.startswith("第02条")
    assert revision == first / "修订02"
    assert original.read_text(encoding="utf-8") == "original"
    assert not list((revision / "交付").iterdir())
    assert (first / "工作文件" / "待审文案.txt").is_file()
    assert (first / "校验" / "图片来源待核对.json").is_file()
    with pytest.raises(ValueError):
        api["save_entry"](tmp_path, brief, revision_of=revision)
    with pytest.raises(ValueError):
        api["save_entry"](tmp_path / "other", brief, revision_of=first)
    brief["shop"] = "另一家门店"
    with pytest.raises(ValueError):
        api["save_entry"](tmp_path, brief, revision_of=first)


@pytest.mark.parametrize(
    "key,value",
    [
        ("required", ["某个未填词"]),
        ("forbidden", ["绘本街"]),
        ("days", []),
        ("pages", []),
    ],
)
def test_invalid_brief_leaves_nothing(tmp_path, brief, key, value):
    brief[key] = value
    with pytest.raises(ValueError):
        api["save_entry"](tmp_path, brief)
    assert not list(tmp_path.iterdir())


def test_unknown_source(brief):
    brief["pages"][0]["slots"][0]["kind"] = "未说明"
    with pytest.raises(ValueError):
        api["prepare"](brief)


def test_safe_paths(tmp_path, brief):
    brief.update(shop="甲/乙", topic="../新稿")
    dest = api["save_entry"](tmp_path, brief)
    assert dest.parent.name == "BF_甲_乙"
    assert dest.is_relative_to(tmp_path.resolve())
