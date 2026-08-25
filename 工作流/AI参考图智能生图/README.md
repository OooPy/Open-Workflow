# AI 参考图智能生图

把产品事实、参考图职责和镜头计划编译成逐图 Prompt，再通过 **ChatGPT 官网人工模式**或可选的 **OpenAI 官方 Images API 模式**完成图片生成、保存、校验和人工验收。

默认路线不控制浏览器、不读取登录态、不自动抓取 ChatGPT 输出。它只生成本地 Prompt 包，图片由人手动上传/下载，再显式导入。这是本项目最稳妥、最容易公开复用的模式。

## 能做什么

- 用 `ProductTruthSet` 锁定不能被模型改动的产品事实。
- 给每张参考图声明职责，避免不同视角互相覆盖。
- 按镜头计划生成一图一 Prompt、一图一预期文件名。
- 用 SQLite 保存不可漂移的配置、Prompt 和输出哈希，支持中断后续跑。
- 导入前先预览 Prompt → 文件映射；`--apply` 后才进行本地非覆盖复制。
- 检查图片格式、尺寸、画幅、SHA-256 和重复输出。
- 把机械校验与人的视觉/语义验收分开。
- 可选使用 OpenAI 官方 Images API；默认仍是 dry-run，付费请求需要两道显式闸门。

## 不做什么

- 不自动操作 ChatGPT 网页，不使用 CDP、Cookie、浏览器配置或自动下载。
- 不内置品牌、店铺、SKU、客户数据、真实 Prompt、真实参考图或内部风格词库。
- 不保证生成图语义正确；最终的身份、结构、左右方向、文字和商用合规必须由人验收。
- 不把运行中的配置、图片、SQLite 或 API 密钥提交到 Git。

## 五步快速开始

需要 Python 3.10 或更高版本。

### 1. 安装核心依赖

```bash
cd 工作流/AI参考图智能生图
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

### 2. 准备并校验配置

先运行不含真实素材的合成示例：

```bash
python scripts/ai_image_workflow.py validate \
  --config examples/fictional_product/product.yaml
```

真实任务请复制模板到忽略 Git 的本地文件，然后只使用你有权处理的参考图：

```bash
cp config/workflow.example.yaml workflow.local.yaml
# 编辑 workflow.local.yaml，并把 PNG/JPEG/WebP 参考图放在配置文件同级 references/
python scripts/ai_image_workflow.py validate --config workflow.local.yaml
```

路径必须是相对于配置文件的便携路径，不能使用绝对路径或 `..`。

### 3. 生成 Prompt 包

```bash
python scripts/ai_image_workflow.py prepare --config workflow.local.yaml
```

任务目录会包含：

```text
runs/<task-id>/
├── manifest.json
├── manual-web-checklist.md
├── prompts/
├── inbox/
└── outputs/
```

相同 `task.id` 与相同内容可重复执行；若配置或 Prompt 漂移，程序会拒绝覆盖并要求使用新的 `task.id`。

### 4. 在 ChatGPT 官网人工生成并导入

打开任务里的 `manual-web-checklist.md`，按顺序人工上传参考图、逐条粘贴 Prompt，并把选中的图片保存到 `inbox/` 指定文件名。

先做只读预览：

```bash
python scripts/ai_image_workflow.py import-outputs --config workflow.local.yaml
```

核对数量、来源、目标、尺寸和 SHA-256 后，再执行本地导入：

```bash
python scripts/ai_image_workflow.py import-outputs \
  --config workflow.local.yaml \
  --apply
```

导入不覆盖不同内容的旧文件；中途失败后可直接重跑，已登记的同一输出会复用。

### 5. 回读、人工验收并完成

```bash
python scripts/ai_image_workflow.py verify --config workflow.local.yaml

# 人工确认身份与视觉语义后再执行：
python scripts/ai_image_workflow.py complete \
  --config workflow.local.yaml \
  --confirmed-by human-reviewer \
  --evidence visual-review-passed

python scripts/ai_image_workflow.py status --config workflow.local.yaml
```

建议 `confirmed-by` 只写角色，不写真实姓名；`evidence` 写不含个人或客户信息的简短证据。

## ProductTruthSet 怎么写

配置中的信息分为四层：

| 层 | 作用 | 例子 |
|---|---|---|
| `product.immutable_facts` | 所有图片都不能改变的客观事实 | 颜色、轮廓、结构、五金位置 |
| `references.identity[].role` | 每张参考图负责证明什么 | 正面轮廓、侧面厚度、底部结构 |
| `shots[]` | 每张图自己的职责 | 场景、构图、光线、画幅、数量 |
| `prompt_rules` | 全任务统一要求与禁区 | 写实、无水印、无重复产品 |

Agent 应先把用户信息整理成真实、可观察、互不冲突的事实，再写场景语言。不要把猜测写进 `immutable_facts`，也不要把任务编号、内部路径或追踪标签渲染进最终 Prompt。

## 可选：OpenAI 官方 Images API

API 模式适合需要无人值守续跑的场景，但会向第三方发送 Prompt 和参考图，并可能产生费用。先安装可选依赖，把配置改为 `task.mode: openai_api`，再 `prepare`：

```bash
pip install -r requirements-api.txt
python scripts/ai_image_workflow.py prepare --config workflow.local.yaml
python scripts/ai_image_workflow.py generate-api --config workflow.local.yaml
```

上一步只输出精确请求预览，不调用 API。确认请求数量、模型、尺寸和目标路径后，再在当前终端临时设置密钥与确认闸门：

```bash
export OPENAI_API_KEY="your-key"
export OPEN_WORKFLOW_IMAGE_API_APPROVED="BOSS_CONFIRMED"
python scripts/ai_image_workflow.py generate-api \
  --config workflow.local.yaml \
  --apply
unset OPENAI_API_KEY OPEN_WORKFLOW_IMAGE_API_APPROVED
```

有参考图时使用官方图片编辑端点；无参考图时使用图片生成端点。默认模型是可配置的 `gpt-image-2`，尺寸来自 `api.size_by_aspect_ratio`。为保证下载后机械 QC 与请求画幅一致，当前 API 路径只接受官方尺寸对应的 `1:1`、`2:3`、`3:2`；其他画幅请走人工模式并自行确认裁切。模型、参数、价格和政策会变化，执行前请核对 [OpenAI 图片生成官方文档](https://developers.openai.com/api/docs/guides/image-generation) 与 [gpt-image-2 模型页](https://developers.openai.com/api/docs/models/gpt-image-2)。

## 状态与恢复

```text
PREPARED  -> 所有输出已登记 -> GENERATED -> 人工语义验收 -> COMPLETED
```

- 真相源是配置快照、Prompt 哈希、输出哈希和本地 SQLite，不是终端最后一行文字。
- 每个 API 输出成功后立即落盘并登记；失败时保留已成功部分，重跑只处理缺失 Prompt。
- 不自动覆盖冲突文件，也不自动替换同一 `task.id` 的配置。
- `runs/`、`.env*`、`*.local.yaml` 和 SQLite 均已忽略；提交前仍应运行敏感信息扫描。

## 测试

```bash
pip install -r requirements-dev.txt
pytest -q
ruff check src scripts tests
```

测试不会调用 OpenAI API，也不会操作浏览器。

## 安全与第三方边界

- 安全说明见 [SECURITY.md](SECURITY.md)。
- 数据流、费用和服务条款边界见 [THIRD_PARTY_SERVICES.md](THIRD_PARTY_SERVICES.md)。
- 本项目代码按仓库根目录 Apache-2.0 许可证开放；你的参考图、生成图以及第三方服务仍受各自权利和条款约束。
