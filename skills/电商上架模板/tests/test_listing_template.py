import json
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
EXAMPLE = ROOT / "examples/listing.json"


@pytest.fixture
def plan():
    return json.loads(EXAMPLE.read_text(encoding="utf-8"))


def run_check(*args):
    return subprocess.run(
        [sys.executable, "-B", "-X", "utf8", str(ROOT / "scripts/check_listing.py"), *args],
        check=False,
        capture_output=True,
        encoding="utf-8",
        errors="replace",
    )


def write_data(tmp_path, data):
    path = tmp_path / "资料.json"
    path.write_text(json.dumps(data), encoding="utf-8")
    return path


def test_reordered_snapshot_and_zero_stock():
    result = run_check(EXAMPLE, "--snapshot", ROOT / "examples/snapshot.json")
    assert result.returncode == 0, result.stderr
    assert "共 2 个 SKU" in result.stdout
    assert "检查字段一致" in result.stdout


def test_snapshot_mismatches(plan, tmp_path):
    observed = plan["商品"]
    observed["SKU"][0]["库存"] = 5
    observed["SKU"].pop()
    observed["图片标记"].reverse()
    result = run_check(EXAMPLE, "--snapshot", write_data(tmp_path, observed))
    assert result.returncode == 1
    assert "SKU/BOX-S/库存" in result.stderr
    assert "快照缺少 SKU/BOX-M" in result.stderr
    assert "内容不一致 图片标记" in result.stderr
    assert "检查字段一致" not in result.stdout


@pytest.mark.parametrize(
    "field, value, error",
    [
        ("库存", -1, "库存"),
        ("库存", False, "库存"),
        ("单价分", 0, "单价分"),
        ("单价分", 1.5, "单价分"),
        ("编码", "BOX-M", "编码重复"),
        ("规格", {"颜色": "雾蓝"}, "缺少 尺寸"),
        ("规格", {"尺寸": "中", "颜色": "雾蓝"}, "规格组合重复"),
    ],
)
def test_bad_sku(plan, tmp_path, field, value, error):
    plan["商品"]["SKU"][0][field] = value
    result = run_check(write_data(tmp_path, plan))
    assert result.returncode == 2
    assert error in result.stderr
    assert not result.stdout


def test_missing_required_attribute(plan, tmp_path):
    plan["要求"]["必填属性"].append("包装")
    result = run_check(write_data(tmp_path, plan))
    assert result.returncode == 2
    assert "缺少 包装" in result.stderr


def test_repeated_field(tmp_path):
    path = tmp_path / "重复.json"
    path.write_text('{"商品": {}, "商品": {}}', encoding="utf-8")
    result = run_check(path)
    assert result.returncode == 2
    assert "同名字段 商品" in result.stderr
