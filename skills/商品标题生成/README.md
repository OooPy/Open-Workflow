# 商品标题生成

按输入顺序拼接短语，遇到放不下的短语就停止，避免把一个属性拆成半个词。默认 ASCII 计 1 单位，其余字符计 2 单位。上限可改，实际使用先确认目标渠道的计量规则。只用 Python 3.10+ 标准库。

## 五步试用

1. 在本目录运行 `python scripts/title_rules.py --help`。
2. 查看 [虚构商品](examples/products.json)。每行是一件商品，货号用字符串，属性用有序字符串数组，类目只填要显示的短语。
3. 运行 `python scripts/title_rules.py examples/products.json`，应各有一条生成、保留、待核。第一条标题为「30年随行杯轻量蓝色350mL」。
4. 按需试用 `python scripts/title_rules.py examples/products.json --no-year --limit 20`。默认需要确认年份，可用 `--year 2030` 填补空年份。多个行级年份字段冲突时不采用批次年份。选择不展示年份时不使用年份字段。
5. 用自己的 JSON 文件替换样例，追加 `--output titles.json` 写新文件。已有标题保留原文并报告长度，不会覆盖已有文件。输出含未纳入的属性。可用 `python -m pytest -q tests` 运行测试。

年份可用四位年、两位年或季年标记。仅使用确认过的值。不自动推测营销词、商品年份或平台审核结论。
