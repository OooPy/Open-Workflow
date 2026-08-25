"""Local prepare/import/verify/complete workflow operations."""

from __future__ import annotations

from pathlib import Path
import shutil
from typing import Any

from .config import WorkflowConfig
from .errors import ConflictError, GateError, WorkflowError
from .io_utils import payload_hash, safe_write_json, safe_write_text, sha256_file
from .prompt_compiler import PromptSpec, compile_prompts
from .qc import inspect_image
from .store import WorkflowStore


_IMAGE_SUFFIXES = {".png", ".jpg", ".jpeg", ".webp"}


def config_hash(config: WorkflowConfig) -> str:
    return payload_hash(config.snapshot())


def _manifest(config: WorkflowConfig, prompts: tuple[PromptSpec, ...]) -> dict[str, Any]:
    return {
        "schema_version": 1,
        "task_id": config.task_id,
        "mode": config.mode,
        "config_hash": config_hash(config),
        "reference_order": [
            {
                "index": index,
                "path": reference.portable_path,
                "role": reference.role,
                "sha256": reference.file_hash,
            }
            for index, reference in enumerate(config.references, start=1)
        ],
        "prompts": [
            {
                "sequence": prompt.sequence,
                "prompt_id": prompt.prompt_id,
                "shot_id": prompt.shot_id,
                "variant": prompt.variant,
                "aspect_ratio": prompt.aspect_ratio,
                "prompt_hash": prompt.prompt_hash,
                "prompt_file": f"prompts/{Path(prompt.expected_filename).stem}.txt",
                "expected_output": f"inbox/{prompt.expected_filename}",
            }
            for prompt in prompts
        ],
    }


def _manual_guide(config: WorkflowConfig, prompts: tuple[PromptSpec, ...]) -> str:
    references = "\n".join(
        f"{index}. `{reference.portable_path}` — {reference.role}"
        for index, reference in enumerate(config.references, start=1)
    ) or "无参考图：本任务按文字 ProductTruthSet 生成。"
    outputs = "\n".join(
        f"- `{prompt.expected_filename}` ← Prompt `{prompt.prompt_id}`"
        for prompt in prompts
    )
    return f"""# ChatGPT 官网人工执行清单

任务：`{config.task_id}`

本清单只用于人工操作，不包含浏览器自动发送、自动下载或登录态读取。

## 1. 上传参考图

按以下顺序手动上传，不要更换职责：

{references}

## 2. 逐条生成

打开 `prompts/`，按编号一次粘贴一条 Prompt。每条只生成并选择一张结果。

## 3. 保存并精确命名

把选中的图片保存到 `inbox/`，名称必须对应：

{outputs}

允许扩展名为 `.png`、`.jpg`、`.jpeg` 或 `.webp`；主文件名不能改变。

## 4. 导入前预览

```bash
python scripts/ai_image_workflow.py import-outputs --config YOUR_CONFIG.yaml
```

确认映射、数量、哈希和尺寸后，再显式增加 `--apply`。本地导入不会上传文件。

## 5. 人工语义验收

机械 QC 只能检查文件、哈希、尺寸和画幅。请人工确认产品身份、细节、左右/文字方向、物理合理性和可用性，再运行 `complete`。
"""


def prepare(config: WorkflowConfig) -> dict[str, Any]:
    prompts = compile_prompts(config)
    config_digest = config_hash(config)
    run_dir = config.run_dir
    registration = {
        "task_id": config.task_id,
        "config_hash": config_digest,
        "config_snapshot": config.snapshot(),
        "run_dir": run_dir,
        "prompts": prompts,
    }
    if config.database_path.is_file():
        with WorkflowStore(config.database_path, create=False) as store:
            if store.has_task(config.task_id):
                store.register_task(**registration)
    prompt_dir = run_dir / "prompts"
    inbox_dir = run_dir / "inbox"
    output_dir = run_dir / "outputs"
    prompt_dir.mkdir(parents=True, exist_ok=True)
    inbox_dir.mkdir(parents=True, exist_ok=True)
    output_dir.mkdir(parents=True, exist_ok=True)

    safe_write_json(run_dir / "manifest.json", _manifest(config, prompts))
    safe_write_text(run_dir / "manual-web-checklist.md", _manual_guide(config, prompts))
    safe_write_text(
        inbox_dir / "README.md",
        "把人工保存的图片放在这里，主文件名必须与 manifest.json 的 expected_output 一致。\n",
    )
    for prompt in prompts:
        prompt_name = f"{Path(prompt.expected_filename).stem}.txt"
        safe_write_text(prompt_dir / prompt_name, prompt.text + "\n")

    with WorkflowStore(config.database_path) as store:
        created = store.register_task(**registration)
        status = store.report(config.task_id)
    return {
        "ok": True,
        "created": created,
        "task_id": config.task_id,
        "mode": config.mode,
        "prompt_count": len(prompts),
        "config_hash": config_digest,
        "run_dir": str(run_dir),
        "status": status["status"],
    }


def _discover_source(source_dir: Path, prompt: PromptSpec) -> Path | None:
    stem = Path(prompt.expected_filename).stem
    candidates = sorted(
        path
        for path in source_dir.glob(f"{stem}.*")
        if path.is_file() and path.suffix.lower() in _IMAGE_SUFFIXES
    )
    if len(candidates) > 1:
        names = ", ".join(path.name for path in candidates)
        raise ConflictError(f"{prompt.prompt_id} 找到多个候选输出：{names}")
    return candidates[0] if candidates else None


