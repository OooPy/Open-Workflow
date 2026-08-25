from __future__ import annotations

import pytest
import yaml

from image_workflow.config import load_config
from image_workflow.errors import ConfigError
from image_workflow.prompt_compiler import compile_prompts


def test_load_and_compile_are_deterministic_and_do_not_leak_tracking_data(
    config_factory,
) -> None:
    config_path = config_factory(task_id="private-tracking-id", count=2)
    config = load_config(config_path)
    first = compile_prompts(config)
    second = compile_prompts(config)

    assert first == second
    assert [item.prompt_id for item in first] == ["hero-shot-01", "hero-shot-02"]
    assert len({item.prompt_hash for item in first}) == 2
    assert "front identity and color" in first[0].text
    assert "One centered silver clasp" in first[0].text
    assert "private-tracking-id" not in first[0].text
    assert "references/front.png" not in first[0].text


def test_missing_required_reference_is_rejected(config_factory) -> None:
    config_path = config_factory()
    (config_path.parent / "references" / "front.png").unlink()
    with pytest.raises(ConfigError, match="参考图不存在"):
        load_config(config_path)


def test_absolute_or_parent_output_paths_are_rejected(config_factory) -> None:
    config_path = config_factory(with_reference=False)
    payload = yaml.safe_load(config_path.read_text(encoding="utf-8"))
    payload["task"]["output_root"] = "../outside"
    config_path.write_text(
        yaml.safe_dump(payload, allow_unicode=True, sort_keys=False), encoding="utf-8"
    )
    with pytest.raises(ConfigError, match="不能包含 '..'"):
        load_config(config_path)


def test_unsupported_reference_extension_is_rejected(config_factory) -> None:
    config_path = config_factory()
    payload = yaml.safe_load(config_path.read_text(encoding="utf-8"))
    payload["references"]["identity"][0]["path"] = "references/front.svg"
    (config_path.parent / "references" / "front.svg").write_text(
        "<svg></svg>", encoding="utf-8"
    )
    config_path.write_text(
        yaml.safe_dump(payload, allow_unicode=True, sort_keys=False), encoding="utf-8"
    )
    with pytest.raises(ConfigError, match="仅支持 PNG/JPEG/WebP"):
        load_config(config_path)


def test_reference_symlink_cannot_escape_config_directory(config_factory) -> None:
    config_path = config_factory()
    reference = config_path.parent / "references" / "front.png"
    outside = config_path.parent.parent / f"{config_path.parent.name}-outside.png"
    outside.write_bytes(reference.read_bytes())
    reference.unlink()
    reference.symlink_to(outside)
    with pytest.raises(ConfigError, match="越出配置文件目录"):
        load_config(config_path)
