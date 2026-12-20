"""从本地计划检查时间线、核验素材并生成独立剪映草稿包。"""

from __future__ import annotations

import argparse
import hashlib
import json
import subprocess
import uuid
from importlib import metadata, util
from pathlib import Path


def _load_timeline():
    spec = util.spec_from_file_location(
        "draft_timeline", Path(__file__).with_name("timeline.py")
    )
    module = util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


timeline = _load_timeline()


def digest_file(path):
    digest = hashlib.sha256()
    with Path(path).open("rb") as stream:
        for block in iter(lambda: stream.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def write_new(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("x", encoding="utf-8") as stream:
        json.dump(data, stream, ensure_ascii=False, indent=2, allow_nan=False)


def check_source_hashes(plan):
    for shot in plan["shots"]:
        if (
            not shot.get("source_sha256")
            or digest_file(shot["source_path"]) != shot["source_sha256"]
        ):
            raise ValueError(f"{shot['id']}: 素材缺少冻结校验值或审核后已变化")
    music = plan.get("music") or {}
    if music.get("segments"):  # noqa: SIM102 - 仅有配乐片段时才要求音频校验
        if not music.get("sha256") or digest_file(music["path"]) != music["sha256"]:
            raise ValueError("音乐缺少冻结校验值或审核后已变化")


def add_text_segments(draft, script, texts):
    encoded_actions = []
    for i, item in enumerate(texts):
        track = script.append_tracks(
            [draft.TrackSpec(draft.TrackType.text, f"文字 {i + 1}")]
        )[0]
        seg = draft.TextSegment(
            item["text"],
            draft.trange_seconds(item["start"], duration=item["duration"]),
            style=draft.TextStyle(
                **{
                    "size": item.get("font_size", 24),
                    "align": 1,
                    **item.get("text_style", {}),
                }
            ),
            border=draft.TextBorder(**item["text_border"])
            if item.get("text_border")
            else None,
            clip_settings=draft.ClipSettings(transform_y=item.get("position_y", 0)),
        )
        if item.get("fade_in", 0):
            seg.add_animation(
                draft.TextIntro.渐显, duration=round(item["fade_in"] * 1_000_000)
            )
        if item.get("fade_out", 0):
            seg.add_animation(
                draft.TextOutro.渐隐, duration=round(item["fade_out"] * 1_000_000)
            )
        script.add_segment(seg, track=track)
        for key in ("text_style", "text_border"):
            if item.get(key):
                encoded_actions.append(
                    {
                        "object": item.get("id", f"text:{i}"),
                        "kind": key,
                        "parameters": item[key],
                        "state": "written_to_package",
                        "native_verified": False,
                    }
                )
    return encoded_actions


def probe_file(path):
    proc = subprocess.run(
        [
            "ffprobe",
            "-v",
            "error",
            "-show_streams",
            "-show_format",
            "-of",
            "json",
            str(path),
        ],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=45,
        check=True,
    )
    return json.loads(proc.stdout)


def freeze(plan, base):
    """Use a copy, keep all original plan and media files unchanged."""
    plan = json.loads(json.dumps(plan, allow_nan=False))
    timeline.validate(plan)
    cache = {}

    def inspect(path, kind, stop, needs_audio=False):
        resolved = (base / path).resolve(strict=True)
        if not resolved.is_file():
            raise ValueError("素材应为本地文件")
        if resolved not in cache:
            before = resolved.stat()
            info = probe_file(resolved)
            fingerprint = digest_file(resolved)
            after = resolved.stat()
            if (after.st_size, after.st_mtime_ns) != (
                before.st_size,
                before.st_mtime_ns,
            ):
                raise ValueError("核验期间素材已变化")
            cache[resolved] = (info, fingerprint)
        info, fingerprint = cache[resolved]
        streams = [
            s
            for s in info["streams"]
            if not s.get("disposition", {}).get("attached_pic")
        ]
        matching = [s for s in streams if s["codec_type"] == kind]
        if not matching or (
            needs_audio and not any(s["codec_type"] == "audio" for s in streams)
        ):
            raise ValueError("缺少画面或要求的音轨")
        duration = matching[0].get("duration")
        if duration in ("N/A", None, ""):
            duration = info["format"]["duration"]
        actual = float(duration)
        if not timeline.finite_number(actual) or stop > actual + 1e-6:
            raise ValueError("剪辑区间超出素材")
        return str(resolved), fingerprint

    for shot in plan["shots"]:
        shot["source_path"], shot["source_sha256"] = inspect(
            shot["source_path"],
            "video",
            shot["source_out"],
            shot["original_audio_volume"] > 0,
        )
    music = plan.get("music") or {}
    if music.get("segments"):
        music["path"], music["sha256"] = inspect(
            music["path"], "audio", max(s["source_out"] for s in music["segments"])
        )
    return plan


def build(plan, output):
    expected = timeline.validate(plan)
    check_source_hashes(plan)
    if output.exists():
        raise FileExistsError("输出目录已存在，请使用新目录")
    if metadata.version("pyJianYingDraft") != "0.3.1":
        raise ValueError("本适配器针对 pyJianYingDraft 0.3.1")
    import pyJianYingDraft as draft

    output.mkdir(parents=True, exist_ok=False)
    script = draft.DraftFolder(str(output)).create_draft(
        "draft", plan["width"], plan["height"], plan["fps"], maintrack_adsorb=False
    )
    script.content["id"] = str(uuid.uuid4()).upper()
    script.content["name"] = plan["title"]
    video = script.append_track(draft.TrackSpec(draft.TrackType.video, "画面与原声"))
    for shot in plan["shots"]:
        seg = draft.VideoSegment(
            shot["source_path"],
            draft.trange_seconds(shot["timeline_start"], duration=shot["duration"]),
            source_timerange=draft.trange_seconds(
                shot["source_in"], duration=shot["source_out"] - shot["source_in"]
            ),
            speed=shot["speed"],
            volume=shot["original_audio_volume"],
            clip_settings=draft.ClipSettings(**shot.get("clip_settings", {})),
        )
        script.add_segment(seg, track=video)
    music = plan.get("music") or {}
    if music.get("segments"):
        audio = script.append_track(draft.TrackSpec(draft.TrackType.audio, "配乐"))
        for item in music["segments"]:
            length = item["source_out"] - item["source_in"]
            seg = draft.AudioSegment(
                music["path"],
                draft.trange_seconds(item["timeline_start"], duration=length),
                source_timerange=draft.trange_seconds(
                    item["source_in"], duration=length
                ),
                volume=item["volume"],
            )
            if item["fade_in"] or item["fade_out"]:
                seg.add_fade(
                    round(item["fade_in"] * 1_000_000),
                    round(item["fade_out"] * 1_000_000),
                )
            script.add_segment(seg, track=audio)
    add_text_segments(draft, script, plan.get("texts", []))
    script.save()
    content = json.loads(Path(script.save_path).read_text(encoding="utf-8"))
    counts = verify_content(content, expected)
    check_source_hashes(plan)
    report = {
        "status": "package_generated",
        "opened_in_editor": False,
        "tracks": counts,
        "duration": expected["duration"],
        "warnings": expected["warnings"],
        "draft_sha256": digest_file(script.save_path),
    }
    write_new(output / "build_report.json", report)
    return report


def verify_content(content, expected):
    tracks = content["tracks"]
    counts = {
        kind: sum(len(t["segments"]) for t in tracks if t["type"] == kind)
        for kind in ("video", "audio", "text")
    }
    if any(expected[k] != v for k, v in counts.items()):
        raise ValueError("草稿轨道片段数与计划不一致")
    if abs(content["duration"] / 1_000_000 - expected["duration"]) > 1e-4:
        raise ValueError("草稿总时长与计划不一致")
    return counts


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("plan", type=Path, help="JSON 剪辑计划或已核验的计划")
    opts = parser.add_mutually_exclusive_group()
    opts.add_argument(
        "--freeze", type=Path, help="检查本地素材，另存带文件校验值的计划"
    )
    opts.add_argument("--build", type=Path, help="用已核验的计划创建新的独立草稿目录")
    args = parser.parse_args()
    try:
        plan = json.loads(args.plan.read_text(encoding="utf-8-sig"))
        result = timeline.validate(plan)
        if args.freeze:
            write_new(args.freeze, freeze(plan, args.plan.resolve().parent))
            result["status"] = "media_checked"
        elif args.build:
            result = build(plan, args.build)
        else:
            result["status"] = "timeline_only"
    except (
        OSError,
        ValueError,
        TypeError,
        OverflowError,
        KeyError,
        AttributeError,
        ImportError,
        subprocess.SubprocessError,
    ) as exc:
        parser.error(str(exc))
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
