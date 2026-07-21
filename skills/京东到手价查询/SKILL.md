---
name: 京东到手价查询
description: 抓取京东商家后台 market-risk（营销价格风险）页面的商品编码 + 普惠到手价 + 理论最低价 + 活动明细, 去重后写入飞书电子表格 A-F 六列（商品ID/到手价/活动名/优惠力度/起止时间）。触发词: 京东到手价 / 到手价查询 / 普惠到手价 / market-risk 价格。
---

# 京东到手价查询

## 这个 skill 解决什么问题

京东商家后台 `market-risk`（营销价格风险）页面有全店商品的「普惠到手价」和「理论最低价」, 但页面上只能一页页翻看, 没有导出功能。本 skill 用 CDP 自动抓取全量数据, 按商品编码去重, 同编码第一次出现时点开「价格详情」抽屉抓活动明细, 最终整列覆盖写入飞书电子表格 A-F 六列, 给运营 / 比价 / 破价监控提供数据底座。

## 目标

CDP 连接已登录的京东商家后台 `market-risk` 页面 → 切换 100 条/页 → 逐页抓取商品编码、普惠到手价、理论最低价 → 同编码第一次出现时点开「价格详情」抽屉抓活动名称/类型/优惠力度/起止时间 → 按商品编码去重 → 写入飞书表 A-F 六列。

## 前置条件

1. **启动带 CDP 的 Chrome**（关键, 否则脚本连不上）。跨平台, 自动判断 Mac / Windows:

   ```bash
   python "skills/京东到手价查询/scripts/launch_chrome.py" --port 9222
   ```

   - 脚本自动按平台选 Chrome 路径: Mac = `/Applications/Google Chrome.app/...`; Windows = `%ProgramFiles%\...\chrome.exe`。
   - 用独立 `--user-data-dir`（`<REPO_ROOT>/.chrome-jd-profile`）, 登录态持久化, 不影响日常 Chrome。
   - **不需要** `--remote-allow-origins`: 脚本用 `suppress_origin=True` 绕过 Chrome 149 的 origin 检查（详见已知坑）。
   - 依赖 `websocket-client`: `python -m pip install websocket-client`。

2. **京东商家后台已登录**: 首次在新 profile 里需扫码登录; 之后 profile 持久化 cookie, 无需重复登录。脚本会自动检测, 未登录时提示「请在 Chrome 窗口扫码登录」。登录后手动导航到 `https://shop.jd.com/jdm/mkt/market/market-risk`。

3. **飞书已配置**: 见 README.md 第 2 步（`config/feishu.yaml` + `.env` + `lark-cli login`）。真实写入需环境变量 `OPEN_WORKFLOW_EXTERNAL_WRITE_APPROVED=BOSS_CONFIRMED`。

## 输出目标

### 飞书电子表格（默认）

由 `config/feishu.yaml` 指定目标 spreadsheet_token + sheet_id, 6 列:
- A=商品ID（商品编码）
- B=普惠到手价
- C=活动名称（如「单品促销」）
- D=优惠力度（如「一口价438.00」）
- E=开始时间
- F=结束时间

写入方式: **A-F 六列从第 2 行起整列覆盖写**, 第 1 行表头补 C-F 列名。时间列(E/F)用小批量(50行/批)写, 大批量(200)会触发飞书限制失败。

### 本地 JSON（抓取中间产物）

- 路径: `skills/京东到手价查询/output/result.json`
- 含全字段: 商品编码、SKU ID、京东价、普惠到手价、理论最低价、单促价、活动明细（名称/类型/ID/优惠力度/促销金额/起止时间）

## 数据规则

1. **商品编码去重**: 同一编码下多个 SKU（不同尺码）只保留**首个出现**的到手价。京东页面一编码多 SKU 时到手价通常相同。
2. **活动明细只抓一次**: 同一编码只在第一次出现时点开抽屉抓活动信息, 其余 SKU 跳过抽屉（省时间）。
3. **到手价为空跳过**: 没参加活动、无普惠到手价的商品不写入飞书。
4. **数字格式**: 到手价、京东价等价格存为字符串数字（如 `"578.00"`）, 去掉 ¥ 符号。

## 执行流程

### 步骤 0: 启动 CDP Chrome 并登录（首次）

跨平台启动（自动判断 Mac / Windows）:

```bash
python "skills/京东到手价查询/scripts/launch_chrome.py" --port 9222
```

在弹出的窗口扫码登录京东商家后台（脚本默认直接打开 `market-risk` 页面, 未登录时会跳到登录页）。确认地址栏是 `shop.jd.com/jdm/mkt/market/market-risk` 而非 passport 登录页。

### 步骤 1: 抓取

```bash
python "skills/京东到手价查询/scripts/scrape_jd.py" --out "skills/京东到手价查询/output/result.json"
```

