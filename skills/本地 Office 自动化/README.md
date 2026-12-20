# 本地 Office 自动化

核对一个本地表格是否有指定列，或把同一组字段填到 Word 正文和表格中。只读预览不修改原件，填写只创建新副本。

## 五步上手

1. 在技能目录用 Python 3.10+ 运行 `python -m pip install -r requirements.txt`。
2. 执行 `python scripts/office_io.py preview examples/packing.tsv --require 品名 数量`。检查 `missing` 是否为空。也支持 UTF-8 CSV、XLS 和 XLSX，Excel 可加 `--sheet 工作表名`。
3. 执行 `python examples/template.py template.docx` 新建演示模板。打开 [示例字段](examples/fields.json) 查看虚构数据，字段名区分大小写，正文或单元格写成 `{{品名}}`。
4. 执行 `python scripts/office_io.py fill template.docx examples/fields.json filled.docx`，再运行 `python scripts/office_io.py preview filled.docx`。应看到玻璃珠和 3 件。重跑请换新文件名。
5. 换用自己的本地文件。只填写正文和表格，不处理文本框、页眉或页脚。请用纯文本段落，标签跨多个格式片段时可能合并样式。用 `python -m pytest -q tests` 做离线回归。

预览默认输出 5 行，`--rows` 可设 1 到 100。表格按首行作标题，采用 pandas 缺失值识别，NA 等文本可能显示为空。没有公式重算。返回码 1 表示缺列，2 表示参数或输入校验失败。预览含文件数据，请在本机查看。
