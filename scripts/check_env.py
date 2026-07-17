#!/usr/bin/env python3
"""环境自检：检查 Open Workflow 运行所需的依赖是否齐全。

clone 仓库后第一步跑这个，缺啥提示装啥。

用法：python scripts/check_env.py
"""

from __future__ import annotations

import shutil
import subprocess
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent


def check(name: str, ok: bool, hint: str = "") -> bool:
    mark = "✅" if ok else "❌"
    print(f"  {mark} {name}")
    if not ok and hint:
        print(f"       {hint}")
    return ok


def run_cmd(cmd: list[str]) -> tuple[int, str]:
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=15)
        return r.returncode, (r.stdout + r.stderr).strip()
    except (FileNotFoundError, subprocess.TimeoutExpired):
        return -1, ""


def main() -> int:
    print("=" * 50)
    print("Open Workflow 环境自检")
    print("=" * 50)

    all_ok = True

    # 1. Node.js
    code, out = run_cmd(["node", "--version"])
    node_ok = code == 0 and out.startswith("v")
    all_ok &= check("Node.js 18+", node_ok,
                    "去 https://nodejs.org 装 LTS 版" if not node_ok else out)
    if node_ok:
        major = int(out.lstrip("v").split(".")[0])
        if major < 18:
            print(f"       ⚠️ 版本 {out} 偏低，建议升级到 18+")
            all_ok = False

    # 2. npm
    npm_ok = shutil.which("npm") is not None
    all_ok &= check("npm", npm_ok, "随 Node.js 一起安装")

    # 3. lark-cli（必需）
    lark_path = shutil.which("lark-cli") or shutil.which("lark-cli.cmd")
    all_ok &= check("lark-cli（飞书 API 载体，必需）", bool(lark_path),
                    "npm install -g @larksuite/cli  然后见 docs/飞书环境准备.md")

    # 4. lark-cli 授权状态
    if lark_path:
        code, out = run_cmd([lark_path, "--profile", "default", "auth", "status", "--json"])
        auth_ok = code == 0 and ("valid" in out.lower() or "needs_refresh" in out.lower())
        all_ok &= check("lark-cli 授权（profile=default）", auth_ok,
                        "lark-cli --profile default auth login  扫码授权" if not auth_ok else "")

    # 5. feishu-tool（可选）
    ft_path = shutil.which("feishu-tool") or shutil.which("feishu-tool.cmd")
    check("feishu-tool（仅云文档图片/双栈鉴权用，可选）", bool(ft_path),
          "需要时 npm install -g feishu-mcp" if not ft_path else "")
    # 可选项不计入 all_ok

    # 6. Python 依赖
    print("\n  Python 依赖：")
    deps = {"pyyaml": "yaml", "pandas": "pandas", "duckdb": "duckdb",
            "python-dotenv": "dotenv", "requests": "requests"}
    for pkg, mod in deps.items():
        code, _ = run_cmd([sys.executable, "-c", f"import {mod}; print({mod}.__version__)"])
        ok = code == 0
        # pandas/duckdb 是可选的（只在特定模式用），不强制
        required = pkg not in ("pandas", "duckdb")
        all_ok &= check(f"  {pkg}" + ("" if ok else f"（pip install {pkg}）"), ok)
        if not ok and not required:
            print(f"       （可选，仅特定 workflow 模式需要）")

    # 7. pytest（跑单测用）
    code, _ = run_cmd([sys.executable, "-c", "import pytest"])
    check("  pytest（跑单测用）", code == 0, "pip install pytest" if code != 0 else "")

    print("\n" + "=" * 50)
    if all_ok:
        print("🎉 核心环境就绪！可以开始用 workflow 了。")
        print("   第一个 workflow：workflows/01-日报数据同步飞书/README.md")
    else:
        print("⚠️ 有必需项缺失，按上面提示补齐后再跑一次本检查。")
    print("=" * 50)
    return 0 if all_ok else 1


if __name__ == "__main__":
    sys.exit(main())
