# 商品素材索引

用一个本地目录管理同款多色的商品图和视频。脚本只读目录和文件大小，不上传、不移动文件。Python 3.10+。

## 五步试用

在本目录运行以下命令。

1. `python -m pip install -r requirements.txt` 安装示例与测试依赖。实际索引工具只需要标准库。
2. `python examples/create_sample.py demo` 生成四张小图。目录结构为 `根目录/货号/颜色/类别/文件`，例如 `demo/A01/蓝色/白底图/01.png`。
3. `python scripts/material_index_query.py demo --sku A01 --color 蓝色` 精确匹配一组，报告缺视频。货号 A010 不会被选中。
4. `python scripts/material_index_query.py demo --sku A01 --sku A02 --required 白底图,详情图 --out catalog.json` 保存索引。应看到两个颜色、蓝色加厚缺详情图、A02 缺货号目录。输出文件须为新路径。
5. `python -m pytest -q tests` 验证查找与缺口。改用自己的根目录和完整货号，先不传 `--out` 预览。加 `--color 蓝色 --contains` 可找出所有含该词的颜色候选，请再人工核色。

## 使用范围

每个类别可有多个文件，脚本只读该类别的直接子文件。收录非空 JPG、JPEG、PNG、WEBP、TIF、TIFF、MP4、MOV、M4V、WEBM。类别按目录名判断，文件类型按后缀判断。隐藏项、链接和空文件跳过，不验证媒体可解码性。结果中的路径相对于输入根目录，便于在同结构的另一台机器使用。
