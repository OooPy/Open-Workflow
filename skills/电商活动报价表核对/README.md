# 电商活动报价表核对

对照两张 XLSX，保留报价行和货盘行号。结果是按输入参数做的单件试算，不含未提供的物流、退货、税费等项目。

## 五步试用

1. 在本目录用 Python 3.10+ 执行 `python -m pip install -r requirements.txt`。
2. 执行 `python scripts/moonlight_pricing.py --demo`。脚本用 [虚构的两张表](examples/price_case.json) 建立临时工作簿。预期达标、未达标、待核各一项，另有一项报价不在货盘。
3. 准备自己的表。报价表需要 SPU 和报价，货盘需要 SPU 和成本。支持 SPUID 或商品编码，报价也可命名基准价、普惠价，成本也可写采购成本。类目列可选。表头放在前 30 行，编码按文本保存。多工作表加 `--offer-sheet` 与 `--catalog-sheet` 指定表名。
4. 执行下方命令。参数都是演示值，请按同一币种和计费口径替换。活动价为报价乘折扣系数，单件利润为活动价乘（1 减费率）再减成本和固定费。两步都四舍五入到分，最后与最低利润比较。
5. 查看 `items` 的状态、原因和行号，以及 `unmatched_offers` 中只出现在报价表的编码。冲突报价会停止。缺值、无缓存的价格公式或类目不一致会标为待核。脚本不会重算公式或写回表格。可运行 `python -m pytest -q tests` 检查示例与边界。

```sh
python scripts/moonlight_pricing.py --offers offers.xlsx --catalog catalog.xlsx --discount 0.90 --fee 0.05 --fixed 3 --min-profit 10
```