可选参数:
- `--max-pages N`: 只抓前 N 页（N=0 不限制, 默认 0; 测试用 `--max-pages 1`）。
- `--no-detail`: 不点抽屉, 只抓到手价（快, 约 75 页几分钟; 加抽屉则按去重编码数点 N 次抽屉, 慢）。
- `--resume`: 断点续跑, 读已有 result.json 跳过已抓编码（配合每页增量保存, 中断后可多次续跑拼完整）。
- `--refresh-detail`: **只重抓活动明细**, 保留已有到手价。对 activity 为空的编码点抽屉, 已有活动的跳过（增量）。适合「到手价已抓全、明细没抓全」时补抓。
- `--port 9222`: CDP 端口（默认 9222）。

**推荐跑法**（京东抽屉连续操作易失效, 详见已知坑）:
1. 先 `--no-detail --resume` 快速跑完全部页, 拿到所有编码+到手价（几轮, 每轮超时后续跑）。
2. 想要活动明细再用 `--refresh-detail` 多轮补抓（每轮自动回第1页从头翻, 只对无 activity 的编码点抽屉; 受京东页面限制, 单轮约能抓 50-100 个, 需多轮累积）。
3. 抽屉连续失败 5 次会自动重导航 market-risk 重置页面状态（但重导航后翻页回来成本高, 整体仍慢）。

脚本自动: **回第 1 页**（京东排序不固定, 上次可能停在末页）→ 切 100 条/页 → 逐页抓 → 同编码点一次抽屉（失败重试3次）→ 翻下一页直到最后一页 → 每页增量保存 JSON → 输出最终 JSON。

### 步骤 2: 预览（必做）

```bash
python "skills/京东到手价查询/scripts/write_feishu.py" --in "skills/京东到手价查询/output/result.json"
```

打印待写入条数、活动明细覆盖率和样本, 不真实写入。

### 步骤 3: 确认后写入（需令牌）

```bash
OPEN_WORKFLOW_EXTERNAL_WRITE_APPROVED=BOSS_CONFIRMED \
  python "skills/京东到手价查询/scripts/write_feishu.py" \
  --in "skills/京东到手价查询/output/result.json" --apply
```

整列覆盖写飞书 A-F 六列（商品ID/到手价/活动名/优惠力度/起止时间）, 第1行补 C-F 表头。

> Windows PowerShell 设环境变量: `$env:OPEN_WORKFLOW_EXTERNAL_WRITE_APPROVED="BOSS_CONFIRMED"`。

## 关键脚本

- `scripts/launch_chrome.py` — 跨平台 CDP Chrome 启动器: 自动判断 Mac / Windows, 用独立 profile 启动并等待 CDP 就绪。
- `scripts/cdp_client.py` — CDP 助手: `suppress_origin=True` 解 Chrome 149 的 403; `connect_to_url` 复用已有 tab; `click_at` 真实鼠标点击; `eval` 执行 JS。
- `scripts/scrape_jd.py` — 抓取主脚本: 切 100 条/页 + 翻页抓取 + 同编码点抽屉 + 去重 + 输出 JSON。
- `scripts/search_detail.py` — 按编码搜索抓单个活动明细（全量抓完后对漏抓编码补抓）。
- `scripts/write_feishu.py` — 飞书写入: 读 `config/feishu.yaml` 配置 + 调用 `feishu_sync_engine` 包写 A-F 六列。

## 京东页面元素定位（2026-06-18 验证, jd-pagination + element-ui 风格）

| 用途 | 选择器 |
|---|---|
| 商品编码 | 行 td[0] 内 `.style-label`, 文本 `商品编码: <14位数字>` |
| SKU ID | 行 td[0] 内 `.sku-label`, 文本 `SKU ID: <14位数字>` |
| 京东价 | `td[1] .price` |
| 普惠到手价 | `td[2]` 内 `.promo-price-item` 里 label=`普惠到手价` 的 `.price` |
| 理论最低价 | `td[2]` 内 `.promo-price-item` 里 label=`理论最低价` 的 `.price` |
| 每页条数选择器 | `.jd-pagination input.jd-input__inner`; **点开后用 `aria-controls` 属性精确定位对应下拉**（见已知坑）, 选文本 `100条/页` |
| 下一页 | `.jd-pagination .btn-next`（最后一页 disabled） |
| 当前页码 | `.jd-pagination .is-active.number` |
| **价格详情抽屉（open 态）** | 点 td[4] 的 `.jd-link`; **必须读 `.jd-drawer.open .jd-drawer__body`**（页面上有多个隐藏的 `.jd-drawer`, 直接 `.jd-drawer__body` 会命中隐藏的 help/feedback 抽屉读空内容） |

## 已知坑

