# 分镜节奏预演

用少量本地色卡试一下开场和切换速度。脚本可检查镜号、依赖环、相对文件位置和时长，也能导出一段无声 MP4。

## 五步试用

1. 进入本目录，用 Python 3.10+ 运行 `python scripts/media.py --help`。实际输出与测试需要能运行 `ffmpeg -version` 和 `ffprobe -version`，并且 FFmpeg 支持 libx264。
2. 打开[片单](examples/plan.json)，运行 `python scripts/media.py examples/plan.json`。两镜合计 60 帧，三段分别为 24、18、18 帧。此步不解码视频。
3. 加 `--out trial.mp4` 生成 960×540 预演。查看回读的 `verified_seconds` 应为 2，播放时在约 1.4 秒处换色。
4. 在自己的目录放入片单和素材，调整 `duration_ms`，用新文件名再导出。时长不足的源视频会导致回读失败。
5. 运行 `python -m pip install pytest` 和 `python -m pytest -q tests` 验证真实合成及错误输入。

## 片单约定

`aspect` 可用 16:9、9:16 或 1:1。镜号 `id` 唯一，`shots` 的先后顺序就是播放顺序。可在 `depends_on` 中列出需先准备的镜号。文件均在片单所在目录或其子目录下。

| method | files | 说明 |
|---|---|---|
| still | 一张 PNG、JPEG 或 PPM | 定格 |
| pair | 同类型的两张图片 | 前后各占约一半帧数，不插帧 |
| live | 一个 MP4 或 MOV | 从非负整数 `in_ms` 处截取，默认从头起 |

时间按累计毫秒舍入到 30 fps，pair 至少两帧。保持原画面比例，不足处补黑边。导出前先在临时目录合成并逐段检查，单次外部命令最长 120 秒，适合短片试剪。
