# 01 - 日报数据同步到飞书

把「每日操作库」的数据（多维表格或本地 DuckDB），**append_only 追加**到飞书电子表格的「长期历史库」。数据进入历史库后不可变（只增不改），适合做日报归档、趋势分析的数据底座。

这是 Open Workflow 的**第一个完整 workflow 项目**，也是后续其他 workflow 的参考样板。

## 这个 workflow 解决什么问题

日常运营场景：每天产生新数据（销售、流量、库存等），你需要
- 一个**当日操作库**：运营每天往里写、改、看
- 一个**长期历史库**：只增不改，存几年的完整记录，用于趋势分析和报表

本 workflow 自动把当日操作库的数据追加到长期历史库，并保证：
- ✅ 不覆盖已有数据（append_only + 唯一键冲突检测）
- ✅ 字段改名/换序不串列（field_id 锚点对齐）
- ✅ 写入超容量自动拒绝（容量门禁）
- ✅ 写完自动回读校验（写后复核）
- ✅ 默认 dry-run 预览，`--apply` 才真写

## 数据流模式

本 workflow 支持两种数据源，对应两个脚本：

```
模式 A：多维表/本地库 → 电子表格（长期库）        → sync_to_feishu_sheets.py
模式 B：多维表 → 多维表（操作库 → 历史库，都是 Bitable）→ sync_from_base.py
```

编排器 `run_daily.py` 负责把「下载本地数据」+「同步飞书」串成一条流水线。

## 快速开始（5 步上手）

### 第 1 步：装环境

```bash
# 仓库根目录
pip install -r packages/feishu_sync_engine/requirements.txt
npm install -g @larksuite/cli     # 飞书 API 调用载体（必需）
lark-cli login                    # user 态授权（见 docs/飞书环境准备.md）
```

跑环境自检：
```bash
python scripts/check_env.py       # 在仓库根目录
```

### 第 2 步：在飞书建表

你需要两个飞书资产（具体步骤见 [`../../docs/飞书环境准备.md`](../../docs/飞书环境准备.md)）：
1. **源多维表**（或本地 DuckDB）：你的当日操作数据
2. **目标电子表格**：长期历史库（每张表对应一个 sheet）

### 第 3 步：填配置

```bash
cd workflows/01-日报数据同步飞书/config
cp tables.example.yaml tables.yaml      # 填入你的表信息
cp .env.example .env                    # 填入飞书 token
```

`tables.yaml` 里每张表一条规则，`${VAR}` 占位自动从 `.env` 读。

### 第 4 步：dry-run 预览

```bash
cd workflows/01-日报数据同步飞书
python scripts/run_daily.py --date 2026-07-17 --dry-run
```

dry-run 不写飞书，只打印「将要写哪些单元格」，确认无误后再真写。

### 第 5 步：真写

```bash
python scripts/run_daily.py --date 2026-07-17 --apply
```

## 只跑某个阶段

```bash
python scripts/run_daily.py --date 2026-07-17 --run-stage sync --dry-run   # 只同步
python scripts/run_daily.py --date 2026-07-17 --run-stage download          # 只下载
python scripts/run_daily.py --date 2026-07-17 --reset                       # 忽略幂等，强制重跑
```

## 直接用同步脚本（不走编排器）

```bash
# 模式 A：多维表/本地库 → 电子表格
python scripts/sync_to_feishu_sheets.py --date 2026-07-17 --config config/tables.yaml --dry-run
python scripts/sync_to_feishu_sheets.py --date 2026-07-17 --config config/tables.yaml --apply

# 模式 B：多维表 → 多维表
python scripts/sync_from_base.py --config config/tables.yaml --dry-run
python scripts/sync_from_base.py --config config/tables.yaml --apply
```

## 目录结构

```
01-日报数据同步飞书/
├── README.md                 # 本文件
├── config/
│   ├── tables.example.yaml   # 表配置模板（复制为 tables.yaml）
│   ├── .env.example          # 环境变量模板（复制为 .env）
│   ├── steps.yaml            # 【可选】下载阶段自定义命令（见 examples/）
│   └── field_registry.json   # field_id 注册表（首次同步自动生成）
├── scripts/
│   ├── run_daily.py          # 编排器：下载 → 同步（幂等、三阶段）
│   ├── sync_to_feishu_sheets.py  # 模式 A：→ 电子表格
│   └── sync_from_base.py     # 模式 B：多维表 → 多维表
├── tests/
│   ├── test_field_mapping.py # 字段对齐单测（零依赖，14 例）
│   └── conftest.py
├── state/                    # 编排器幂等账本（自动生成，gitignored）
└── examples/                 # 配置示例
```

## 验证安装

```bash
pytest tests/ -q              # 应看到 14 passed
```

## 适配你自己的业务

本 workflow 不绑定任何平台/店铺/品牌。要接入你的数据：
1. 数据在飞书多维表 → 用 `source_type: bitable`
2. 数据在本地数据库 → 用 `source_type: local_duckdb`（或参考 `sync_to_feishu_sheets.py` 扩展其他源）
3. 下载阶段有自定义命令 → 填 `config/steps.yaml`（见 `examples/steps.example.yaml`）

## 设计文档

- 字段对齐原理（field_id 锚点）：见 `tests/test_field_mapping.py` 的四类场景
- 安全模式（dry-run/容量门禁/append_only/写后复核）：见各脚本顶部 docstring
- 引擎能力清单：见 [`../../packages/feishu_sync_engine/README.md`](../../packages/feishu_sync_engine/README.md)
