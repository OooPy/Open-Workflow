from __future__ import annotations

import csv
import hashlib
import json
import zipfile
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path

import pytest

SPEC = spec_from_file_location(
    "video_pack",
    Path(__file__).resolve().parents[1] / "scripts/prepare_video_batches.py",
)
prep = module_from_spec(SPEC)
SPEC.loader.exec_module(prep)


def media(width=1080, height=1920, duration="8", rotation=None):
    stream = {
        "codec_type": "video",
        "width": width,
        "height": height,
        "duration": duration,
    }
    if rotation is not None:
        stream["side_data_list"] = [{"rotation": rotation}]
    return {"streams": [stream], "format": {"duration": duration}}


def candidate(tmp_path, name, content=b"valid-video", color="", origin="本地"):
    path = tmp_path / name
    path.write_bytes(content)
    return {"path": str(path), "origin": origin, "color": color}


@pytest.mark.parametrize("duration", ["4.999", "N/A", "nan", "inf", None])
def test_duration_must_be_verified_and_at_least_five_seconds(duration):
    with pytest.raises(ValueError):
        prep.parse_video_info(media(duration=duration))


def test_rotation_and_short_edge_resolution():
    result = prep.parse_video_info(media(1920, 1080, "5", 90))
    assert (result["width"], result["height"], result["orientation"]) == (
        1080,
        1920,
        "portrait",
    )
    with pytest.raises(ValueError):
        prep.parse_video_info(media(540, 1920))


def test_complete_preparation_reuses_sku_and_deduplicates_content(
    tmp_path, monkeypatch
):
    files = [
        candidate(tmp_path, "p1.mp4", b"portrait-black", "黑色"),
        candidate(tmp_path, "p2.mp4", b"portrait-white", "白色"),
        candidate(tmp_path, "duplicate.mp4", b"portrait-black", "黑色"),
        candidate(tmp_path, "p3.mp4", b"portrait-third", "黑色"),
        candidate(tmp_path, "landscape.mp4", b"landscape", "银色"),
        candidate(tmp_path, "short.mp4", b"short"),
    ]
    probes = []

    def fake_probe(path, ffprobe):
        probes.append(str(path))
        if path.name == "short.mp4":
            return media(duration="4")
        return media(1920, 1080) if path.name == "landscape.mp4" else media()

    monkeypatch.setattr(prep, "probe_file", fake_probe)
    requests = {
        "rows": [
            {"row": 2, "product_id": "10001", "sku": "BOX100"},
            {"row": 3, "product_id": "10002", "sku": "BOX100"},
            {"row": 4, "product_id": "10002", "sku": "BOX100"},
            {"row": 5, "product_id": "10003", "sku": "MISSING"},
        ]
    }
    out = tmp_path / "delivery"
    summary = prep.prepare_batches(requests, {"BOX100": files}, out, workers=2)
    assert summary["videos"] == 6
    assert summary["products_with_video"] == 2
    assert summary["missing_products"] == 1
    assert summary["duplicate_rows"] == 1
    assert len(probes) == len(files)
    with (out / "整理明细.csv").open(encoding="utf-8-sig", newline="") as handle:
        rows = list(csv.DictReader(handle))
    assert {row["方向"] for row in rows} == {"portrait"}
    assert {row["颜色"] for row in rows} == {"黑色", "白色"}
    assert {row["原始行号"] for row in rows if row["商品ID"] == "10002"} == {"3,4"}
    assert (tmp_path / "p1.mp4").read_bytes() == b"portrait-black"
    with zipfile.ZipFile(out / "主图视频_第001批_6个.zip") as archive:
        assert archive.testzip() is None
        assert len(archive.namelist()) == 6
        assert all("/" not in name for name in archive.namelist())
    again = prep.prepare_batches(requests, {"BOX100": files}, out, workers=2)
    assert again["videos"] == 6
    assert len(probes) == len(files) + 1, "合格文件使用缓存；上次失败的文件重新核验"
    assert len(list(out.glob("第*批/*.mp4"))) == 6


def test_batch_limit_200_and_existing_files_are_read_back(tmp_path, monkeypatch):
    source = candidate(tmp_path, "source.mp4")
    monkeypatch.setattr(prep, "probe_file", lambda *_: media())
    requests = {
        "rows": [
            {"row": n + 2, "product_id": str(10000 + n), "sku": "BOX1"}
            for n in range(201)
        ]
    }
    out = tmp_path / "delivery"
    summary = prep.prepare_batches(requests, {"BOX1": [source]}, out)
    assert [batch["count"] for batch in summary["batches"]] == [200, 1]
    assert len(list((out / "第001批").iterdir())) == 200
    assert len(list((out / "第002批").iterdir())) == 1
    altered = out / "第001批" / "10000-BOX1-1.mp4"
    altered.write_bytes(b"someone-else")
    with pytest.raises(ValueError, match="不匹配"):
        prep.prepare_batches(requests, {"BOX1": [source]}, out)
    assert altered.read_bytes() == b"someone-else"


