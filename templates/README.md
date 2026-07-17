# 可复用模板

本目录放跨 workflow 复用的配置/脚本模板。每个模板都是**占位符版本**，复制后填入你自己的值即可。

## 模板清单

- `.env.example`：环境变量模板（飞书 token 等，复制为 `.env` 后填值）
- `field_registry.example.json`：field_id 字段注册表空模板（首次同步自动生成，一般不用手填）

> 各 workflow 自己的配置模板在 `workflows/<名字>/config/` 下（如 `tables.example.yaml`）。
