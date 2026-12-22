"""Interrupt scans on disposable macOS images. Accept no device or media paths."""

import os
import shutil
import sys
import tempfile
from contextlib import closing, contextmanager
from pathlib import Path
from unittest.mock import patch

from pyvidsort import media

from .benchmark_macos import Image, call, command, show
from .fixtures import generate


def check(image, home, original):
    root = image.mount
    recordings = [root / name / "take.mp4" for name in ("a", "b")]

    def snapshot():
        assert not image.verify()["WritableVolume"]
        return [(p.stat().st_mtime_ns, p.read_bytes()) for p in recordings]

    before = snapshot()
    assert all(data == original for _, data in before)
    walk = os.fwalk

    def missing(*args, **kwargs):
        # Expose the empty host mount point only during enumeration.
        with image.offline():
            yield from walk(*args, **kwargs)

    def interrupted(*args, **kwargs):
        # Stop after one branch. Close every descriptor before a normal unmount.
        with closing(walk(*args, **kwargs)) as stream:
            for entry in stream:
                yield entry
                if Path(entry[0]) == root / "a":
                    break
            else:
                raise AssertionError("Expected the first recording folder")
        with image.offline():
            assert not root.is_mount()

    def scan():
        result = call(home, "scan", str(root), "-r")
        metrics = result["metrics"]
        for field in ("measured_read_bytes", "charged_bytes", "probes", "sampled_frames"):
            assert metrics[field] == 0
        return result

    def counters(result):
        return {
            key: result["metrics"][key]
            for key in ("elapsed_seconds", "cpu_seconds", "measured_read_bytes", "probes")
        }

    original_open = media.open_checked

    @contextmanager
    def disconnected_before_probe(*args):
        # The walk is complete. The mount returns before scan handles the
        # missing file, so a final root identity check alone would pass.
        with image.offline(), original_open(*args) as stream:
            yield stream

    cold = scan()
    warm = scan()
    assert all(r["complete"] and r["files"] == 2 and not r["errors"] for r in (cold, warm))
    (tagged,) = call(home, "find", "--path", "b/take.mp4")["items"]
    call(home, "tag", "add", tagged["id"], "--tag", "coast")
    outcomes = []
    for fault, files in ((missing, 0), (interrupted, 1), (disconnected_before_probe, 2)):
        if fault is disconnected_before_probe:
            with patch.object(media, "open_checked", side_effect=fault) as opened:
                report = call(home, "scan", str(root), "-r", "--profile", "light")
            assert opened.call_count == 1 and report["planned_probes"] == 2
            assert not report["recording_issues"] and report["metrics"]["probes"] == 0
        else:
            with patch.object(os, "fwalk", fault):
                report = scan()
        assert not report["complete"] and report["errors"] and report["files"] == files
        assert not call(home, "find")["files"]
        assert call(home, "find", "--offline-only")["files"] == 2
        (item,) = call(home, "find", "--offline-only", "--tag", "coast")["items"]
        assert not item["online"] and not item["complete"] and item["id"] == tagged["id"]
        try:
            call(home, "duplicates", "--exact")
        except ValueError as exc:
            assert "incomplete" in str(exc)
        else:
            raise AssertionError("Accepted an incomplete inventory")
        assert snapshot() == before
        resumed = scan()
        assert resumed["complete"] and resumed["files"] == 2
        (restored,) = call(home, "find", "--tag", "coast")["items"]
        assert restored["id"] == tagged["id"] and restored["online"] and restored["complete"]
        outcomes.append({"visited": files, "offline": 2, "tagged": 1, "rescan": counters(resumed)})
    probe = call(home, "scan", str(root), "-r", "--profile", "light")
    assert probe["complete"] and not probe["errors"] and probe["metrics"]["probes"] == 2
    exact = call(home, "duplicates", "--exact")
    assert exact["complete"] and len(exact["groups"]) == 1
    assert exact["logical_potential_bytes"] == len(original)
    assert snapshot() == before
    show(
        filesystem=image.fs,
        read_only=True,
        clips=2,
        cold=counters(cold),
        warm=counters(warm),
        interruptions=outcomes,
        probes_after_reconnect=probe["metrics"]["probes"],
        verified_logical_bytes=exact["logical_potential_bytes"],
        catalog_bytes=(home / "catalog.sqlite").stat().st_size,
        source_changes=0,
    )


def main():
    if sys.platform != "darwin" or not __debug__ or len(sys.argv) != 1:
        raise SystemExit("Run on macOS without arguments and with assertions enabled.")
    # Avoid automatic directory cleanup if detaching a test volume fails.
    base = Path(tempfile.mkdtemp(prefix="pyvidsort-scan-", dir="/private/tmp"))
    generate(base / "fixture")
    source = base / "fixture/a/001.mp4"
    for fs in ("APFS", "ExFAT"):
        image = Image(base, fs)
        command(
            "/usr/bin/hdiutil",
            "create",
            "-size",
            "256m",
            "-fs",
            fs,
            "-volname",
            image.name,
            image.path,
        )
        try:
            image.attach()
            for name in ("a", "b"):
                folder = image.mount / name
                folder.mkdir()
                shutil.copyfile(source, folder / "take.mp4")
            image.detach()
            image.attach(readonly=True)
            check(image, base / (fs + "-catalog"), source.read_bytes())
        finally:
            if image.attached:
                image.detach()
    shutil.rmtree(base)


if __name__ == "__main__":
    main()
