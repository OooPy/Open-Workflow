"""Portable YAML configuration and ProductTruthSet validation."""

from __future__ import annotations

from dataclasses import dataclass
import hashlib
from pathlib import Path
import re
from typing import Any

import yaml

from .errors import ConfigError


_SAFE_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{1,79}$")
_ALLOWED_IMAGE_SUFFIXES = {".png", ".jpg", ".jpeg", ".webp"}


@dataclass(frozen=True)
class ProductTruthSet:
    category: str
    summary: str
    immutable_facts: tuple[str, ...]
    forbidden_changes: tuple[str, ...]


@dataclass(frozen=True)
class ReferenceImage:
    path: Path
    portable_path: str
    role: str
    file_hash: str | None


@dataclass(frozen=True)
class Shot:
    shot_id: str
    role: str
    count: int
    aspect_ratio: str
    scene: str
    composition: str
    lighting: str
    instructions: tuple[str, ...]


@dataclass(frozen=True)
class ApiSettings:
    model: str
    quality: str
    output_format: str
    size_by_aspect_ratio: dict[str, str]


@dataclass(frozen=True)
class WorkflowConfig:
    source_path: Path
    task_id: str
    mode: str
    output_root: Path
    prompt_language: str
    product: ProductTruthSet
    references: tuple[ReferenceImage, ...]
    require_identity_references: bool
    shots: tuple[Shot, ...]
    positive_rules: tuple[str, ...]
    negative_rules: tuple[str, ...]
    aspect_ratio_tolerance: float
    api: ApiSettings

    @property
    def run_dir(self) -> Path:
        return self.output_root / self.task_id

    @property
    def database_path(self) -> Path:
        return self.output_root / "workflow.sqlite"

    def snapshot(self) -> dict[str, Any]:
        """Return a stable, portable payload suitable for hashing and manifests."""
        return {
            "version": 1,
            "task": {
                "id": self.task_id,
                "mode": self.mode,
                "prompt_language": self.prompt_language,
            },
            "product": {
                "category": self.product.category,
                "summary": self.product.summary,
                "immutable_facts": list(self.product.immutable_facts),
                "forbidden_changes": list(self.product.forbidden_changes),
            },
            "references": {
                "require_identity": self.require_identity_references,
                "identity": [
                    {
                        "path": reference.portable_path,
                        "role": reference.role,
                        "sha256": reference.file_hash,
                    }
                    for reference in self.references
                ],
            },
            "shots": [
                {
                    "id": shot.shot_id,
                    "role": shot.role,
                    "count": shot.count,
                    "aspect_ratio": shot.aspect_ratio,
                    "scene": shot.scene,
                    "composition": shot.composition,
                    "lighting": shot.lighting,
                    "instructions": list(shot.instructions),
                }
                for shot in self.shots
            ],
            "prompt_rules": {
                "positive": list(self.positive_rules),
                "negative": list(self.negative_rules),
            },
            "qc": {"aspect_ratio_tolerance": self.aspect_ratio_tolerance},
            "api": {
                "model": self.api.model,
                "quality": self.api.quality,
                "output_format": self.api.output_format,
                "size_by_aspect_ratio": self.api.size_by_aspect_ratio,
            },
        }


def _mapping(value: Any, label: str) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise ConfigError(f"{label} 必须是 YAML mapping")
    return value


