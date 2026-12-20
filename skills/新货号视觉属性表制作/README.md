# 新货号视觉属性表制作

按货号从本地索引取图，在新的 Excel 副本中填入缩略图。配图前可以查看哪些货号没找到图、哪些文件缺失或重复。原工作簿和原图保持不变。

## 五步试用

在包含本文件的目录打开终端，使用 Python 3.10 或更高版本。示例使用新目录，重复试用请更换目录名。

### 1. 安装依赖

```bash
python -m pip install -r requirements.txt
```

### 2. 生成样例

```bash
python examples/create_sample.py output/demo
```

脚本生成 `视觉表.xlsx`、`索引.xlsx` 和两张纯色图片。示例特意包含重复文件名、缺图和未进入索引的货号。查看后关闭工作簿。

### 3. 查看预览

```bash
python scripts/build_visual_attribute_table.py --visual-table output/demo/视觉表.xlsx --index-table output/demo/索引.xlsx
```

检查 `total_rows` 为 3，`ok_count` 为 1，`skip_count` 为 2。第一行去重后有两张图。另两行分别缺文件和缺索引。预览结果显示在终端。

### 4. 另存带图副本

```bash
python scripts/build_visual_attribute_table.py --visual-table output/demo/视觉表.xlsx --index-table output/demo/索引.xlsx --execute --output output/demo/看图副本.xlsx
```

只接受新文件名。执行会按当前输入重新选图。没有任何可嵌入的图片时返回 `no_images`，不生成副本。

### 5. 检查交付结果

确认报告中的 `status` 为 `verified`、`image_count` 为 2。打开 `output/demo/看图副本.xlsx`，首个货号的前两个图片位置各有一张图。程序回读核对图片的锚点、数量和内容。若执行报错，请保留原表并排查原因，勿使用未经核验的副本。

## 换用自有素材

视觉表默认表头为“货号、图片1、图片2、图片3、图片4、图片5”，其他字段可自行保留。索引表每个货号限一行，按下表准备。

| 货号 | 目录 | 文件名 |
| --- | --- | --- |
| DEMO-A | images | front.jpg,back.png |

目录相对于素材根目录，默认以索引文件所在目录为根。仅使用本地相对路径。每个文件名单元格中的多个名字用半角或全角逗号分隔。支持 PNG、JPG、JPEG，缺文件时尝试同名的另一种格式。程序将缩略图压成 120 × 120 像素 JPEG，透明区域填白，建议使用方形原图。按同一行内的缩略图内容去重，不跨货号去重。

| 参数 | 用途 |
| --- | --- |
| `--image-root` | 更换素材根目录 |
| `--sheets` 和 `--index-sheet` | 视觉工作表名可以逗号分隔，索引只选一张表，两侧默认各自的活动表 |
| `--visual-header` 和 `--index-header` | 分别指定表头行，默认都是第 1 行 |
| `--sku-field` 和 `--index-sku-field` | 分别指定货号字段，推荐把货号保存为文本 |
| `--folder-field` 和 `--name-fields` | 指定目录列及文件名候选列，如 `--name-fields 主图,备选图`，首个有可用图片的列生效 |
| `--image-fields` | 指定一至五个图片列，如 `--image-fields 正面,侧面`，按给定顺序填图 |

请用普通的本地 `.xlsx`，货号和索引字段应为静态值。所选图片位置需为空或仅含程序的“有图”标记，不支持合并单元格。对成功匹配的行，副本会清除所选位置原有的图片和标记后重新填入。缺图行保持原样，已有图片可能仍在，请结合 `skip_reasons` 和 `plans` 核对。宏和复杂绘图不属于支持范围。

离线测试可在安装 pytest 后运行 `python -m pytest -q tests`。
