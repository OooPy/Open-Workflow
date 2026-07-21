# 京东到手价查询

把京东商家后台 `market-risk`（营销价格风险）页面的全店商品**普惠到手价 + 理论最低价 + 活动明细**抓下来, 按商品编码去重, 写入飞书电子表格 A-F 六列。给运营比价、破价监控、活动复盘提供数据底座。

京东后台只让你一页页翻看到手价, 没有导出按钮; 全店几千个 SKU 手动抄不现实。本 skill 用 CDP 自动化解决。

> 这是 Open Workflow 的一个 **skill**（技能）: 单一场景的自动化能力。换上你的飞书表配置就能跑。

---

## 能做什么

- ✅ CDP 连接已登录的京东后台, 全量翻页抓「普惠到手价 / 理论最低价 / 单促价」
- ✅ 同一商品编码下多 SKU 自动去重, 只保留首个到手价
- ✅ 点开「价格详情」抽屉抓活动明细（活动名 / 类型 / 优惠力度 / 起止时间）
- ✅ 按商品编码断点续跑（`--resume`）和只补抓活动明细（`--refresh-detail`）
- ✅ 整列覆盖写飞书 A-F 六列, 时间列用小批量（50 行/批）绕开飞书限制
- ✅ 默认 dry-run 预览, `--apply` + 环境变量门禁（`OPEN_WORKFLOW_EXTERNAL_WRITE_APPROVED=BOSS_CONFIRMED`）才真实写入
- ✅ 跨平台: 自动判断 Mac / Windows 启动 CDP Chrome

## 不做什么

- ❌ 不做京东 API 调用（京东商家 OpenAPI 没有到手价接口, 只能页面抓）
- ❌ 不破解登录态（你自己在 Chrome 里扫码登录）
- ❌ 不写多平台（只针对京东 `market-risk` 页面 DOM）

---

## 快速开始（5 步上手）

### 第 1 步: 装环境

```bash
# 仓库根目录
pip install -r packages/feishu_sync_engine/requirements.txt
pip install websocket-client python-dotenv pyyaml   # 本 skill 额外依赖
npm install -g @larksuite/cli                         # 飞书 API 载体（必需）
lark-cli login                                       # user 态授权
```

> 详细飞书授权见 `docs/飞书环境准备.md`。

### 第 2 步: 配置飞书表

```bash
cd skills/京东到手价查询/config
cp feishu.example.yaml feishu.yaml
cp .env.example .env
```

打开飞书电子表格, 从 URL 拿到 `spreadsheet_token`, 用 `lark-cli sheets list --spreadsheet-token <token>` 拿 `sheet_id`, 填进 `.env`:

```
JD_PRICE_SPREADSHEET_TOKEN=你的电子表格token
JD_PRICE_SHEET_ID=你的sheet_id
```

表头保持这样（A/B 已有则只补 C-F）:

| A 商品ID | B 普惠到手价 | C 活动名称 | D 优惠力度 | E 开始时间 | F 结束时间 |
|---|---|---|---|---|---|

### 第 3 步: 启动 CDP Chrome 并登录京东

```bash
# 仓库根目录
python skills/京东到手价查询/scripts/launch_chrome.py --port 9222
```

弹出独立 Chrome 窗口（用独立 profile, 不影响你日常 Chrome）, 扫码登录京东商家后台。登录后确认地址栏是 `shop.jd.com/jdm/mkt/market/market-risk`。

### 第 4 步: 抓取

```bash
# 测试用, 只抓 1 页:
python skills/京东到手价查询/scripts/scrape_jd.py --max-pages 1

# 全量抓（不点抽屉, 快, 先拿全到手价）:
python skills/京东到手价查询/scripts/scrape_jd.py --no-detail

# 再补抓活动明细（多轮累积, 单轮约 50-100 个）:
python skills/京东到手价查询/scripts/scrape_jd.py --refresh-detail
```

抓取结果在 `output/result.json`。超时了加 `--resume` 续跑。

