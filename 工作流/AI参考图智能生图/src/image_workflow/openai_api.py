"""Optional official OpenAI Images API adapter with a two-part apply gate."""

from __future__ import annotations

import base64
import binascii
from contextlib import ExitStack
import hashlib
import os
from pathlib import Path
from typing import Any

from .config import WorkflowConfig
from .errors import ConflictError, GateError, WorkflowError
from .prompt_compiler import PromptSpec, compile_prompts
from .qc import expected_ratio, inspect_image
from .store import WorkflowStore
from .workflow import config_hash


_APPROVAL_ENV = "OPEN_WORKFLOW_IMAGE_API_APPROVED"
_APPROVAL_VALUE = "BOSS_CONFIRMED"


def _extension(output_format: str) -> str:
    return ".jpg" if output_format == "jpeg" else f".{output_format}"


def _size(config: WorkflowConfig, prompt: PromptSpec) -> str:
    try:
        size = config.api.size_by_aspect_ratio[prompt.aspect_ratio]
    except KeyError as exc:
        raise GateError(
            f"API 模式缺少画幅 {prompt.aspect_ratio} 对应的 size_by_aspect_ratio"
        ) from exc
    width, height = (int(part) for part in size.split("x", maxsplit=1))
    requested = expected_ratio(prompt.aspect_ratio)
    actual = width / height
    if abs(actual - requested) / requested > config.aspect_ratio_tolerance:
        raise GateError(
            f"API 尺寸 {size} 与镜头画幅 {prompt.aspect_ratio} 不一致；"
            "请改用 1:1、2:3 或 3:2，避免付费后才失败"
        )
    return size


def api_preview(config: WorkflowConfig) -> dict[str, Any]:
    if config.mode != "openai_api":
        raise GateError("只有 task.mode=openai_api 的配置才能进入付费 API 路径")
    prompts = compile_prompts(config)
    with WorkflowStore(config.database_path, create=False) as store:
        store.assert_task(config.task_id, config_hash(config))
        existing = {
            prompt.prompt_id: store.get_output(config.task_id, prompt.prompt_id) is not None
            for prompt in prompts
        }
    return {
        "ok": True,
        "apply": False,
        "external_write": "OpenAI Images API paid requests",
        "warning": "执行会产生外部 API 请求与可能费用；实时价格请以 OpenAI 官方页面为准。",
        "task_id": config.task_id,
        "model": config.api.model,
        "quality": config.api.quality,
        "output_format": config.api.output_format,
        "reference_count": len(config.references),
        "request_count": sum(1 for value in existing.values() if not value),
        "items": [
            {
                "prompt_id": prompt.prompt_id,
                "size": _size(config, prompt),
                "output": str(
                    config.run_dir
                    / "outputs"
                    / (Path(prompt.expected_filename).stem + _extension(config.api.output_format))
                ),
                "skip_existing": existing[prompt.prompt_id],
            }
            for prompt in prompts
        ],
        "apply_gate": f"设置 {_APPROVAL_ENV}={_APPROVAL_VALUE} 并增加 --apply",
    }


def _require_gate() -> str:
    if os.environ.get(_APPROVAL_ENV) != _APPROVAL_VALUE:
        raise GateError(
            f"API 外部写入闸门未满足：先查看 dry-run，再设置 {_APPROVAL_ENV}={_APPROVAL_VALUE}"
        )
    api_key = os.environ.get("OPENAI_API_KEY", "").strip()
    if not api_key:
        raise GateError("缺少 OPENAI_API_KEY；密钥只应通过环境变量提供")
    return api_key


def generate_with_api(config: WorkflowConfig) -> dict[str, Any]:
    preview = api_preview(config)
    api_key = _require_gate()
    try:
        from openai import OpenAI
    except ImportError as exc:
        raise GateError("未安装可选依赖 openai；请安装 requirements-api.txt") from exc

    prompts = compile_prompts(config)
    client = OpenAI(api_key=api_key)
    generated = 0
    reused = 0
    items: list[dict[str, Any]] = []
    with WorkflowStore(config.database_path, create=False) as store:
        store.assert_task(config.task_id, config_hash(config))
        for prompt in prompts:
            existing = store.get_output(config.task_id, prompt.prompt_id)
            if existing:
                reused += 1
                items.append({"prompt_id": prompt.prompt_id, "status": "reused"})
                continue
            destination = config.run_dir / "outputs" / (
                Path(prompt.expected_filename).stem + _extension(config.api.output_format)
            )
            if destination.exists():
                raise ConflictError(
                    f"目标文件已存在但未登记，拒绝发起可能重复计费的请求：{destination}"
                )
            request = {
                "model": config.api.model,
                "prompt": prompt.text,
                "size": _size(config, prompt),
                "quality": config.api.quality,
                "output_format": config.api.output_format,
            }
            try:
                if config.references:
                    with ExitStack() as stack:
                        images = [
                            stack.enter_context(reference.path.open("rb"))
                            for reference in config.references
                        ]
                        response = client.images.edit(image=images, **request)
                else:
                    response = client.images.generate(**request)
            except Exception as exc:
                raise WorkflowError(
                    f"OpenAI Images API 请求失败（{prompt.prompt_id}）；已保留此前成功状态，可重试续跑：{exc}"
                ) from exc
            encoded = response.data[0].b64_json if response.data else None
            if not encoded:
                raise WorkflowError(f"API 未返回 b64_json：{prompt.prompt_id}")
            try:
                image_bytes = base64.b64decode(encoded, validate=True)
            except (ValueError, binascii.Error) as exc:
                raise WorkflowError(f"API 返回的图片编码无效：{prompt.prompt_id}") from exc
            file_hash = hashlib.sha256(image_bytes).hexdigest()
            owner = store.output_hash_owner(config.task_id, file_hash)
            if owner and owner != prompt.prompt_id:
                raise ConflictError(
                    f"API 为 {prompt.prompt_id} 返回了与 {owner} 完全相同的图片"
                )
            destination.parent.mkdir(parents=True, exist_ok=True)
            try:
                with destination.open("xb") as handle:
                    handle.write(image_bytes)
                inspection = inspect_image(
                    destination, prompt.aspect_ratio, config.aspect_ratio_tolerance
                )
            except Exception:
                if destination.exists():
                    destination.unlink()
                raise
            store.record_output(
                task_id=config.task_id,
                prompt_id=prompt.prompt_id,
                file_path=destination,
                file_hash=inspection.file_hash,
                width=inspection.width,
                height=inspection.height,
                image_format=inspection.image_format,
                source="openai-api",
            )
            generated += 1
            items.append(
                {
                    "prompt_id": prompt.prompt_id,
                    "status": "generated",
                    "output": str(destination),
                    "sha256": inspection.file_hash,
                }
            )
        report = store.report(config.task_id)
    preview.update(
        {
            "apply": True,
            "generated": generated,
            "reused": reused,
            "status": report["status"],
            "items": items,
        }
    )
    return preview
