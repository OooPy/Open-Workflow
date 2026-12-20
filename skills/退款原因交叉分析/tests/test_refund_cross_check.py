"""Offline checks for the public command and its sample files."""

import json
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


def run(*args, fails=False):
    proc = subprocess.run(
        [
            sys.executable,
            "-I",
            "-B",
            "-X",
            "utf8",
            str(ROOT / "scripts" / "refund_attribution.py"),
            *map(str, args),
        ],
        cwd=ROOT,
        capture_output=True,
        encoding="utf-8",
        timeout=20,
        check=False,
    )
    if fails:
        assert proc.returncode == 2 and not proc.stdout, proc.stderr
        assert "Traceback" not in proc.stderr
        return proc.stderr
    assert proc.returncode == 0, proc.stderr
    return json.loads(proc.stdout)


TARGET = ["--shop", "青", "--item", "S01", "--category", "收纳"]
RULES = ["--rules", "examples/rules.json"]


def data(tmp_path, body):
    file = tmp_path / "input.csv"
    file.write_text(
        "店铺,货号,类目,案例,标签,反馈,评价,商品属性\n" + body, encoding="utf-8"
    )
    return file


def test_group_overlap_and_subjective_threshold():
    result = run("examples/cases.txt", *RULES, *TARGET)
    assert result["总案例"] == 3 and result["有效覆盖"]["标签"] == 2
    assert result["主观标签占比"] == 0.5 and result["主观标签占比达到预警"] is True
    counts = result["词组命中案例"]
    size = counts["尺寸"]
    assert size["主观标签下命中"] == size["反馈"] == size["双渠道印证"] == 1
    assert size["商品属性"] == 2 and size["属性同现"] == 1
    assert counts["密封"]["标签同现"] == 1 and counts["密封"]["双渠道印证"] == 0
    assert "盒子" not in json.dumps(result, ensure_ascii=False)


def test_missing_labels_not_zero(tmp_path):
    result = run(data(tmp_path, "青,S01,收纳,F8,,,,短款"), *RULES, *TARGET)
    assert result["主观标签占比"] is None
    assert result["主观标签占比达到预警"] is None
    assert result["词组命中案例"]["尺寸"]["反馈或评价"] == 0


def test_ambiguous_rows_no_leaks(tmp_path):
    row = "青,S01,收纳,F4,不合适,仅供内部核对的消息,很短,\n"
    error = run(data(tmp_path, row + row), *RULES, *TARGET, fails=True)
    assert "仅供内部" not in error and "F4" not in error


def test_new_dictionary(tmp_path):
    rules = tmp_path / "rules.json"
    rules.write_text(
        '{"收纳":{"词组":{"外观":["外形"]},"主观标签":["无意购买"],"预警比例":0.2}}',
        encoding="utf-8",
    )
    result = run("examples/cases.txt", "--rules", rules, *TARGET)
    assert result["词组命中案例"]["外观"]["反馈"] == 1 and result["主观标签数"] == 0


@pytest.mark.parametrize("value", ["", [], [" "]])
def test_invalid_dictionary(tmp_path, value):
    rules = tmp_path / "rules.json"
    rules.write_text(
        json.dumps(
            {
                "收纳": {
                    "词组": {"测试": value},
                    "主观标签": ["无意购买"],
                    "预警比例": 0.2,
                }
            }
        ),
        encoding="utf-8",
    )
    run("examples/cases.txt", "--rules", rules, *TARGET, fails=True)


def test_unknown_scope():
    run("examples/cases.txt", *RULES, *TARGET, "--item", "未提供", fails=True)
