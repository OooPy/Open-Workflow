"""飞书双栈鉴权统一预检闸口（纯能力，零业务依赖）。

两个独立主入口 + 一个便利别名：
- :func:`ensure_lark_auth_ready` —— lark-cli（``@larksuite/cli``）user 态预检
- :func:`ensure_feishu_tool_auth_ready` —— feishu-tool（feishu-mcp）user 态预检
- :func:`ensure_feishu_auth_ready` —— 便利别名，返回两栈分别状态（非单一 bool）

核心机制（spike 实证，见 ``docs/governance/feishu-openapi.md#鉴权预检规范``）：
- lark-cli 无 ``auth refresh`` 子命令；access_token 距过期 ≤300s 且 refresh_token
  有效时，SDK 在 API 调用时自动用 refresh_token 刷新（**无浏览器**）。
  ``needs_refresh`` 时调一次轻量 API ``/open-apis/authen/v1/user_info`` 即触发刷新。
- feishu-tool 的 ``canRefresh:true`` 表示 SDK 调业务工具时自动刷新，预检无需额外调用；
  ``canRefresh:false`` 且 ``isValid:false`` 时需弹浏览器重新授权
  （飞书平台限制，不可避免，auth_guard 友好提示而非自动弹窗）。

依赖说明（避免循环）：
- 本模块只用 :func:`.lark_cli.run_lark_capture`（最低层 subprocess 封装，
  无 preflight、无重试），不依赖带 preflight 的 ``run_lark_json`` 系列，故无循环 import。
- ``lark_cli.run_lark_json(preflight=True)`` 通过**函数内延迟 import** 调本模块，
  模块级无反向依赖。
"""

from __future__ import annotations

import shutil
import subprocess
from datetime import datetime, timezone
from typing import Any

from .lark_cli import DEFAULT_PROFILE, _parse_json_output_or_none, resolve_lark_cli

# ───────────────────────────── 类型 / 异常 ─────────────────────────────


class AuthExpiredError(RuntimeError):
    """鉴权已过期（refresh_token 也失效），需 Boss 手动重新授权。

    消息含具体恢复指令，调用方应原样展示给用户，不要在此之上再包装。
    """


# ───────────────────────────── 缓存 ─────────────────────────────

# ready=True 的结果按 TTL 缓存，避免每次 API 调用都跑 auth status（~1s）。
# ready=False 不缓存（每次都查，反正要报错或提示）。
_AUTH_CACHE: dict[str, dict[str, Any]] = {}

# access_token 距过期 ≤ 此秒数时，lark-cli SDK 会自动用 refresh_token 刷新。
# 见 .venv/.../lark_oapi/channel/auth/device_flow.py uat_needs_refresh() slack_seconds=300。
_REFRESH_SLACK_SECONDS = 300
# TTL 安全边际：缓存比真实 expires_at 早这么多秒失效，避免缓存命中后立即过期。
_TTL_SAFETY_MARGIN_SECONDS = 60
# auth status 返回不含 expires_at 时的保守 TTL。
_FALLBACK_TTL_SECONDS = 60


def _clear_cache(stack: str = "all") -> None:
    """清除鉴权缓存（测试 / 强制重查时用）。"""
    if stack == "all":
        _AUTH_CACHE.clear()
    else:
        _AUTH_CACHE.pop(stack, None)


def _cache_key(stack: str, profile: str | None = None) -> str:
    return f"{stack}:{profile or DEFAULT_PROFILE}" if stack == "lark" else stack


def _ttl_from_expires_at(expires_at_iso: str | None) -> int:
    """根据 expires_at 算缓存 TTL：min(剩余有效 - 60s 安全边际, 300s)。

    expires_at 不可解析时退化为 60s 保守 TTL。
    """
    if not expires_at_iso:
        return _FALLBACK_TTL_SECONDS
    try:
        expires_at = _parse_iso(expires_at_iso)
    except Exception:
        return _FALLBACK_TTL_SECONDS
    now = datetime.now(timezone.utc)
    remaining = (expires_at - now).total_seconds()
    if remaining <= _TTL_SAFETY_MARGIN_SECONDS:
        return 0  # 已过期或即将过期，不缓存
    return int(min(remaining - _TTL_SAFETY_MARGIN_SECONDS, 300))


def _parse_iso(iso_str: str) -> datetime:
    """解析 ISO 8601 时间（含 +08:00 时区偏移）。Python 3.12 fromisoformat 原生支持。"""
    dt = datetime.fromisoformat(iso_str)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt


