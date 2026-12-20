import json
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def plan():
    return json.loads((ROOT / "examples/storyboard.json").read_text(encoding="utf-8"))


def run_plan(plan, tmp_path):
    path = tmp_path / "分镜.json"
    path.write_text(json.dumps(plan), encoding="utf-8")
    return subprocess.run(
        [sys.executable, "-B", "-X", "utf8", str(ROOT / "scripts/plan_shots.py"), str(path)],
        check=False,
        capture_output=True,
        encoding="utf-8",
        errors="replace",
    )


def test_timeline_and_shoot_order(plan, tmp_path):
    result = run_plan(plan, tmp_path)
    assert result.returncode == 0, result.stderr
    assert "2.5 秒 → 6 秒  B" in result.stdout
    assert "现场预计 171 秒，预算 180 秒" in result.stdout
    assert "声音（预估）" in result.stdout
    assert [s.split()[0] for s in result.stdout.splitlines() if "每条 " in s] == list("CABD")


def test_trial_can_move_setup_without_changing_timeline(plan, tmp_path):
    plan["试拍镜号"] = "D"
    plan["现场预算秒"] = 170
    result = run_plan(plan, tmp_path)
    assert result.returncode == 1
    assert "超预算 1 秒" in result.stderr
    assert "0 秒 → 2.5 秒  A" in result.stdout
    assert [s.split()[0] for s in result.stdout.splitlines() if "每条 " in s] == list("DBAC")


@pytest.mark.parametrize(
    "field, value, error",
    [
        ("成片毫秒", 2499, "合计 11999 毫秒"),
        ("镜号", "B", "重复镜号"),
        ("拍摄条数", True, "拍摄条数"),
        ("机位", "窗前", "未登记"),
        ("前留秒", -1, "前留秒"),
    ],
)
def test_bad_shot(plan, tmp_path, field, value, error):
    plan["分镜"][0][field] = value
    result = run_plan(plan, tmp_path)
    assert result.returncode == 2
    assert error in result.stderr
    assert not result.stdout
