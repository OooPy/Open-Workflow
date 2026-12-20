# 详情页拼接与切片

按文件名自然排序，如 1、2、10。先将每张图缩放到同一宽度，再连续取行输出 JPEG。切片可跨越源图边界，末片只保留实际高度。Python 3.10+。

## 五步试用

从本目录开始。

1. `python -m pip install -r requirements.txt` 安装依赖。
2. `python examples/create_sample.py demo` 在新目录生成三张纯色图。
3. `python scripts/stitch_detail_pages.py demo --width 400 --height 500` 检查预览。源图按红、绿、蓝排列，预计总高 1400 像素。
4. `python scripts/stitch_detail_pages.py demo --width 400 --height 500 --out ready` 导出。打开 ready 查看三张 JPEG，高度依次为 500、500、400。第一张包含红和绿，末张包含绿和蓝。已有目录不会被覆盖。
5. `python -m pytest -q tests` 检查切口和透明底处理。换成实际详情图目录后先预览顺序，在 manifest.json 查看每张源图的起止位置、每片压缩质量、字节数及文件摘要。

## 范围

输入限当前目录的单帧 JPG、JPEG、PNG、WEBP、TIF、TIFF。图片按方向信息旋转，透明部分补白。默认宽 790 像素，限高 1500 像素，每片严格小于 1 MiB。这些是工具默认值，请核对目标渠道的实际要求。处理时保留一张源图和分片画布，无需生成超长整图。源图与缩放后的每张图分别限制在 4000 万像素以内。输出必须放到源目录之外。
