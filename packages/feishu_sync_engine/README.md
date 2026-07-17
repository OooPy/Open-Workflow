# feishu_sync_engine — 飞书同步引擎

可复用的飞书读写能力包。封装飞书电子表格、多维表格、云文档的通用读写能力，**不含任何业务表 ID 绑定**——`app_token` / `table_id` / `sheet_id` 全部由调用方作为参数或配置传入。

## 能力分层

| 子模块 | 能力 | 关键符号 |
|---|---|---|
| `lark_cli` | lark-cli 子进程封装（命令构建/执行/JSON解析/重试/profile） | `run_lark_json`、`run_lark_api_json`、`run_lark_capture` |
| `auth_guard` | 双栈鉴权统一预检（lark-cli + feishu-tool） | `ensure_lark_auth_ready`、`ensure_feishu_auth_ready` |
| `feishu_sheet` | 电子表格单元格读写/批量/注释 | `values_from_sheet`、`write_cells`、`set_cell_comments` |
| `feishu_sync` | 多维表格通用 CRUD + FeishuClient | `FeishuClient`、`FeishuSync`、`get_tenant_access_token` |
| `feishu_doc` | 云文档块树/文字/图片/内嵌表格读写 | `extract_text`、`download_image`、`create_document_blocks` |
| `feishu_reader` | 高层读取封装类 | `FeishuReader`（sheet/base/wiki 一体） |
| `field_mapping` | field_id 锚点字段映射（纯函数） | `reconcile_fields`、`build_row_by_field_id` |

## 安装依赖

```bash
# 1. Python 依赖
pip install -r requirements.txt

# 2. npm 工具（必需）——飞书 API 调用载体
npm install -g @larksuite/cli

# 3. 可选：图片下载 / 双栈鉴权
npm install -g feishu-mcp
```

详见 [`../../docs/飞书环境准备.md`](../../docs/飞书环境准备.md)。

## 快速用法

```python
from feishu_sync_engine import run_lark_json, FeishuReader

# lark-cli 子进程调用（需先 lark-cli login 授权）
result = run_lark_json(["base", "+record-list", "--app", "YOUR_BASE_TOKEN"])

# 高层读取
reader = FeishuReader()
rows = reader.read_sheet_records(
    spreadsheet_token="YOUR_SHEET_TOKEN",
    sheet_id="YOUR_SHEET_ID",
    header_row=1,
)
```

## 写入安全

所有写操作默认走 **dry-run**（由调用方控制），并支持注入 `write_guard` 审批回调：

```python
from feishu_sync_engine import set_write_guard

def my_guard(provider, target, action):
    if not confirmed_by_human(target):
        raise PermissionError(f"未批准写入 {target}")

set_write_guard(my_guard)
```

## 设计原则

- **零业务耦合**：本包不硬编码任何表 ID / token / 店铺名，全部由调用方传入。
- **环境变量占位**：配置里的 `${VAR}` 由 `resolve_env_ref` 解析为 `os.environ`（配合 python-dotenv 加载 `.env`）。
- **dry-run 优先**：写操作必须显式 `--apply`，默认只预览。
