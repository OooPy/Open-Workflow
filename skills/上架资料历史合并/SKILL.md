---
name: listing-history-merge
description: 将一份或多份本地上架资料按顺序追加到字段一致的历史表。用于归档、纯值合并、预览整行重复、检查公式缓存和备份回读。
---

# 上架资料历史合并

在本目录运行命令。首次使用见 [README.md](README.md)。

1. 核对本地 `.xlsx`、源文件顺序、两侧工作表名和 Excel 表名。源表的表头名称及次序应与目标一致。关闭工作簿，确认操作对象是用于归档的普通数据表。
2. 执行 `python scripts/merge_listing_history.py plan --target 历史.xlsx --source 批次.xlsx --plan output/plan.json`。多个批次依次重复 `--source`。预览只新建计划文件。
3. 展示目标原行数、预计追加数、历史匹配数、批次内重复数、公式错误及无缓存留空数。存在阻断原因时停止。只按整行比较，相同货号的不同记录保留。
4. 获得用户对本次追加的确认后，执行 `python scripts/merge_listing_history.py apply --plan output/plan.json --confirm-merge`。仅在用户明确要求追加重复行时增加 `--allow-existing-rows`。只用自己生成并核对过的计划。
5. 核对返回的 `status` 为 `applied`，原行数与追加行数之和等于总行数，公式与外部工作簿链接均为零。交付目标和备份位置。回读不符时检查恢复结果，避免重复追加。

本工具不计算公式。源表普通公式取已有缓存，错误或缺失缓存按空白处理。若空白影响业务含义，请先在表格软件中重新计算并保存源文件，再生成新计划。
