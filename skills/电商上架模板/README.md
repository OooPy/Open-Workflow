# 电商上架模板

为一款商品核对必填项和多个 SKU。可以只做本地预检，也可以另给一份快照对照。示例中的整理盒、库存和价格均为虚构，脚本不会登录、保存或上架。

## 五步上手

1. 在本目录打开终端，运行 `python --version`。准备 Python 3.10 或以上版本，运行工具只需标准库。
2. 执行 `python -X utf8 scripts/check_listing.py examples/listing.json`，应看到“本地预检通过，款号 BOX，共 2 个 SKU”。
3. 执行 `python -X utf8 scripts/check_listing.py examples/listing.json --snapshot examples/snapshot.json`。示例快照交换了 SKU 行序，仍应显示“两份资料的检查字段一致”。
4. 将 [资料模板](templates/listing.json) 另存为 `my-item.json`。按 [阶段指南](SKILL.md) 改写要求与商品。每个实际可选组合填一行 SKU。字段用法见下表。
5. 执行 `python -X utf8 scripts/check_listing.py my-item.json`。若有独立快照，参照 [快照格式](examples/snapshot.json) 整理成 `my-snapshot.json`，在命令末尾追加 `--snapshot my-snapshot.json`。退出码 0 表示选定检查通过，1 表示两份资料存在差异，2 表示输入有误。

## 字段约定

| 字段 | 填法 |
| --- | --- |
| 必填属性、规格维度 | 按渠道要求自定义为名称列表，无要求时填 `[]` |
| 款号、标题、类目、属性 | 款号等用文本保存，属性里填完整的名称和值。数值型属性把单位写进值里 |
| 图片标记 | 有序且不重复的非空名称列表，首项代表主图。仅检查标记，实际图像另核 |
| SKU | 编码唯一，规格字段精确匹配维度，组合不可重复。单规格无维度时只填一行，规格填 `{}` |
| 单价分、库存 | 前者为正整数，后者为非负整数。库存 0 表示明确无库存，未知值不能填 0 |

快照顶层只放商品对象。比对范围限于上述商品字段，包含属性内的所有值。SKU 按编码匹配，图片顺序敏感。试着在快照副本里改一个库存数，即可看到对应的 SKU 和差异字段。脚本只读文件，不判断快照来源或时效。

查看参数请运行 `python scripts/check_listing.py --help`。开发测试需安装 pytest，然后执行 `python -m pytest -q tests`。
