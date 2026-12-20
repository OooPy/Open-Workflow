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
            str(ROOT / "scripts" / "diagnose.py"),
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


SCOPE = [
    "--shop",
    "青",
    "--item",
    "A01",
    "--start",
    "2030-01-01",
    "--through",
    "2030-01-03",
]
SAMPLE = "examples/daily.txt"
WORDS = "examples/keywords.txt"


def replace(tmp_path, old, new, source=SAMPLE):
    text = (ROOT / source).read_text(encoding="utf-8")
    assert old in text
    path = tmp_path / "edited.csv"
    path.write_text(text.replace(old, new), encoding="utf-8")
    return path


def test_all_panels():
    result = run(SAMPLE, *SCOPE, "--keywords", WORDS)
    assert result["销售"]["成交金额"] == "300.30" and result["销售"]["订单数"] == 6
    assert result["推广"]["投产比"] == 4
    assert result["推广"]["点击率"] == 0.1 and result["推广"][
        "平均点击花费"
    ] == pytest.approx(0.666667)
    assert result["流量"]["加购率"] == 0.09
    assert result["利润"]["合计"] == "20.00" and result["利润"]["日均斜率"] == -7.5
    assert result["利润"]["末日偏离"] == -7 and result["利润"]["偏离提醒"] is True
    words = {r["关键词"]: r for r in result["关键词"]}
    assert words["画笔"]["点击率"] == 0.1 and words["画笔"]["最佳排名"] == 6
    assert words["彩笔"]["点击率"] == 0 and words["彩笔"]["最佳排名"] is None


def test_incomplete_range(tmp_path):
    data = replace(tmp_path, "2030-01-02", "2030-01-05")
    result = run(data, *SCOPE)
    assert result["缺失日期"] == ["2030-01-02"]
    assert result["销售"]["成交金额"] is result["关键词"] is None
    assert result["利润"]["日均斜率"] is None


def test_partial_field(tmp_path):
    data = replace(tmp_path, "120.20,3", ",3")
    result = run(data, *SCOPE)
    assert result["销售"]["成交金额"] is result["销售"]["金额退款率"] is None
    assert result["销售"]["订单数"] == 6
    assert result["指标缺口"] == {"成交金额": ["2030-01-02"]}


def test_zero_spend_and_zero_cart():
    result = run(SAMPLE, *SCOPE, "--start", "2030-01-02", "--through", "2030-01-02")
    assert result["推广"]["消耗"] == "0.00" and result["推广"]["投产比"] is None
    assert result["利润"]["日均斜率"] is None
    assert run(SAMPLE, *SCOPE, "--through", "2030-01-01")["流量"]["加购率"] == 0


def test_incomplete_word_totals(tmp_path):
    data = replace(tmp_path, "60,5,9", "60,,9", WORDS)
    result = run(SAMPLE, *SCOPE, "--keywords", data)
    word = next(row for row in result["关键词"] if row["关键词"] == "画笔")
    assert word["展现量"] == 150 and word["点击率"] is word["点击量"] is None


@pytest.mark.parametrize(
    "old,new",
    [
        ("2030-01-02", "2030-01-01"),
        ("120.20", "nan"),
        ("120.20", "-10"),
        ("120.20", "3.141"),
        (",2,0,30", ",1.5,0,30"),
    ],
)
def test_invalid_day(tmp_path, old, new):
    run(replace(tmp_path, old, new), *SCOPE, fails=True)


def test_scope_and_threshold():
    run(SAMPLE, *SCOPE, "--shop", "其他", fails=True)
    assert not run(SAMPLE, *SCOPE, "--z-limit", 10)["利润"]["偏离提醒"]