| 踩坑 | 解决 |
|------|------|
| Chrome 149 连 CDP 报 403 Forbidden（rejected origin） | websocket-client 加 `suppress_origin=True` 不发 Origin 头; **不需要** `--remote-allow-origins=*`（该 flag 在 PowerShell/cmd 的 `*` 会被通配符处理传不进去） |
| `/json/new` 新建 tab 后页面不加载（about:blank） | 改用复用已有 tab + `Page.navigate` 驱动 |
| **每页条数下拉点开后, `querySelectorAll('.jd-select-dropdown__item')` 命中的是分类筛选器而非分页器**（页面上有多个下拉） | 用分页器 input 的 `aria-controls` 属性精确定位它对应的下拉选项列表; 兜底找「可见且含100条/页」的 dropdown。见 `set_page_size_100` |
| **`.btn-next` 坐标点击（dispatchMouseEvent）无效, 页面不翻页** | 改用 DOM `.click()` 点按钮; 点后**轮询首行编码变化**确认翻页生效, 不靠固定 sleep 或读 `currentPage`（DOM 时序不可靠） |
| element-ui 翻页后 `currentPage` DOM 更新有延迟, 误判结束 | 不用 `currentPage >= totalPages` 判断结束; 用「btn-next disabled」或「连续 2 页首编码相同」判定真正结束 |
| **京东后台默认排序不固定, 且上次抓取可能停在最后一页（如第75页）, 下次启动直接翻页失败** | 脚本启动后**先检测当前页码, 非第1页则点页码「1」翻回首页**再开始抓。见 `scrape` 的回首页逻辑 |
| **抽屉选择器 `.jd-drawer__body` 命中页面上隐藏的 help/feedback 抽屉, 读空内容 → 活动明细全丢** | 锁定 `.jd-drawer.open .jd-drawer__body`（只有 open 态的价格详情抽屉） |
| **抽屉上半部分（商品信息）先加载, 下半部分（活动明细: 活动id/优惠力度/时间）异步加载更慢; 轮询只验「含编码」会在活动未加载时就读, 解析出空** | 轮询条件必须含「活动id」或「优惠力度」字样才读, 确保活动明细已加载 |
| **抽屉真实文本结构无「促销」独立行, 原 `parse_drawer_detail` 假设的锚点不存在, 解析全失败** | 重写解析器: 以「活动id:」为锚点, 前一行是活动类型（如「单品促销」）, 键值行（优惠力度/开始时间/结束时间）按冒号切。见 `parse_drawer_detail` |
| **抽屉连续操作 ~50 次后页面状态退化, 抽屉打不开/读不到内容（京东组件内存泄漏或反自动化）** | 单个抽屉失败重试 3 次; 连续失败 5 次触发**重导航 market-risk** 重置页面状态后从当前页继续。但仍受京东限制, 单轮约能抓 50-100 个活动明细, 需 `--refresh-detail` 多轮累积 |
| 全量抓取超时（后台 600 秒上限, 抽屉慢） | 脚本**每页增量保存** result.json; 支持 `--resume`/`--refresh-detail` 断点续跑; 或 `--no-detail` 先快速跑完全部页再用 `--refresh-detail` 补抽屉 |
| 商品编码与 SKU ID 都是 14 位数字易混 | 商品编码同款多码共享（需去重）; SKU ID 每码唯一。飞书「商品ID」列 = 商品编码 |
| 飞书 `+cells-set` 用 `--cells`（2D 对象数组 `[[{value:...}]]`）, 非 `--values` | 本 skill 改用 `+write --values`（2D 数组 `[[v,...],...]`）。见 `write_feishu.py` 的 `write_range` |
| **`+write` 写 200 行单次失败（请求体过大）** | `write_range` 分批写入, 默认每批 200 行 |
| **时间列（E/F）写 200 行/批会失败（飞书对时间字符串批量写入有限制）** | 时间列用小批量（50 行/批）; 价格/文本列 200 行/批仍可。见 `write_range` 的 `batch` 参数 |

## 历史演进

- 2026-06-18: v1, CDP 抓 market-risk 全量到手价 + 同编码点抽屉抓活动明细 + 飞书整列覆盖写（A/B 两列）。
- 2026-06-23: v2, 修复抽屉抓取 4 个 bug（`.open` 选择器 / 轮询等活动加载 / 重写解析器 / 可靠关闭）; 加启动回第1页、连续失败重导航、下拉 `aria-controls` 精准定位; 新增 `--refresh-detail` 增量补抓活动明细模式; 飞书写入扩展到 A-F 六列（加活动名/优惠力度/起止时间）, 时间列用 50 行/批。
- 2026-07-15: v3, 跨平台适配——新增 `launch_chrome.py` 自动判断 Mac / Windows 启动 CDP Chrome; SKILL.md 全部命令从 Windows PowerShell 改为跨平台 bash, Mac 直接可跑。
- 2026-07-21: 开源到 Open Workflow——`write_feishu.py` 配置驱动化（token 走 `config/feishu.yaml` + `.env` 占位）; import 切到 `packages/feishu_sync_engine`; 环境变量前缀统一为 `OPEN_WORKFLOW_`。