def _text(value: Any, label: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ConfigError(f"{label} 必须是非空文本")
    return value.strip()


def _text_list(value: Any, label: str, *, allow_empty: bool = True) -> tuple[str, ...]:
    if value is None and allow_empty:
        return ()
    if not isinstance(value, list):
        raise ConfigError(f"{label} 必须是文本列表")
    result = tuple(_text(item, f"{label}[]") for item in value)
    if not allow_empty and not result:
        raise ConfigError(f"{label} 不能为空")
    return result


def _portable_path(base: Path, value: Any, label: str) -> tuple[Path, str]:
    raw = _text(value, label)
    candidate = Path(raw)
    if candidate.is_absolute() or ".." in candidate.parts:
        raise ConfigError(f"{label} 必须是配置文件目录内的相对路径，不能包含 '..'")
    resolved_base = base.resolve()
    resolved = (resolved_base / candidate).resolve()
    if not resolved.is_relative_to(resolved_base):
        raise ConfigError(f"{label} 解析后越出配置文件目录")
    return resolved, candidate.as_posix()


def _safe_id(value: Any, label: str) -> str:
    identifier = _text(value, label)
    if not _SAFE_ID.fullmatch(identifier):
        raise ConfigError(
            f"{label} 仅允许 2-80 位 ASCII 字母、数字、点、下划线和连字符"
        )
    return identifier


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def load_config(path: str | Path, *, check_reference_files: bool = True) -> WorkflowConfig:
    source_path = Path(path).expanduser().resolve()
    if not source_path.is_file():
        raise ConfigError(f"配置文件不存在：{source_path}")
    try:
        raw = yaml.safe_load(source_path.read_text(encoding="utf-8"))
    except yaml.YAMLError as exc:
        raise ConfigError(f"YAML 解析失败：{exc}") from exc
    root = _mapping(raw, "root")
    if root.get("version") != 1:
        raise ConfigError("version 当前必须为 1")

    task = _mapping(root.get("task"), "task")
    task_id = _safe_id(task.get("id"), "task.id")
    mode = _text(task.get("mode", "manual_web"), "task.mode")
    if mode not in {"manual_web", "openai_api"}:
        raise ConfigError("task.mode 只能是 manual_web 或 openai_api")
    prompt_language = _text(task.get("prompt_language", "en"), "task.prompt_language")
    if prompt_language not in {"en", "zh"}:
        raise ConfigError("task.prompt_language 只能是 en 或 zh")
    output_root, _ = _portable_path(
        source_path.parent, task.get("output_root", "runs"), "task.output_root"
    )

    product_raw = _mapping(root.get("product"), "product")
    product = ProductTruthSet(
        category=_text(product_raw.get("category"), "product.category"),
        summary=_text(product_raw.get("summary"), "product.summary"),
        immutable_facts=_text_list(
            product_raw.get("immutable_facts"),
            "product.immutable_facts",
            allow_empty=False,
        ),
        forbidden_changes=_text_list(
            product_raw.get("forbidden_changes", []), "product.forbidden_changes"
        ),
    )

    references_raw = _mapping(root.get("references", {}), "references")
    require_identity = bool(references_raw.get("require_identity", True))
    identity_raw = references_raw.get("identity", [])
    if not isinstance(identity_raw, list):
        raise ConfigError("references.identity 必须是列表")
    references: list[ReferenceImage] = []
    for index, item in enumerate(identity_raw, start=1):
        entry = _mapping(item, f"references.identity[{index}]")
        resolved, portable = _portable_path(
            source_path.parent,
            entry.get("path"),
            f"references.identity[{index}].path",
        )
        if resolved.suffix.lower() not in _ALLOWED_IMAGE_SUFFIXES:
            raise ConfigError(
                f"参考图仅支持 PNG/JPEG/WebP：{portable}"
            )
        if check_reference_files and not resolved.is_file():
            raise ConfigError(f"参考图不存在：{portable}")
        references.append(
            ReferenceImage(
                path=resolved,
                portable_path=portable,
                role=_text(entry.get("role"), f"references.identity[{index}].role"),
                file_hash=_sha256(resolved) if resolved.is_file() else None,
            )
        )
    if require_identity and not references:
        raise ConfigError("references.require_identity=true 时至少需要 1 张身份参考图")

    shots_raw = root.get("shots")
    if not isinstance(shots_raw, list) or not shots_raw:
        raise ConfigError("shots 必须是非空列表")
    shots: list[Shot] = []
    seen_shots: set[str] = set()
    total_outputs = 0
    for index, item in enumerate(shots_raw, start=1):
        entry = _mapping(item, f"shots[{index}]")
        shot_id = _safe_id(entry.get("id"), f"shots[{index}].id")
        if shot_id in seen_shots:
            raise ConfigError(f"shots.id 重复：{shot_id}")
        seen_shots.add(shot_id)
        count = entry.get("count", 1)
        if not isinstance(count, int) or isinstance(count, bool) or not 1 <= count <= 20:
            raise ConfigError(f"shots[{index}].count 必须是 1-20 的整数")
        total_outputs += count
        shots.append(
            Shot(
                shot_id=shot_id,
                role=_text(entry.get("role"), f"shots[{index}].role"),
                count=count,
                aspect_ratio=_text(
                    entry.get("aspect_ratio", "1:1"), f"shots[{index}].aspect_ratio"
                ),
                scene=_text(entry.get("scene"), f"shots[{index}].scene"),
                composition=_text(
                    entry.get("composition"), f"shots[{index}].composition"
                ),
                lighting=_text(entry.get("lighting"), f"shots[{index}].lighting"),
                instructions=_text_list(
                    entry.get("instructions", []), f"shots[{index}].instructions"
                ),
            )
        )
    if total_outputs > 100:
        raise ConfigError("单个任务最多生成 100 张图")

    rules = _mapping(root.get("prompt_rules", {}), "prompt_rules")
    qc = _mapping(root.get("qc", {}), "qc")
    tolerance = qc.get("aspect_ratio_tolerance", 0.08)
    if not isinstance(tolerance, (int, float)) or isinstance(tolerance, bool):
        raise ConfigError("qc.aspect_ratio_tolerance 必须是数字")
    tolerance = float(tolerance)
    if not 0 <= tolerance <= 0.5:
        raise ConfigError("qc.aspect_ratio_tolerance 必须介于 0 和 0.5")

    api_raw = _mapping(root.get("api", {}), "api")
    output_format = _text(api_raw.get("output_format", "png"), "api.output_format")
    if output_format not in {"png", "jpeg", "webp"}:
        raise ConfigError("api.output_format 只能是 png、jpeg 或 webp")
    sizes_raw = _mapping(
        api_raw.get(
            "size_by_aspect_ratio",
            {
                "1:1": "1024x1024",
                "2:3": "1024x1536",
                "3:2": "1536x1024",
                "4:5": "1024x1536",
                "5:4": "1536x1024",
            },
        ),
        "api.size_by_aspect_ratio",
    )
    sizes = {
        _text(key, "api.size_by_aspect_ratio key"): _text(
            value, f"api.size_by_aspect_ratio.{key}"
        )
        for key, value in sizes_raw.items()
    }
    api = ApiSettings(
        model=_text(api_raw.get("model", "gpt-image-2"), "api.model"),
        quality=_text(api_raw.get("quality", "high"), "api.quality"),
        output_format=output_format,
        size_by_aspect_ratio=sizes,
    )
    if api.quality not in {"auto", "low", "medium", "high"}:
        raise ConfigError("api.quality 只能是 auto、low、medium 或 high")
    unsupported_sizes = sorted(
        value
        for value in api.size_by_aspect_ratio.values()
        if value not in {"1024x1024", "1024x1536", "1536x1024"}
    )
    if unsupported_sizes:
        raise ConfigError(
            "api.size_by_aspect_ratio 含不支持的尺寸：" + ", ".join(unsupported_sizes)
        )

    return WorkflowConfig(
        source_path=source_path,
        task_id=task_id,
        mode=mode,
        output_root=output_root,
        prompt_language=prompt_language,
        product=product,
        references=tuple(references),
        require_identity_references=require_identity,
        shots=tuple(shots),
        positive_rules=_text_list(rules.get("positive", []), "prompt_rules.positive"),
        negative_rules=_text_list(rules.get("negative", []), "prompt_rules.negative"),
        aspect_ratio_tolerance=tolerance,
        api=api,
    )