def _is_expired(iso_str: str | None) -> bool:
    """ISO 时间是否已过（None 视为未过期，保守不判死）。"""
    if not iso_str:
        return False
    try:
        return datetime.now(timezone.utc) >= _parse_iso(iso_str)
    except Exception:
        return False


# ───────────────────────────── lark-cli 栈 ─────────────────────────────


def _lark_auth_status_payload(profile: str | None = None) -> dict[str, Any] | None:
    """跑 ``lark-cli --profile <p> auth status --json``，返回解析后 payload 或 None。

    用 run_lark_capture（最低层，无 preflight、无重试），避免与 lark_cli.run_lark_json 循环。
    """
    from .lark_cli import run_lark_capture

    completed = run_lark_capture(
        ["auth", "status", "--json"],
        timeout=15,
        profile=profile,
    )
    output = f"{completed.stdout or ''}\n{completed.stderr or ''}".strip()
    if not output:
        return None
    return _parse_json_output_or_none(output)


def _extract_lark_user_identity(payload: dict[str, Any]) -> dict[str, Any]:
    """从 auth status payload 提取 user identity 块。

    lark-cli auth status --json 结构（spike 实证）::

        {"identities": {"user": {"tokenStatus": "valid", "expiresAt": ..., ...}}}

    旧版/某些 lark-cli 版本可能把 tokenStatus 放顶层（feishu_reader.py 的兼容写法），
    两处都取，优先嵌套。
    """
    identities = payload.get("identities") or {}
    user_block = identities.get("user") or {}
    if not isinstance(user_block, dict):
        user_block = {}
    # 兼容：若嵌套块无 tokenStatus 但顶层有，合并顶层
    if not user_block.get("tokenStatus") and payload.get("tokenStatus"):
        user_block = {**user_block, "tokenStatus": payload.get("tokenStatus")}
    return user_block


def _lark_detail(token_status: str) -> str:
    """lark-cli 鉴权状态的中文描述（抽出避免行过长 + S105 误判字面量）。"""
    if token_status == "needs_refresh":  # noqa: S105 - 字面量含 refresh 被 ruff 误判为密码
        return "lark-cli user 鉴权就绪（access_token 即将过期，下次 API 调用自动刷新）"
    return "lark-cli user 鉴权就绪"


def check_lark_auth(profile: str | None = None) -> dict[str, Any]:
    """检查 lark-cli user 鉴权状态，**不抛异常**，返回结构化结果。

    供 doctor / env_doctor 等诊断场景用；业务调用请用 :func:`ensure_lark_auth_ready`。

    返回::

        {
          "ready": bool,          # True=可直接调 API（valid 或 needs_refresh）
          "status": str,          # valid / needs_refresh / expired / missing / error
          "detail": str,          # 人类可读
          "expires_at": str|None,
          "refresh_expires_at": str|None,
          "profile": str,
        }
    """
    selected_profile = profile or DEFAULT_PROFILE
    try:
        resolve_lark_cli()
    except SystemExit:
        return {
            "ready": False,
            "status": "missing",
            "detail": "lark-cli 未安装，请跑 npm install -g @larksuite/cli",
            "expires_at": None,
            "refresh_expires_at": None,
            "profile": selected_profile,
        }

    payload = _lark_auth_status_payload(profile=selected_profile)
    if payload is None:
        return {
            "ready": False,
            "status": "error",
            "detail": "lark-cli auth status 无输出或非 JSON",
            "expires_at": None,
            "refresh_expires_at": None,
            "profile": selected_profile,
        }

    user_block = _extract_lark_user_identity(payload)
    token_status = str(user_block.get("tokenStatus") or "").strip().lower()
    expires_at = user_block.get("expiresAt")
    refresh_expires_at = user_block.get("refreshExpiresAt")

    # refresh_token 已过期 → 必须重新授权（弹浏览器，平台限制）
    if _is_expired(refresh_expires_at):
        return {
            "ready": False,
            "status": "expired",
            "detail": (
                "lark-cli user 授权的 refresh_token 已过期（飞书平台限制，access_token "
                "过期后 7 天内无 API 活动即失效）。请跑 "
                f"lark-cli --profile {selected_profile} auth login 重新授权一次。"
            ),
            "expires_at": expires_at,
            "refresh_expires_at": refresh_expires_at,
            "profile": selected_profile,
        }

    # valid / needs_refresh 都算 ready（needs_refresh 时 SDK 调 API 自动刷新）
    if token_status in ("valid", "needs_refresh"):
        return {
            "ready": True,
            "status": token_status,
            "detail": _lark_detail(token_status),
            "expires_at": expires_at,
            "refresh_expires_at": refresh_expires_at,
            "profile": selected_profile,
        }

    return {
        "ready": False,
        "status": "expired" if token_status else "missing",
        "detail": (
            f"lark-cli user 鉴权状态异常: tokenStatus={token_status or '（空）'}。"
            f"请跑 lark-cli --profile {selected_profile} auth login 重新授权。"
        ),
        "expires_at": expires_at,
        "refresh_expires_at": refresh_expires_at,
        "profile": selected_profile,
    }


