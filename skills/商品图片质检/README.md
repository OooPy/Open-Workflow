# 商品图片质检

离线检查一组主图或白底图，输出尺寸、四角亮度、疑似主体边界、异常项和相似图配对。仅读取当前目录的图片，不递归、不修改原件。Python 3.10+。

## 五步试用

从本目录开始。

1. 运行 `python -m pip install -r requirements.txt` 安装 Pillow 和测试依赖。
2. 运行 `python examples/create_sample.py demo` 在新目录生成两张相同的虚构提袋图和一张棕色小图。
3. 运行 `python scripts/image_qa.py demo`。应有 3 张可读图片、1 对距离为 0 的相似图。小图会提示短边不足、疑似非白底和贴边。
4. 运行 `python scripts/image_qa.py demo --min-side 500 --white 235 --distance 3 --out review.json` 保存报告。输出文件必须为新文件。
5. 运行 `python -m pytest -q tests` 检查异常图处理。将 demo 替换成自己的图片文件夹，按实际用途调节参数。

## 如何判断

- 先按图片方向旋转，透明处按白底合成。默认短边下限为 600 像素。四角各自取 RGB 三通道均值中的最小值，与 `--white`（默认 240）比较。主体边框按任一通道低于阈值的像素计算，浅色商品、阴影和边框会影响结果。
- `similar_pairs` 用 256 位灰度差异指纹，位差不超过 `--distance`（默认 4）时列为待核。图像损坏时记录错误并排除配对。色差和细节变化可能没有反映在指纹里，务必查看原图。
- 仅检查 JPG、JPEG、PNG、WEBP、TIF、TIFF 的首帧。两两比较的耗时随数量平方增长，建议按款、按目录分批处理。
