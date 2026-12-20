# 京东商品关键词排名

把按天导出的商品词下排名整理成一份可筛选的工作簿。下载操作参照 [SKILL.md](SKILL.md)，脚本不连接账号、数据库或网盘。

## 五步试用

1. 在本目录使用 Python 3.10+，执行 `python -m pip install -r requirements.txt`。
2. 运行 `python scripts/parse_keyword_rank.py --demo --output demo.xlsx`。输入为[虚构的两日样例](examples/ranks.json)，应看到三行明细。编号 0007 的书页夹从第 12 位上升到第 9 位，「较前日提升」为 3。
3. 在仓库外按店铺和筛选条件分目录保存报表。一天只放一个文件，文件名如 `2031-04-01-商品词下排名.xlsx` 或 `2031-04-01.csv`。下方 `reports` 请换成实际目录。
4. 执行第一条命令。如返回 `missing_days`，先补齐文件再复查。若出现 `filename_dates`，表示这些文件没有日期列，要另行核实文件名与平台日期一致。
5. 执行第二条命令生成新的工作簿，按商品及搜索词筛选。已有结果不会覆盖。运行 `python -m pytest -q tests` 可验证解析与错误处理。

```sh
python scripts/parse_keyword_rank.py --folder reports --start 2031-04-01 --end 2031-04-02
python scripts/parse_keyword_rank.py --folder reports --start 2031-04-01 --end 2031-04-02 --output ranks.xlsx
```

## 数据约定

- 支持纯值 Excel 首个工作表和 UTF-8 CSV，第一行是表头。必填列为 SKU ID、搜索词、商品排名。商品编号要保留前导零，建议使用文本。若只有「商品信息」合并列，请先单独整理出 SKU ID。
- 可选日期、商品名称、搜索人数、曝光次数、点击次数、成交金额、成交件数。日期列采用 YYYY-MM-DD 或 Excel 日期，必须与文件名前缀一致。仅统计文件层面的日期覆盖，实际页面导出范围需另核。
- 同日同商品同词的相同指标只保留一条，指标冲突则停止。缺失指标留空，有效零值保留。「较前日提升」为前日名次减当日名次，负数表示排名下降。
- 返回 0 代表核验通过，1 代表缺少日期，2 代表输入或输出错误。仅表头的文件需要人工确认，不当作零数据。
