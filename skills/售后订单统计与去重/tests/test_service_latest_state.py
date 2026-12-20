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
            str(ROOT / "scripts" / "after_sale_sync.py"),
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


RANGE = ["--start", "2030-01-01", "--through", "2030-01-08"]


def test_example_and_separate_stores():
    data = run("examples/events.txt", *RANGE)
    assert [
        data[k] for k in ("待处理", "已结束", "待核", "合并记录", "截止日后记录")
    ] == [1, 1, 1, 2, 1]
    assert data["分段"][0]["已结束"] == 1
    assert data["分段"][1]["待处理"] == 1
    assert data["待处理清单"][0]["记录号"] == [4]
    assert data["待核清单"][0]["记录号"] == [5, 6]


def events(tmp_path, rows):
    file = tmp_path / "in.csv"
    file.write_text("店铺,订单,更新时间,状态\n" + rows, encoding="utf-8")
    return file


def test_out_of_order_and_duplicate(tmp_path):
    line = "a,07,2030-01-07 14:00:00,已关闭\n"
    data = run(
        events(tmp_path, line + "a,07,2030-01-01 12:00:00,待处理\n" + line), *RANGE
    )
    assert data["合并记录"] == 2 and data["已结束"] == 1


def test_custom_status_and_missing(tmp_path):
    data = run(
        events(tmp_path, "x,1,2030-01-01 00:00:00,补件\nx,2,2030-01-02 00:00:00,\n"),
        *RANGE,
        "--pending",
        "补件",
    )
    assert data["待核"] == 1 and data["待处理"] == 1


def test_earlier_order(tmp_path):
    data = run(
        events(tmp_path, "a,07,2030-01-01 23:59:59,处理中"),
        *RANGE,
        "--start",
        "2030-01-02",
    )
    assert data["早于起始日的订单"] == 1 and data["待处理"] == 0


@pytest.mark.parametrize(
    "row", ["a,,2030-01-01 12:00:00,待处理", "a,1,未知,已关闭", ""]
)
def test_missing_key_or_timestamp(tmp_path, row):
    run(events(tmp_path, row), *RANGE, fails=True)


@pytest.mark.parametrize(
    "options", [["--days", 0], ["--pending", "已关闭"], ["--days", 367]]
)
def test_invalid_options(options):
    run("examples/events.txt", *RANGE, *options, fails=True)
