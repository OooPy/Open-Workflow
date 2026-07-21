# -*- coding: utf-8 -*-
"""launch_chrome.find_chrome smoke 测试。

find_chrome 是纯函数（只依赖 platform.system 与文件系统），不涉及 CDP
或浏览器启动，可安全在 CI 跑。固化跨平台 Chrome 路径解析，避免回归。
"""
from __future__ import annotations

import platform
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
from launch_chrome import MARKET_RISK_URL, find_chrome  # noqa: E402


def test_market_risk_url_is_stable() -> None:
    """MARKET_RISK_URL 是脚本默认入口，改动会让登录态/书签失效。"""
    assert MARKET_RISK_URL == "https://shop.jd.com/jdm/mkt/market/market-risk"


def test_find_chrome_returns_str_or_raises() -> None:
    """find_chrome 在支持平台返回路径字符串，不支持平台抛 NotImplementedError。"""
    system = platform.system()
    if system in ("Darwin", "Windows"):
        try:
            chrome = find_chrome()
            assert isinstance(chrome, str)
            assert chrome  # 非空
        except FileNotFoundError:
            pytest.skip("本机未安装 Chrome，跳过路径断言")
    else:
        with pytest.raises(NotImplementedError):
            find_chrome()
