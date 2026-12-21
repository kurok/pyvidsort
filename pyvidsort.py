"""Preview or copy videos into folders by modification date or format."""

import argparse
import shutil
from datetime import datetime
from pathlib import Path

FORMATS = {".mp4", ".mov", ".mkv", ".avi", ".webm", ".m4v", ".wmv", ".flv",
           ".mpg", ".mpeg", ".3gp", ".mts", ".m2ts"}


def organize(source, destination, by="date", apply=False):
    """Scan one directory, leaving original files untouched."""
    for video in sorted(source.iterdir()):
        extension = video.suffix.lower()
        if extension not in FORMATS or video.is_symlink() or not video.is_file():
            continue
        folder = extension[1:]
        if by == "date":
            folder = datetime.fromtimestamp(video.stat().st_mtime).strftime("%Y/%m")
        target = destination / folder / video.name
        if target.exists() or target.is_symlink():
            print(f"Skipping existing {target}")
            continue
        if not apply:
            print(f"Would copy {video} -> {target}")
            continue
        target.parent.mkdir(parents=True, exist_ok=True)
        with video.open("rb") as original:
            copy = target.open("xb")
            try:
                with copy:
                    shutil.copyfileobj(original, copy)
            except OSError:
                target.unlink()
                raise
        shutil.copystat(video, target)
        print(f"Copied {video} -> {target}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path, help="folder to scan (non-recursive)")
    parser.add_argument("destination", type=Path)
    parser.add_argument("--by", choices=("date", "format"), default="date")
    parser.add_argument("--apply", action="store_true", help="copy files instead of previewing")
    args = parser.parse_args()
    try:
        organize(**vars(args))
    except OSError as error:
        parser.exit(1, f"Error: {error}\n")


if __name__ == "__main__":
    main()
