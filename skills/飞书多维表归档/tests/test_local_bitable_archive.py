import json
import runpy
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
api = runpy.run_path(str(ROOT / "scripts/duckdb_archiver.py"))
load = api["load_pages"]
archive = api["archive"]
query = api["query"]
example = ROOT / "examples/records.json"


def test_archive(tmp_path):
    records, _ = load([example], ["数量"], ["已核"])
    db = tmp_path / "archive.duckdb"
    assert archive(db, "one", records)["new"] == 2 and not db.exists()
    assert archive(db, "one", records, True)["verified"] == 2
    assert archive(db, "one", records, True)["new"] == 0
    assert query(db, "two") == []
    assert query(db, "one", "状态", "完成")[0]["fields"]["数量"] == 0
    assert archive(db, "one", {"sample-a": "{}", "extra": "{}"}, True)["conflicts"] == 1
    assert len(query(db, "one")) == 2


def test_pages(tmp_path):
    first, second = tmp_path / "a", tmp_path / "b"
    for n, path in enumerate([first, second]):
        path.write_text(
            json.dumps(
                {
                    "items": [{"record_id": str(n), "fields": {}}],
                    "has_more": n == 0,
                    "total": 2,
                }
            ),
            encoding="utf8",
        )
    assert len(load([first, second])[0]) == 2
    with pytest.raises(ValueError):
        load([first])
    with pytest.raises(ValueError):
        load([second, first])


@pytest.mark.parametrize(
    "bad",
    [
        "{}",
        '[{"record_id":"a"}]',
        '{"items":[],"code":4}',
        '{"items":[],"items":[]}',
        '[{"record_id":"a","fields":{"n":1e-400}}]',
    ],
)
def test_invalid(tmp_path, bad):
    p = tmp_path / "bad"
    p.write_text(bad, encoding="utf8")
    with pytest.raises((ValueError, TypeError)):
        load([p])


def test_duplicates(tmp_path):
    p = tmp_path / "input"
    a = {"record_id": "s", "fields": {"n": False}}
    p.write_text(json.dumps([a, a]), encoding="utf8")
    assert load([p])[1] == 1
    with pytest.raises(RuntimeError):
        load([p], ["n"])
    p.write_text(json.dumps([a, dict(a, fields={"n": 0})]), encoding="utf8")
    with pytest.raises(ValueError):
        load([p])
