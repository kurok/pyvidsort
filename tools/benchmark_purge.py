"""Measure recovery and purge on freshly generated recordings, without accepting any paths."""

import json
import os
import shutil
import subprocess
import tempfile
import threading
import time
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

from pyvidsort import catalog, quarantine
from pyvidsort.cleanup import Cleanup
from pyvidsort.cli import parser, run
from pyvidsort.purge import Purge
from pyvidsort.resources import usage
from pyvidsort.review import Session, Stale


def measure(root, name, action, *, sample=False):
    def available():
        v = os.statvfs(root)
        return v.f_bavail * v.f_frsize

    before = available()
    low = before
    stop = threading.Event()

    def monitor():
        nonlocal low
        while not stop.wait(0.01):
            low = min(low, available())

    if sample:
        worker = threading.Thread(target=monitor)
        worker.start()
    cpu = usage()[0]
    t = time.monotonic()
    try:
        result = action()
    finally:
        if sample:
            stop.set()
            worker.join()
    elapsed = time.monotonic() - t
    spent = usage()[0] - cpu
    after = available()
    print(
        json.dumps(
            {
                "stage": name,
                "elapsed_s": round(elapsed, 5),
                "cpu_s": round(spent, 5),
                "pct_core": round(spent * 100 / elapsed, 2),
                "before": before,
                "after": after,
                "change": after - before,
                **({"peak_used_bytes": before - min(low, after)} if sample else {}),
            }
        ),
        flush=True,
    )
    return result


def generate(path):
    subprocess.run(
        [
            "ffmpeg",
            "-nostdin",
            "-v",
            "error",
            "-f",
            "lavfi",
            "-i",
            "testsrc2=size=1280x720:rate=24:duration=16",
            "-f",
            "lavfi",
            "-i",
            "sine=frequency=440:duration=16",
            "-c:v",
            "libx264",
            "-preset",
            "veryfast",
            "-crf",
            "15",
            "-threads",
            "1",
            "-c:a",
            "aac",
            path,
        ],
        check=True,
    )


def reviewed(file, home, trim=False, *, duration=16):
    """Stand in for a reviewer on the disposable recording only."""
    args = parser().parse_args(
        [
            "scan",
            str(file.parent),
            "--profile",
            "light",
            "--volume",
            "Demo",
            "--work-dir",
            str(home),
        ]
    )
    scan = run(args)
    assert scan["complete"] and not scan["errors"]
    session = queue(file, home, scan["files"], [0, duration])
    session.mark(
        {
            "key": next(iter(session.items)),
            "revision": session.snapshot()["items"][0]["decision"]["revision"],
            "choice": "trim" if trim else "delete",
            "trim": [2, 12] if trim else None,
        }
    )
    return session, Cleanup(session, True)


def queue(file, home, count, interval):
    with closing(catalog.connect(home)) as db:
        return Session(
            db,
            home,
            {
                "volume": "Demo",
                "analyzed": count,
                "complete": True,
                "version_bytes": 0,
                "potential_bytes": 0,
                "skipped": [],
                "excluded": [],
                "errors": [],
                "warnings": [],
                "queue": [
                    {
                        "rank": 1,
                        "kind": "hold",
                        "source": "original",
                        "path": file.name,
                        "interval": interval,
                    }
                ],
            },
        )


def marked(file, home, trim=False):
    session, cleanup = reviewed(file, home, trim)
    plan = cleanup.preview()["files"][0]
    return session, cleanup, plan


def apply(cleanup, plan):
    return cleanup.commit({"ticket": plan["ticket"], "confirm": "APPLY"})


def approve_synthetic(root, session, plan, prefix):
    service = Purge(session)
    preview = measure(
        root, prefix + " preview", lambda: service.preview({"ids": [plan["id"]], "goal_bytes": 0})
    )
    assert not preview["blocked"], preview
    target = preview["items"][0]
    print(
        json.dumps(
            {k: target[k] for k in ("kind", "logical_bytes", "allocated_bytes", "survivor_bytes")}
        )
    )
    body = {
        "ticket": preview["ticket"],
        "confirm": preview["phrase"],
        "acknowledgments": [target["ack"]] if target["ack"] else [],
    }
    result = measure(root, prefix + " purge", lambda: service.commit(body))
    assert not result["errors"] and result["logical_bytes"] == target["logical_bytes"], result
    assert not (root / target["target"]).exists()
    assert (root / target["survivor"]).stat().st_size == target["survivor_bytes"]


