# 生意参谋商品流量批量下载

一个 Skill 管理分批取数、断点续跑和合表。默认只处理本地文件。可选下载模式从已获授权的本机浏览器取回已就绪报表，不登录、不更新平台报表。详见 [SKILL.md](SKILL.md)。

## 五步试用

1. 在本目录使用 Python 3.10+，运行 `python -m pip install -r requirements.txt`。
2. 运行 `python scripts/fetch_product_flow.py --demo --output demo.xlsx`。使用[虚构示例](examples/flow.json)，三个不同编号分两批，结果应有三行明细。输出需使用新文件名。
3. 在仓库外准备 UTF-8 的 `products.txt` 和一个独立空目录 `reports`。清单中每行一个至少四位的数字编号，保留开头的零。下文路径相对于当前目录，实际使用时请替换。
4. 执行下方第一条命令获取下载清单。空目录会显示「待下载」并返回 1。依照清单逐批导出，命名为 `batch-001.xlsx`、`batch-002.xlsx` 等，或使用同名 UTF-8 CSV。同号只放一份。原命令可反复运行以查找缺口。
5. 所有批次显示「已核验」后，运行第二条命令生成汇总表，检查第一列的来源批次和总行数。执行 `python -m pytest -q tests` 可重跑离线验证。

```sh
python scripts/fetch_product_flow.py --ids products.txt --folder reports --start 2031-03-01 --end 2031-03-07
python scripts/fetch_product_flow.py --ids products.txt --folder reports --start 2031-03-01 --end 2031-03-07 --output summary.xlsx
```

## 可选下载现有报表

仅在已授权下载时使用。安装 `python -m pip install "playwright>=1.40,<2"`，在本人已登录且已开放本机调试端口的专用浏览器中保留一个生意参谋页面。进入取数报表，确认店铺显示名与本次各批报表都在当前页唯一可见、日期一致、已准备好下载。不要对外开放浏览器端口。

在仓库外按 [下载清单样例](examples/download.json) 填写页面上的准确店铺显示名、日期及各批报表名、预期下载文件名和编号。样例每批两个商品，与上面的默认十个商品不同。以下示例请替换端口占位符和本地文件路径。

```sh
python scripts/fetch_product_flow.py --ids products.txt --folder reports --start 2031-03-01 --end 2031-03-01 --size 2 --download download.json --port PORT
```

程序只点击清单内待下载报表行的「下载」，不请求下载链接。建议文件名、每批商品和日期均核对后才以批次名写入目录。若页面使用异步任务而未产生浏览器下载事件，或表格、弹窗和下载名不匹配，先核实原任务，必要时手动下载后改用离线步骤。浏览器本身可能保留下载副本，请检查个人下载目录。网页适配使用模拟页面验证，真实网页变化时须重新核对。

## 输入和边界

- 可用 `--size` 指定每批 1 到 10 个商品。断点直接从已下载文件和原清单重建，不需额外状态文件。
- Excel 读取首个工作表，首行须为唯一的列名，使用纯值。至少有「商品ID」「日期」两列，亦支持「商品编号」「宝贝ID」「统计日期」「数据日期」。日期为 Excel 日期或 YYYY-MM-DD。长编号应从导出开始就使用文本。CSV 明细按文本保留。
- 脚本逐行核对日期在区间内、各批商品集合完整、表头一致。不能据此证明平台逐日都有数据或已覆盖每个流量来源，仍须核对导出的时间筛选和行数。不同店铺、批次或日期范围勿混放。
- 返回 0 表示批次验证通过，返回 1 表示待下载或待核，返回 2 表示参数或文件问题。有缺批、错批、读表失败时不会生成半份汇总表。
