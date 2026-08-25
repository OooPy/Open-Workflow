#!/usr/bin/env python3
"""Command-line entry point for the reference-image workflow."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys
from typing import Any


PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT / "src"))

from image_workflow.config import load_config  # noqa: E402
from image_workflow.errors import WorkflowError  # noqa: E402
from image_workflow.openai_api import api_preview, generate_with_api  # noqa: E402
from image_workflow.prompt_compiler import compile_prompts  # noqa: E402
from image_workflow.workflow import (  # noqa: E402
    complete,
    import_outputs,
    prepare,
    status,
    verify,
)


def _print(value: Any) -> None:
    print(json.dumps(value, ensure_ascii=False, indent=2))


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="ai-image-workflow",
        description=(
            "把 ProductTruthSet 编译为可审计 Prompt 队列，并以人工官网或官方 API 模式安全生图。"
        ),
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    def add_config(command: argparse.ArgumentParser) -> None:
        command.add_argument(
            "--config", required=True, type=Path, help="YAML 配置文件路径"
        )

    validate_parser = subparsers.add_parser("validate", help="只读校验配置与 Prompt 数量")
    add_config(validate_parser)

    prepare_parser = subparsers.add_parser("prepare", help="生成本地 Prompt 包并登记任务快照")
    add_config(prepare_parser)

    status_parser = subparsers.add_parser("status", help="读取任务状态与逐图登记结果")
    add_config(status_parser)

    import_parser = subparsers.add_parser(
        "import-outputs", help="预览或导入人工从 ChatGPT 官网保存的图片"
    )
    add_config(import_parser)
    import_parser.add_argument(
        "--source-dir", type=Path, help="图片来源目录；默认使用任务的 inbox/"
    )
    import_parser.add_argument(
        "--apply", action="store_true", help="确认预览后执行本地非覆盖复制与登记"
    )

    verify_parser = subparsers.add_parser("verify", help="回读文件并校验哈希、格式、尺寸和画幅")
    add_config(verify_parser)

    complete_parser = subparsers.add_parser(
        "complete", help="人工语义验收后把任务标记为 COMPLETED"
    )
    add_config(complete_parser)
    complete_parser.add_argument(
        "--confirmed-by",
        required=True,
        help="验收角色标识，例如 human-reviewer；不建议写真实姓名",
    )
    complete_parser.add_argument(
        "--evidence", required=True, help="简短验收证据，例如 visual-review-passed"
    )

    api_parser = subparsers.add_parser(
        "generate-api", help="预览或执行 OpenAI 官方 Images API 请求"
    )
    add_config(api_parser)
    api_parser.add_argument(
        "--apply", action="store_true", help="在环境变量双闸满足后执行外部付费请求"
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    try:
        config = load_config(args.config)
        if args.command == "validate":
            prompts = compile_prompts(config)
            _print(
                {
                    "ok": True,
                    "task_id": config.task_id,
                    "mode": config.mode,
                    "reference_count": len(config.references),
                    "shot_count": len(config.shots),
                    "prompt_count": len(prompts),
                    "output_root": str(config.output_root),
                }
            )
            return 0
        if args.command == "prepare":
            _print(prepare(config))
            return 0
        if args.command == "status":
            _print(status(config))
            return 0
        if args.command == "import-outputs":
            result = import_outputs(
                config,
                apply=args.apply,
                source_dir=args.source_dir,
            )
            _print(result)
            return 0 if result["ok"] else 1
        if args.command == "verify":
            result = verify(config)
            _print(result)
            return 0 if result["ok"] else 1
        if args.command == "complete":
            _print(
                complete(
                    config,
                    confirmed_by=args.confirmed_by,
                    evidence=args.evidence,
                )
            )
            return 0
        if args.command == "generate-api":
            _print(generate_with_api(config) if args.apply else api_preview(config))
            return 0
    except WorkflowError as exc:
        print(
            json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False, indent=2),
            file=sys.stderr,
        )
        return 2
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
