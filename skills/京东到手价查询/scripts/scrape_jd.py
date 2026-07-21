# -*- coding: utf-8 -*-
"""抓取京东 market-risk 页面: 商品编码 + 普惠到手价 + 理论最低价 + 活动明细。

流程:
1. 连接已登录的 market-risk 页面(需 Boss 先在 Chrome 扫码登录)。
2. 点击每页条数选择器, 选 100 条/页(纯元素定位, 非视觉点击)。
3. 逐页抓取: 每行的商品编码、SKU ID、京东价、普惠到手价、理论最低价。
4. 去重: 同一商品编码只保留首个出现的到手价。
5. 活动明细: 同编码第一次出现时, 点开该行「价格详情」抽屉, 抓活动名/id/优惠力度/起止时间。
6. 翻下一页直到最后一页。
7. 输出 JSON 到 stdout 和文件。

用法:
    python scrape_jd.py [--port 9222] [--max-pages N] [--out result.json]
    --max-pages 0 表示不限制(跑完全部页), 默认 0
"""
from __future__ import annotations

import argparse
import json
import re
import sys
import time
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))
from cdp_client import CDPClient, CDPError, is_chrome_up  # noqa: E402

MARKET_RISK_URL = "https://shop.jd.com/jdm/mkt/market/market-risk"
PRICE_LABEL_RE = re.compile(r"[¥￥]?\s*([\d.]+)")


def parse_price(text: str) -> str | None:
    """从 '￥578.00' / '578.00' 提取数字字符串, 失败返回 None。"""
    if not text:
        return None
    m = PRICE_LABEL_RE.search(text.replace(",", ""))
    return m.group(1) if m else None


# ---- 页面交互 JS ----

# 抓取当前页所有行的字段。返回 list[dict]
EXTRACT_ROWS_JS = """
(() => {
  const trs = [...document.querySelectorAll('tr')].filter(tr => tr.querySelector('td'));
  return trs.map(tr => {
    const tds = [...tr.querySelectorAll('td')];
    if (tds.length < 4) return null;
    const info = tds[0].innerText;
    const mSku = info.match(/SKU ID:\\s*(\\d+)/);
    const mCode = info.match(/商品编码:\\s*(\\d+)/);
    // 优惠价格列里的三个 label->price
    const promo = {};
    for (const p of tds[2].querySelectorAll('.promo-price-item')) {
      const label = p.querySelector('.promo-label')?.innerText?.trim();
      const price = p.querySelector('.price')?.innerText?.trim();
      if (label && price) promo[label] = price;
    }
    return {
      productName: (tds[0].querySelector('.product-name')?.innerText || '').trim(),
      skuId: mSku ? mSku[1] : null,
      itemCode: mCode ? mCode[1] : null,
      jdPrice: (tds[1].innerText || '').trim(),
      puHuiPrice: promo['普惠到手价'] || null,
      theoryMinPrice: promo['理论最低价'] || null,
      danCuPrice: promo['单促价'] || null,
    };
  }).filter(x => x && x.itemCode);
})()
"""

# 获取分页信息: 当前页/总页数/总条数
PAGER_INFO_JS = """
(() => {
  const total = document.querySelector('.jd-pagination__total')?.innerText || '';
  const active = document.querySelector('.jd-pagination .is-active')?.innerText || '';
  const numbers = [...document.querySelectorAll('.jd-pagination .number')].map(n => parseInt(n.innerText)).filter(n => !isNaN(n));
  const maxPage = numbers.length ? Math.max(...numbers) : 1;
  const mTotal = total.match(/(\\d+)\\s*条/);
  return {
    currentPage: parseInt(active) || 1,
    totalPages: maxPage,
    totalItems: mTotal ? parseInt(mTotal[1]) : null,
    pageSize: document.querySelector('.jd-pagination input.jd-input__inner')?.value || '',
  };
})()
"""

