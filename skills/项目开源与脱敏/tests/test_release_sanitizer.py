import json
import runpy
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
prepare = runpy.run_path(str(ROOT / "scripts/prepare.py"))["prepare"]


def test_preview_then_export(tmp_path):
    args = (ROOT / "examples/source", ROOT / "examples/plan.json")
    out = tmp_path / "review"
    assert prepare(*args)["written"] == 0 and not out.exists()
    assert prepare(*args, out)["written"] == 1
    assert "<YOUR_TEAM>" in (out / "guide.md").read_text(encoding="utf-8")
    with pytest.raises(FileExistsError):
        prepare(*args, out)


@pytest.mark.parametrize(
    "name", ["../outside.py", "a\\b.py", ".git/file.py", ".env", "data.db", "d:/x.md"]
)
def test_forbidden_paths(tmp_path, name):
    src = tmp_path / "src"
    src.mkdir()
    plan = tmp_path / "plan.json"
    plan.write_text(json.dumps({"files": [name]}), encoding="utf-8")
    assert not prepare(src, plan)["ok"]


def test_no_partial_output_or_echo(tmp_path):
    src = tmp_path / "src"
    src.mkdir()
    (src / "a.md").write_text("ok", encoding="utf-8")
    private = "7" * 13
    (src / "b.py").write_text("# " + private, encoding="utf-8")
    plan = tmp_path / "plan.json"
    plan.write_text(json.dumps({"files": ["a.md", "b.py"]}), encoding="utf-8")
    report = prepare(src, plan, tmp_path / "out")
    assert not report["ok"] and private not in json.dumps(report)
    assert report["issues"][0]["file"] == 2
    assert not (tmp_path / "out").exists()
