# SKU 名单清洗与差异对比

同一份新名单，追加时保留旧成员，替换时可能移除旧成员。用两次预览先看清差别。工具仅依赖 Python 3.10+ 标准库。

## 五步试用

1. 在这个技能目录打开终端。查看 [原名单](examples/before.txt) 和 [新名单](examples/next.txt)，示例均为虚构。
2. 执行 `python scripts/self_whitelist_sku.py --before examples/before.txt --incoming examples/next.txt --mode append`。新增 `0040`，原有三个编号全部保留。
3. 把最后的 `append` 换成 `replace`。此时会移除 `0020`，新名单中的 `0009` 重复了一次。
4. 换成自己的 UTF-8 纯文本文件。用空白、中英文逗号或换行分隔，不要表头。前导零保留。若确认原名单为空，用 `--empty` 代替 `--before 文件`。
5. 核对 `added`、`retained`、`removed` 与 `counts.save`，需要时取出 `save_text`。追加保持旧顺序，替换保持新顺序。`save_required` 只反映成员是否改变。

完整结果包含编号，只在本机查看。工具不会写文件或提交平台。回归测试可运行 `python -m pip install pytest` 和 `python -m pytest -q tests`。
