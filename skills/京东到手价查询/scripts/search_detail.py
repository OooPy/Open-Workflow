# -*- coding: utf-8 -*-
"""按商品编码搜索, 单独抓活动明细。

用途: 全量抓取后, 对少数抽屉打不开的编码, 用页面搜索框定位再抓。

用法:
    python search_detail.py --in result.json --codes <示例编码1> <示例编码2>
"""
from __future__ import annotations

import argparse
import json
import time
from pathlib import Path

from cdp_client import CDPClient, is_chrome_up
from scrape_jd import MARKET_RISK_URL, click_price_detail_for_row, parse_drawer_detail

SPU_INPUT_JS = """
(() => {
  const inputs = [...document.querySelectorAll('input.jd-input__inner')];
  return inputs.find(i => (i.placeholder || '').includes('SPU')) || null;
})()
"""


def search_code(cdp: CDPClient, code: str) -> int:
    """在 SPU 搜索框输入编码, 点查询, 等表格刷新。

    返回目标编码所在行索引(0-based), 找不到返回 -1。
    同编码多 SKU 会占多行, 返回第一个匹配行。
    """
    # 清空搜索框并输入编码
    cdp.eval(f"""
        (() => {{
          const inputs = [...document.querySelectorAll('input.jd-input__inner')];
          const spu = inputs.find(i => (i.placeholder || '').includes('SPU'));
          if (!spu) return false;
          const nativeSetter = Object.getOwnPropertyDescriptor(window.HTMLInputElement.prototype, 'value').set;
          nativeSetter.call(spu, {code!r});
          spu.dispatchEvent(new Event('input', {{ bubbles: true }}));
          spu.dispatchEvent(new Event('change', {{ bubbles: true }}));
          return true;
        }})()
    """)
    time.sleep(0.5)
    # 点查询按钮
    cdp.eval("""
        (() => {
          const btns = [...document.querySelectorAll('button')];
          const query = btns.find(b => (b.innerText || '').trim() === '查询' && b.offsetParent !== null);
          if (query) query.click();
        })()
    """)
    # 等表格刷新(轮询目标编码出现在行里)
    deadline = time.time() + 10.0
    while time.time() < deadline:
        time.sleep(0.6)
        row_idx = cdp.eval("""
            (() => {
              const trs = [...document.querySelectorAll('tr')].filter(tr => tr.querySelector('td'));
              for (let i = 0; i < trs.length; i++) {
                const m = (trs[i].innerText || '').match(/商品编码:\\s*(\\d+)/);
                if (m && m[1] === %r) return i;
              }
              return -1;
            })()
        """ % code)
        if isinstance(row_idx, int) and row_idx >= 0:
            return row_idx
        # 检查"暂无数据"
        no_data = cdp.eval("""!!document.querySelector('.jd-table__empty-text, .el-table__empty-text')""")
        if no_data:
            return -1
    return -1


def reset_search(cdp: CDPClient) -> None:
    """清空搜索框, 重新查询, 恢复全量列表。"""
    cdp.eval("""
        (() => {
          const inputs = [...document.querySelectorAll('input.jd-input__inner')];
          const spu = inputs.find(i => (i.placeholder || '').includes('SPU'));
          if (spu) {
            const nativeSetter = Object.getOwnPropertyDescriptor(window.HTMLInputElement.prototype, 'value').set;
            nativeSetter.call(spu, '');
            spu.dispatchEvent(new Event('input', { bubbles: true }));
          }
        })()
    """)
    time.sleep(0.3)
    cdp.eval("""
        (() => {
          const btns = [...document.querySelectorAll('button')];
          const query = btns.find(b => (b.innerText || '').trim() === '查询' && b.offsetParent !== null);
          if (query) query.click();
        })()
    """)
    time.sleep(2.0)


def main() -> None:
    ap = argparse.ArgumentParser(description="按编码搜索抓活动明细")
    ap.add_argument("--port", type=int, default=9222)
    ap.add_argument("--in", dest="in_path", required=True, help="result.json 路径")
    ap.add_argument("--codes", nargs="*", default=[], help="要抓的编码(不传则自动找 activity 为空的)")
    args = ap.parse_args()

    in_path = Path(args.in_path)
    data = json.loads(in_path.read_text(encoding="utf-8"))
    records = {r["itemCode"]: r for r in data.get("records", [])}

    if args.codes:
        targets = args.codes
    else:
        targets = [code for code, r in records.items() if not r.get("activity")]
    print(f"==> 待抓 {len(targets)} 个编码的活动明细: {targets}")

    if not is_chrome_up(args.port):
        raise SystemExit(f"Chrome CDP 端口 {args.port} 未就绪")
    cdp = CDPClient.connect_to_url(args.port, "market-risk")
    cur = cdp.eval("location.href") or ""
    if "market-risk" not in cur:
        cdp.navigate(MARKET_RISK_URL, settle_seconds=5.0)
    time.sleep(1.5)

    for code in targets:
        print(f"\n==> 搜索 {code} ...")
        row_idx = search_code(cdp, code)
        if row_idx < 0:
            print(f"    搜索无结果, 跳过")
            continue
        print(f"    搜到, 在第 {row_idx} 行")
        for attempt in range(3):
            detail = click_price_detail_for_row(cdp, row_index=row_idx, max_retries=1)
            if detail:
                records[code]["activity"] = detail
                print(f"    ✅ {code}: {detail.get('activityType')} {detail.get('discountRule')} ({detail.get('startTime')}~{detail.get('endTime')})")
                break
            time.sleep(1.0)
        else:
            # 该编码可能没参加活动(抽屉无活动信息), 记录为空活动
            records[code]["activity"] = {"activityType": "无活动", "discountRule": "", "note": "抽屉无活动明细, 商品可能未参加活动"}
            print(f"    ⚠️  {code}: 抽屉无活动明细(可能未参加活动), 已标记")

    # 恢复全量列表
    reset_search(cdp)

    # 写回
    data["records"] = list(records.values())
    in_path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")

    has_act = sum(1 for r in records.values() if r.get("activity"))
    print(f"\n==> 完成, 活动明细 {has_act}/{len(records)} ({has_act/len(records)*100:.1f}%)")


if __name__ == "__main__":
    main()