def test_by_sku_packs_one_video_and_preserves_product_mapping(tmp_path, monkeypatch):
    preferred = candidate(tmp_path, "portrait.mp4", b"portrait")
    other = candidate(tmp_path, "horizontal.mp4", b"horizontal")
    monkeypatch.setattr(
        prep,
        "probe_file",
        lambda path, _: media() if path.name == "portrait.mp4" else media(1920, 1080),
    )
    requests = {
        "rows": [
            {"row": 2, "product_id": "00101", "sku": "CUP-A"},
            {"row": 3, "product_id": "00102", "sku": "CUP-A"},
            {"row": 4, "product_id": "00102", "sku": "CUP-A"},
            {"row": 5, "sku": "NO-VIDEO"},
        ]
    }
    out = tmp_path / "delivery"
    candidates = {"CUP-A": [other, preferred]}
    result = prep.prepare_batches(requests, candidates, out, by_sku=True)

    assert result["videos"] == 1
    assert result["products_with_video"] == 2
    assert result["missing_skus"] == 1
    assert result["status"] == "complete_with_gaps"
    with zipfile.ZipFile(out / "主图视频_第001批_1个.zip") as archive:
        assert archive.namelist() == ["CUP-A.mp4"]
        assert archive.read("CUP-A.mp4") == b"portrait"
    with (out / "商品编码对应表.csv").open(encoding="utf-8-sig", newline="") as handle:
        mapping = [
            (row["商品ID"], row["原始行号"], row["文件名"])
            for row in csv.DictReader(handle)
        ]
        assert mapping == [
            ("00101", "2", "CUP-A.mp4"),
            ("00102", "3,4", "CUP-A.mp4"),
            ("", "5", ""),
        ]
    assert prep.prepare_batches(requests, candidates, out, by_sku=True) == result


def test_unknown_output_and_path_traversal_are_rejected(tmp_path, monkeypatch):
    source = candidate(tmp_path, "source.mp4")
    monkeypatch.setattr(prep, "probe_file", lambda *_: media())
    out = tmp_path / "delivery"
    out.mkdir()
    (out / "existing.txt").write_text("keep", encoding="utf-8")
    requests = {"rows": [{"row": 2, "product_id": "1", "sku": "BOX1"}]}
    with pytest.raises(ValueError, match="已有"):
        prep.prepare_batches(requests, {"BOX1": [source]}, out)
    requests["rows"][0]["sku"] = "../escape"
    with pytest.raises(ValueError):
        prep.prepare_batches(requests, {}, tmp_path / "safe")
    assert not (tmp_path / "escape").exists()


def test_only_mp4_and_verified_metadata_are_packaged(tmp_path, monkeypatch):
    mov = candidate(tmp_path, "movie.mov")
    bad = candidate(tmp_path, "broken.mp4")
    absent = {"path": str(tmp_path / "absent.mp4"), "origin": "手工", "color": ""}
    monkeypatch.setattr(prep, "probe_file", lambda *_: {"streams": [], "format": {}})
    requests = {"rows": [{"row": 2, "product_id": "1", "sku": "BOX1"}]}
    summary = prep.prepare_batches(
        requests, {"BOX1": [mov, bad, absent]}, tmp_path / "out"
    )
    assert summary["videos"] == 0
    assert summary["missing_products"] == 1
    assert summary["rejected_candidates"] == 3


def test_output_content_hash_matches_manifest(tmp_path, monkeypatch):
    source = candidate(tmp_path, "source.mp4", b"verified-source")
    monkeypatch.setattr(prep, "probe_file", lambda *_: media())
    requests = {"rows": [{"row": 2, "product_id": "1", "sku": "BOX1"}]}
    out = tmp_path / "out"
    prep.prepare_batches(requests, {"BOX1": [source]}, out)
    manifest = json.loads((out / "整理清单.json").read_text(encoding="utf-8"))
    item = manifest["items"][0]
    assert item["sha256"] == hashlib.sha256(b"verified-source").hexdigest()
    assert (out / item["batch"] / item["filename"]).read_bytes() == b"verified-source"


def test_existing_zip_with_same_names_but_other_content_is_not_accepted(
    tmp_path, monkeypatch
):
    source = candidate(tmp_path, "source.mp4", b"verified-source")
    monkeypatch.setattr(prep, "probe_file", lambda *_: media())
    requests = {"rows": [{"row": 2, "product_id": "1", "sku": "BOX1"}]}
    out = tmp_path / "out"
    prep.prepare_batches(requests, {"BOX1": [source]}, out)
    with zipfile.ZipFile(out / "主图视频_第001批_1个.zip", "w") as archive:
        archive.writestr("1-BOX1-1.mp4", b"other-content")
    with pytest.raises(ValueError, match="ZIP内容哈希不匹配"):
        prep.prepare_batches(requests, {"BOX1": [source]}, out)


