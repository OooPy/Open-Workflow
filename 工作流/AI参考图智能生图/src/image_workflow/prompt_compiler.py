"""Compile a ProductTruthSet into deterministic, auditable image prompts."""

from __future__ import annotations

from dataclasses import dataclass
import hashlib

from .config import Shot, WorkflowConfig


@dataclass(frozen=True)
class PromptSpec:
    sequence: int
    prompt_id: str
    shot_id: str
    variant: int
    aspect_ratio: str
    expected_filename: str
    text: str
    prompt_hash: str


def _bullets(items: tuple[str, ...]) -> str:
    return "\n".join(f"- {item}" for item in items) if items else "- None specified."


def _reference_roles(config: WorkflowConfig) -> str:
    if not config.references:
        return "- No reference images are attached; follow the written product facts exactly."
    return "\n".join(
        f"- Reference image {index}: {reference.role}."
        for index, reference in enumerate(config.references, start=1)
    )


def _english_prompt(config: WorkflowConfig, shot: Shot, variant: int) -> str:
    variant_note = (
        f"Variation {variant} of {shot.count}: keep the requested shot role, but create a "
        "meaningfully distinct pose, placement, or camera variation from the other variants."
        if shot.count > 1
        else "Create one resolved composition for this shot role."
    )
    extra = _bullets(shot.instructions)
    positives = _bullets(config.positive_rules)
    negatives = _bullets(config.negative_rules)
    forbidden = _bullets(config.product.forbidden_changes)
    return f"""Create exactly one production-ready image.

IDENTITY LOCK
Preserve the same product identity across all attached reference images. Treat the written ProductTruthSet as immutable. Do not redesign, simplify, replace, mirror, recolor, or invent product details.

PRODUCT TRUTH SET
- Category: {config.product.category}
- Summary: {config.product.summary}
{_bullets(config.product.immutable_facts)}

REFERENCE RESPONSIBILITIES
{_reference_roles(config)}

SHOT PLAN
- Role: {shot.role}
- Aspect ratio: {shot.aspect_ratio}
- Scene: {shot.scene}
- Composition: {shot.composition}
- Lighting: {shot.lighting}
- Variant instruction: {variant_note}
{extra}

GLOBAL REQUIREMENTS
{positives}

FORBIDDEN CHANGES
{forbidden}
{negatives}

OUTPUT CONTRACT
Return only one final image. No collage, comparison grid, caption, watermark, UI, border, or explanatory text. The product must remain clearly visible and physically plausible."""


def _chinese_prompt(config: WorkflowConfig, shot: Shot, variant: int) -> str:
    variant_note = (
        f"第 {variant}/{shot.count} 个版本：保持该镜头职责，但与同组其他版本在动作、摆放或机位上形成明显差异。"
        if shot.count > 1
        else "为该镜头职责完成一个明确构图。"
    )
    refs = (
        "\n".join(
            f"- 参考图 {index}：{reference.role}。"
            for index, reference in enumerate(config.references, start=1)
        )
        if config.references
        else "- 未附参考图；严格依据文字事实生成。"
    )

    def zh_bullets(items: tuple[str, ...]) -> str:
        return "\n".join(f"- {item}" for item in items) if items else "- 无额外要求。"

    return f"""只生成一张可直接使用的成品图。

身份锁定
所有已附参考图代表同一件产品。ProductTruthSet 是不可变事实，不得重新设计、简化、替换、镜像、改色或臆造产品细节。

产品事实
- 类目：{config.product.category}
- 概述：{config.product.summary}
{zh_bullets(config.product.immutable_facts)}

参考图职责
{refs}

镜头计划
- 职责：{shot.role}
- 画幅：{shot.aspect_ratio}
- 场景：{shot.scene}
- 构图：{shot.composition}
- 光线：{shot.lighting}
- 版本要求：{variant_note}
{zh_bullets(shot.instructions)}

全局要求
{zh_bullets(config.positive_rules)}

禁止变化
{zh_bullets(config.product.forbidden_changes)}
{zh_bullets(config.negative_rules)}

输出合同
只返回一张最终图片。不要拼图、对比网格、文字说明、水印、界面、边框或解释。产品必须清晰可见且符合真实物理结构。"""


def compile_prompts(config: WorkflowConfig) -> tuple[PromptSpec, ...]:
    prompts: list[PromptSpec] = []
    sequence = 0
    for shot in config.shots:
        for variant in range(1, shot.count + 1):
            sequence += 1
            text = (
                _chinese_prompt(config, shot, variant)
                if config.prompt_language == "zh"
                else _english_prompt(config, shot, variant)
            )
            prompt_id = f"{shot.shot_id}-{variant:02d}"
            filename = f"{sequence:03d}_{shot.shot_id}_{variant:02d}.png"
            prompts.append(
                PromptSpec(
                    sequence=sequence,
                    prompt_id=prompt_id,
                    shot_id=shot.shot_id,
                    variant=variant,
                    aspect_ratio=shot.aspect_ratio,
                    expected_filename=filename,
                    text=text,
                    prompt_hash=hashlib.sha256(text.encode("utf-8")).hexdigest(),
                )
            )
    return tuple(prompts)
