"""Generate a small offline test set in a fresh, disposable folder."""

import argparse
import itertools
import shutil
import subprocess
from pathlib import Path


def generate(dest):
    dest.mkdir(parents=True, exist_ok=False)
    for folder in ("a", "b"):
        (dest / folder).mkdir()
    source = dest / "a/001.mp4"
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
            "testsrc2=size=160x96:rate=12:duration=2",
            "-f",
            "lavfi",
            "-i",
            "sine=frequency=440:duration=2",
            "-fflags",
            "+bitexact",
            "-flags:v",
            "+bitexact",
            "-flags:a",
            "+bitexact",
            "-threads",
            "1",
            "-c:v",
            "mpeg4",
            "-c:a",
            "aac",
            "-metadata",
            "creation_time=2024-01-01T00:00:00Z",
            str(source),
        ],
        check=True,
    )
    shutil.copyfile(source, dest / "b/001.mp4")
    shutil.copyfile(source, dest / "-renamed copy.MP4")
    # Same container size, different payload. Keep a deliberately broken case too.
    altered = bytearray(source.read_bytes())
    altered[len(altered) // 2] ^= 1
    (dest / "different.mp4").write_bytes(altered)
    (dest / "broken.mov").write_bytes(b"truncated")
    (dest / "empty.mp4").touch()


def usb_sample(dest):
    """Create eight different takes and their exact copies in a fresh directory."""
    dest.mkdir(mode=0o700)
    first, second = dest / "A", dest / "B"
    first.mkdir()
    second.mkdir()
    for n in range(8):
        seconds = 6 + n % 4
        for suffix, size in (("mp4", "1280x720"), ("LRF", "320x180")):
            path = first / f"take-{n:02d}.{suffix}"
            subprocess.run(
                [
                    "ffmpeg",
                    "-hide_banner",
                    "-nostdin",
                    "-loglevel",
                    "error",
                    "-n",
                    "-f",
                    "lavfi",
                    "-i",
                    f"testsrc2=size={size}:rate=24:duration={seconds},hue=h={n * 37}",
                    "-f",
                    "lavfi",
                    "-i",
                    f"sine=frequency={400 + n * 60}:sample_rate=48000:duration={seconds}",
                    "-map",
                    "0:v:0",
                    "-map",
                    "1:a:0",
                    "-filter_threads",
                    "1",
                    "-threads:v",
                    "1",
                    "-g",
                    "24",
                    "-c:v",
                    "libx264",
                    "-preset",
                    "veryfast",
                    "-crf",
                    "25",
                    "-pix_fmt",
                    "yuv420p",
                    "-c:a",
                    "aac",
                    "-b:a",
                    "64k",
                    "-f",
                    "mp4",
                    str(path),
                ],
                check=True,
            )
            shutil.copyfile(path, second / path.name)


def generate_pairs(root):
    root.mkdir()

    def encode(name, inputs, output):
        subprocess.run(
            [
                "ffmpeg",
                "-nostdin",
                "-v",
                "error",
                "-n",
                *inputs,
                *output,
                "-threads",
                "1",
                str(root / name),
            ],
            check=True,
        )

    def pattern(name, video, hz, language="eng", *options):
        encode(
            name,
            ["-f", "lavfi", "-i", video, "-f", "lavfi", "-i", f"sine=frequency={hz}:duration=6"],
            [
                "-c:v",
                "libx264",
                "-g",
                "5",
                "-pix_fmt",
                "yuv420p",
                "-c:a",
                "aac",
                "-metadata:s:a:0",
                f"language={language}",
                *options,
            ],
        )

    pattern("main.mp4", "testsrc2=s=320x180:r=10:d=6", 440)
    encode(
        "small.mp4",
        ["-i", str(root / "main.mp4")],
        ["-vf", "scale=160:90", "-g", "5", "-c:v", "mpeg4", "-c:a", "copy"],
    )
    encode(
        "alternate.mp4",
        ["-i", str(root / "main.mp4"), "-f", "lavfi", "-i", "sine=frequency=880:duration=6"],
        [
            "-map",
            "0:v",
            "-map",
            "1:a",
            "-c:v",
            "copy",
            "-c:a",
            "aac",
            "-ac",
            "2",
            "-metadata:s:a:0",
            "language=fra",
        ],
    )
    # Keep the setting fixed and move a different foreground subject through it.
    for i, y in enumerate((35, 110)):
        graph = f"smptebars=s=320x180:r=10:d=6[bg];color=white:s=40x32:r=10:d=6[fg];[bg][fg]overlay=x=42*t:y={y}"
        pattern(f"take{i}.mp4", graph, 500 + i)
    pattern("unrelated.mp4", "testsrc=s=320x180:r=10:d=6", 660)
    pattern("dark.mp4", "color=black:s=320x180:r=10:d=6", 880)
    return {
        tuple(sorted(pair))
        for pair in itertools.combinations(["main.mp4", "small.mp4", "alternate.mp4"], 2)
    }


def labeled(dest):
    """Build the larger training set described by manifest.example.json."""
    generate(dest)
    scene = dest / "scene"
    generate_pairs(scene)
    source = scene / "main.mp4"

    def encode(name, *filters):
        subprocess.run(
            [
                "ffmpeg",
                "-v",
                "error",
                "-nostdin",
                "-n",
                "-threads",
                "1",
                "-i",
                str(source),
                *filters,
                "-threads",
                "1",
                "-c:v",
                "libx264",
                "-pix_fmt",
                "yuv420p",
                "-c:a",
                "aac",
                str(scene / name),
            ],
            check=True,
        )

    encode("excerpt.mp4", "-ss", "1", "-t", "3")
    encode("portrait.mp4", "-vf", "transpose=clock", "-g", "120", "-sc_threshold", "0")
    encode("shake.mp4", "-vf", "crop=256:144:32+30*sin(n*2):18+16*cos(n*2)")
    encode("night.mp4", "-vf", "eq=brightness=-0.35:contrast=0.5", "-an")
    encode("moment.mp4", "-vf", "drawbox=color=black:t=fill:enable='lt(t,2)+gte(t,4)'")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("dest", type=Path)
    kind = parser.add_mutually_exclusive_group()
    kind.add_argument("--labeled", action="store_true", help="include short review examples")
    kind.add_argument("--usb", action="store_true", help="16 MP4s and paired LRFs for scan trials")
    args = parser.parse_args()
    try:
        if args.usb:
            usb_sample(args.dest)
        else:
            (labeled if args.labeled else generate)(args.dest)
    except FileExistsError:
        # This script also runs without an installed pyvidsort, so it has its own texts.
        name = repr(str(args.dest))
        raise SystemExit(
            f"Error: {name} already exists. Nothing changed. Choose a new folder."
        ) from None
    except FileNotFoundError as error:
        name = repr(str(error.filename))
        raise SystemExit(
            f"Error: {name} is missing. Install FFmpeg, or check the folder."
        ) from None
