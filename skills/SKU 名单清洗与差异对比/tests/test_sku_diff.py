import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

from self_whitelist_sku import build_plan, main, sku_ids


def test_merge_keeps_original_order():
    plan = build_plan("02,1,02", "1，07 07\n2", "append")
    assert plan["save_text"] == "02,1,07,2"
    assert plan["added"] == ["07", "2"]
    assert not plan["removed"]
    assert plan["retained"] == ["02", "1"]


def test_replacement_preview():
    plan = build_plan("1,2", "3,2", "replace")
    assert plan["removed"] == ["1"]
    assert plan["save_ids"] == ["3", "2"]
    assert plan["save_required"]
    assert not build_plan("2,3", plan["save_text"], "replace")["save_required"]


@pytest.mark.parametrize("text", ["", " , ", "3.14", "2e4", "-4", "１", "6,A"])
def test_invalid_input(text):
    with pytest.raises(ValueError):
        sku_ids(text)


def test_no_silent_empty_snapshot():
    with pytest.raises(ValueError):
        build_plan("", "3", "replace")
    assert build_plan(None, "3", "append")["before_ids"] == []
    with pytest.raises(ValueError):
        build_plan("1", "2", "oops")


def test_cli_review(capsys):
    main(
        [
            "--before",
            str(ROOT / "examples/before.txt"),
            "--incoming",
            str(ROOT / "examples/next.txt"),
            "--mode",
            "replace",
        ]
    )
    report = json.loads(capsys.readouterr().out)
    assert report["removed"] == ["0020"]
    assert report["added"] == ["0040"]
    assert report["incoming_duplicates"] == 1
    assert report["save_text"] == "0009,0040,0007"


def test_requires_explicit_source():
    with pytest.raises(SystemExit):
        main(["--incoming", "any.txt", "--mode", "append"])
