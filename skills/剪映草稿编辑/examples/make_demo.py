"""Create local test media and a copy of the sample plan in a new folder."""

import argparse
import shutil
import subprocess
from pathlib import Path


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path, help="新的演示目录")
    args = parser.parse_args()
    args.folder.mkdir(parents=True, exist_ok=False)
    shutil.copyfile(Path(__file__).with_name("plan.json"), args.folder / "plan.json")
    cmd = ["ffmpeg", "-v", "error", "-nostdin", "-n", "-f", "lavfi", "-i"]
    subprocess.run(
        [
            *cmd,
            "testsrc2=size=1280x720:rate=25:duration=6",
            "-c:v",
            "libx264",
            "-pix_fmt",
            "yuv420p",
            str(args.folder / "sample.mp4"),
        ],
        check=True,
    )
    subprocess.run(
        [
            *cmd,
            "sine=frequency=440:duration=5",
            "-c:a",
            "pcm_s16le",
            str(args.folder / "tone.wav"),
        ],
        check=True,
    )


if __name__ == "__main__":
    main()
