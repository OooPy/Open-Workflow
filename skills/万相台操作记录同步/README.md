# 万相台操作记录同步

利用本地分页快照补齐一个账户的操作台账，保留历史版本，输出本次增量和待核明细。运行脚本只需 Python 3.10+ 标准库。网页核对流程见 [SKILL.md](SKILL.md)，脚本不自动访问网页。

## 五步试用

1. 在本目录执行 `python scripts/wxt_operation_sync.py --help`。打开 [虚构样例](examples/snapshot.json)，其中一个场景两页共三条，另一个场景已核实为空。
2. 运行 `python scripts/wxt_operation_sync.py --demo`，应看到 `added` 为 3，`written` 为 false，未写文件。
3. 运行 `python scripts/wxt_operation_sync.py --demo --output run-a`。新目录含可作为下次输入的 `ledger.json` 及「台账」「新增」「待核」三份 UTF-8 CSV。已有目录不会覆盖。
4. 运行 `python scripts/wxt_operation_sync.py --snapshot examples/snapshot.json --ledger run-a/ledger.json`。此时应看到新增 0、重复 3、合计 3。省略 `--ledger` 表示从空台账开始。
5. 将自己的快照和历史台账放在仓库外，替换上一步路径，核对预览后用 `--output` 指向新的私有目录。测试使用 `python -m pip install pytest` 和 `python -m pytest -q tests`。

## 快照约定

- `account` 为自定的稳定账户别名。`start`、`end` 为北京时间自然日，含首尾。无时区的时间按北京时间处理，其余时间转换后再核对。每条记录须保留秒。
- `scenes` 是计划范围。`groups` 须逐项提供对应场景的 `total` 和连续页码的 `pages`。末页需标记 `last: true`。仅当平台明确返回空态时，方可使用空页数组、零总数和 `empty_confirmed: true`。
- 一条变更一行。详情中的编号使用「操作ID: 710」「计划ID: 820」「商品ID: 902」「单元ID: 203」格式。出现多个商品时重复写「商品ID」，不同计划或单元需先核对来源。只保留平台实际明示的编号。`before` 和 `after` 为可选文本，保留单位。
- 快照须由用户或获准的智能体整理成示例格式。脚本验证已提供的分页结构和计数，无法独立证明网页筛选正确或平台信息完整。只把相同账户、相同场景、相同操作编号且内容一致的项视为重复。相同编号内容不同会停止。无操作编号时保留为待核，不以时间近似匹配。
- 返回 0 表示快照处理完成，1 表示有待核项，2 表示格式、范围或文件错误。返回 1 时指定了输出目录仍会生成已核台账和待核清单。CSV 用于查看，公式前缀按文本保护，精确编号和下次合并以 JSON 为准。
