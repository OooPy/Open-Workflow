# 配置示例

本目录放各场景的配置示例，供参考：

- `steps.example.yaml`：下载阶段自定义命令示例（编排器 `run_daily.py` 用）
- `tables.example.yaml`：表配置示例（在 `../config/`，复制后修改）

## 常见场景

### 场景 1：数据在飞书多维表，要归档到电子表格

```yaml
# config/tables.yaml
target_spreadsheet_token: ${LONGTERM_SHEET_TOKEN}
tables:
  my_daily:
    platform: my_shop
    source_type: bitable
    source:
      base_token: ${SOURCE_BASE_TOKEN}
      table_id: ${SOURCE_TABLE_ID}
    target:
      sheet_title: 每日数据
    schema_key: my_daily
    date_column: 日期
    unique_key: [日期]
```

### 场景 2：数据在本地 DuckDB，要归档到电子表格

```yaml
tables:
  my_daily_local:
    source_type: local_duckdb
    source:
      db_path: ./data/runtime.db
      table_name: fact_daily
    target:
      sheet_title: 每日数据
    date_column: date
    unique_key: [date]
```

### 场景 3：多维表 A 的数据追加到多维表 B（都是 Bitable）

走 `sync_from_base.py`：

```yaml
tables:
  my_append:
    source_type: base_to_base
    source:
      base_token: ${SRC_BASE}
      table_id: ${SRC_TABLE}
    target:
      base_token: ${DST_BASE}
      table_id: ${DST_TABLE}
    unique_key: [record_id]
```
