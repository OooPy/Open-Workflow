# 上架资料历史合并

把若干批次顺序追加到同结构的 Excel 历史表。预览会统计重复行、公式和缺失缓存。执行时先备份，再核对工作副本、替换目标并重新读取。输入和结果都在本机。

## 五步试用

从包含本文件的目录开始，准备 Python 3.10 或更高版本。示例使用新目录，重跑请更换目录名。

### 1. 安装依赖

```bash
python -m pip install -r requirements.txt
```

### 2. 生成示例数据

```bash
python examples/create_sample.py output/demo
```

生成 `历史.xlsx` 和 `批次.xlsx`。示例包含同一货号的不同颜色，以及一个没有缓存结果的公式。查看后关闭文件。

### 3. 预览追加范围

```bash
python scripts/merge_listing_history.py plan --target output/demo/历史.xlsx --source output/demo/批次.xlsx --plan output/demo/plan.json
```

示例的 `append_rows` 为 2，`existing_row_matches` 和 `batch_duplicates` 都为 0。源表摘要中的 `missing_cache_blanks` 为 1。仅当 `blocked_reasons` 为空且可接受留空时继续。计划含本地文件位置和校验值，留在本机即可。

### 4. 确认后执行

```bash
python scripts/merge_listing_history.py apply --plan output/demo/plan.json --confirm-merge
```

执行会更新示例历史表。计划之后保存过任一输入文件，都需重新预览并指定一个新的计划文件名。历史已有的完整行和同批重复行默认阻止写入。确需保留全部重复行时，可在这条命令末尾加 `--allow-existing-rows`。

### 5. 复核结果

检查报告的 `status` 为 `applied`，历史表从 1 行增至 3 行，`formula_cells` 与 `external_links` 都为 0。打开 `output/demo/历史.xlsx`，同货号两种颜色应同时存在，最后一行数量留空。用 `backup_path` 定位写入前副本，需恢复时关闭表格软件，保留当前结果后复制备份至原位置。

## 使用自己的文件

| 设置 | 默认值 | 更换方式 |
| --- | --- | --- |
| 历史工作表和表名 | 历史、HistoryData | `--target-sheet` 和 `--target-table` |
| 批次工作表和表名 | 批次、ListingData | `--source-sheet` 和 `--source-table` |
| 源文件 | 必填 | 多个文件按追加顺序重复传入 `--source` |
| 备份目录 | 历史文件同级的“备份” | 在 `apply` 时指定 `--backup-dir` |

工作表名是底部标签。表名可在 Excel 的“表设计”中查看。普通数据区域请先用“插入表格”建立带表头的表。每个工作簿使用一个选定的表，表头不可空白、重名或调换顺序，不支持汇总行。目标工作簿不能包含公式或外部工作簿链接，表下方请预留空白区域。复杂绘图、宏和其他特殊对象不属于本工具的保留范围。

公式只使用源文件中已保存的结果。缺失缓存以及以 `#` 开头的公式结果都会留空，分别计入 `missing_cache_blanks` 和 `formula_error_blanks`。转换后整行为空时跳过。需保留这些结果时先核对并将相应字段转为静态值。

离线测试可在安装 pytest 后运行 `python -m pytest -q tests`。