# 切换每页条数到 100。点开下拉后用 DOM .click() 选 100条/页(element-ui option 支持原生 click)。
def set_page_size_100(cdp: CDPClient, max_attempts: int = 4) -> bool:
    """切到 100 条/页, 失败重试 max_attempts 次。

    关键: 页面上有多个 .jd-select-dropdown__item(分类筛选/上下架/分页条数),
    querySelectorAll 会命中第一个(筛选器)而非分页器。必须用分页器 input 的
    aria-controls 关联到正确的下拉选项列表。
    """
    for attempt in range(1, max_attempts + 1):
        cur = cdp.eval("""document.querySelector('.jd-pagination input.jd-input__inner')?.value || ''""")
        if cur and "100" in cur:
            return True
        # 点开分页器的下拉
        cdp.click_element('.jd-pagination input.jd-input__inner', wait_after=1.2)
        # 用 aria-controls 精确定位分页器的下拉选项(element-ui popper 渲染在 body)
        clicked = cdp.eval("""
            (() => {
              const input = document.querySelector('.jd-pagination input.jd-input__inner');
              if (!input) return false;
              const ctrlId = input.getAttribute('aria-controls');
              let dropdown = null;
              if (ctrlId) {
                // aria-controls 指向的 listbox 容器
                dropdown = document.getElementById(ctrlId);
              }
              // 兜底: 找可见的、含「100条/页」的 dropdown
              if (!dropdown) {
                const drops = [...document.querySelectorAll('.jd-select-dropdown')];
                dropdown = drops.find(d => d.offsetParent !== null && (d.innerText||'').includes('100条/页'));
              }
              if (!dropdown) return false;
              const items = [...dropdown.querySelectorAll('.jd-select-dropdown__item')];
              const target = items.find(i => (i.innerText||'').trim() === '100条/页');
              if (!target) return false;
              target.click();
              return true;
            })()
        """)
        if clicked:
            time.sleep(2.5)  # 等表格重新加载
            val = cdp.eval("""document.querySelector('.jd-pagination input.jd-input__inner')?.value || ''""")
            if "100" in (val or ""):
                return True
        time.sleep(1.0)
    return False


def click_next_page(cdp: CDPClient) -> bool:
    """点「下一页」按钮(DOM click; 坐标点击对 element-ui 分页按钮无效), 返回是否成功。

    翻页后轮询等待表格首行编码变化, 确认真的翻页了(而非固定 sleep)。
    """
    disabled = cdp.eval("""
        (() => {
          const btn = document.querySelector('.jd-pagination .btn-next');
          if (!btn) return true;
          return btn.disabled || (btn.className||'').includes('disabled');
        })()
    """)
    if disabled:
        return False
    # 滚到底部确保按钮在 DOM 中(固定列表头不影响 DOM click, 但滚动是好习惯)
    cdp.eval("window.scrollTo(0, document.body.scrollHeight)")
    # 记录翻页前的首行编码, 用于判断是否真的翻了页
    before_first = cdp.eval("""
        (() => {
          const trs = [...document.querySelectorAll('tr')].filter(tr => tr.querySelector('td'));
          const m = (trs[0]?.innerText||'').match(/商品编码:\\s*(\\d+)/);
          return m ? m[1] : null;
        })()
    """)
    clicked = cdp.eval("""
        (() => {
          const btn = document.querySelector('.jd-pagination .btn-next');
          if (!btn) return false;
          btn.click();
          return true;
        })()
    """)
    if not clicked:
        return False
    # 轮询等首行编码变化(最多 8 秒), 确认翻页生效
    deadline = time.time() + 8.0
    while time.time() < deadline:
        time.sleep(0.5)
        after_first = cdp.eval("""
            (() => {
              const trs = [...document.querySelectorAll('tr')].filter(tr => tr.querySelector('td'));
              const m = (trs[0]?.innerText||'').match(/商品编码:\\s*(\\d+)/);
              return m ? m[1] : null;
            })()
        """)
        if after_first and after_first != before_first:
            return True
    return False  # 超时未变化, 视为翻页失败


