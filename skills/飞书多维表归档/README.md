# 飞书多维表归档

将一张表的多页 JSON 快照逐条写入本地 DuckDB，保留完整记录、嵌套字段和原始标识。适合审阅历史和去除重复导出。云端数据保持不变，附件字段只保存元数据。Python 3.10+。

## 五步试用

1. 进入技能目录，运行 `python -m pip install -r requirements.txt`。以下命令使用虚构快照。
2. 查看 [样例](examples/records.json)，运行 `python scripts/duckdb_archiver.py plan --source demo --db sample.duckdb --input examples/records.json`。预期新增 2 条，不创建数据库。
3. 将上一步的 `plan` 换成 `apply`，事务提交前逐条核对，关闭后再以只读模式重开核对。重复执行应新增 0 条。
4. 运行 `python scripts/duckdb_archiver.py query --source demo --db sample.duckdb --field 状态 --equals 完成`，应匹配 1 条。追加 `--output results.json` 可保存本地明细，已有文件不会覆盖。
5. 使用获授权的记录列表接口结果，保存每页完整 JSON，按顺序给 `--input` 传入多个文件。所有页必须属于同一张表和同一查询范围。将 `demo` 换成固定的表别名。测试用 `python -m pytest -q tests`。

## 输入和校验

支持记录数组、带 `items` 的对象或外层带 `data` 的响应。每条必须有文本 `record_id` 和对象 `fields`。程序核对可用的 `has_more`、`total` 和重复标识。没有分页信息的文件需要自行确认范围。可在 plan 和 apply 添加 `--number 数量 --checkbox 已核` 验证非空字段，不改写字段原值。数字金额若需逐位精确，请以字符串导出，无法无损处理的小数会拒绝读取。

同一来源和记录标识下，内容不同会阻断整批。想保留新的历史版本，可显式使用另一快照别名。数据库表为 `bitable_archive`，包含 `source_name`、`record_id` 与 `payload`。请使用本工具创建的可信数据库，将输入和归档文件留在仓库之外。
