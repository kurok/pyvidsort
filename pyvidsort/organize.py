"""Preview or copy videos into folders by modification date or format."""

import shutil
from datetime import datetime

FORMATS = {
    ".mp4",
    ".mov",
    ".mkv",
    ".avi",
    ".webm",
    ".m4v",
    ".wmv",
    ".flv",
    ".mpg",
    ".mpeg",
    ".3gp",
    ".mts",
    ".m2ts",
}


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
