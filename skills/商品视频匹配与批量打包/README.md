# 商品视频匹配与批量打包

把一个货号下的多个候选视频整理成可交付的 ZIP。可按商品编码分别命名，也可让多个商品共用一个货号视频。工具只在本地操作，无上传入口。

## 五步试用

在本目录操作，使用 Python 3.10+ 和带 ffprobe 的 FFmpeg。生成演示片还需 libx264 编码器。

1. 运行 `ffprobe -version` 和 `python scripts/prepare_video_batches.py --help`。
2. 查看 [商品清单](examples/requests.json)。每行有 sku 货号、product_id 商品编码及可选的原表行号 row。用字符串保存编号和前导零。货号用英文字母、数字、下划线或短横线，以字母或数字开头。
3. 在一个新目录生成两段纯色测试片，运行 `python examples/make_demo.py output/media`。
4. 执行 `python scripts/prepare_video_batches.py --requests examples/requests.json --media output/media --by-sku --output output/packed`。预期 3 个商品、2 个货号、2 条视频和 1 个压缩包。
5. 在结果目录核对「商品编码对应表.csv」「整理明细.csv」和「整理总结.json」，解压查看文件。安装 pytest 后执行 `python -m pytest -q tests`，测试用模拟探测结果，不用 FFmpeg。

## 使用自己的素材

- `--media` 只检查指定目录下的「货号.mp4」和同名货号文件夹中一层的 MP4。需要保留颜色等信息时，将 [候选示例](examples/candidates.json) 另存到自己的素材目录，使用 `--candidates 候选.json` 替换 `--media` 参数。相对路径以候选 JSON 所在目录为准。只使用可信的本地文件。
- 画面旋转后短边至少 720 像素，时长至少 5 秒。竖屏优先，其次方形和横屏；同方向下兼顾不同颜色和分辨率。仅比较同一货号内的重复文件内容。每批最多 200 个文件。以上为工具默认筛选规则，使用前另核对目标渠道要求。
- `--by-sku` 下可省略商品编码，每个货号一条。去掉此参数则要求数字商品编码，按「商品编码-货号-序号」命名，每个商品最多 3 条。
- 缺少合格素材时仍交付已通过的部分，退出码为 1，查看「缺失商品.csv」和「未通过视频参数.csv」。参数或输入错误返回 2。相同输入可重跑，工具会比较整理计划并核对已有文件和压缩包；换素材或改规则请指定新目录。
- 明细、清单、缓存可能含本机路径和商品信息，请放在自己的私有目录，不要提交到公开仓库。ZIP 内只放视频，原视频自身的声音、画面和元数据仍须人工审核。
