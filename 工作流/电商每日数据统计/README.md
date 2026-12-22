# 电商每日数据统计｜下载流程

覆盖淘宝和京东日统清单里的 41 个登记项，以及千牛官方订单原件、自营旧库存明细两项关联来源。每次选一个报表 ID，独立保存原件和下载回执。历史、按需及财务报表也通过精确 ID 启用。

```powershell
python daily_reports.py --list
python daily_reports.py --list --platform jd
python daily_reports.py jd-settled-bills --describe
```

| 下载方式 | 覆盖范围 | 使用者需准备 |
| --- | --- | --- |
| 内置页面 | 淘宝商品排行和店铺关键词，京东 POP 的交易、流量、SPU，京东自营交易和 SPU | 对应平台已登录的独立 Chrome |
| 个人空间模板 | 淘宝店铺日报、店铺流量、商品流量、商品关键词 | 自己的生意参谋已保存分日报表 |
| 店铺页面配置 | 万相台、达摩盘、京准通、财务、库存、行业及其他页面报表 | 按店铺角色核对页面控件、筛选条件和下载中心，填写本机配置 |
| 授权连接器 | 聚水潭订单及千牛逐订单优惠 | 本机已授权的数据连接器。工作流负责接参、运行并保存原件 |

每个登记项在 `--describe` 中列出来源、日期口径和页面操作。可在 [下载清单](download_catalog.py) 查看全集。[下载配置示例](下载配置示例.md) 包括直接导出、下载中心、页面表格和授权连接器。

## 上手

1. 用 Python 3.11 或更新版本，在本目录执行 `python -m pip install -r requirements.txt`。
2. 网页下载需用独立 Chrome 配置登录。下面是 Windows PowerShell 示例，端口和路径可按本机调整。

   ```powershell
   & "$env:ProgramFiles\Google\Chrome\Application\chrome.exe" --remote-debugging-address=127.0.0.1 --remote-debugging-port=9319 --user-data-dir="$env:LOCALAPPDATA\OpenWorkflow\DailyReportsChrome"
   ```

3. 生意参谋个人空间设为分日、自动更新、最近 1 天。店铺日报、店铺流量、商品流量、商品关键词的默认模板名依次为「店铺级日报」「店铺流量来源数据」「商品日报级流量来源」「商品日报级搜索关键词」。商品表按需设置商品范围。可用 `--name` 指定自己的模板名。
4. 一次指定一张表和后台可见的精确店铺显示名。默认取北京时间昨日，时点快照默认当天。内置商智和生意参谋日更模板首次按昨日取数。日期窗按 `--describe` 中的日期字段配置 `--start` 和 `--date`。

   ```powershell
   python daily_reports.py taobao-product-keywords --port 9319 --shop "样品店"
   python daily_reports.py jd-flow-sources --port 9319 --shop "样品店"
   python daily_reports.py taobao-wxt-product --port 9319 --shop "样品店" --profile wxt-product.local.json
   ```

5. 查看 `output/<业务日或日期窗>/<店铺标识>/<报表ID>/` 下的原件和回执。可用 `--out` 指定本地目录。需要对淘宝店铺、流量、商品及商智概况、流量、SPU 做额外的表头与日期校验时，可用 `--check-table` 调用已有的离线报表处理工具。

## 权限、等待和续查

- 网页下载使用当前 Chrome 账号权限。平台要求登录、验证或授权时，由使用者按正常流程处理。
- 支持下载中心的流程会记录提交前的任务身份。用同一报表、日期、店铺和配置重跑时会先续查原任务。京东已结算的交易汇总和费用明细保存在同一个原工作簿。
- 回执记录源文件及校验值。页面表格模式只保存核对范围后的当前可见行。分页、有虚拟滚动或需完整原件的表应使用平台文件导出或授权连接器。
- 真实报表、回执和 `*.local.json` 配置保存在使用者本机。生产调度、入库及利润统计由使用者自行接入。

## 开发验证

安装 pytest 和 Playwright Chromium，再运行 `python -m pytest -q tests`。测试使用模拟平台页面、下载队列及虚构文件。
