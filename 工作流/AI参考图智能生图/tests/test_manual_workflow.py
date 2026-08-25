from __future__ import annotations

from pathlib import Path

import pytest
import yaml

from conftest import make_image
from image_workflow.config import load_config
from image_workflow.errors import ConfigError, ConflictError, GateError
from image_workflow.prompt_compiler import compile_prompts
from image_workflow.workflow import complete, import_outputs, prepare, status, verify


def test_prepare_is_idempotent_and_rejects_payload_drift(config_factory) -> None:
    config_path = config_factory(count=1)
    config = load_config(config_path)
    assert prepare(config)["created"] is True
    assert prepare(config)["created"] is False
    assert (config.run_dir / "manifest.json").is_file()
    assert len(list((config.run_dir / "prompts").glob("*.txt"))) == 1

    payload = yaml.safe_load(config_path.read_text(encoding="utf-8"))
    payload["product"]["summary"] = "A changed payload with the same task id."
    config_path.write_text(
        yaml.safe_dump(payload, allow_unicode=True, sort_keys=False), encoding="utf-8"
    )
    changed = load_config(config_path)
    with pytest.raises(ConflictError):
        prepare(changed)


def test_prepare_rejects_reference_content_drift(config_factory) -> None:
    config_path = config_factory(count=1)
    config = load_config(config_path)
    prepare(config)
    make_image(config_path.parent / "references" / "front.png", (200, 10, 20))
    changed_reference = load_config(config_path)
    with pytest.raises(ConflictError, match="配置内容发生漂移"):
        prepare(changed_reference)


def test_manual_preview_import_verify_and_human_completion(config_factory) -> None:
    config = load_config(config_factory(count=2))
    prepare(config)
    prompts = compile_prompts(config)
    make_image(config.run_dir / "inbox" / prompts[0].expected_filename, (10, 20, 30))
    make_image(config.run_dir / "inbox" / prompts[1].expected_filename, (40, 50, 60))

    preview = import_outputs(config, apply=False)
    assert preview["ok"] is True
    assert preview["imported"] == 0
    assert status(config)["status"] == "PREPARED"
    assert not list((config.run_dir / "outputs").glob("*.png"))

    applied = import_outputs(config, apply=True)
    assert applied["imported"] == 2
    assert applied["status"] == "GENERATED"
    assert verify(config) == {
        "ok": True,
        "task_id": config.task_id,
        "status": "GENERATED",
        "prompt_count": 2,
        "verified_count": 2,
        "issues": [],
    }

    resumed = import_outputs(config, apply=True)
    assert resumed["imported"] == 0
    assert resumed["reused"] == 2

    result = complete(
        config, confirmed_by="human-reviewer", evidence="visual-review-passed"
    )
    assert result["status"] == "COMPLETED"
    assert status(config)["output_count"] == 2


def test_apply_requires_all_expected_files_and_does_not_partially_copy(
    config_factory,
) -> None:
    config = load_config(config_factory(count=2))
    prepare(config)
    first = compile_prompts(config)[0]
    make_image(config.run_dir / "inbox" / first.expected_filename)

    preview = import_outputs(config, apply=False)
    assert preview["ok"] is False
    assert len(preview["missing"]) == 1
    with pytest.raises(GateError, match="未执行任何复制"):
        import_outputs(config, apply=True)
    assert not list((config.run_dir / "outputs").glob("*.png"))


def test_duplicate_images_are_rejected_before_copy(config_factory) -> None:
    config = load_config(config_factory(count=2))
    prepare(config)
    prompts = compile_prompts(config)
    first = make_image(
        config.run_dir / "inbox" / prompts[0].expected_filename, (1, 2, 3)
    )
    second = config.run_dir / "inbox" / prompts[1].expected_filename
    second.write_bytes(first.read_bytes())
    with pytest.raises(ConflictError, match="完全相同"):
        import_outputs(config, apply=False)


def test_complete_requires_all_outputs(config_factory) -> None:
    config = load_config(config_factory(count=1))
    prepare(config)
    with pytest.raises(GateError, match="机械校验尚未通过"):
        complete(config, confirmed_by="human-reviewer", evidence="looked-good")


def test_status_before_prepare_is_read_only(config_factory) -> None:
    config = load_config(config_factory(count=1))
    assert not config.database_path.exists()
    with pytest.raises(GateError, match="请先运行 prepare"):
        status(config)
    assert not config.database_path.exists()


def test_extension_must_match_actual_image_format(config_factory) -> None:
    config = load_config(config_factory(count=1))
    prepare(config)
    prompt = compile_prompts(config)[0]
    png = make_image(config.run_dir / "inbox" / "temporary.png")
    disguised = config.run_dir / "inbox" / Path(prompt.expected_filename).with_suffix(".jpg")
    disguised.write_bytes(png.read_bytes())
    with pytest.raises(ConfigError, match="扩展名与实际格式不一致"):
        import_outputs(config, apply=False)
