"""Deterministic, generated creator rehearsal. No external directories or devices."""

import json
import shutil
import tempfile
import time
from contextlib import closing
from pathlib import Path

from pyvidsort import catalog, library, media
from pyvidsort.cli import parser, run
from pyvidsort.resources import Budget
from pyvidsort.suggestions import picture
from tools.benchmark_readonly import measure
from tools.benchmark_similarity import generate, state


def main():
    if not __debug__:
        raise SystemExit("Assertions are required.")
    with tempfile.TemporaryDirectory() as d:
        base = Path(d).resolve()
        root, work, trial = base / "media", base / "work", base / "trial"
        generate(root)
        shutil.copyfile(root / "main.mp4", root / "renamed.mp4")
        shutil.copyfile(root / "small.mp4", root / "main.LRF")
        shutil.copyfile(root / "dark.mp4", root / "dark.LRF")
        before = state(root)
        trial.mkdir()
        sample = measure(root, trial, 8)
        assert sample["paired_previews"] == 2 and sample["exact"]["groups"] == 1
        assert sample["first_jpeg"]["encoded_bytes"] and sample["analyze_warm"]["reused"] == 8
        for name in before:
            assert name not in json.dumps(sample)

        def invoke(*args):
            data = run(parser().parse_args([*map(str, args), "--work-dir", str(work)]))
            assert not data.get("errors"), data.get("errors")
            return data

        started = time.monotonic()
        scan = invoke("scan", root, "--volume", "Trial", "--profile", "light")
        exact = invoke("duplicates", "--volume", "Trial", "--exact")
        (group,) = exact["groups"]
        assert [group["keeper"], *group["copies"]] == ["main.mp4", "renamed.mp4"]
        goal = (root / "main.mp4").stat().st_size
        queue = invoke("review", "--volume", "Trial", "--list", "--goal", goal)
        assert queue["verified_bytes"] == goal and not queue["remaining_bytes"]
        entries = {i["path"]: i for i in invoke("find")["items"]}

        def uid(name):
            return entries[name + ".mp4"]["id"]

        invoke("decide", uid("renamed"), "--reject")
        invoke("decide", uid("main"), "--keep")
        elapsed = round(time.monotonic() - started, 4)
        scores = invoke("quality", "--volume", "Trial")
        dark = next(c for c in scores["clips"] if c["path"] == "dark.mp4")
        assert dark["audio"] and "underexposure" in dark["reasons"]
        invoke("tag", "add", uid("dark"), "--in", 2, "--out", 4, "--tag", "keeper")
        invoke("decide", uid("dark"), "--keep")
        invoke("decide", uid("alternate"), "--protect")
        offline = root.rename(base / "offline")

        def find():
            (item,) = invoke("find", "--include-offline", "--tag", "keeper")["items"]
            assert item["seek"] == 2 and item["id"] == uid("dark")
            return item

        assert not find()["online"]
        offline.rename(root)
        item = find()
        assert item["online"]
        b = Budget(work, seconds=10)
        with closing(catalog.connect(work)) as index, library.connect(work) as db:
            (record,) = library.records(index, db, ids=[item["id"]])
            library.checked(index, record)
            with media.open_checked(root, record["path"], record["stamp"]) as f:
                pts, jpeg = picture(f, item["seek"], b)
        assert 2 <= pts < 2.2 and jpeg
        assert state(root) == before
        print(
            json.dumps(
                {
                    "clips": scan["files"],
                    "exact_matches": 1,
                    "false_exact_matches": 0,
                    "protected_losses": 0,
                    "source_changes": 0,
                    "target_bytes": goal,
                    "freed_bytes": 0,
                    "scripted_decision_seconds": elapsed,
                    "technical_flags": scores["flagged"],
                    "dark_keeper_reasons": dark["reasons"],
                    "offline_seek": item["seek"],
                    "reconnect_pts": pts,
                    "reconnect": b.metrics(),
                },
                indent=2,
            )
        )


if __name__ == "__main__":
    main()
