# 货盘表指定货号插图

一次补一组货号的全部匹配空行。生成带原图链接的缩略图，先在工作副本内保存，再用另一个 Excel 实例重新打开核对后交付。保留原工作簿。Python 3.10+，预览不需要 Excel。

## 五步试用

从本目录开始，使用虚构示例。正式使用只打开可信的本地工作簿。

1. 运行 `python -m pip install -r requirements.txt`。仅需要保存带图副本时，在已安装桌面 Excel 的 Windows 电脑运行 `python -m pip install pywin32`。
2. 运行 `python examples/create_sample.py demo` 创建示例目录。图片名与完整货号一致，支持 JPG、JPEG、PNG 和 WEBP。首行为表头，货号建议使用文本格式。
3. 运行 `python scripts/images.py demo/货盘.xlsx demo/图片 --sku A01 --sku B02`。A01 对应第 2 行可补、第 3 行已有图、第 6 行已有内容。B02 第 5 行缺图。A010 未选中。
4. 需要写入时关闭工作簿。在 Windows 运行 `python scripts/images.py demo/货盘.xlsx demo/图片 --sku A01 --sku B02 --out demo/补图.xlsx`。预期 `verified_rows` 只含 2，点击新增缩略图可打开原图。输出路径的父目录应已存在，文件不能已存在。
5. 运行 `python -m pytest -q tests` 检查离线逻辑。换成自己的文件，可通过 `--sheet`、`--sku-header`、`--image-header` 指定工作表名和首行列名，默认依次为货盘、货号、图。先重新预览。

## 边界

- 文件上限 50 MiB，仅支持 xlsx。货号比较去除首尾空格，区分大小写。公式产生的货号不参与匹配。图片目录只看第一层，重复文件名对应不同扩展名时不自动选择。缺失、损坏、合并区域、已有值或已有图片锚点会单独标记。
- 跨平台预览基于 openpyxl 对图片的识别，复杂形状、隐藏行和工作表保护可能导致实际写入停止。写入前 Excel 会再次核对目标。图列和目标行可能被适当调宽、调高。原图链接依赖本机路径，移动表格或原图后可能失效。
- 测试中的 Excel 操作使用模拟对象，不能证明本机 Excel 版本兼容。交付前请用样例验证真实保存、回读及点击链接，再检查复杂工作簿的格式。
