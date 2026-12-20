# 淘宝关键词流量解析

将关键词的搜索指数、竞争指数、均价和转化率与可选的本品加购数据合并，生成按搜索指数降序排列的 Excel。示例词与数字全部虚构，报告只作分析参考。

## 五步复现

1. 在本目录打开终端，运行 `python --version`，确认 Python 版本为 3.10 或更高。
2. 运行 `python -m pip install "openpyxl>=3.1,<4" "pytest>=8,<10"` 准备离线演示和测试。已有依赖可跳过安装。
3. 运行 `python scripts/extract_traffic_analysis.py --demo`，无需账户、浏览器或网络。
4. 在终端打印的 `output` 子目录中打开 `关键词市场行情.xlsx`。应有 4 个词，“纸船书签”排首位，“星云纸杯”合并了 5% 的本品加购率，“云朵笔帽”显示暂无数据，行情数字留空。
5. 运行 `python -m pytest -q tests` 检查分档边界、合并、缺失值和工作簿。运行 `python scripts/extract_traffic_analysis.py --help` 查看全部参数。

## 套用本地数据

参照 [行情样例](samples/market.jsonl) 每行写一个 JSON 对象，包含 `word`、`search_index`、`competition_index`、`avg_price` 和带百分号的 `click_cvr`。仅当页面明确提示无数据时写 `no_data` 为 `true`。可选的 [本品样例](samples/product.json) 中，加购率用百分数数值表示，5 即 5%。按完整关键词匹配。可用 `--output-dir` 指定尚不存在的目录。

```sh
python scripts/extract_traffic_analysis.py --report samples/market.jsonl --my-kw-json samples/product.json
```

搜索指数低于 5000 的词不建议投放。搜竞比至少 15 且转化率至少 1.2% 时优先考虑。搜竞比至少 8 且转化率至少 1% 或本品加购率至少 5% 时列入中等档。其余词中转化率至少 1.5%，或转化率至少 1.2% 且加购率至少 5%，归入高转化档。剩余词标为谨慎。竞争指数为零时搜竞比留空。建议区间按市场均价的 1.2 至 1.5 倍计算，属于示例经验规则，不保证投放结果。

## 可选的本机只读查询

仅限本人已获授权的店铺。运行 `python -m pip install -r requirements.txt`。使用仅监听本机回环地址的专用 Chromium 调试浏览器，自行登录并核对账号，打开一个“洞察 → 流量解析”页面。把下例中的 `PORT` 替换为整数调试端口。

```sh
python scripts/extract_traffic_analysis.py --query 星云纸杯 纸船书签 --port PORT
```

每批 1 至 30 个不重复的词。脚本按词新建临时标签，保留页面默认周期和类目，提取文本后关闭临时标签。成功时另存 `行情.jsonl`。仅生成链接用 `--encode 星云纸杯`，检查提取逻辑用 `--cdp-fn`，这两项都不连接浏览器。

脚本不会发起投放、改价或保存登录凭据。登录验证、页面跳转、超时或主要字段不完整时停止。平台可能合并同义词，需要人工查看实际匹配及类目。离线测试未验证当前平台界面。真实查询结果请仅保留在本地。
