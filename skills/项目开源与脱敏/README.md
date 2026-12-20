# 项目开源与脱敏

在发布一个小工具前，先审查计划分享的文本。只读明确列出的文件，可按字面值替换环境名称，发现问题时不给出原文。Python 3.10+，仅标准库。

## 五步试用

1. 在这个 Skill 的目录运行 `python scripts/prepare.py --help`。
2. 查看 [模拟项目](examples/source/guide.md) 和 [演示清单](examples/plan.json)。`files` 是相对于源目录的文件名。清单必须放在源目录外。
3. 执行 `python scripts/prepare.py examples/source examples/plan.json`。预期 `ok` 为真、`written` 为 0。返回码 2 表示输入有问题或需要复核。
4. 指定新的目录执行 `python scripts/prepare.py examples/source examples/plan.json --out local-review`。打开生成的 `guide.md`，确认模拟团队名已经替换为占位符。已有目录不会被覆盖。
5. 换成自己的清单，逐项完成 [发布前审阅](review.md)。检查替换是否破坏程序语义。使用 `python -m pytest -q tests` 可运行本工具的离线测试。

## 边界

程序不访问网络、不执行被扫描的代码、不复制仓库历史。支持 UTF-8 的常见源码、文档和示例配置。直接拒绝链接、越界、隐藏路径、二进制和过大的文件。示例替换表只能存放非机密的标记。检测到疑似凭据时，应从拟公开的源文件中移除并改由运行环境提供。不要把真实凭据填进规则。

模式检查有漏报和误报。它无法判断商业机密、数据权利和全部可识别信息。审核时还要看文件名、测试、依赖、许可证和截图。输出目录只用于本地审阅，请放在公开仓库之外。
