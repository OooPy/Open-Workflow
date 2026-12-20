from __future__ import annotations

import importlib.util
import json
from pathlib import Path

import pytest
from openpyxl import Workbook, load_workbook
from openpyxl.worksheet.table import Table, TableStyleInfo

SCRIPT_PATH = Path(__file__).parents[1] / "scripts" / "history_merge_core.py"


def load_module():
    spec = importlib.util.spec_from_file_location("listing_history_merge", SCRIPT_PATH)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def create_table_workbook(
    path: Path,
    *,
    table_name: str,
    headers: list[str],
    rows: list[list[object]],
    sheet_name: str = "历史",
) -> None:
    workbook = Workbook()
    worksheet = workbook.active
    worksheet.title = sheet_name
    worksheet.append(headers)
    for row in rows:
        worksheet.append(row)
    last_row = len(rows) + 1
    table = Table(displayName=table_name, ref=f"A1:{chr(64 + len(headers))}{last_row}")
    table.tableStyleInfo = TableStyleInfo(
        name="TableStyleMedium2",
        showFirstColumn=False,
        showLastColumn=False,
        showRowStripes=True,
        showColumnStripes=False,
    )
    worksheet.add_table(table)
    workbook.save(path)


def test_plan_keeps_same_sku_rows_and_reports_source_formula_cells(tmp_path: Path) -> None:
    module = load_module()
    headers = ["货号", "颜色", "图片"]
    target = tmp_path / "历史.xlsx"
    source = tmp_path / "批次.xlsx"
    create_table_workbook(
        target,
        table_name="HistoryData",
        headers=headers,
        rows=[["DEMO-A", "黑色", "看图"]],
    )
    create_table_workbook(
        source,
        table_name="ListingData",
        headers=headers,
        rows=[["DEMO-A", "白色", "看图"], ["DEMO-B", "红色", "=1/0"]],
    )

    plan = module.create_plan(
        target_path=target,
        source_paths=[source],
        target_sheet="历史",
        source_sheet="历史",
        target_table="HistoryData",
        source_table="ListingData",
    )

    assert plan["append_rows"] == 2
    assert plan["source_summaries"][0]["formula_cells"] == 1
    assert plan["existing_row_matches"] == 0
    assert plan["blocked_reasons"] == []


def test_apply_writes_source_formula_results_as_static_values_and_keeps_target_formula_free(
    tmp_path: Path,
) -> None:
    module = load_module()
    headers = ["货号", "颜色", "图片"]
    target = tmp_path / "历史.xlsx"
    source = tmp_path / "批次.xlsx"
    plan_path = tmp_path / "merge-plan.json"
    create_table_workbook(
        target,
        table_name="HistoryData",
        headers=headers,
        rows=[["DEMO-A", "黑色", "看图"]],
    )
    create_table_workbook(
        source,
        table_name="ListingData",
        headers=headers,
        rows=[["DEMO-B", "红色", "=1/0"]],
    )
    plan = module.create_plan(
        target_path=target,
        source_paths=[source],
        target_sheet="历史",
        source_sheet="历史",
        target_table="HistoryData",
        source_table="ListingData",
    )
    plan_path.write_text(json.dumps(plan, ensure_ascii=False), encoding="utf-8")

    report = module.apply_plan(plan_path, confirm_merge=True)

    workbook = load_workbook(target, data_only=False)
    worksheet = workbook["历史"]
    assert worksheet["A3"].value == "DEMO-B"
    assert worksheet["C3"].value is None
    assert worksheet.tables["HistoryData"].ref == "A1:C3"
    assert module.count_formulas(workbook) == 0
    assert Path(report["backup_path"]).exists()


