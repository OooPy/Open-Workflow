"""lark-cli 子进程封装（纯能力，零业务依赖）。

封装飞书 ``lark-cli``（``@larksuite/cli``）命令行工具的调用：
命令构建、子进程执行、JSON 解析、重试、profile 解析。

lark-cli 是 Node.js 工具，需先 ``npm install -g @larksuite/cli`` 并用
``lark-cli login`` 完成 user 态授权（见 docs/飞书环境准备.md）。

本模块不含 CLI argparse 入口（由各 workflow 的业务脚本自行组织），
也不含外部写审批（由调用方按需注入闸口）。
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import time
from pathlib import Path
from typing import Any

# 仓库根：packages/feishu_sync_engine/lark_cli.py → parents[1] = Open Workflow 根
ROOT = Path(__file__).resolve().parents[1]
# lark-cli profile 名：开源版默认 "default"，可用环境变量覆盖
DEFAULT_PROFILE = os.environ.get("OPEN_WORKFLOW_FEISHU_PROFILE", "default")
TOOL_ENV = "OPEN_WORKFLOW_FEISHU_TOOL"
WRITE_CONFIRM = "WRITE_FEISHU"
SEND_CONFIRM = "SEND_FEISHU"
BASE_RECORD_BATCH_MAX = 200
DEFAULT_API_RETRIES = 3


def default_tool_path() -> Path:
    return Path(__file__).resolve()


def resolve_feishu_tool_path() -> Path:
    raw = os.environ.get(TOOL_ENV, "").strip()
    if not raw:
        return default_tool_path()
    path = Path(raw).expanduser()
    if not path.is_absolute():
        path = ROOT / path
    return path.resolve()


def resolve_lark_cli() -> str:
    configured = os.environ.get("LARK_CLI", "").strip()
    candidates = [configured, shutil.which("lark-cli"), shutil.which("lark-cli.cmd")]
    for item in candidates:
        if not item:
            continue
        found = shutil.which(item)
        if found:
            return found
        path = Path(item).expanduser()
        if path.exists():
            return str(path)
    raise SystemExit("lark-cli not found. Install with: npm install -g @larksuite/cli")


def _with_profile(args: list[str], profile: str | None = None) -> list[str]:
    selected_profile = profile if profile is not None else DEFAULT_PROFILE
    if not selected_profile or "--profile" in args:
        return args
    return ["--profile", selected_profile, *args]


def _build_command(args: list[str], *, profile: str | None = None) -> list[str]:
    executable = resolve_lark_cli()
    lark_args = _with_profile(args, profile=profile)
    if executable.lower().endswith(".ps1"):
        return [
            "powershell.exe",
            "-NoProfile",
            "-ExecutionPolicy",
            "Bypass",
            "-File",
            executable,
            *lark_args,
        ]
    return [executable, *lark_args]


def run_lark(
    args: list[str], *, timeout: int = 60, profile: str | None = None, preflight: bool = True
) -> int:
    if preflight:
        _preflight_lark_auth(profile=profile)
    command = _build_command(args, profile=profile)
    completed = subprocess.run(
        command,
        cwd=str(ROOT),
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=timeout,
    )
    return completed.returncode


def run_lark_capture(
    args: list[str], *, timeout: int = 60, profile: str | None = None
) -> subprocess.CompletedProcess[str]:
    command = _build_command(args, profile=profile)
    return subprocess.run(
        command,
        cwd=str(ROOT),
        check=False,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=timeout,
    )


def parse_json_output(text: str) -> dict[str, Any]:
    start = text.find("{")
    end = text.rfind("}")
    if start < 0 or end < start:
        raise RuntimeError(f"lark-cli 未返回 JSON: {text[:300]}")
    return json.loads(text[start : end + 1])


def _parse_json_output_or_none(text: str) -> dict[str, Any] | None:
    try:
        return parse_json_output(text)
    except Exception:
        return None


def _should_retry_lark_payload(payload: dict[str, Any] | None) -> bool:
    if not isinstance(payload, dict):
        return False
    error = payload.get("error")
    if not isinstance(error, dict):
        return False
    return str(error.get("code") or "") == "5000"


# token 过期/失效错误码：触发清缓存 + 重试（auth_guard 兜底降级层）。
# 99991661=invalid access token, 99991663=access token expired,
# 99991664=user access token expired, 99991671=scope unauthorized
_TOKEN_EXPIRED_CODES = {"99991661", "99991663", "99991664", "99991671"}


def _is_token_expired_error(payload: dict[str, Any] | None) -> bool:
    """判断 payload 是否为 token 过期/失效错误（触发 auth_guard 兜底刷新重试）。"""
    if not isinstance(payload, dict):
        return False
    error = payload.get("error")
    if not isinstance(error, dict):
        return False
    return str(error.get("code") or "") in _TOKEN_EXPIRED_CODES


def _preflight_lark_auth(profile: str | None = None) -> None:
    """调用前预检 lark-cli user 鉴权（函数内延迟 import auth_guard 避免循环依赖）。

    受 ``OPEN_WORKFLOW_FEISHU_AUTH_PREFLIGHT=0`` 环境变量控制可关闭。
    预检失败（AuthExpiredError）会透传给调用方，不在低层吞错。
    """
    if os.environ.get("OPEN_WORKFLOW_FEISHU_AUTH_PREFLIGHT", "1").strip() == "0":
        return
    # 延迟 import：auth_guard.run_lark_capture 反向依赖本模块，函数内 import 打破循环
    from .auth_guard import ensure_lark_auth_ready

    ensure_lark_auth_ready(profile=profile)


def run_lark_json(
    args: list[str], *, timeout: int = 60, profile: str | None = None, preflight: bool = True
) -> dict[str, Any]:
    if preflight:
        _preflight_lark_auth(profile=profile)
    last_output = ""
    last_code = 0
    for attempt in range(DEFAULT_API_RETRIES):
        completed = run_lark_capture(args, timeout=timeout, profile=profile)
        output = f"{completed.stdout or ''}\n{completed.stderr or ''}".strip()
        payload = _parse_json_output_or_none(output) if output else None
        if completed.returncode == 0 and payload is not None:
            if _should_retry_lark_payload(payload) and attempt < DEFAULT_API_RETRIES - 1:
                time.sleep(attempt + 1)
                continue
            return payload
        # 兜底：token 过期错误 → 清缓存 + 重试（auth_guard 预检漏判时的降级层）
        if _is_token_expired_error(payload) and attempt < DEFAULT_API_RETRIES - 1:
            from .auth_guard import _clear_cache, _trigger_lark_token_refresh

            _clear_cache("lark")
            _trigger_lark_token_refresh(profile=profile)
            time.sleep(attempt + 1)
            continue
        if (
            completed.returncode != 0
            and _should_retry_lark_payload(payload)
            and attempt < DEFAULT_API_RETRIES - 1
        ):
            time.sleep(attempt + 1)
            continue
        last_output = output
        last_code = completed.returncode
        break
    raise RuntimeError(f"lark-cli 调用失败 code={last_code}: {last_output[:500]}")


def run_lark_json_safe(
    args: list[str], *, timeout: int = 60, profile: str | None = None, preflight: bool = True
) -> dict[str, Any]:
    if preflight:
        try:
            _preflight_lark_auth(profile=profile)
        except Exception:
            pass  # safe 变体不因预检抛错阻断，让真实调用暴露问题
    last_output = ""
    for attempt in range(DEFAULT_API_RETRIES):
        try:
            completed = run_lark_capture(args, timeout=timeout, profile=profile)
        except subprocess.TimeoutExpired:
            return {"ok": False, "error": {"message": f"lark-cli subprocess timeout ({timeout}s)"}}
        output = f"{completed.stdout or ''}\n{completed.stderr or ''}".strip()
        last_output = output
        if not output:
            return {"ok": False, "raw": output}
        payload = _parse_json_output_or_none(output)
        if payload is None:
            return {"ok": False, "raw": output}
        # 兜底：token 过期错误 → 清缓存 + 重试
        if _is_token_expired_error(payload) and attempt < DEFAULT_API_RETRIES - 1:
            from .auth_guard import _clear_cache, _trigger_lark_token_refresh

            _clear_cache("lark")
            _trigger_lark_token_refresh(profile=profile)
            time.sleep(attempt + 1)
            continue
        if _should_retry_lark_payload(payload) and attempt < DEFAULT_API_RETRIES - 1:
            time.sleep(attempt + 1)
            continue
        return payload
    return {"ok": False, "raw": last_output}


# 含中文的 --data 直传会被 Windows cmd.exe GBK 编码破坏(returncode 255)。
# lark-cli 的 --data 支持 @file 语法,但要求文件路径是 cwd(ROOT)下的相对路径。
# 详见 task: 飞书 docx 写块能力(2026-07-10 实测确认)。
_DATA_FILE_RELPATH = "_tmp_lark_data.json"


def _has_non_ascii(s: str) -> bool:
    """检测字符串是否含非 ASCII 字符(中文等)。"""
    return any(ord(c) > 127 for c in s)


def _run_lark_with_data_file(
    args: list[str],
    body_str: str,
    *,
    timeout: int = 60,
    profile: str | None = None,
) -> dict[str, Any]:
    """含中文时走 @file:写临时 JSON 到 ROOT 下相对路径,调完即删。

    lark-cli 的 --data @file 要求文件路径是 cwd(=ROOT)下的相对路径,
    绝对路径会被安全校验拒绝。预检由调用方(run_lark_api_json 顶层)负责，
    本函数透传 preflight=False 避免重复预检。
    """
    abs_path = ROOT / _DATA_FILE_RELPATH
    abs_path.write_text(body_str, encoding="utf-8")
    args = [*args, "--data", f"@{_DATA_FILE_RELPATH}"]
    try:
        return run_lark_json(args, timeout=timeout, profile=profile, preflight=False)
    finally:
        abs_path.unlink(missing_ok=True)


def run_lark_api_json(
    method: str,
    path: str,
    *,
    params: dict[str, Any] | None = None,
    data: dict[str, Any] | None = None,
    as_identity: str = "user",
    timeout: int = 60,
    profile: str | None = None,
    preflight: bool = True,
) -> dict[str, Any]:
    if preflight:
        _preflight_lark_auth(profile=profile)
    args = ["api", method.upper(), path, "--as", as_identity, "--format", "json"]
    if params:
        params_str = json.dumps(params, ensure_ascii=False)
        if _has_non_ascii(params_str):
            # query 参数含中文极罕见;若遇到需手动处理(走 data @file 或 URL encode)
            raise RuntimeError("lark-cli --params 不支持非 ASCII,请改用 data 或 URL encode")
        args.extend(["--params", params_str])
    if data:
        body_str = json.dumps(data, ensure_ascii=False)
        if _has_non_ascii(body_str):
            # 含中文:走 @file 绕 cmd.exe GBK 编码坑(实测确认)
            return _run_lark_with_data_file(args, body_str, timeout=timeout, profile=profile)
        args.extend(["--data", body_str])
    return run_lark_json(args, timeout=timeout, profile=profile, preflight=False)


def load_json_arg(value: str | None, file_path: str | None) -> str | None:
    if value and file_path:
        raise SystemExit("Use either --json or --json-file, not both.")
    if file_path:
        path = Path(file_path).expanduser()
        if not path.is_absolute():
            path = ROOT / path
        data = json.loads(path.read_text(encoding="utf-8"))
        return json.dumps(data, ensure_ascii=False)
    if value:
        json.loads(value)
        return value
    return None


def enforce_base_batch_payload_limit(payload: str) -> None:
    data = json.loads(payload)
    candidates = [
        data.get("rows"),
        data.get("records"),
        data.get("record_id_list"),
    ]
    for value in candidates:
        if isinstance(value, list) and len(value) > BASE_RECORD_BATCH_MAX:
            raise SystemExit(
                "Base 批量写入单次最多 "
                f"{BASE_RECORD_BATCH_MAX} 条；当前 {len(value)} 条，请先分批。"
            )
