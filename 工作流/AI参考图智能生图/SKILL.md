---
name: ai-reference-image-workflow
description: 将产品信息和参考图整理为 ProductTruthSet，编译逐图 Prompt，并通过 ChatGPT 官网人工模式或可选 OpenAI 官方 Images API 完成可恢复的生图、导入、QC 与人工验收。
---

# AI 参考图智能生图

## 触发条件

用户要求“根据商品/对象信息写提示词并生图”“参考图生图”“把生图流程跑起来”或“生成一组身份一致的图片”时使用。

只查看、审查、比较或输出候选时保持只读；用户明确要求制作或执行后，才创建本地配置和运行目录。网页/API 外部动作仍按下面的独立闸门处理。

## 唯一入口

```bash
python scripts/ai_image_workflow.py <command> --config <yaml>
```

不要另写平行脚本。先读本项目 `README.md`，复用 `config/workflow.example.yaml`。

## 执行顺序

1. 从用户提供的文字和已授权参考图中提取可观察事实，建立 `ProductTruthSet`。
2. 为每张参考图写唯一职责；不确定的细节不进入不可变事实。
3. 把每个输出拆为独立 `shot`，明确职责、场景、构图、光线、画幅和数量。
4. 在真正生图前向用户预览：任务对象、参考图数量/顺序、输出数量、每张职责、模式和排除项。
5. 运行 `validate` 和 `prepare`。以生成的 `manifest.json` 和 SQLite 快照为事实源。
6. 默认采用 `manual_web`：由人手动上传参考图、粘贴 Prompt、选择并下载图片。不得用 CDP、Cookie、浏览器 profile 或程序化抓取 ChatGPT 输出。
7. `import-outputs` 先不带 `--apply` 展示精确映射；确认后才执行本地导入。
8. 运行 `verify`。机械 QC 通过后，必须由人检查身份、结构、方向、文字、物理合理性和用途合规，最后运行 `complete`。

## Prompt 合同

- Prompt 一图一份，不要求模型一次返回拼图或多图。
- ProductTruthSet 优先级高于场景美化；冲突时保持产品真实。
- 所有参考图表示同一对象，并按声明职责共同约束身份。
- 不把任务 ID、SKU、内部路径、客户/店铺名、追踪标签或凭据写入最终 Prompt。
- 不能从图片确认的事实，标记为未知或先向用户核实，禁止臆造。

## 外部服务闸门

### ChatGPT 官网模式（默认）

- 只生成执行清单，不自动控制网页，不读取或下载网页输出。
- 用户/人工操作者负责登录、上传、生成、候选选择和保存。
- 只有保存后的本地文件进入本项目导入流程。

### OpenAI API 模式（可选）

- 配置必须明确为 `task.mode: openai_api`。
- 先运行无 `--apply` 的 `generate-api`，展示模型、请求数、参考图数、尺寸、目标文件和费用影响。
- 执行必须同时具备 `--apply`、`OPEN_WORKFLOW_IMAGE_API_APPROVED=BOSS_CONFIRMED` 和环境变量 `OPENAI_API_KEY`。
- 不在回复、日志、配置、测试或 Git 中回显/保存密钥。
- API 失败时回读 SQLite 和输出目录，只续跑缺失项，避免重复计费。

## 验收

- `verify` 返回 `ok: true`，已验证数量等于 Prompt 数量。
- 状态只有在带人工角色和证据的 `complete` 后才是 `COMPLETED`。
- 运行产物留在 `runs/`，不得作为开源示例提交。
