# 小红书商单制作

适用于美食、旅行或门店合作图文。用同一份简报管理路线、文案和图片来源。工具校验及归档已填写的方案，不代替内容创作或事实核查。

## 五步试用

在本目录使用 Python 3.10+。建档工具只依赖标准库。

1. 打开 [虚构简报](examples/brief.json)。门店和路线均为示例，不可直接发布。先运行 `python scripts/create_entry.py --help`。
2. 执行 `python scripts/create_entry.py examples/brief.json`。预期看到 1 天、2 页、3 个槽位，磁盘无新增文件。必写词和禁写词仅检查标题与正文的逐字匹配。
3. 运行 `python scripts/create_entry.py examples/brief.json --root output/posts`。脚本打印新条目路径，同日同店再次建档会递增条目编号。
4. 查看条目中的「工作文件/执行单.md」「工作文件/待审文案.txt」和「校验/图片来源待核对.json」。按 [图层核验说明](layers.md) 准备 PSD。交付目录保留为空，直到人工验收。
5. 将命令中的「原条目目录」替换为步骤 3 的路径，执行 `python scripts/create_entry.py examples/brief.json --root output/posts --revision-of "原条目目录"`。预期多出「修订02」，原稿不变。安装 pytest 后用 `python -m pytest -q tests` 验证。

## 换成自己的内容

在仓库外保存自己的 JSON 和输出。shop 为含分店的商家名，topic 为主题。title、body 是拟交付文案，required、forbidden、verify 分别记录必写词、禁写词和待核实信息。days 每一天对应有序的地点数组。pages 每页有标题 heading 和图片 slots，图片类型 kind 选择实拍、AI示意或留空。根据实际页数和拍摄权限增减槽位。

使用 `--date YYYY-MM-DD` 指定首次建档日期。修订只接收归档根内同商家的原条目。不要把原始商单、照片、客户信息或发布账号放在公开仓库里。