def test_apply_blocks_exact_row_replay_without_explicit_override(tmp_path: Path) -> None:
    module = load_module()
    headers = ["货号", "颜色", "图片"]
    target = tmp_path / "历史.xlsx"
    source = tmp_path / "批次.xlsx"
    plan_path = tmp_path / "merge-plan.json"
    row = ["DEMO-A", "黑色", "看图"]
    create_table_workbook(target, table_name="HistoryData", headers=headers, rows=[row])
    create_table_workbook(source, table_name="ListingData", headers=headers, rows=[row])
    plan = module.create_plan(
        target_path=target,
        source_paths=[source],
        target_sheet="历史",
        source_sheet="历史",
        target_table="HistoryData",
        source_table="ListingData",
    )
    plan_path.write_text(json.dumps(plan, ensure_ascii=False), encoding="utf-8")

    with pytest.raises(module.ReplayProtectionError):
        module.apply_plan(plan_path, confirm_merge=True)


def test_formula_error_is_blank_but_normal_cached_formula_value_is_preserved() -> None:
    module = load_module()

    assert module.to_static_value("#DIV/0!", formula_origin=True) is None
    assert module.to_static_value(42, formula_origin=True) == 42
    assert module.to_static_value("原始文本", formula_origin=False) == "原始文本"


def test_plan_supports_different_source_and_target_sheet_names(tmp_path: Path) -> None:
    module = load_module()
    headers = ["货号", "颜色", "图片"]
    target = tmp_path / "历史.xlsx"
    source = tmp_path / "批次.xlsx"
    create_table_workbook(target, table_name="HistoryData", headers=headers, rows=[])
    create_table_workbook(
        source,
        table_name="ListingData",
        headers=headers,
        rows=[["DEMO-B", "红色", "看图"]],
        sheet_name="批次",
    )

    plan = module.create_plan(
        target_path=target,
        source_paths=[source],
        target_sheet="历史",
        source_sheet="批次",
        target_table="HistoryData",
        source_table="ListingData",
    )

    assert plan["target"]["sheet"] == "历史"
    assert plan["source_sheet"] == "批次"
    assert plan["append_rows"] == 1


@pytest.fixture()
def batch(tmp_path):
    module = load_module()
    target, source = tmp_path / "history.xlsx", tmp_path / "batch.xlsx"
    for path, name, code in [(target, "HistoryData", "DEMO-A"), (source, "ListingData", "DEMO-B")]:
        create_table_workbook(path, table_name=name, headers=["货号", "数量"], rows=[[code, 1]])

    def preview(paths=None):
        plan = module.create_plan(
            target_path=target, source_paths=paths or [source],
            target_sheet="历史", source_sheet="历史",
            target_table="HistoryData", source_table="ListingData",
        )
        location = tmp_path / "plan.json"
        location.write_text(json.dumps(plan), encoding="utf-8")
        return location

    return module, target, source, preview


def test_plan_rejects_duplicate_headers_and_mismatch(batch):
    module, _, source, preview = batch
    for headers, reason in [(["数量", "货号"], "不一致"), (["货号", "货号"], "重复")]:
        create_table_workbook(source, table_name="ListingData", headers=headers, rows=[])
        with pytest.raises(module.MergeValidationError, match=reason):
            preview()


def test_blocked_target_formula_and_lock(batch):
    module, target, _, preview = batch
    workbook = load_workbook(target)
    workbook.active["B2"] = "=1+1"
    workbook.save(target)
    workbook.close()
    plan = preview()
    assert json.loads(plan.read_text(encoding="utf-8"))["blocked_reasons"]
    with pytest.raises(module.MergeValidationError, match="公式"):
        module.apply_plan(plan, confirm_merge=True)
    target.with_name("~$" + target.name).touch()
    with pytest.raises(module.MergeValidationError, match="锁"):
        preview()


