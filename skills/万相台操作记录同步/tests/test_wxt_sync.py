import csv
import json
import runpy
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
api = runpy.run_path(str(ROOT / "scripts/wxt_operation_sync.py"))


@pytest.fixture
def snapshot():
    return api["read"](ROOT / "examples/snapshot.json")


def group(data):
    return data["groups"][data["scenes"][0]]


def first(data):
    return group(data)["pages"][0]["rows"][0]


def test_merge_readback(snapshot, tmp_path):
    result = api["reconcile"](snapshot)
    out = tmp_path / "result"
    assert result["summary"]["added"] == 3
    assert result["added"][1]["action"] == "pause_promotion"
    api["save_new"](result, out)
    ledger = api["read"](out / "ledger.json")
    assert ledger == result["ledger"]
    second = api["reconcile"](snapshot, ledger)
    assert second["summary"]["added"] == 0 and second["summary"]["duplicates"] == 3
    ledger["items"].pop()
    third = api["reconcile"](snapshot, ledger)
    assert third["summary"]["added"] == 1
    with pytest.raises(ValueError):
        api["save_new"](third, out)


@pytest.mark.parametrize(
    "mutation",
    [
        lambda t: group(t).update(total=4),
        lambda t: group(t)["pages"][-1].update(number=3),
        lambda t: group(t)["pages"][-1].update(last=False),
        lambda t: t["groups"]["人群推广"].update(empty_confirmed=False),
        lambda t: t["scenes"].append("另一个场景"),
        lambda t: first(t).update(time="2031-05-02T22:50:00Z"),
        lambda t: first(t).update(detail="操作ID: 810 计划ID: 820 计划ID: 821"),
    ],
)
def test_coverage(snapshot, mutation):
    mutation(snapshot)
    with pytest.raises(ValueError):
        api["reconcile"](snapshot)


def test_duplicate_page(snapshot):
    pages = group(snapshot)["pages"]
    pages[1]["rows"] = list(reversed(pages[0]["rows"]))
    group(snapshot)["total"] = 4
    with pytest.raises(ValueError, match="重复页面"):
        api["collect"](snapshot)


def test_no_id_review(snapshot, tmp_path):
    first(snapshot)["detail"] = "=1+2"
    result = api["reconcile"](snapshot)
    assert result["summary"]["review"] == 1 and len(result["ledger"]["items"]) == 2
    api["save_new"](result, tmp_path / "result")
    with (tmp_path / "result" / "待核.csv").open(encoding="utf-8-sig") as source:
        assert list(csv.reader(source))[1][-1] == "'=1+2"


def test_conflicting_history(snapshot):
    old = api["reconcile"](snapshot)["ledger"]
    first(snapshot)["after"] = "8"
    with pytest.raises(ValueError, match="冲突"):
        api["reconcile"](snapshot, old)
    old["account"] = "其他示例"
    with pytest.raises(ValueError, match="账户"):
        api["reconcile"](snapshot, old)


def test_cancel_pause(snapshot):
    row = first(snapshot)
    row.update(detail="操作ID: 710 计划ID: 820 取消暂停推广", type="暂停计划")
    assert api["reconcile"](snapshot)["added"][0]["action"] == "other"


def test_duplicate_keys():
    with pytest.raises(ValueError):
        json.loads('{"field":1,"field":2}', object_pairs_hook=api["unique_pairs"])
