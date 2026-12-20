# 商品图文内容策划

输入一款商品、已核实的特征和一组场景简报，输出三图内容卡。每张图都有拍摄任务、机位、想展示的特征和一句指令，供拍摄前复核。

## 五步试用

1. 进入本目录，用 Python 3.10+ 运行 `python scripts/dewu_full_content_generate.py --help`。工具仅需标准库。
2. 打开[笔盒样例](examples/brief.json)，查看三个画面角色和两种编排顺序。
3. 运行 `python scripts/dewu_full_content_generate.py examples/brief.json --out cards.json`。预期得到两组共六张卡，第三份简报与第一份重复。
4. 再运行 `python scripts/dewu_full_content_generate.py examples/brief.json --history cards.json`，应无新增内容。可通过另一个新文件保存累计的 `keys`。
5. 换入自己的简报并检查镜头是否切实可拍。用 `python -m pip install pytest` 和 `python -m pytest -q tests` 运行测试。

## 字段与排重

- `facts` 填至少一个已确认特征，`angles` 至少三个不同的拍摄角度。每个 `patterns` 条目从 `roles` 选三个不同角色。文本内不要使用竖线。
- 每组轮换角色顺序，按场景确定机位，在同一组内不重复。可选文本 `seed` 可更换抽样起点。相同输入和运行环境可复现。
- 按商品编号、受众、用途、配色、场景和有序机位组合排重。更改文案或角色说明不会单独构成新方案；历史文件应仅纳入确需排除的方案。键包含简报文字，注意本地保管。
- 此脚本不识别商品照片。若镜头角度与特征冲突，请人工交换机位或更改规划。