def test_external_workbook_link_is_detected(batch):
    from openpyxl.packaging.relationship import Relationship
    from openpyxl.workbook.external_link.external import ExternalBook, ExternalLink

    module, target, _, preview = batch
    workbook = load_workbook(target)
    link = ExternalLink(externalBook=ExternalBook(id="rId1"))
    link.file_link = Relationship(type="externalLinkPath", Target="sample.xlsx", TargetMode="External")
    workbook._external_links.append(link)
    workbook.save(target)
    workbook.close()
    plan = preview()
    assert json.loads(plan.read_text(encoding="utf-8"))["target"]["external_links"] == 1
    with pytest.raises(module.MergeValidationError, match="外部链接"):
        module.apply_plan(plan, confirm_merge=True)


def test_prevent_batch_replay_and_plan_edit(batch):
    module, target, source, preview = batch
    other = source.with_name("copy.xlsx")
    other.write_bytes(source.read_bytes())
    plan = preview([source, other])
    before = target.read_bytes()
    with pytest.raises(module.ReplayProtectionError):
        module.apply_plan(plan, confirm_merge=True)
    edited = json.loads(plan.read_text(encoding="utf-8"))
    edited["batch_duplicates"] = 0
    plan.write_text(json.dumps(edited), encoding="utf-8")
    with pytest.raises(module.MergeValidationError, match="不一致"):
        module.apply_plan(plan, confirm_merge=True)
    assert target.read_bytes() == before


def test_change_since_preview_and_explicit_apply(batch):
    module, _, source, preview = batch
    plan = preview()
    with pytest.raises(module.MergeValidationError, match="confirm-merge"):
        module.apply_plan(plan)
    source.write_bytes(source.read_bytes() + b"changed")
    with pytest.raises(module.MergeValidationError, match="预览后变化"):
        module.apply_plan(plan, confirm_merge=True)


def test_collision_below_table_preserves_existing_content(batch):
    module, target, _, preview = batch
    book = load_workbook(target)
    book.active["A3"] = "备注"
    book.save(target)
    book.close()
    before = target.read_bytes()
    with pytest.raises(module.MergeValidationError, match="已有内容"):
        module.apply_plan(preview(), confirm_merge=True)
    assert target.read_bytes() == before


def test_failed_readback_restores_target(batch, monkeypatch):
    module, target, _, preview = batch
    original = target.read_bytes()
    verify = module._verify_output

    def fail_final_readback(path, *args):
        if path == target:
            raise module.MergeValidationError("模拟验收未通过")
        verify(path, *args)

    monkeypatch.setattr(module, "_verify_output", fail_final_readback)
    with pytest.raises(module.MergeValidationError, match="回滚"):
        module.apply_plan(preview(), confirm_merge=True)
    assert target.read_bytes() == original


def test_literal_formula_like_text_is_still_text(batch):
    module, target, source, preview = batch
    book = load_workbook(source)
    cell = book.active["B2"]
    cell.value = "=literal"
    cell.data_type = "s"
    book.save(source)
    book.close()
    module.apply_plan(preview(), confirm_merge=True)
    book = load_workbook(target)
    assert book.active["B3"].data_type == "s"
    assert book.active["B3"].value == "=literal"
    book.close()


def test_documented_cli_on_sample(tmp_path):
    import subprocess
    import sys

    root = SCRIPT_PATH.parents[1]
    cli = str(SCRIPT_PATH.with_name("merge_listing_history.py"))

    def run(*args):
        return subprocess.run(
            [sys.executable, "-B", "-X", "utf8", *args],
            cwd=tmp_path,
            encoding="utf-8", errors="replace", capture_output=True, check=True,
        ).stdout

    run(str(root / "examples/create_sample.py"), "output/demo")
    plan_path = "output/demo/plan.json"
    plan = json.loads(run(
        cli, "plan", "--target", "output/demo/历史.xlsx",
        "--source", "output/demo/批次.xlsx", "--plan", plan_path,
    ))
    assert plan["append_rows"] == 2
    assert plan["source_summaries"][0]["missing_cache_blanks"] == 1
    report = json.loads(run(cli, "apply", "--plan", plan_path, "--confirm-merge"))
    assert report["status"] == "applied" and report["new_rows"] == 3
    assert Path(report["backup_path"]).is_file()
