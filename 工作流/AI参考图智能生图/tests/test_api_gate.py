from __future__ import annotations

import base64
from io import BytesIO
from types import SimpleNamespace

from PIL import Image
import pytest
import yaml

from conftest import make_image
from image_workflow.config import load_config
from image_workflow.errors import GateError
from image_workflow.openai_api import api_preview, generate_with_api
from image_workflow.workflow import prepare, verify


def _encoded_png() -> str:
    buffer = BytesIO()
    Image.new("RGB", (64, 64), (7, 8, 9)).save(buffer, format="PNG")
    return base64.b64encode(buffer.getvalue()).decode("ascii")


def test_api_preview_is_dry_run_and_apply_requires_two_environment_gates(
    config_factory, monkeypatch
) -> None:
    config = load_config(
        config_factory(mode="openai_api", count=1, with_reference=False)
    )
    prepare(config)
    preview = api_preview(config)
    assert preview["apply"] is False
    assert preview["request_count"] == 1
    assert preview["model"] == "gpt-image-2"

    monkeypatch.delenv("OPEN_WORKFLOW_IMAGE_API_APPROVED", raising=False)
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    with pytest.raises(GateError, match="外部写入闸门"):
        generate_with_api(config)

    monkeypatch.setenv("OPEN_WORKFLOW_IMAGE_API_APPROVED", "BOSS_CONFIRMED")
    with pytest.raises(GateError, match="OPENAI_API_KEY"):
        generate_with_api(config)


def test_api_adapter_uses_official_generation_shape_without_network(
    config_factory, monkeypatch
) -> None:
    config = load_config(
        config_factory(mode="openai_api", count=1, with_reference=False)
    )
    prepare(config)
    calls: list[dict] = []

    class FakeImages:
        def generate(self, **kwargs):
            calls.append(kwargs)
            return SimpleNamespace(
                data=[SimpleNamespace(b64_json=_encoded_png())]
            )

        def edit(self, **kwargs):  # pragma: no cover - this fixture has no refs
            raise AssertionError("edit should not be called")

    class FakeClient:
        def __init__(self, api_key: str):
            assert api_key == "test-key-not-real"
            self.images = FakeImages()

    import openai

    monkeypatch.setattr(openai, "OpenAI", FakeClient)
    monkeypatch.setenv("OPEN_WORKFLOW_IMAGE_API_APPROVED", "BOSS_CONFIRMED")
    monkeypatch.setenv("OPENAI_API_KEY", "test-key-not-real")

    result = generate_with_api(config)
    assert result["generated"] == 1
    assert result["status"] == "GENERATED"
    assert calls[0]["model"] == "gpt-image-2"
    assert calls[0]["size"] == "1024x1024"
    assert "input_fidelity" not in calls[0]
    assert verify(config)["ok"] is True

    resumed = generate_with_api(config)
    assert resumed["generated"] == 0
    assert resumed["reused"] == 1
    assert len(calls) == 1


def test_api_reference_mode_uses_official_edit_shape(config_factory, monkeypatch) -> None:
    config_path = config_factory(mode="openai_api", count=1, with_reference=True)
    payload = yaml.safe_load(config_path.read_text(encoding="utf-8"))
    make_image(config_path.parent / "references" / "side.png", (80, 90, 100))
    payload["references"]["identity"].append(
        {"path": "references/side.png", "role": "side depth and construction"}
    )
    config_path.write_text(
        yaml.safe_dump(payload, allow_unicode=True, sort_keys=False), encoding="utf-8"
    )
    config = load_config(config_path)
    prepare(config)
    calls: list[dict] = []
    handles = []

    class FakeImages:
        def edit(self, **kwargs):
            calls.append(kwargs)
            handles.extend(kwargs["image"])
            assert len(kwargs["image"]) == 2
            assert all(not handle.closed for handle in kwargs["image"])
            return SimpleNamespace(data=[SimpleNamespace(b64_json=_encoded_png())])

        def generate(self, **kwargs):  # pragma: no cover - references force edit
            raise AssertionError("generate should not be called")

    class FakeClient:
        def __init__(self, api_key: str):
            self.images = FakeImages()

    import openai

    monkeypatch.setattr(openai, "OpenAI", FakeClient)
    monkeypatch.setenv("OPEN_WORKFLOW_IMAGE_API_APPROVED", "BOSS_CONFIRMED")
    monkeypatch.setenv("OPENAI_API_KEY", "test-key-not-real")
    result = generate_with_api(config)
    assert result["generated"] == 1
    assert calls[0]["model"] == "gpt-image-2"
    assert "input_fidelity" not in calls[0]
    assert all(handle.closed for handle in handles)


def test_api_preview_rejects_ratio_size_mismatch_before_paid_request(
    config_factory,
) -> None:
    config_path = config_factory(mode="openai_api", count=1, with_reference=False)
    payload = yaml.safe_load(config_path.read_text(encoding="utf-8"))
    payload["shots"][0]["aspect_ratio"] = "4:5"
    payload["api"]["size_by_aspect_ratio"] = {"4:5": "1024x1536"}
    config_path.write_text(
        yaml.safe_dump(payload, allow_unicode=True, sort_keys=False), encoding="utf-8"
    )
    config = load_config(config_path)
    prepare(config)
    with pytest.raises(GateError, match="避免付费后才失败"):
        api_preview(config)