def _trigger_lark_token_refresh(profile: str | None = None) -> bool:
    """调一次轻量只读 API 触发 lark-cli SDK 用 refresh_token 自动刷新。

    lark-cli 无 auth refresh 子命令（spike 实证）；access_token 距过期 ≤300s 时，
    SDK 在 API 调用时自动用 refresh_token 换新（见 lark_oapi uat_runner.py）。
    用 run_lark_capture（无 preflight）跑 api GET，避免循环。

    返回 True 表示触发成功（不保证刷新成功，只保证调用发出）。
    """
    from .lark_cli import _with_profile, resolve_lark_cli

    executable = resolve_lark_cli()
    args = _with_profile(
        ["api", "GET", "/open-apis/authen/v1/user_info", "--as", "user", "--format", "json"],
        profile=profile,
    )
    try:
        subprocess.run(
            [executable, *args],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=20,
        )
        return True
    except Exception:
        return False


def ensure_lark_auth_ready(
    profile: str | None = None,
    *,
    use_cache: bool = True,
) -> dict[str, Any]:
    """确保 lark-cli user 鉴权就绪；就绪正常返回，失效抛 :class:`AuthExpiredError`。

    - ``valid`` / ``needs_refresh`` → 正常返回结果 dict（ready=True）
    - ``needs_refresh`` → 额外调一次轻量 API 触发 SDK 自动刷新（无浏览器）
    - refresh_token 过期 → 抛 AuthExpiredError（含恢复指令）

    TTL 缓存：ready=True 的结果按 ``min(expires_at 剩余 - 60s, 300s)`` 缓存，
    避免每次 API 调用都跑 auth status。``use_cache=False`` 强制重查。
    """
    selected_profile = profile or DEFAULT_PROFILE
    cache_key = _cache_key("lark", selected_profile)

    if use_cache:
        cached = _AUTH_CACHE.get(cache_key)
        if cached and cached.get("_expires_at_ts", 0) > datetime.now(timezone.utc).timestamp():
            return cached

    result = check_lark_auth(profile=selected_profile)

    # needs_refresh：调一次轻量 API 触发 SDK 自动刷新（无浏览器）
    if result["ready"] and result["status"] == "needs_refresh":
        _trigger_lark_token_refresh(profile=selected_profile)
        # 刷新后重查一次状态（刷新可能把 tokenStatus 变成 valid）
        result = check_lark_auth(profile=selected_profile)

    if not result["ready"]:
        raise AuthExpiredError(result["detail"])

    # 缓存 ready 结果（按 expires_at 算 TTL）
    ttl = _ttl_from_expires_at(result.get("expires_at"))
    if ttl > 0:
        cached_entry = {**result, "_expires_at_ts": datetime.now(timezone.utc).timestamp() + ttl}
        _AUTH_CACHE[cache_key] = cached_entry
    return result


# ───────────────────────────── feishu-tool 栈 ─────────────────────────────


