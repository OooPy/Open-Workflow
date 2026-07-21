# -*- coding: utf-8 -*-
"""跨平台启动带 CDP 调试的 Chrome, 自动判断 Mac / Windows。

用法:
    python launch_chrome.py [--port 9222]

启动后打开 about:blank, 用户手动导航到京东商家后台并扫码登录。
独立 --user-data-dir (<REPO_ROOT>/.chrome-jd-profile), 登录态持久化。
"""
from __future__ import annotations

import argparse
import platform
import subprocess
import sys
import time
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[3]
PROFILE_DIR = REPO_ROOT / ".chrome-jd-profile"
MARKET_RISK_URL = "https://shop.jd.com/jdm/mkt/market/market-risk"


def find_chrome() -> str:
    """返回当前平台的 Chrome 可执行文件路径。"""
    system = platform.system()
    if system == "Darwin":  # macOS
        path = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
        if Path(path).exists():
            return path
        raise FileNotFoundError("Mac 上未找到 Chrome, 请确认已安装在 /Applications")
    if system == "Windows":
        candidates = [
            Path.cwd().drive + "\\Program Files\\Google\\Chrome\\Application\\chrome.exe",
            "C:\\Program Files\\Google\\Chrome\\Application\\chrome.exe",
            "C:\\Program Files (x86)\\Google\\Chrome\\Application\\chrome.exe",
        ]
        for c in candidates:
            if Path(c).exists():
                return c
        raise FileNotFoundError("Windows 上未找到 chrome.exe")
    raise NotImplementedError(f"暂不支持 {system} 平台")


def launch(port: int = 9222, url: str = MARKET_RISK_URL) -> None:
    chrome = find_chrome()
    system = platform.system()
    PROFILE_DIR.mkdir(parents=True, exist_ok=True)

    args = [
        chrome,
        f"--remote-debugging-port={port}",
        f"--user-data-dir={PROFILE_DIR}",
        "--no-first-run",
        "--no-default-browser-check",
        url,
    ]

    print(f"[{system}] 启动 CDP Chrome (端口 {port})...")
    print(f"  Chrome: {chrome}")
    print(f"  Profile: {PROFILE_DIR}")
    print(f"  打开页面: {url}")

    # macOS 上后台启动(不阻塞); Windows 用 Popen
    if system == "Darwin":
        subprocess.Popen(args, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    else:
        subprocess.Popen(
            args,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            creationflags=subprocess.CREATE_NEW_PROCESS_GROUP,  # type: ignore[attr-defined]
        )

    # 等 Chrome 起来
    import urllib.request

    for _ in range(15):
        try:
            with urllib.request.urlopen(f"http://localhost:{port}/json/version", timeout=2) as resp:
                if "Chrome" in resp.read().decode(errors="replace"):
                    print(f"✅ CDP Chrome 已就绪 (端口 {port})")
                    print(f"   已打开: {url}")
                    print(f"   如跳到登录页, 请在 Chrome 窗口扫码登录京东商家后台。")
                    return
        except Exception:
            time.sleep(1)
    print("⚠️  Chrome 启动超时, 请检查是否已有 Chrome 实例占用了该 profile", file=sys.stderr)
    sys.exit(1)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="启动跨平台 CDP Chrome")
    parser.add_argument("--port", type=int, default=9222, help="CDP 调试端口")
    cli = parser.parse_args()
    launch(port=cli.port)
