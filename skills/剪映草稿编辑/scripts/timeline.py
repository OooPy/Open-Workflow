"""对视频、配乐和字幕计划进行离线检查。"""

import math


def finite_number(value):
    return (
        isinstance(value, (int, float))
        and not isinstance(value, bool)
        and math.isfinite(value)
    )


def check_shot_timing(shot, previous_end):
    sid = shot["id"]
    errors, warnings = [], []
    start, duration, speed = shot["timeline_start"], shot["duration"], shot["speed"]
    if (
        min(start, shot["source_in"], shot["original_audio_volume"]) < 0
        or duration <= 0
        or speed <= 0
    ):
        errors.append(f"{sid}: 非法时间/速度/音量")
    if abs((shot["source_out"] - shot["source_in"]) - duration * speed) > 0.04:
        errors.append(f"{sid}: 源片范围与时长/速度不一致")
    if start < previous_end - 0.04:
        errors.append(f"{sid}: 主画面轨重叠或顺序错误")
    if start > previous_end + 0.04:
        warnings.append(
            f"{sid}: 前方存在 {start - previous_end:.3f} 秒画面空白，需明确意图"
        )
    return errors, warnings, start + duration


def validate_clip_settings(shot):
    allowed = {
        "alpha",
        "rotation",
        "scale_x",
        "scale_y",
        "transform_x",
        "transform_y",
        "flip_horizontal",
        "flip_vertical",
    }
    errors = []
    for key, value in shot.get("clip_settings", {}).items():
        if key not in allowed:
            errors.append(f"{shot['id']}: 未支持的画面参数 {key}")
        elif key.startswith("flip_"):
            if not isinstance(value, bool):
                errors.append(f"{shot['id']}: {key} 必须为布尔值")
        elif not finite_number(value):
            errors.append(f"{shot['id']}: {key} 必须为有限数字")
        elif (key.startswith("scale_") and value <= 0) or (
            key == "alpha" and not 0 <= value <= 1
        ):
            errors.append(f"{shot['id']}: {key} 超出合法范围")
    return errors


def _numbers(item, names):
    for name in names:
        if not finite_number(item.get(name)) or item[name] < 0:
            raise ValueError(f"字段 {name} 需要非负的有限数字")


def _text(value):
    if not isinstance(value, str) or not value.strip():
        raise ValueError("编号、路径与文本不能为空")
    return value


def _rows(value):
    if not isinstance(value, list) or not all(isinstance(item, dict) for item in value):
        raise ValueError("轨道内容应为对象数组")
    return value


def validate(plan):
    for field in ("width", "height", "fps"):
        if type(plan[field]) is not int or plan[field] <= 0:
            raise ValueError(f"{field} 应为正整数")
    _text(plan["title"])
    warnings = []
    ids = set()
    end = 0.0
    for shot in _rows(plan["shots"]):
        sid = _text(shot["id"])
        if sid in ids:
            raise ValueError("镜头编号重复")
        ids.add(sid)
        _text(shot["source_path"])
        _numbers(
            shot,
            (
                "timeline_start",
                "duration",
                "source_in",
                "source_out",
                "speed",
                "original_audio_volume",
            ),
        )
        errors, gaps, next_end = check_shot_timing(shot, end)
        errors.extend(validate_clip_settings(shot))
        if errors:
            raise ValueError("；".join(errors))
        if (
            shot["timeline_start"] < end - 1e-6
            or shot["source_out"] <= shot["source_in"]
        ):
            raise ValueError("画面存在重叠或源区间非法")
        effective = (shot["source_out"] - shot["source_in"]) / shot["speed"]
        if abs(effective - shot["duration"]) > 1e-6:
            raise ValueError("请统一素材区间、倍速和目标时长")
        warnings.extend(gaps)
        end = next_end
    if not ids:
        raise ValueError("至少需要一个镜头")
    music = plan.get("music") or {}
    segments = _rows(music.get("segments", []))
    music_end = 0.0
    for seg in segments:
        _text(music["path"])
        _numbers(
            seg,
            (
                "timeline_start",
                "source_in",
                "source_out",
                "volume",
                "fade_in",
                "fade_out",
            ),
        )
        length = seg["source_out"] - seg["source_in"]
        if length <= 0 or seg["fade_in"] + seg["fade_out"] > length + 1e-6:
            raise ValueError("配乐区间或淡化时长非法")
        if seg["timeline_start"] < music_end - 1e-6:
            raise ValueError("配乐段重叠")
        music_end = seg["timeline_start"] + length
        if music_end > end + 1e-6:
            raise ValueError("配乐超出画面")
    texts = _rows(plan.get("texts", []))
    for text in texts:
        _text(text["text"])
        _numbers(text, ("start", "duration"))
        if not text["duration"] or text["start"] + text["duration"] > end + 1e-6:
            raise ValueError("字幕超出画面")
        for name in ("fade_in", "fade_out", "font_size"):
            if name in text:
                _numbers(text, (name,))
        if text.get("fade_in", 0) + text.get("fade_out", 0) > text["duration"] + 1e-6:
            raise ValueError("字幕淡化长于字幕")
        if (
            not finite_number(text.get("position_y", 0))
            or text.get("font_size", 24) <= 0
        ):
            raise ValueError("字幕位置或字号无效")
    return {
        "duration": round(end, 6),
        "video": len(ids),
        "audio": len(segments),
        "text": len(texts),
        "warnings": warnings,
    }
