# 剪映草稿编辑

先检查时间线，再核对原片，最后按需生成独立草稿包。自带案例是 4 秒的合成测试片，有两个镜头、一段配乐和一条字幕。可单独运行前两步，无需登录和安装剪映。

## 五步试用

从本目录运行。基础校验使用 Python 3.10+ 标准库。完整示例使用 Python 3.12、带 ffprobe 和 libx264 的 FFmpeg，以及 [pyJianYingDraft 0.3.1](https://pypi.org/project/pyJianYingDraft/0.3.1/)。

1. 阅读 [时间线样例](examples/plan.json)，执行 `python scripts/jianying_draft.py --help`。
2. 执行 `python scripts/jianying_draft.py examples/plan.json`。预期阶段为 `timeline_only`，总时长 4 秒。该步骤尚未查看素材文件。
3. 执行 `python examples/make_demo.py output/demo` 生成测试图案、测试音和计划副本。再执行 `python scripts/jianying_draft.py output/demo/plan.json --freeze output/checked.json` 检查素材时长、所需轨道并记录文件校验值。预期阶段为 `media_checked`。
4. 阅读核验结果，在独立环境运行 `python -m pip install -r requirements-draft.txt`，再执行 `python scripts/jianying_draft.py output/checked.json --build output/package`。工具核对原件变化，调用第三方库写出新草稿，回读片段数和总时长。请使用新的输出路径，重复执行不覆盖。
5. 对照 `output/package/build_report.json` 检查 `draft` 子目录。报告中的 `opened_in_editor` 为假，意味着尚未经过剪映原生验证。按所用版本支持的方式导入副本，试听配乐、检查切点、字幕与变速段，保存后重开。第三方库和不同剪映版本可能不兼容。不要替换现有草稿库或手改应用索引。

## 制作自己的计划

- 所有时间以秒计。素材路径相对于计划文件，也可以指定用户拥有且允许读取的本地文件。视频示例为 MP4，配乐为 WAV。不要移动生成草稿后引用的源文件。
- `shots` 按成片顺序排列。每个镜头的素材出点减入点必须等于成片时长乘倍速。原声不为零时要求素材有音轨。画面重叠会报错，明显空白会给出提示。可用 `clip_settings` 指定缩放、旋转、位移、翻转和透明度。
- 不需要配乐时省略 `music`。使用配乐时，同一文件的各段需按时间线排列，不能重叠。字幕 `texts` 可以省略。示例中字幕参数含字号、位置和渐显渐隐时长。
- 校验后的计划及草稿可能含原文件完整路径、文案和内容指纹，放在本机私有目录。修改计划、素材或路径后重新核验，生成新副本。复杂转场、特效和人工修改需要在编辑器复核。
- 安装 pytest 后使用 `python -m pytest -q tests` 运行离线测试。测试通过只说明校验和回读规则满足样例。可选的真实草稿构建依赖第三方库，参考[上游项目](https://github.com/GuanYixuan/pyJianYingDraft)。
