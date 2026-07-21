# -*- coding: utf-8 -*-
"""CDP 浏览器助手: 连接已启动的调试 Chrome, 驱动京东 market-risk 页面。

设计要点(全部经真实页面验证):
- Chrome 149 默认拒绝带 localhost origin 的 WebSocket 握手(403),
  用 suppress_origin=True 不发 Origin 头绕过。
- 复用已有 page tab, 用 Page.navigate 驱动(不用 /json/new, 它在新版 Chrome
  创建后不自动加载)。
- 点击用 Input.dispatchMouseEvent 真实鼠标事件, 比 DOM .click() 更能触发
  Vue/element-ui 的展开下拉等交互。
"""
from __future__ import annotations

import json
import time
import urllib.request
from typing import Any

import websocket

DEFAULT_PORT = 9222


class CDPError(RuntimeError):
    pass


class CDPClient:
    """单个 page target 的 CDP 连接。"""

    def __init__(self, ws_url: str, timeout: float = 30.0) -> None:
        # suppress_origin=True: Chrome 149 origin 检查的解法
        self.ws = websocket.create_connection(ws_url, timeout=timeout, suppress_origin=True)
        self.timeout = timeout
        self._mid = 0

    @classmethod
    def connect_to_url(cls, port: int, url_contains: str, timeout: float = 30.0) -> "CDPClient":
        """连到 URL 含 url_contains 的 page tab; 找不到则连第一个 page tab。"""
        targets = list_pages(port)
        pages = [t for t in targets if t.get("type") == "page"]
        if not pages:
            raise CDPError(f"端口 {port} 没有可用 page target")
        tab = next((p for p in pages if url_contains in p.get("url", "")), pages[0])
        return cls(tab["webSocketDebuggerUrl"], timeout=timeout)

    def send(self, method: str, params: dict | None = None) -> dict:
        self._mid += 1
        self.ws.send(json.dumps({"id": self._mid, "method": method, "params": params or {}}))
        deadline = time.time() + self.timeout
        while time.time() < deadline:
            msg = json.loads(self.ws.recv())
            if msg.get("id") == self._mid:
                if "error" in msg:
                    raise CDPError(f"{method} 失败: {json.dumps(msg['error'], ensure_ascii=False)[:300]}")
                return msg.get("result", {})
        raise CDPError(f"{method} 超时")

    def eval(self, expression: str, await_promise: bool = False) -> Any:
        """执行 JS 并返回值。表达式需 returnByValue 友好(返回基本类型/对象)。"""
        result = self.send("Runtime.evaluate", {
            "expression": expression,
            "returnByValue": True,
            "awaitPromise": await_promise,
        })
        value = result.get("result", {}).get("value")
        if result.get("exceptionDetails"):
            desc = result["exceptionDetails"].get("exception", {}).get("description", "")
            raise CDPError(f"JS 执行异常: {desc[:300]}")
        return value

    # ---- 高级操作 ----

    def navigate(self, url: str, settle_seconds: float = 4.0) -> None:
        self.send("Page.enable")
        res = self.send("Page.navigate", {"url": url})
        err = res.get("errorText")
        if err:
            raise CDPError(f"导航失败: {err}")
        time.sleep(settle_seconds)

    def click_at(self, x: int, y: int) -> None:
        """真实鼠标点击坐标(触发 Vue 交互更可靠)。"""
        self.send("Input.dispatchMouseEvent", {"type": "mouseMoved", "x": x, "y": y})
        self.send("Input.dispatchMouseEvent", {"type": "mousePressed", "x": x, "y": y, "button": "left", "clickCount": 1})
        self.send("Input.dispatchMouseEvent", {"type": "mouseReleased", "x": x, "y": y, "button": "left", "clickCount": 1})

    def click_element(self, css_selector: str, wait_after: float = 1.0) -> bool:
        """点击匹配选择器的第一个元素的中心点。返回是否点中。"""
        box = self.eval(f"""
            (() => {{
              const el = document.querySelector({css_selector!r});
              if(!el) return null;
              const r = el.getBoundingClientRect();
              if(r.width === 0 || r.height === 0) return null;
              return {{x: Math.round(r.x + r.width/2), y: Math.round(r.y + r.height/2)}};
            }})()
        """)
        if not box:
            return False
        self.click_at(box["x"], box["y"])
        if wait_after:
            time.sleep(wait_after)
        return True

    def press_key(self, key: str, code: str, vk: int) -> None:
        self.send("Input.dispatchKeyEvent", {"type": "keyDown", "key": key, "code": code, "windowsVirtualKeyCode": vk})
        self.send("Input.dispatchKeyEvent", {"type": "keyUp", "key": key, "code": code, "windowsVirtualKeyCode": vk})

    def close(self) -> None:
        try:
            self.ws.close()
        except Exception:
            pass


def list_pages(port: int = DEFAULT_PORT) -> list[dict]:
    with urllib.request.urlopen(f"http://localhost:{port}/json", timeout=10) as resp:
        return json.load(resp)


def is_chrome_up(port: int = DEFAULT_PORT) -> bool:
    try:
        with urllib.request.urlopen(f"http://localhost:{port}/json/version", timeout=3) as resp:
            return "Chrome" in resp.read().decode(errors="replace")
    except Exception:
        return False


def wait_for_login(cdp: CDPClient, login_hint: str, timeout: float = 600.0, poll: float = 5.0) -> bool:
    """轮询当前 URL, 等待离开登录页(passport/login 域)。返回是否已登录。"""
    deadline = time.time() + timeout
    while time.time() < deadline:
        url = cdp.eval("location.href") or ""
        if "passport" not in url and "login" not in url:
            return True
        if time.time() % 30 < poll:  # 每 ~30s 提醒一次
            print(f"  等待登录中... 请在 Chrome 窗口{login_hint}")
        time.sleep(poll)
    return False
