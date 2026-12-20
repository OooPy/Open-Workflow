# 视频素材检索与整理

手里有一张拍摄日志，想找出“桥头等雨停”的几秒钟。这个工具按文字召回候选，只读 UTF-8 JSON 索引，不访问相册或视频文件。

## 五步试用

1. 在本目录使用 Python 3.10+，运行 `python scripts/video_agent.py --help`。检索只需标准库。
2. 查看[示例索引](examples/catalog.json)，运行 `python scripts/video_agent.py examples/catalog.json --query "桥头 雨停"`。共命中两条，c2 同时匹配地点和台词，排在 c1 前面。
3. 加上 `--since 2030-04-03 --until 2030-04-03 --limit 1`，复看 c2 的第 1200 至 5200 毫秒。起止日期都计入。
4. 用 `--out picks.json` 保存到全新文件。加 `--include-text` 会一并输出台词、地点和备注，请自行检查隐私。
5. 按样例换成自己的索引。用 `python -m pip install pytest` 和 `python -m pytest -q tests` 运行测试。

## 记录格式

每条必填唯一片段编号 `id`、`filename` 和 `time`（YYYY-MM-DD 或带 T 的时间戳，按记录所写日期过滤）。同一个文件可对应多段。可一同给出非负整数 `in_ms`、`out_ms`，出点必须更晚。

查询用空格分词，匹配任一词即可。按不同命中词个数从多到少排列，同分按时间文本和编号排序。可搜索文件名、`description`、`meaning`、`special_meaning`、`transcript`、`location`。空查询会按日期列出候选，默认最多展示 20 条。结果不会核实源片是否存在或时间码是否越界。