def close_open_drawer(cdp: CDPClient, timeout: float = 3.0) -> bool:
    """可靠关闭当前打开的价格详情抽屉。

    只点 `.jd-drawer.open` 内的关闭按钮(避免误点页面上其它隐藏抽屉的按钮),
    然后轮询 `.jd-drawer.open` 消失确认真正关闭。
    """
    cdp.eval("""
        (() => {
          const d = document.querySelector('.jd-drawer.open');
          if (!d) return;
          const btn = d.querySelector('.jd-drawer__close-btn');
          if (btn) btn.click();
        })()
    """)
    deadline = time.time() + timeout
    while time.time() < deadline:
        time.sleep(0.15)
        if not cdp.eval("!!document.querySelector('.jd-drawer.open')"):
            return True
    return False


def _try_drawer_once(cdp: CDPClient, row_index: int, row_code: str | None) -> str | None:
    """单次尝试: 关残留抽屉 -> 点链接 -> 轮询等抽屉加载完 -> 读文本 -> 关抽屉。

    返回抽屉完整文本(含活动明细)或 None。失败时调用方负责重试。
    """
    # 先关掉可能残留的抽屉
    close_open_drawer(cdp, timeout=1.5)
    time.sleep(0.2)

    # 点该行的价格详情链接(td:nth-child(5) a)
    cdp.eval(f"""
        (() => {{
          const trs = [...document.querySelectorAll('tr')].filter(tr => tr.querySelector('td'));
          const link = trs[{row_index}]?.querySelector('td:nth-child(5) a, td:nth-child(5) .jd-link');
          if (link) link.click();
        }})()
    """)

    # 轮询等待抽屉打开、编码匹配且活动信息加载完(含「活动id」), 最多 8 秒。
    detail_text = None
    deadline = time.time() + 8.0
    while time.time() < deadline:
        time.sleep(0.3)
        text = cdp.eval("""
            (() => {
              const d = document.querySelector('.jd-drawer.open');
              if (!d) return null;
              const body = d.querySelector('.jd-drawer__body') || d;
              return body.innerText || '';
            })()
        """)
        if not text:
            continue
        code_ok = (not row_code) or (row_code in text)
        activity_ok = "活动id" in text or "优惠力度" in text or "开始时间" in text
        if code_ok and activity_ok:
            detail_text = text
            break
        # 商品没参加活动时抽屉可能没活动id; 用编码匹配 + 文本稳定兜底
        if code_ok and len(text) > 200 and "普惠到手价" in text:
            time.sleep(0.4)
            text2 = cdp.eval("""
                (() => {
                  const d = document.querySelector('.jd-drawer.open');
                  if (!d) return null;
                  const body = d.querySelector('.jd-drawer__body') || d;
                  return body.innerText || '';
                })()
            """)
            if text2 == text:
                detail_text = text2
                break

    # 关闭抽屉
    close_open_drawer(cdp, timeout=2.0)
    return detail_text


def click_price_detail_for_row(cdp: CDPClient, row_index: int, max_retries: int = 3) -> dict | None:
    """点指定行的「价格详情」链接, 抓抽屉里的活动明细, 关闭抽屉。

    修复要点(2026-06-23):
    1. 抽屉选择器锁定 `.jd-drawer.open`(页面上有多个隐藏 .jd-drawer)。
    2. 轮询等「活动id」加载完再读(抽屉下半部分异步加载慢)。
    3. 关闭只点 open 抽屉的关闭按钮 + 轮询确认关闭。
    4. 失败重试 max_retries 次: 连续抓取中途抽屉可能偶发失效(页面状态退化),
       重试可恢复。重试间稍作等待让页面冷却。
    """
    # 取当前行编码, 用于抽屉内容校验
    row_code = cdp.eval(f"""
        (() => {{
          const trs = [...document.querySelectorAll('tr')].filter(tr => tr.querySelector('td'));
          const m = (trs[{row_index}]?.innerText||'').match(/商品编码:\\s*(\\d+)/);
          return m ? m[1] : null;
        }})()
    """)

    for attempt in range(1, max_retries + 1):
        try:
            detail_text = _try_drawer_once(cdp, row_index, row_code)
        except Exception as e:
            print(f"      [重试 {attempt}/{max_retries}] 抽屉异常: {e}")
            detail_text = None
        if detail_text:
            return parse_drawer_detail(detail_text)
        if attempt < max_retries:
            time.sleep(0.8)  # 重试前冷却
    return None