def import_outputs(
    config: WorkflowConfig,
    *,
    apply: bool,
    source_dir: Path | None = None,
) -> dict[str, Any]:
    prompts = compile_prompts(config)
    source_dir = (source_dir or (config.run_dir / "inbox")).expanduser().resolve()
    if not source_dir.is_dir():
        raise GateError(f"输出收件箱不存在：{source_dir}")

    prepared: list[dict[str, Any]] = []
    missing: list[str] = []
    incoming_hashes: dict[str, str] = {}
    for prompt in prompts:
        source = _discover_source(source_dir, prompt)
        if source is None:
            missing.append(prompt.expected_filename)
            continue
        inspection = inspect_image(
            source, prompt.aspect_ratio, config.aspect_ratio_tolerance
        )
        other = incoming_hashes.get(inspection.file_hash)
        if other and other != prompt.prompt_id:
            raise ConflictError(
                f"{prompt.prompt_id} 与 {other} 使用了完全相同的图片，拒绝批量导入"
            )
        incoming_hashes[inspection.file_hash] = prompt.prompt_id
        destination = config.run_dir / "outputs" / (
            Path(prompt.expected_filename).stem + source.suffix.lower()
        )
        prepared.append(
            {
                "prompt": prompt,
                "source": source,
                "destination": destination,
                "inspection": inspection,
            }
        )

    with WorkflowStore(config.database_path, create=False) as store:
        store.assert_task(config.task_id, config_hash(config))
        for item in prepared:
            prompt = item["prompt"]
            inspection = item["inspection"]
            destination = item["destination"]
            existing = store.get_output(config.task_id, prompt.prompt_id)
            if existing and existing["file_hash"] != inspection.file_hash:
                raise ConflictError(f"{prompt.prompt_id} 已登记不同图片，拒绝覆盖")
            owner = store.output_hash_owner(config.task_id, inspection.file_hash)
            if owner and owner != prompt.prompt_id:
                raise ConflictError(
                    f"{prompt.prompt_id} 的图片已属于 {owner}，拒绝重复登记"
                )
            if destination.exists() and sha256_file(destination) != inspection.file_hash:
                raise ConflictError(f"目标文件已存在且内容不同，拒绝覆盖：{destination}")

        if apply and missing:
            raise GateError(
                f"缺少 {len(missing)} 张输出，未执行任何复制：{', '.join(missing)}"
            )

        imported = 0
        reused = 0
        if apply:
            for item in prepared:
                prompt = item["prompt"]
                source = item["source"]
                destination = item["destination"]
                inspection = item["inspection"]
                existing = store.get_output(config.task_id, prompt.prompt_id)
                if existing:
                    reused += 1
                    continue
                destination.parent.mkdir(parents=True, exist_ok=True)
                if not destination.exists():
                    shutil.copy2(source, destination)
                destination_inspection = inspect_image(
                    destination, prompt.aspect_ratio, config.aspect_ratio_tolerance
                )
                store.record_output(
                    task_id=config.task_id,
                    prompt_id=prompt.prompt_id,
                    file_path=destination,
                    file_hash=destination_inspection.file_hash,
                    width=destination_inspection.width,
                    height=destination_inspection.height,
                    image_format=destination_inspection.image_format,
                    source="manual-web",
                )
                imported += 1
        status = store.report(config.task_id)

    return {
        "ok": not missing,
        "apply": apply,
        "task_id": config.task_id,
        "source_dir": str(source_dir),
        "ready_count": len(prepared),
        "missing": missing,
        "imported": imported,
        "reused": reused,
        "status": status["status"],
        "mapping": [
            {
                "prompt_id": item["prompt"].prompt_id,
                "source": str(item["source"]),
                "destination": str(item["destination"]),
                "sha256": item["inspection"].file_hash,
                "dimensions": [
                    item["inspection"].width,
                    item["inspection"].height,
                ],
            }
            for item in prepared
        ],
    }


def verify(config: WorkflowConfig) -> dict[str, Any]:
    with WorkflowStore(config.database_path, create=False) as store:
        store.assert_task(config.task_id, config_hash(config))
        report = store.report(config.task_id)
    issues: list[str] = []
    verified = 0
    for item in report["items"]:
        if not item["file_path"]:
            issues.append(f"{item['prompt_id']}: 尚未登记输出")
            continue
        path = Path(item["file_path"])
        try:
            inspection = inspect_image(
                path, item["aspect_ratio"], config.aspect_ratio_tolerance
            )
        except WorkflowError as exc:
            issues.append(f"{item['prompt_id']}: {exc}")
            continue
        if inspection.file_hash != item["file_hash"]:
            issues.append(f"{item['prompt_id']}: 文件哈希与登记值不一致")
            continue
        verified += 1
    return {
        "ok": not issues and verified == report["prompt_count"],
        "task_id": config.task_id,
        "status": report["status"],
        "prompt_count": report["prompt_count"],
        "verified_count": verified,
        "issues": issues,
    }


def complete(config: WorkflowConfig, *, confirmed_by: str, evidence: str) -> dict[str, Any]:
    confirmed_by = confirmed_by.strip()
    evidence = evidence.strip()
    if not confirmed_by or not evidence:
        raise GateError("complete 必须提供 --confirmed-by 和 --evidence")
    verification = verify(config)
    if not verification["ok"]:
        raise GateError("机械校验尚未通过，不能完成人工验收")
    with WorkflowStore(config.database_path, create=False) as store:
        store.complete(config.task_id, confirmed_by=confirmed_by, evidence=evidence)
        report = store.report(config.task_id)
    return {
        "ok": True,
        "task_id": config.task_id,
        "status": report["status"],
        "confirmed_by": confirmed_by,
        "review_evidence": evidence,
    }


def status(config: WorkflowConfig) -> dict[str, Any]:
    with WorkflowStore(config.database_path, create=False) as store:
        store.assert_task(config.task_id, config_hash(config))
        return store.report(config.task_id)
