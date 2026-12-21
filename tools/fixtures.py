"""Generate a small offline test set in a fresh, disposable folder."""

import argparse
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


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("dest", type=Path)
    generate(parser.parse_args().dest)
