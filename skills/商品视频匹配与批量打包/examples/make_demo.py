"""Generate two synthetic clips for a local smoke check."""

import argparse
import subprocess
from pathlib import Path


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path, help="尚不存在的演示目录")
    args = parser.parse_args()
    args.folder.mkdir(parents=True, exist_ok=False)
    for sku, color in (("BOX01", "teal"), ("CUP02", "gray")):
        subprocess.run(
            [
                "ffmpeg",
                "-v",
                "error",
                "-nostdin",
                "-n",
                "-f",
                "lavfi",
                "-i",
                f"color=c={color}:s=720x960:d=6:r=24",
                "-c:v",
                "libx264",
                "-pix_fmt",
                "yuv420p",
                str(args.folder / (sku + ".mp4")),
            ],
            check=True,
        )


if __name__ == "__main__":
    main()