def _feishu_tool_auth_payload() -> dict[str, Any] | None:
    """跑 ``feishu-tool auth``，返回解析后 payload 或 None。

    feishu-tool（feishu-mcp）的 auth 命令返回含 isValid/canRefresh 字段的 JSON。
    用 subprocess 直接调（feishu-tool 不走 lark-cli profile 体系）。
    """
    tool = shutil.which("feishu-tool") or shutil.which("feishu-tool.cmd")
    if not tool:
        return None
    try:
        completed = subprocess.run(
            [tool, "auth"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=15,
        )
    except subprocess.TimeoutExpired:
        return None
    output = f"{completed.stdout or ''}\n{completed.stderr or ''}".strip()
    if not output:
        return None
    return _parse_json_output_or_none(output)


def check_feishu_tool_auth() -> dict[str, Any]:
    """检查 feishu-tool user 鉴权状态，**不抛异常**，返回结构化结果。

    供 doctor / env_doctor 诊断用；业务调用请用 :func:`ensure_feishu_tool_auth_ready`。

    返回::

        {
          "ready": bool,          # True=可调 feishu-tool 工具
          "status": str,          # valid / refreshable / expired / missing / error
          "detail": str,
          "is_valid": bool|None,
          "can_refresh": bool|None,
        }
    """
    payload = _feishu_tool_auth_payload()
    if payload is None:
        # 无法判断（工具未装或无输出）→ 保守视为 ready（不阻断，让真实调用暴露问题）
        return {
            "ready": True,
            "status": "unknown",
            "detail": "feishu-tool 未安装或 auth 无输出；鉴权状态未知，保守放行",
            "is_valid": None,
            "can_refresh": None,
        }

    is_valid = bool(payload.get("isValid"))
    can_refresh = bool(payload.get("canRefresh"))

    if is_valid:
        return {
            "ready": True,
            "status": "valid",
            "detail": "feishu-tool user 鉴权有效",
            "is_valid": is_valid,
            "can_refresh": can_refresh,
        }

    if can_refresh:
        # SDK 调业务工具时自动刷新（无浏览器），预检无需额外调
        return {
            "ready": True,
            "status": "refreshable",
            "detail": "feishu-tool access_token 过期但 refresh_token 有效，下次工具调用自动刷新",
            "is_valid": is_valid,
            "can_refresh": can_refresh,
        }

    # isValid:false, canRefresh:false → refresh_token 也过期，需弹浏览器重新授权
    return {
        "ready": False,
        "status": "expired",
        "detail": (
            "feishu-tool user 授权的 refresh_token 已过期。请跑任意 feishu-tool 工具"
            "（如 feishu-tool get_feishu_root_folder_info '{}')触发浏览器授权，完成后重试。"
        ),
        "is_valid": is_valid,
        "can_refresh": can_refresh,
    }


def ensure_feishu_tool_auth_ready(*, use_cache: bool = True) -> dict[str, Any]:
    """确保 feishu-tool user 鉴权就绪；就绪正常返回，失效抛 :class:`AuthExpiredError`。

    - ``isValid:true`` → 正常返回
    - ``isValid:false, canRefresh:true`` → 正常返回（SDK 调业务工具时自动刷新，无浏览器）
    - ``isValid:false, canRefresh:false`` → 抛 AuthExpiredError（需弹浏览器，平台限制）
    """
    cache_key = _cache_key("feishu_tool")

    if use_cache:
        cached = _AUTH_CACHE.get(cache_key)
        if cached and cached.get("_expires_at_ts", 0) > datetime.now(timezone.utc).timestamp():
            return cached

    result = check_feishu_tool_auth()
    if not result["ready"]:
        raise AuthExpiredError(result["detail"])

    # feishu-tool auth 不返回 expires_at，保守缓存 60s
    cached_entry = {
        **result,
        "_expires_at_ts": datetime.now(timezone.utc).timestamp() + _FALLBACK_TTL_SECONDS,
    }
    _AUTH_CACHE[cache_key] = cached_entry
    return result


# ───────────────────────────── 统一入口（便利别名） ─────────────────────────────


def ensure_feishu_auth_ready(
    stack: str = "all",
    *,
    profile: str | None = None,
    use_cache: bool = True,
) -> dict[str, dict[str, Any]]:
    """统一预检两栈鉴权，返回**两栈分别状态**（非单一 bool）。

    ``stack`` 取值：
    - ``"all"`` → 检查 lark + feishu_tool 两栈
    - ``"lark"`` → 只检查 lark-cli 栈
    - ``"feishu_tool"`` → 只检查 feishu-tool 栈

    返回::

        {"lark": {...}, "feishu_tool": {...}}  # stack="all" 时
        {"lark": {...}}                         # stack="lark" 时
        {"feishu_tool": {...}}                  # stack="feishu_tool" 时

    注意：``stack="all"`` 时若任一栈失效即抛 AuthExpiredError
    （两栈独立，但便利别名默认要求都 ready）。
    只想检查单栈且不抛异常请直接调 :func:`check_lark_auth` / :func:`check_feishu_tool_auth`。
    """
    results: dict[str, dict[str, Any]] = {}
    if stack in ("all", "lark"):
        results["lark"] = ensure_lark_auth_ready(profile=profile, use_cache=use_cache)
    if stack in ("all", "feishu_tool"):
        results["feishu_tool"] = ensure_feishu_tool_auth_ready(use_cache=use_cache)
    return results


def check_feishu_auth_all(
    *,
    profile: str | None = None,
) -> dict[str, dict[str, Any]]:
    """检查两栈鉴权状态，**不抛异常**（诊断专用，给 doctor / env_doctor 用）。

    返回 ``{"lark": {...}, "feishu_tool": {...}}``，每个值是 check_*_auth 的结果。
    """
    return {
        "lark": check_lark_auth(profile=profile),
        "feishu_tool": check_feishu_tool_auth(),
    }
