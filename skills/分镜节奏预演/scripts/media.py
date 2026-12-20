"""Plan or render a silent storyboard preview. Only local files are accepted."""

import argparse
import json
import runpy
import shutil
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory

board = runpy.run_path(str(Path(__file__).with_name("board.py")))
need = board["need"]
FPS = 30
SIZES = {"16:9": "960:540", "9:16": "540:960", "1:1": "720:720"}
IMAGES = {".ppm", ".png", ".jpg", ".jpeg"}
MOVIES = {".mp4", ".mov"}


def verified(folder, source):
    root = folder.resolve()
    p = Path(source)
    need(
        not p.is_absolute() and not p.drive and ".." not in p.parts,
        "请使用片单目录内相对路径",
    )
    path = (root / p).resolve()
    need(path.is_relative_to(root) and path.is_file(), "找不到片单目录内的素材")
    return path


def _jobs(folder, shots, temp, size):
    elapsed, previous, jobs = (0, 0, [])
    for shot in shots:
        elapsed += shot["duration_ms"]
        end = round(elapsed * FPS / 1000)
        frames = end - previous
        previous = end
        pair = shot["method"] == "pair"
        need(frames >= (2 if pair else 1), "镜头时长不足预演一帧")
        clips = [(shot["preview"], frames)]
        if pair:
            clips = [
                (shot["uploads"][0], frames // 2),
                (shot["uploads"][1], frames - frames // 2),
            ]
        for source, length in clips:
            start = shot["in_ms"] if shot["method"] == "live" else None
            jobs.append(
                (
                    verified(folder, source),
                    length,
                    start,
                    temp / f"{len(jobs):05}.mp4",
                    size,
                )
            )
    return (jobs, elapsed)


def run(args):
    result = subprocess.run(
        args,
        check=False,
        capture_output=True,
        timeout=120,
        encoding="utf-8",
        errors="replace",
    )
    if result.returncode:
        raise ValueError(f"{args[0]} 处理失败：{result.stderr[-250:]}")
    return result.stdout


def verify_video(path, frames, size):
    raw = run(
        [
            "ffprobe",
            "-v",
            "error",
            "-count_frames",
            "-select_streams",
            "v:0",
            "-show_entries",
            "stream=width,height,nb_read_frames,duration",
            "-of",
            "json",
            str(path),
        ]
    )
    streams = json.loads(raw).get("streams", [])
    need(len(streams) == 1, "预演没有视频流")
    measured = streams[0]
    need(f"{measured.get('width')}:{measured.get('height')}" == size, "预演尺寸不符")
    need(
        measured.get("nb_read_frames") == str(frames),
        "实际帧数不符，请检查源片入点和长度",
    )
    duration = float(measured.get("duration", 0))
    need(abs(duration - frames / FPS) < 1 / FPS, "实际时长不符")
    return duration


def render(jobs, temp, dest, total, size):
    need(dest.suffix.lower() == ".mp4" and not dest.exists(), "请指定全新的 MP4 文件")
    for source, frames, start, path, _ in jobs:
        inputs = (
            ["-ss", f"{start / 1000:.3f}", "-f", "mov"]
            if start is not None
            else [
                "-f",
                "image2",
                "-pattern_type",
                "none",
                "-loop",
                "1",
                "-framerate",
                str(FPS),
            ]
        )
        filters = (
            f"fps={FPS},scale={size}:force_original_aspect_ratio=decrease,"
            f"pad={size}:(ow-iw)/2:(oh-ih)/2,setsar=1,format=yuv420p"
        )
        run(
            [
                "ffmpeg",
                "-nostdin",
                "-v",
                "error",
                "-protocol_whitelist",
                "file",
                *inputs,
                "-i",
                str(source),
                "-map",
                "0:v:0",
                "-map_metadata",
                "-1",
                "-an",
                "-frames:v",
                str(frames),
                "-vf",
                filters,
                "-c:v",
                "libx264",
                "-preset",
                "veryfast",
                "-bf",
                "0",
                str(path),
            ]
        )
        verify_video(path, frames, size)
    listing = temp / "parts.txt"
    listing.write_text(
        "".join(f"file '{job[3].name}'\n" for job in jobs), encoding="ascii"
    )
    merged = temp / "preview.mp4"
    run(
        [
            "ffmpeg",
            "-nostdin",
            "-v",
            "error",
            "-f",
            "concat",
            "-safe",
            "1",
            "-i",
            str(listing),
            "-an",
            "-c:v",
            "copy",
            "-movflags",
            "+faststart",
            str(merged),
        ]
    )
    duration = verify_video(merged, total, size)
    with merged.open("rb") as src, dest.open("xb") as out:
        shutil.copyfileobj(src, out)
    need(merged.stat().st_size == dest.stat().st_size, "成片复制不完整")
    return duration


def preview(plan, output=None):
    data = json.loads(plan.read_text(encoding="utf-8-sig"))
    shots, order = board["prepare"](data)
    aspect = data.get("aspect", "16:9")
    need(aspect in tuple(SIZES), "仅支持 16:9、9:16 或 1:1")
    size = SIZES[aspect]
    for shot in shots:
        valid = MOVIES if shot["method"] == "live" else IMAGES
        need(
            all(Path(f).suffix.lower() in valid for f in shot["uploads"]),
            "文件类型与预演方式不一致",
        )
    with TemporaryDirectory() as tmp:
        jobs, ms = _jobs(plan.parent, shots, Path(tmp), size)
        total = sum(job[1] for job in jobs)
        info = {
            "dependency_order": order,
            "playback": [s["id"] for s in shots],
            "size": size,
            "fps": FPS,
            "frames": total,
            "duration_ms": ms,
            "part_frames": [j[1] for j in jobs],
        }
        if output is not None:
            info["verified_seconds"] = render(jobs, Path(tmp), output, total, size)
        return info


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("plan", type=Path)
    parser.add_argument("--out", type=Path, help="保存为新的 MP4，省略时只检查片单")
    args = parser.parse_args()
    try:
        print(json.dumps(preview(args.plan, args.out), ensure_ascii=False, indent=2))
    except (ValueError, OSError, subprocess.TimeoutExpired) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
