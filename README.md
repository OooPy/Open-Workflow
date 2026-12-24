# Open-Workflow

可公开开放的工作流仓库。把经过实战验证的自动化工作流，**脱敏后**开放给任何人使用——clone 下来，换上你自己的配置，本地就能跑。

## 适合谁

- 想自动化日常数据同步、报表生成、平台操作的人
- 不想从零造轮子，想直接复用成熟工作流的人
- 即使是新手，照着 README 也能跑起来的人

## 快速开始

```bash
# 1. clone
git clone https://github.com/OooPy/Open-Workflow.git
cd Open-Workflow

# 2. 选一个项目，按它自己的 README 安装最小依赖
#    示例：AI 参考图智能生图（无需 Node.js / lark-cli）
cd 工作流/AI参考图智能生图
pip install -r requirements.txt
#    按项目 README.md 的 5 步上手

# 日报同步等需要连接飞书的项目可从仓库根目录检查 lark-cli 环境
# python scripts/check_env.py
```

想先跑一个不需要账号的例子，可以在仓库根目录用 Python 3.10+ 执行下面的命令。示例使用虚构记录，应返回一条有效记录和空的问题列表。

```bash
python skills/飞书多维表字段格式/scripts/check_fields.py skills/飞书多维表字段格式/examples/sample.json
```

下表从「上架资料历史合并」到「相册短片裁切与片单检查」的 40 个技能都提供离线示例和测试。按各自 README 安装依赖，再从对应技能目录运行 `python -m pytest -q tests`。在智能体中使用时，请保留整个技能目录和其中的 `SKILL.md`，以便找到脚本、模板和样例。

核对销售或投放数据时，可以先在下表选择平台报表工具，检查本地导出的文件，再根据单品经营诊断的示例整理字段。商品图文策划、分镜节奏预演和相册裁切检查都可单独使用。各工具的输入格式见对应示例。

想整理商品素材，可以先用「商品素材索引」查缺图，再用「商品图片质检」检查相似图，最后用「详情页拼接与切片」准备交付。每一步都可以单独使用。首次试用请先跑虚构示例，真实账单、平台导出和媒体文件请保存在仓库外。

## 目录结构

```
Open-Workflow/
├── README.md
├── docs/
│   ├── 飞书环境准备.md         # 小白向：lark-cli 安装 + 飞书应用授权全流程
│   └── 开放迁移指南.md         # 往本仓库加内容前的脱敏检查清单
├── packages/                    # 可复用工具包（各项目共享）
│   └── feishu_sync_engine/     #   飞书同步引擎（读写电子表格/多维表/云文档）
├── skills/                      # 【技能类项目】每个子文件夹一个可复用的自动化技能
│   ├── 01-日报数据同步飞书/     #   日报数据 → 飞书长期库
│   ├── 上架资料历史合并/         #   Excel 资料归档
│   └── …                        #   完整列表见下方
├── 工作流/                      # 【工作流类项目】多步骤编排的完整流程
│   └── AI参考图智能生图/         #   ProductTruthSet → Prompt → 生图 → QC
├── 智能体/                      # 【智能体类项目】AI agent 配置与提示词
├── templates/                   # 可复用配置模板
└── scripts/                     # 通用工具脚本
    └── check_env.py            #   环境自检
```

### 项目归类规则（硬性要求）

新项目必须放进三个父文件夹之一，**每个项目独占一个子文件夹**：

| 父文件夹 | 放什么 |
|---|---|
| `skills/` | 可复用的自动化技能（单一目标、可独立调用的工具/脚本） |
| `工作流/` | 多步骤编排的完整流程（串联多个技能/阶段） |
| `智能体/` | AI agent 配置、提示词、行为定义 |

## 现有项目

