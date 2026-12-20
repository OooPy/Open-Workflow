# 商品主图批量排版

挑出场景图或白底候选，按原图比例放大或缩小，居中裁成指定尺寸。可在左上角放一枚自有透明标志。输出为 JPEG。

## 五步试用

1. 在本目录使用 Python 3.10+，运行 `python -m pip install -r requirements.txt`。
2. 运行 `python examples/sample.py cards`，创建两张纯色测试卡和一个圆形标志。
3. 运行 `python scripts/jd_main_image.py cards --logo cards/mark.png --filter scene --size 800 800`。应只选中 sky.png，写入 0 张。
4. 在同一命令末尾追加 `--out layout`，新建目录并回读 1 张 800×800 图片。打开 layout/frame-001.jpg，查看标志和商品位置。
5. 运行 `python -m pytest -q tests`。换用自己的目录时先预览，再选择新输出目录；无标志时省略 `--logo`。

## 筛选与复核

只处理目录第一层的 JPG、PNG、WebP、TIFF 静态图片，跳过隐藏文件、链接和指定的标志。使用显示方向，透明区铺白。四边每隔 4 像素采样，RGB 三通道均不低于 240 的样点占比达到 90% 时标为 white。默认 all，scene 选取其余图片。此法会误判白框或贴边商品。

默认画布 1000×1000，标志按原像素放置。宽高比与画布相差超过 6 倍的素材须先单独处理。输出目录必须不存在且上一级目录已存在。遇到磁盘写入或回读异常，目录中可能有部分结果，请更换新目录再试。
