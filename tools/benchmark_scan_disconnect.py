"""Interrupt scans on disposable macOS images. Accept no device or media paths."""

import os
import shutil
import sys
import tempfile
from contextlib import closing, contextmanager
from pathlib import Path
from unittest.mock import patch

from pyvidsort import catalog, media

from .benchmark_macos import Image, call, command, show
from .fixtures import generate


@contextmanager
def drop_before_probe(image):
    original_open = media.open_checked

    @contextmanager
    def disconnected(*args):
        # Remount before the open error reaches the scanner.
        with image.offline(), original_open(*args) as stream:
            yield stream

    with patch.object(media, "open_checked", side_effect=disconnected) as opened:
        yield
        assert opened.call_count == 1


def check_replacement(image, home, original):
    """Finish a disposable transfer, then interrupt its first metadata scan."""
    root = image.mount
    path = root / "b" / "take.mp4"
    with path.open("xb") as f:
        f.write(original[:-1])
    assert call(home, "scan", str(root), "-r")["complete"]
    (tagged,) = call(home, "find", "--path", "b/take.mp4")["items"]
    call(home, "tag", "add", tagged["id"], "--tag", "earlier")
    with path.open("ab") as f:
        f.write(original[-1:])
    paths = [root / name / "take.mp4" for name in ("a", "b")]
    before = [(p.stat().st_mtime_ns, p.read_bytes()) for p in paths]
    args = ("scan", str(root), "-r", "--profile", "light", "--details")
    with drop_before_probe(image):
        stopped = call(home, *args)
    assert not stopped["complete"] and stopped["errors"]
    assert [c["size"] for c in stopped["clips"]] == [len(original)] * 2
    (saved,) = call(home, "find", "--offline-only", "--tag", "earlier")["items"]
    assert saved["id"] == tagged["id"] and saved["bytes"] == len(original) - 1
    assert not saved["online"] and not saved["complete"]
    resumed = call(home, *args)
    assert resumed["complete"] and not resumed["errors"] and resumed["metrics"]["probes"] == 2
    (updated,) = call(home, "find", "--path", "b/take.mp4")["items"]
    assert updated["id"] != tagged["id"] and updated["bytes"] == len(original)
    assert not call(home, "find", "--include-offline", "--tag", "earlier")["files"]
    assert before == [(p.stat().st_mtime_ns, p.read_bytes()) for p in paths]
    show(
        filesystem=image.fs,
        earlier_tag_found_offline=True,
        inherited_tags=0,
        stopped_cpu_seconds=stopped["metrics"]["cpu_seconds"],
        resumed_cpu_seconds=resumed["metrics"]["cpu_seconds"],
        catalog_bytes=(home / "catalog.sqlite").stat().st_size,
        source_changes_during_scans=0,
    )


def check_remap(image, home, uid, before):
    """Interrupt a confirmed change of mount point on the same read-only image."""

    def mapping():
        with closing(catalog.connect(home)) as db:
            return catalog.stats(db, home)["roots"][0]["path"]

    old = image.mount
    with image.offline(change_mount=True):
        assert not old.is_mount()
    assert image.mount != old and not image.verify()["WritableVolume"]
    args = ("scan", str(image.mount), "-r", "--profile", "light", "--details")
    with drop_before_probe(image):
        stopped = call(home, *args, "--confirm-root")
    assert not stopped["complete"] and stopped["errors"] and len(stopped["clips"]) == 2
    (tagged,) = call(home, "find", "--offline-only", "--tag", "coast")["items"]
    assert tagged["id"] == uid and not tagged["complete"] and not tagged["online"]
    assert mapping() == str(old)
    try:
        call(home, *args)
    except ValueError as exc:
        assert "--confirm-root" in str(exc)
    else:
        raise AssertionError("An interrupted attempt authorized the new mapping")
    result = call(home, *args, "--confirm-root")
    assert result["complete"] and not result["errors"] and result["metrics"]["probes"] == 2
    assert mapping() == str(image.mount)
    # The remount changed the clip ID. Only the same recording may carry the tag.
    (current,) = call(home, "find", "--path", "b/take.mp4")["items"]
    (tagged,) = call(home, "find", "--include-offline", "--tag", "coast")["items"]
    assert current["id"] != uid and tagged["id"] == current["id"]
    assert tagged["online"] and tagged["complete"] and result["labels"]["moved"] == 1
    assert not image.verify()["WritableVolume"]
    paths = [image.mount / name / "take.mp4" for name in ("a", "b")]
    assert before == [(p.stat().st_mtime_ns, p.read_bytes()) for p in paths]
    show(
        remap=image.fs,
        earlier_id_preserved=True,
        retry_required_confirmation=True,
        inherited_tags=result["labels"]["moved"],
        stopped_cpu_seconds=stopped["metrics"]["cpu_seconds"],
        confirmed_cpu_seconds=result["metrics"]["cpu_seconds"],
        catalog_bytes=(home / "catalog.sqlite").stat().st_size,
    )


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

    cold = scan()
    warm = scan()
    assert all(r["complete"] and r["files"] == 2 and not r["errors"] for r in (cold, warm))
    (tagged,) = call(home, "find", "--path", "b/take.mp4")["items"]
    call(home, "tag", "add", tagged["id"], "--tag", "coast")
    outcomes = []
    for fault, files in ((missing, 0), (interrupted, 1), (drop_before_probe, 2)):
        if fault is drop_before_probe:
            with drop_before_probe(image):
                report = call(home, "scan", str(root), "-r", "--profile", "light")
            assert report["planned_probes"] == 2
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
    check_remap(image, home, tagged["id"], before)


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
                (image.mount / name).mkdir()
            shutil.copyfile(source, image.mount / "a" / "take.mp4")
            check_replacement(image, base / (fs + "-replacement"), source.read_bytes())
            image.detach()
            image.attach(readonly=True)
            check(image, base / (fs + "-catalog"), source.read_bytes())
        finally:
            if image.attached:
                image.detach()
    shutil.rmtree(base)


if __name__ == "__main__":
    main()