def parse_drawer_detail(text: str) -> dict:
    """从抽屉文本解析活动明细。

    抽屉文本结构示例(值全虚构, 只示意锚点位置):
        ...
        <活动类型> <更新时间戳>     ← 活动类型 + 时间戳(可作锚点, 在活动id前两行)
        <活动类型>                  ← 活动类型(纯, 在活动id前一行)
        活动id：<示例活动id>
        优惠力度：<示例优惠力度>
        开始时间：<示例开始时间>
        结束时间：<示例结束时间>

    解析策略: 以「活动id：」为锚点(最稳定), 反推活动类型; 键值行直接按冒号切。
    """
    out: dict[str, Any] = {}
    lines = [l.strip() for l in text.split("\n") if l.strip()]
    # 找「活动id：」锚点的位置
    id_idx = None
    for i, line in enumerate(lines):
        if "活动id" in line and "：" in line:
            out["activityId"] = line.split("：", 1)[-1].strip()
            id_idx = i
            break
    # 键值行(优惠力度/开始时间/结束时间等)
    for line in lines:
        if "：" in line:
            key, _, val = line.partition("：")
            key = key.strip()
            val = val.strip()
            if key == "优惠力度":
                out["discountRule"] = val
            elif key == "开始时间":
                out["startTime"] = val
            elif key == "结束时间":
                out["endTime"] = val
    # 活动类型: 锚点「活动id：」的前一行是纯活动类型(如「单品促销」)
    if id_idx is not None and id_idx > 0:
        type_line = lines[id_idx - 1]
        # 前一行可能是「单品促销」(纯类型)或带时间戳的「单品促销 <YYYY-MM-DD HH:MM>」
        # 取前两行里更"纯"的那个作 activityType
        out["activityType"] = type_line.split(" ")[0] if " " in type_line else type_line
        # 活动名: 京东此抽屉里活动名 == 活动类型(单品促销即活动名), 复用
        out["activityName"] = out["activityType"]
        # 锚点前两行可能是「单品促销 <时间戳>」, 记录为活动更新时间
        if id_idx >= 2:
            ts_line = lines[id_idx - 2]
            ts_match = re.search(r"(\d{4}-\d{2}-\d{2}\s+\d{2}:\d{2})", ts_line)
            if ts_match:
                out["activityUpdateTime"] = ts_match.group(1)
    return out