def test_unused_candidates_do_not_read_full_source_contents(tmp_path, monkeypatch):
    files = [candidate(tmp_path, f"source{n}.mp4", str(n).encode()) for n in range(7)]
    monkeypatch.setattr(prep, "probe_file", lambda *_: media())
    hash_calls = []
    original_hash = prep.sha256_file

    def track_hash(path):
        if path.parent == tmp_path:
            hash_calls.append(path.name)
        return original_hash(path)

    monkeypatch.setattr(prep, "sha256_file", track_hash)
    requests = {
        "rows": [
            {"row": 2, "product_id": "1", "sku": "BOX1"},
            {"row": 3, "product_id": "2", "sku": "BOX1"},
        ]
    }
    prep.prepare_batches(requests, {"BOX1": files}, tmp_path / "out")
    assert len(hash_calls) == 3


def test_copy_failure_propagates_and_same_input_resumes_without_overwrite(
    tmp_path, monkeypatch
):
    files = [candidate(tmp_path, f"source{n}.mp4", str(n).encode()) for n in range(3)]
    monkeypatch.setattr(prep, "probe_file", lambda *_: media())
    original_copy = prep.shutil.copyfile

    def fail_one_source(source, target):
        if str(source) == files[1]["path"]:
            raise OSError("模拟读取失败")
        return original_copy(source, target)

    monkeypatch.setattr(prep.shutil, "copyfile", fail_one_source)
    requests = {"rows": [{"row": 2, "product_id": "1", "sku": "BOX1"}]}
    out = tmp_path / "out"
    with pytest.raises(OSError, match="模拟读取失败"):
        prep.prepare_batches(requests, {"BOX1": files}, out)
    assert not list(out.glob("*.zip"))
    copied = {path.name: path.read_bytes() for path in (out / "第001批").glob("*.mp4")}
    monkeypatch.setattr(prep.shutil, "copyfile", original_copy)
    summary = prep.prepare_batches(requests, {"BOX1": files}, out)
    assert summary["videos"] == 3
    assert len(list((out / "第001批").glob("*.mp4"))) == 3
    assert all(
        (out / "第001批" / name).read_bytes() == data for name, data in copied.items()
    )


def test_json_replace_preserves_target_during_transient_permission_error(
    tmp_path, monkeypatch
):
    target = tmp_path / "cache.json"
    target.write_text('{"old": true}', encoding="utf-8")
    original_bytes = target.read_bytes()
    original_replace = prep.os.replace
    attempts, delays = [], []

    def briefly_locked(source, destination):
        attempts.append(str(destination))
        assert target.read_bytes() == original_bytes
        assert json.loads(source.read_text(encoding="utf-8")) == {"new": True}
        if len(attempts) == 1:
            raise PermissionError("模拟网络磁盘读句柄暂未释放")
        return original_replace(source, destination)

    monkeypatch.setattr(prep.os, "replace", briefly_locked)
    monkeypatch.setattr("time.sleep", delays.append)
    prep._write_json(target, {"new": True})
    assert len(attempts) == 2
    assert delays == [0.1]
    assert json.loads(target.read_text(encoding="utf-8")) == {"new": True}
    assert not target.with_name("cache.json.tmp").exists()


def test_json_replace_permanent_permission_error_is_bounded_and_preserves_target(
    tmp_path, monkeypatch
):
    target = tmp_path / "cache.json"
    target.write_text('{"old": true}', encoding="utf-8")
    original_bytes = target.read_bytes()
    attempts, delays = [], []

    def always_locked(source, destination):
        attempts.append(str(destination))
        raise PermissionError("永久权限错误")

    monkeypatch.setattr(prep.os, "replace", always_locked)
    monkeypatch.setattr("time.sleep", delays.append)
    with pytest.raises(PermissionError, match="永久权限错误"):
        prep._write_json(target, {"new": True})
    assert len(attempts) == 5
    assert delays == [0.1, 0.25, 0.5, 1]
    assert target.read_bytes() == original_bytes
    assert json.loads(
        target.with_name("cache.json.tmp").read_text(encoding="utf-8")
    ) == {"new": True}


def test_matching_is_exact_and_does_not_scan_unlisted_folders(tmp_path):
    for name in ("G1", "G10"):
        (tmp_path / name).mkdir()
        (tmp_path / name / "clip.mp4").touch()
    (tmp_path / "G1.mp4").touch()
    (tmp_path / "G1-extra.mp4").touch()
    result = prep.discover(
        tmp_path, {"rows": [{"sku": "G1"}, {"sku": "G2"}]}, by_sku=True
    )
    assert [prep.Path(r["path"]).name for r in result["G1"]] == ["G1.mp4", "clip.mp4"]
    assert result["G2"] == []


def test_relative_candidates(tmp_path):
    result = prep.candidate_paths({"G1": [{"path": "clip.mp4"}]}, tmp_path)
    assert prep.Path(result["G1"][0]["path"]) == (tmp_path / "clip.mp4").resolve()
    with pytest.raises(ValueError):
        prep.candidate_paths({"G1": [{}]}, tmp_path)


def test_safe_csv(tmp_path):
    dest = tmp_path / "report.csv"
    prep._write_csv(dest, [{"color": "=2+2"}], {"color": "颜色"})
    assert "'=2+2" in dest.read_text(encoding="utf-8-sig")
