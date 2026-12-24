import sys
from pathlib import Path
from xml.etree import ElementTree as ET
from zipfile import ZipFile

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

import demo
from generate import codes, config_from, run
from rules import Rules, height_cm, titles, units
from workbook import HEIGHT, TAB, N, pack, records


@pytest.fixture
def cfg(tmp_path):
    folder = tmp_path / "inputs"
    demo.create(folder)
    return config_from(folder / "settings.json")


def test_mixed_and_repeated(cfg):
    report = run(cfg, ["demo-a\\", "missing", "DEMO-A", "DEMO-B"], True)
    assert report["missing_vip"] == ["MISSING"]
    assert [i["sku"] for i in report["items"]] == ["DEMO-A", "DEMO-B"]
    assert all(not i["pending"] for i in report["items"])
    data = list(records(report["file"], TAB, ["货号", "类目"]))
    assert data[0][HEIGHT] == "4.5"
    assert data[0]["鞋面内里材质"] == data[0]["鞋垫材质"] == "人造短毛绒"
    assert data[0]["淘宝标题"] == "示例品牌织物2025秋冬新款时装靴中跟方头粗跟女鞋通勤"
    assert "闭合方式" not in data[0] and "图片" not in data[0]
    with ZipFile(report["file"]) as book:
        doc = ET.fromstring(book.read("xl/worksheets/sheet1.xml"))
        assert not doc.findall(".//" + N + "f")
        assert doc.find(".//" + N + 'c[@r="F2"]').get("s") == "4"
        assert not any("media/" in n for n in book.namelist())
    repeated = run(cfg, ["DEMO-A", "DEMO-B"], True)
    assert repeated["status"] == "reused" and repeated["file"] == report["file"]
    assert "第002批" in run(cfg, ["DEMO-B"], True)["file"]


def test_none_and_preview(cfg):
    assert run(cfg, ["DEMO"])["missing_vip"] == ["DEMO"]
    assert run(cfg, ["DEMO-X"], True)["status"] == "no_output"
    assert run(cfg, ["DEMO-A"])["status"] == "preview"
    assert not cfg["output"].exists()


def test_source_failure_is_not_missing(cfg):
    cfg["vip_dir"] = cfg["vip_dir"] / "unavailable"
    with pytest.raises(FileNotFoundError):
        run(cfg, ["DEMO-A"], True)


def test_duplicate_visual_conflict(cfg):
    rows = [["款号", "主款式", "鞋头款式", "跟型"], ["DEMO-A", "时装靴", "尖头", "粗跟"]]
    (cfg["vip_dir"] / "来源二.xlsx").write_bytes(pack({"商品属性": demo.sheet(rows)}))
    result = run(cfg, ["DEMO-A", "DEMO-B"], True)
    assert "冲突" in result["blocked"]["DEMO-A"]
    assert [i["sku"] for i in result["items"]] == ["DEMO-B"]


def test_purchase_missing(cfg):
    cfg["purchases"][0]["file"].write_bytes(
        pack({"总表": demo.sheet([["款号", "跟高（cm）", "ERP材质"], ["DEMO-B", 4, "织物"]])})
    )
    result = run(cfg, ["DEMO-A"], True)
    assert result["blocked"]["DEMO-A"] == "缺采购资料"
    assert not cfg["output"].exists()


def test_unmapped_required_is_pending(cfg):
    cfg["seasons"]["靴类"]["wear"] = "无匹配季节"
    result = run(cfg, ["DEMO-B"], True)
    assert result["items"][0]["pending"] == ["适用季节"]
    with ZipFile(result["file"]) as archive:
        doc = ET.fromstring(archive.read("xl/worksheets/sheet1.xml"))
        assert doc.find(".//" + N + 'c[@r="O2"]').get("s") == "6"


def test_byte_limit_dedup_and_guide():
    words = [(1, "*", "女鞋"), (2, "*", "女鞋"), (3, "*", "春" * 20), (4, "*", "通勤")]
    title, guide = titles(
        "示例", "2025年秋季", "弹力靴/袜靴", "尖头", 6.5, "酒杯跟", ["织物", "", ""], {}, words
    )
    assert units(title) <= 60 and len(guide) <= 15
    assert "春" not in title and title.endswith("女鞋通勤")
    assert units("字A/") == 4
    assert height_cm("60毫米") == 6 and height_cm("3-5") is None
    assert codes(["001a,001A、002b"]) == ["001A", "002B"]


def test_fallback_is_visible(cfg):
    rules = Rules(cfg)
    rules.allowed["时装靴"]["鞋面内里材质"]["pu"] = "PU"
    warnings = []
    assert rules.convert("时装靴", "鞋面内里材质", "合成革混合", warnings) == "PU"
    assert warnings