### 第 5 步: 写入飞书

```bash
# 预览（必做）:
python skills/京东到手价查询/scripts/write_feishu.py

# 真实写入:
OPEN_WORKFLOW_EXTERNAL_WRITE_APPROVED=BOSS_CONFIRMED \
  python skills/京东到手价查询/scripts/write_feishu.py --apply
```

> Windows PowerShell: `$env:OPEN_WORKFLOW_EXTERNAL_WRITE_APPROVED="BOSS_CONFIRMED"` 再跑。

---

## 数据规则

1. **商品编码去重**: 同一编码下多个 SKU（不同尺码）只保留首个出现的到手价。京东一编码多 SKU 时到手价通常相同。
2. **活动明细只抓一次**: 同一编码只在第一次出现时点开抽屉抓活动信息, 其余 SKU 跳过抽屉。
3. **到手价为空跳过**: 没参加活动、无普惠到手价的商品不写入飞书。

## 命令速查

| 命令 | 用途 |
|---|---|
| `launch_chrome.py --port 9222` | 启动带 CDP 的 Chrome 并打开 market-risk |
| `scrape_jd.py` | 全量抓取（到手价 + 活动明细） |
| `scrape_jd.py --no-detail` | 只抓到手价（快） |
| `scrape_jd.py --resume` | 断点续跑（跳过已抓编码） |
| `scrape_jd.py --refresh-detail` | 只补抓活动明细（保留已有到手价） |
| `scrape_jd.py --max-pages 1` | 测试用, 只抓 1 页 |
| `search_detail.py --in result.json --codes <编码>` | 按编码搜索抓单个活动明细 |
| `write_feishu.py` | 预览待写入数据（dry-run） |
| `write_feishu.py --apply` | 真实写入飞书（需环境变量门禁） |

## 目录结构

```
skills/京东到手价查询/
├── README.md                     # 本文件（5 步上手）
├── SKILL.md                      # 详细技术文档（含已知坑 16 条）
├── .gitignore                    # 排除 output/ config/feishu.yaml config/.env
├── config/
│   ├── feishu.example.yaml       # 飞书表配置模板（占位）
│   ├── .env.example              # 环境变量模板（占位）
│   ├── feishu.yaml               # 你填的真实配置（不进 git）
│   └── .env                      # 你填的真实 token（不进 git）
├── scripts/
│   ├── launch_chrome.py          # 跨平台 CDP Chrome 启动器
│   ├── cdp_client.py             # CDP 助手（绕 Chrome 149 origin 检查）
│   ├── scrape_jd.py              # 抓取主脚本（翻页 + 点抽屉 + 去重）
│   ├── search_detail.py          # 按编码搜索抓单个活动明细
│   └── write_feishu.py           # 飞书写入（调 feishu_sync_engine 包）
├── tests/
│   ├── test_parse_drawer.py      # 抽屉解析器 smoke 测试
│   └── test_launch_chrome.py     # find_chrome 跨平台测试
└── output/                       # 抓取中间产物 result.json（不进 git）
```

## 依赖

- **Python 3.10+**（用了 `str | None` 语法）
- `websocket-client`（CDP 连接）
- `python-dotenv`（加载 .env）
- `pyyaml`（读 config/feishu.yaml）
- `packages/feishu_sync_engine`（本仓库的飞书能力包）
- **npm**: `@larksuite/cli`（飞书 API 载体, 见 `docs/飞书环境准备.md`）

## 跨平台

- Mac / Windows 都支持（`launch_chrome.py` 自动判断平台选 Chrome 路径）
- Linux 暂未适配（Chrome 路径需手动加, 见 `launch_chrome.py:find_chrome`）

## 已知坑

详见 `SKILL.md` 的「已知坑」章节, 含 16 条踩坑 + 解法（Chrome 149 origin 检查 / 京东抽屉内存泄漏 / 飞书批量写限制等）。

## 许可

见仓库根目录 `LICENSE`。
