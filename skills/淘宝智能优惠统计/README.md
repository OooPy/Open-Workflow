# 淘宝智能优惠统计

从一个智能优惠活动的分页商品列表提取商品编号、状态、近 30 日成交额和购买人数，输出 CSV、JSON 明细和数量摘要。示例不含真实活动或商品。

## 五步复现

1. 在本目录打开终端，运行 `python --version`，确认 Python 版本至少为 3.10。
2. 演示只用标准库。测试时如缺依赖，运行 `python -m pip install "pytest>=8,<10"`。
3. 运行 `python scripts/collect.py --demo`，也可以运行 `python scripts/collect.py --from-json samples/pages.json`。
4. 打开终端打印的 `output` 子目录。核对 `统计摘要.json` 中有 2 页、3 个不同商品、生效中 2 个、待开始 1 个。对照 `商品明细.json` 与 `商品明细.csv`，第二条成交额和人数为空，第三条均为零。用表格软件导入 CSV 时把商品编号列指定为文本，保留前导零。
5. 运行 `python -m pytest -q tests` 检查重复编号、异常页和缺失值。运行 `python scripts/collect.py --help` 查看全部参数。

## 套用本地数据

复制 [虚构分页](samples/pages.json) 到个人数据目录，按字段填入页面总数 `total`、每页条数 `page_size` 和分页数组 `pages`。每个商品行的前五项依次为占位空串、含“商品ID”的文本、成交额、购买人数、状态。缺失值保留空串。再用 `--from-json` 指向副本，可用 `--output-dir` 指定尚不存在的目录。

## 可选的本机只读采集

仅限本人已获授权的店铺。运行 `python -m pip install -r requirements.txt`。使用仅监听本机回环地址的专用 Chromium 调试浏览器，自行登录并核对店铺。仅打开一个智能优惠活动页，手动打开商品列表抽屉并回到第一页，确认没有待保存的改动。把下例中的 `PORT` 换成该浏览器的整数调试端口。

```sh
python scripts/collect.py --port PORT
```

脚本会在已打开的列表中切换为每页 50 条并翻到最后一页，不勾选、增删商品或提交修改，不关闭商家的标签页，不读取或保存登录凭据。页数、每页行数、总数和唯一商品数都要一致。遇到登录验证、页面结构变化、翻页超时或数量变化时停止，先人工核对。离线测试未验证当前平台界面。真实数据请仅保留在本地。
