# 飞书多维表字段格式

排查一条记录为何写不进去时，先在本地检查数据形状。支持数字、文本、单选、多选、复选框、日期、人员、电话、链接、附件和记录关联。Python 3.10+，仅用标准库。

## 五步上手

1. 进入本目录，运行 `python scripts/check_fields.py --help`。
2. 阅读 [格式速查](fields.md) 和 [虚构样例](examples/sample.json)。输入仅包含字段元数据 `schema` 与拟新增的 `records`。
3. 执行 `python scripts/check_fields.py examples/sample.json`。应看到 `valid: 1` 与空的问题列表。
4. 执行 `python scripts/check_fields.py examples/invalid.json`。应看到 3 个问题，进程返回 1。把单选数组改成一个字符串，把数字字符串改成数字，删除未知字段后复查。
5. 将自己的字段清单和少量匿名记录放到仓库外的 JSON 文件，以该文件路径替换示例。用 `python scripts/check_fields.py --date 2030-01-02T09:00:00+08:00` 把带时区的时间换成毫秒整数。

字段清单可取自飞书列出字段接口返回的完整 `items`，使用前先合并分页。格式检查通过不代表用户身份、表权限、附件归属或关联记录有效。工具不会调用平台。输入结构错误返回 2。测试命令为 `python -m pytest -q tests`。
