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

# 飞书类项目另需 lark-cli，可在仓库根目录运行：
# python scripts/check_env.py
```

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
│   └── 01-日报数据同步飞书/     #   日报数据 → 飞书长期库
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
| 京东到手价查询 | skills | CDP 抓取京东商家后台 market-risk 全量普惠到手价 + 活动明细, 写入飞书电子表格 A-F 六列 | [README](skills/京东到手价查询/README.md) |
| AI参考图智能生图 | 工作流 | 把产品事实和参考图职责编译为逐图 Prompt，支持 ChatGPT 官网人工模式与可选 OpenAI 官方 API，含幂等状态、导入、QC 和人工验收 | [README](工作流/AI参考图智能生图/README.md) |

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
