import json
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


def run_card(path):
    return subprocess.run(
        [sys.executable, "-B", "-X", "utf8", str(ROOT / "scripts/check_card.py"), str(path)],
        capture_output=True,
        check=False,
        encoding="utf-8",
        errors="replace",
    )


def test_example():
    result = run_card(ROOT / "examples/card.json")
    assert result.returncode == 0, result.stderr
    assert "事实 1，推断 2，假设 1，缺资料 1" in result.stdout
    assert "E2 初样摆放记录" in result.stdout


@pytest.mark.parametrize(
    "index, change, error",
    [
        (0, {"结论": "任何东西都放得下"}, "原样引用"),
        (1, {"引用": ["E9"]}, "已有证据编号"),
        (1, {"引用": []}, "需要引用证据"),
        (1, {"理由": " "}, "理由"),
        (2, {"验证办法": ""}, "验证办法"),
        (3, {"主题": "核心人群"}, "有且只有一条"),
        (4, {"结论": "很耐用"}, "缺资料时"),
    ],
)
def test_bad_entry(tmp_path, index, change, error):
    data = json.loads((ROOT / "examples/card.json").read_text(encoding="utf-8"))
    data["条目"][index].update(change)
    path = tmp_path / "定位卡.json"
    path.write_text(json.dumps(data), encoding="utf-8")
    result = run_card(path)
    assert result.returncode == 2
    assert error in result.stderr
    assert not result.stdout