def scrape(
    port: int,
    max_pages: int,
    out_path: Path | None,
    fetch_detail: bool,
    resume: bool = False,
    refresh_detail: bool = False,
) -> dict:
    if not is_chrome_up(port):
        raise SystemExit(f"Chrome CDP 端口 {port} 未就绪, 请先启动带 --remote-debugging-port={port} 的 Chrome")
    cdp = CDPClient.connect_to_url(port, "market-risk")
    # 确认在 market-risk 页
    cur_url = cdp.eval("location.href") or ""
    if "market-risk" not in cur_url:
        print(f"当前 URL 不是 market-risk ({cur_url[:60]}), 尝试导航...")
        cdp.navigate(MARKET_RISK_URL, settle_seconds=5.0)
        cur_url = cdp.eval("location.href") or ""
        if "passport" in cur_url or "login" in cur_url:
            raise SystemExit("需要登录: 请在 Chrome 窗口扫码登录京东商家后台后重跑")

    # 断点续跑 / 只重抓明细: 读已有 result.json
    results: dict[str, dict] = {}
    if (resume or refresh_detail) and out_path and out_path.exists():
        try:
            old = json.loads(out_path.read_text(encoding="utf-8"))
            for r in old.get("records", []):
                if r.get("itemCode"):
                    results[r["itemCode"]] = r
            print(f"==> 已加载 {len(results)} 条历史记录")
            # refresh_detail: 纯增量模式, 不清空已有 activity。
            # 只对 activity 为 None 的编码重抓(循环里 need_detail 判断)。
            # 这样多轮续跑能累积: 已抓到活动的跳过, 没抓到的补抓。
            # 注意: 京东后台排序每轮可能变化, 多轮翻不同页可覆盖更多编码。
            if refresh_detail:
                missing = sum(1 for r in results.values() if not r.get("activity"))
                print(f"==> refresh_detail: 增量模式, 还有 {missing} 条待补抓活动明细")
        except Exception as e:
            print(f"==> 读取历史失败({e}), 从头开始")

    print("==> 设置每页 100 条")
    if not set_page_size_100(cdp):
        raise SystemExit("无法切换到 100 条/页, 页面结构可能已变")

    # 回到第 1 页: 京东后台默认排序不固定, 且上次抓取可能停在最后一页;
    # 每次启动都先翻回首页, 确保从头开始完整翻页。
    cur_active = cdp.eval("document.querySelector('.jd-pagination .is-active')?.innerText || ''")
    if cur_active and cur_active.strip() != "1":
        print(f"==> 当前在第 {cur_active.strip()} 页, 翻回第 1 页")
        cdp.eval("""
            (() => {
              const nums = [...document.querySelectorAll('.jd-pagination .number')];
              const p1 = nums.find(n => n.innerText.trim() === '1');
              if (p1) p1.click();
            })()
        """)
        # 轮询等回到第1页(首编码变化或 active=1)
        deadline = time.time() + 8.0
        while time.time() < deadline:
            time.sleep(0.5)
            a = cdp.eval("document.querySelector('.jd-pagination .is-active')?.innerText || ''")
            if a.strip() == "1":
                break
        time.sleep(1.5)  # 等表格渲染

    page = 0
    prev_first_code = None
    stagnant_pages = 0  # 连续未变化页数(用于判断真正结束)
    consecutive_drawer_fail = 0  # 连续抽屉抓取失败次数(页面状态退化检测)

    def save_partial(out_path: Path | None) -> None:
        if not out_path:
            return
        partial = {
            "scrapeTime": time.strftime("%Y-%m-%d %H:%M:%S"),
            "totalUniqueCodes": len(results),
            "records": list(results.values()),
        }
        out_path.write_text(json.dumps(partial, ensure_ascii=False, indent=2), encoding="utf-8")

    def reset_page_state(target_page: int) -> None:
        """重导航到 market-risk 并翻到 target_page, 重置抽屉组件状态。

        连续抽屉操作 ~50 次后页面状态会退化(抽屉打不开/读不到内容),
        重导航是最可靠的恢复方式。重导后需重设每页100 + 翻到目标页。
        """
        print(f"==> 重导航 market-risk 重置页面状态, 然后翻回第 {target_page} 页")
        cdp.navigate(MARKET_RISK_URL, settle_seconds=5.0)
        time.sleep(1.5)
        set_page_size_100(cdp)
        # 翻到目标页(逐页点下一页, 比跳转页码更稳)
        for _ in range(target_page - 1):
            if not click_next_page(cdp):
                print(f"    重导航后翻到第 {target_page} 页失败, 停在当前页")
                break
        time.sleep(1.0)

    while True:
        page += 1
        time.sleep(1.0)  # 等表格渲染
        rows = cdp.eval(EXTRACT_ROWS_JS) or []
        first_code = rows[0]["itemCode"] if rows else None
        print(f"==> 第 {page} 页, 本页 {len(rows)} 行, 首编码 {first_code}")

        # 翻页失效检测: 若本页首编码与上页完全相同, 视为翻页失败
        if first_code and first_code == prev_first_code:
            stagnant_pages += 1
            print(f"    ! 首编码与上页相同(连续 {stagnant_pages} 次), 疑似翻页失效")
            if stagnant_pages >= 2:
                print("==> 连续 2 次内容未变, 判定结束")
                break
        else:
            stagnant_pages = 0
        prev_first_code = first_code

        new_codes_this_page = 0
        for idx, row in enumerate(rows):
            code = row["itemCode"]
            price = parse_price(row.get("puHuiPrice") or "")
            existing = results.get(code)
            # 是否需要点抽屉抓活动明细: 新编码 或 activity 为空都需要。
            # 续跑时已抓到 activity 的编码跳过(增量)。
            need_detail = fetch_detail and (existing is None or not existing.get("activity"))
            if existing and not need_detail:
                continue  # 已抓过且无需刷新明细, 去重跳过
            record = {
                "itemCode": code,
                "productName": row.get("productName", ""),
                "skuId": row.get("skuId"),
                "jdPrice": parse_price(row.get("jdPrice")),
                "puHuiPrice": price,
                "theoryMinPrice": parse_price(row.get("theoryMinPrice")),
                "danCuPrice": parse_price(row.get("danCuPrice")),
                "activity": existing.get("activity") if existing else None,
            }
            if need_detail:
                try:
                    detail = click_price_detail_for_row(cdp, idx)
                    record["activity"] = detail
                    if detail and detail.get("activityId"):
                        consecutive_drawer_fail = 0
                        print(f"    + {code} 到手价 {price} | 活动: {detail.get('activityName','无')}")
                    else:
                        consecutive_drawer_fail += 1
                        print(f"    + {code} 到手价 {price} | 活动: 无(连续失败 {consecutive_drawer_fail})")
                        # 连续失败超阈值: 页面状态退化, 重导航重置
                        if consecutive_drawer_fail >= 5:
                            print(f"    !! 连续 {consecutive_drawer_fail} 次抽屉失败, 触发重导航重置")
                            save_partial(out_path)
                            consecutive_drawer_fail = 0
                            reset_page_state(page)
                            # 重导后重新抓本页 rows(行索引变了)
                            rows = cdp.eval(EXTRACT_ROWS_JS) or []
                            # 跳出 for 循环, 重新从本页开头抓(避免行索引错位)
                            break
                except Exception as e:
                    print(f"    ! {code} 抽屉抓取失败: {e}")
                    consecutive_drawer_fail += 1
            else:
                print(f"    + {code} 到手价 {price}")
            results[code] = record
            new_codes_this_page += 1

        print(f"    本页新增编码 {new_codes_this_page}, 累计去重 {len(results)}")
        save_partial(out_path)  # 每页增量保存, 防超时丢进度

        if max_pages and page >= max_pages:
            print(f"==> 达到 --max-pages {max_pages}, 停止")
            break
        if not click_next_page(cdp):
            print("==> 下一页失败(到最后一页或翻页异常), 停止")
            break

    cdp.close()

    output = {
        "scrapeTime": time.strftime("%Y-%m-%d %H:%M:%S"),
        "totalUniqueCodes": len(results),
        "records": list(results.values()),
    }
    if out_path:
        out_path.write_text(json.dumps(output, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"\n==> 已写入 {out_path} ({len(results)} 条去重编码)")
    return output


def main() -> None:
    ap = argparse.ArgumentParser(description="抓取京东 market-risk 普惠到手价")
    ap.add_argument("--port", type=int, default=9222)
    ap.add_argument("--max-pages", type=int, default=0, help="0=不限制")
    ap.add_argument("--out", default=None, help="输出 JSON 路径")
    ap.add_argument("--no-detail", action="store_true", help="不点抽屉, 只抓到手价(快)")
    ap.add_argument("--resume", action="store_true", help="断点续跑: 读已有 result.json 跳过已抓编码")
    ap.add_argument(
        "--refresh-detail",
        action="store_true",
        help="只重抓活动明细: 保留已有到手价, 对每个编码(含已存在)重新点抽屉刷新 activity",
    )
    args = ap.parse_args()

    out_path = Path(args.out) if args.out else Path(__file__).resolve().parent.parent / "output" / "result.json"
    out_path.parent.mkdir(parents=True, exist_ok=True)

    scrape(
        args.port,
        args.max_pages,
        out_path,
        fetch_detail=not args.no_detail,
        resume=args.resume,
        refresh_detail=args.refresh_detail,
    )


if __name__ == "__main__":
    main()