| 项目 | 归类 | 做什么 | 文档 |
|---|---|---|---|
| 01-日报数据同步飞书 | skills | 把每日数据（多维表/本地库）append_only 归档到飞书长期历史库 | [README](skills/01-日报数据同步飞书/README.md) |
| 电商每日数据统计 | 工作流 | 查询并按单表运行淘宝和京东日统下载流程，保存本地原件与回执 | [README](工作流/电商每日数据统计/README.md) |
| 批量AB测图 | skills | 按商品 ID 和货号上传方图，开启千牛免费测图并核对生效素材，按图包日期选择是否入账 | [README](skills/批量AB测图/README.md) |
| 淘宝订单优惠明细 | skills | 用自己的千牛登录会话按订单号只读提取优惠名称、金额和层级 | [README](skills/淘宝订单优惠明细/README.md) |
| 京东 POP 商品上架 | skills | 核对商品和 SKU 资料，按草稿、提交暂不上架或在售目标操作并回读 | [README](skills/京东POP商品上架/README.md) |
| 京东自营批量发品 | skills | 核对自营类目原生模板与鞋类图片 ZIP，逐包上传并回读导入任务 | [README](skills/京东自营批量发品/README.md) |
| 京东到手价查询 | skills | CDP 抓取京东商家后台 market-risk 全量普惠到手价 + 活动明细, 写入飞书电子表格 A-F 六列 | [README](skills/京东到手价查询/README.md) |
| AI参考图智能生图 | 工作流 | 把产品事实和参考图职责编译为逐图 Prompt，支持 ChatGPT 官网人工模式与可选 OpenAI 官方 API，含幂等状态、导入、QC 和人工验收 | [README](工作流/AI参考图智能生图/README.md) |
| 淘宝上架资料生成 | skills | 按完整货号匹配唯品会和采购资料，导出淘宝纯值款式表并提示缺项 | [README](skills/淘宝上架资料生成/README.md) |
| 上架资料历史合并 | skills | 预览多份上架资料的重复项和公式风险，按计划合并纯值，备份后回读 | [README](skills/上架资料历史合并/README.md) |
| 新货号视觉属性表制作 | skills | 根据货号匹配本地图片，在 Excel 副本中生成缩略图并列出缺图项 | [README](skills/新货号视觉属性表制作/README.md) |
| 淘宝品牌新享统计 | skills | 核对活动明细与汇总，生成并回读 Excel 报表 | [README](skills/淘宝品牌新享统计/README.md) |
| 淘宝智能优惠统计 | skills | 校验优惠明细分页与总数，汇总优惠数据 | [README](skills/淘宝智能优惠统计/README.md) |
| 淘宝关键词流量解析 | skills | 解析关键词流量指标，生成分级和建议价格报告 | [README](skills/淘宝关键词流量解析/README.md) |
| 货品定位卡 | skills | 将商品事实、受众与场景组织成可追溯的定位卡 | [README](skills/货品定位卡/README.md) |
| 视频脚本策划 | skills | 整理镜头、成片顺序和实拍顺序，核算拍摄预算 | [README](skills/视频脚本策划/README.md) |
| 项目开源与脱敏 | skills | 按文件清单预览敏感项和替换结果，生成独立的本地审阅目录 | [README](skills/项目开源与脱敏/README.md) |
| 电商上架模板 | skills | 检查上架资料、规格、库存和图片，对照本地商品快照 | [README](skills/电商上架模板/README.md) |
| 飞书多维表字段格式 | skills | 离线核对新增记录的字段类型、选项、时间和关联值 | [README](skills/飞书多维表字段格式/README.md) |
| 飞书多维表归档 | skills | 把完整记录快照存入本地 DuckDB，核对重复、历史冲突并离线查询。云端记录保持不变 | [README](skills/飞书多维表归档/README.md) |
| 货盘表指定货号插图 | skills | 按指定货号给 Excel 空白行补缩略图及原图链接。原生另存需 Windows 桌面 Excel | [README](skills/货盘表指定货号插图/README.md) |
| 生意参谋商品流量批量下载 | skills | 按商品拆分下载任务，续下缺批，检查商品与日期覆盖后合并流量来源报表 | [README](skills/生意参谋商品流量批量下载/README.md) |
| 京东商品关键词排名 | skills | 核对分日报表是否齐全，按商品和搜索词整理排名及较前日变化 | [README](skills/京东商品关键词排名/README.md) |
| 万相台操作记录同步 | skills | 用操作快照核对推广调整历史，去重、补漏并生成本地台账 | [README](skills/万相台操作记录同步/README.md) |
| 商品素材索引 | skills | 按完整货号和颜色检索本地图片与视频，列出缺失素材 | [README](skills/商品素材索引/README.md) |
| 商品视频匹配与批量打包 | skills | 检查视频时长、分辨率和重复内容，按商品或货号分批打包并回读 ZIP | [README](skills/商品视频匹配与批量打包/README.md) |
| 小红书商单制作 | skills | 把商家简报、路线文案和图片槽位整理成制作单，管理修订和 PSD 验收 | [README](skills/小红书商单制作/README.md) |
| 剪映草稿编辑 | skills | 检查剪辑时间线和素材，按需生成可导入的本地草稿包 | [README](skills/剪映草稿编辑/README.md) |
| 家庭记账 | skills | 合并微信和支付宝账单，核对退款和重复流水，按类别汇总净支出 | [README](skills/家庭记账/README.md) |
| 商品图片质检 | skills | 检查坏图、近似图和图片质量，保留原件供人工复核 | [README](skills/商品图片质检/README.md) |
| 详情页拼接与切片 | skills | 将详情图自然排序、统一宽度并连续分片，核对输出数量和字节大小 | [README](skills/详情页拼接与切片/README.md) |
| 商品标题生成 | skills | 按给定类目、确认年份和属性优先级生成标题，保留已有标题并列出冲突 | [README](skills/商品标题生成/README.md) |
| 跨店潜力商品分析 | skills | 按货号对照两个货盘，找出缺款并比较不同销量组的属性分布 | [README](skills/跨店潜力商品分析/README.md) |
| 单品经营诊断 | skills | 汇总单品销售、流量、付费、利润趋势和关键词，标出资料缺口 | [README](skills/单品经营诊断/README.md) |
| 退款原因交叉分析 | skills | 比较退款选项与匿名反馈的主题分布，列出需要进一步核查的线索 | [README](skills/退款原因交叉分析/README.md) |
| 售后订单统计与去重 | skills | 按店铺和订单核对最新售后状态，区分待处理项与冲突 | [README](skills/售后订单统计与去重/README.md) |
| 京东商智报表处理 | skills | 核对交易概况、商品销售和多级渠道报表，避免流量重复统计 | [README](skills/京东商智报表处理/README.md) |
| 淘宝生意参谋报表处理 | skills | 检查店铺日报、商品排行、店铺流量来源的日期与字段 | [README](skills/淘宝生意参谋报表处理/README.md) |
| 淘宝万相台推广报表分析 | skills | 核对账户、场景、计划、商品、人群、内容、地域七类投放报表 | [README](skills/淘宝万相台推广报表分析/README.md) |
| 淘宝达摩盘数据处理 | skills | 解析商品级与店铺级报表，核对日期、主键和比例字段 | [README](skills/淘宝达摩盘数据处理/README.md) |
| 得物商品销售日报处理 | skills | 核对商品销售日报，检查数值格式与来源文件 | [README](skills/得物商品销售日报处理/README.md) |
| 本地 Office 自动化 | skills | 本地预览 Excel、CSV、TSV 和 Word，检查缺列，把模板字段填入 Word 副本 | [README](skills/本地%20Office%20自动化/README.md) |
| SKU 名单清洗与差异对比 | skills | 保留前导零，预览追加或替换将新增、移除、保留哪些 SKU | [README](skills/SKU%20名单清洗与差异对比/README.md) |
| 电商活动报价表核对 | skills | 按 SPU 对照两张报价与成本表，用自定义费用试算单件利润，列出缺项和冲突 | [README](skills/电商活动报价表核对/README.md) |
| 商品主图批量排版 | skills | 筛选图片、统一尺寸并叠加自备标志，输出到新目录 | [README](skills/商品主图批量排版/README.md) |
| 视频素材检索与整理 | skills | 按时间、描述、台词和地点检索本地素材清单，返回候选片段 | [README](skills/视频素材检索与整理/README.md) |
| 分镜节奏预演 | skills | 校验镜头依赖与时长，按画幅制作本地分镜预演 | [README](skills/分镜节奏预演/README.md) |
| 商品图文内容策划 | skills | 按商品属性安排多组图文的角色与拍摄角度，检查重复组合 | [README](skills/商品图文内容策划/README.md) |
| 相册短片裁切与片单检查 | skills | 检查竖屏裁切是否保留指定主体，核对镜头时长及片单 | [README](skills/相册短片裁切与片单检查/README.md) |

## 现有工具包

| 包 | 能力 | 文档 |
|---|---|---|
| feishu_sync_engine | 飞书电子表格/多维表/云文档的通用读写，含 dry-run 双闸、field_id 锚点、写后复核 | [README](packages/feishu_sync_engine/README.md) |

## 仓库定位与边界

- **放什么**：与具体店铺、平台账号、本机路径无关的通用工作流、方法论、模板、可复用脚本。
- **不放什么**：凭据/密钥、客户隐私、本机固定路径、平台账号信息、店铺经营数据。
- **脱敏原则**：所有 token / table_id / 店铺名 / 品牌 / 真实数据都不入库，用 `${VAR}` 占位 + `.env`（已 gitignore）。详见 [`docs/开放迁移指南.md`](docs/开放迁移指南.md)。

## 贡献新 workflow

想往本仓库加新的工作流？按 [`docs/开放迁移指南.md`](docs/开放迁移指南.md) 的清单逐项脱敏检查后再提交。