def saved_keep(working, keeper, home, cleanup, plan):
    """Another ranking protects a subrange after a whole-file preview."""
    before = [catalog.stamp(p.stat()) for p in (working, keeper)]
    other = queue(working, home, 2, [1, 3.5])
    mark = {"key": next(iter(other.items)), "choice": "keep", "trim": None, "revision": 0}
    other.mark(mark)

    def attempt():
        try:
            apply(cleanup, plan)
        except Stale as exc:
            if "Keep" not in str(exc):
                raise
            return
        raise AssertionError("A saved Keep was ignored.")

    measure(working.parent, "late Keep blocks quarantine", attempt)
    assert not cleanup.preview()["files"] and not cleanup.journal.records()
    assert not (working.parent / quarantine.VAULT).exists()
    assert [catalog.stamp(p.stat()) for p in (working, keeper)] == before
    assert working.read_bytes() == keeper.read_bytes()
    other.mark(dict(mark, revision=1, choice=None))
    return cleanup.preview()["files"][0]


def overlapping_cleanup(working, keeper, home, cleanup, plan):
    """Issue two single-file tickets, then commit them in separate operations."""
    other = queue(keeper, home, 2, [0, 16])
    mark = {"key": next(iter(other.items)), "choice": "delete", "trim": None, "revision": 0}
    other.mark(mark)
    second = Cleanup(other, True)
    ticket = second.preview()["files"][0]
    root = working.parent
    keeper_stamp = catalog.stamp(keeper.stat())
    measure(root, "quarantine duplicate", lambda: apply(cleanup, plan))
    before = cleanup.journal.records()

    def attempt():
        try:
            apply(second, ticket)
        except Stale as exc:
            if "survivor" not in str(exc):
                raise
            return
        raise AssertionError("The second operation moved the last live original.")

    measure(root, "block second quarantine", attempt)
    assert not second.preview()["files"]
    assert cleanup.journal.records() == before
    assert not (root / quarantine.VAULT / ticket["id"]).exists()
    assert catalog.stamp(keeper.stat()) == keeper_stamp
    assert keeper.read_bytes() == (root / plan["archive"]).read_bytes()
    other.mark(dict(mark, revision=1, choice=None))


def benchmark(root, home):
    working = root / "working.mp4"
    keeper = root / "keeper.mp4"
    generate(keeper)
    shutil.copyfile(keeper, working)
    assert keeper.stat().st_ino != working.stat().st_ino
    session, cleanup, plan = marked(working, home)
    plan = saved_keep(working, keeper, home, cleanup, plan)
    move = quarantine.move

    def interrupt(*args):
        move(*args)
        raise InterruptedError("after source rename")

    def simulate():
        with patch.object(quarantine, "move", interrupt):
            try:
                apply(cleanup, plan)
            except InterruptedError:
                return
            raise AssertionError("missing interruption")

    measure(root, "interrupted move", simulate)
    assert not working.exists()
    with closing(catalog.connect(home)) as db:
        recovery = Cleanup(Session.recovery(db, home, "Demo"), restore_only=True)
    item = recovery.preview()["history"][0]
    assert item["state"] == "prepared"
    measure(
        root, "restore", lambda: recovery.commit({"ticket": item["ticket"], "confirm": "RESTORE"})
    )
    assert working.read_bytes() == keeper.read_bytes()
    session, cleanup, plan = marked(working, home)
    overlapping_cleanup(working, keeper, home, cleanup, plan)
    approve_synthetic(root, session, plan, "duplicate")
    session, cleanup, plan = marked(keeper, home, True)
    print(json.dumps({"predicted_trim_bytes": plan["potential_bytes"]}))
    start = shutil.disk_usage(root).free
    measure(root, "render and quarantine", lambda: apply(cleanup, plan), sample=True)
    approve_synthetic(root, session, plan, "edit")
    final = shutil.disk_usage(root).free
    print(
        json.dumps({"stage": "edit net", "before": start, "after": final, "change": final - start})
    )
    output = root / plan["output"]
    subprocess.run(
        [
            "ffmpeg",
            "-nostdin",
            "-v",
            "error",
            "-xerror",
            "-threads",
            "1",
            "-i",
            output,
            "-map",
            "0:v:0",
            "-map",
            "0:a:0",
            "-f",
            "null",
            "-",
        ],
        check=True,
    )
    print("Verified restored bytes and decoded final video and audio.")


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(dir=Path.home()) as media, tempfile.TemporaryDirectory() as db:
        benchmark(Path(media), Path(db))
