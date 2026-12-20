# 相册短片裁切与片单检查

想把横版风景照放进竖屏短片，桥两头的景物能否一起保留？提供一份文字片单即可提前检查。程序不会打开照片或改动源视频。

## 五步试用

1. 从本目录使用 Python 3.10+ 运行 `python scripts/planning.py --help`。运行只需标准库。
2. 查看[四秒片单](examples/short.json)。首镜 60 帧，次镜 66 帧，两镜之间重叠 6 帧。
3. 运行 `python scripts/planning.py examples/short.json`。应得到 120 帧、4 秒，s2 的两个主体无法同时放入 9:16 画面。
4. 加 `--out review.json` 保存到新文件。可选 `--strict`，有待复核镜头时仍输出报告并返回 1；片单错误返回 2。
5. 换入自己的素材编号和参数，按镜号逐一查看裁切。测试使用 `python -m pip install pytest` 和 `python -m pytest -q tests`。

## 填写片单

- 统一以 30 fps 换算帧数。镜头 `start` 含起点、`end` 不含终点。转场重叠量填在后一个镜头的 `overlap` 中。视频的 `source_frames` 为可用总帧数，`source_in` 默认 0。
- `must_include`、`exclude` 填已登记的必用和禁用素材编号。素材尺寸为旋转后可见宽高。片单检查依据所填数据，不能证明实际文件可读。
- `regions` 是需要保留的矩形列表，左上角为原点，x、y、width、height 为相对整幅图的 0 至 1 数值。视频请考虑镜头中主体运动覆盖的区域。
- 裁切尽量围绕全部保护区域居中。输出 `crop` 同样使用相对坐标。`review_ids` 列出没有标注或主体超框的镜头。未经人工复核，不建议直接应用这些框。
