"""Sorted library pages and storage review use the existing browser boundaries."""

import json
from unittest.mock import patch

from pyvidsort import library
from pyvidsort.library_web import Library
from pyvidsort.review import Stale
from tests.test_web import ReviewFixture


class LibrarySortTests(ReviewFixture):
    def test_sort_precedes_paging_and_reconnect(self):
        with self.db:
            self.db.executemany(
                """INSERT INTO clips(root,path,generation,size,stamp,protections,companions)
                VALUES ('Test',?,1,?,'unused','[]','[]')""",
                [(f"test-{n:03}.mp4", 11 + n // 2) for n in range(101)],
            )
            for path, duration, created in (
                (self.target.name, 11, "2025-01-01T04:00:00+05:00"),
                (self.reference.name, 7, "2025-01-01T00:00:00Z"),
            ):
                self.db.execute(
                    "UPDATE clips SET metadata=? WHERE root='Test' AND path=?",
                    (json.dumps({"duration": duration, "created": created}), path),
                )
        browser = Library(self.session)

        def find(**payload):
            return browser.request({"action": "find", **payload})

        def paths(result):
            return [item["path"] for item in result["items"]]

        first = find(sort="largest", save="sorted")
        self.assertEqual(paths(first)[:3], ["test-100.mp4", "test-098.mp4", "test-099.mp4"])
        self.assertEqual(first["files"], 103)
        self.assertEqual(first["bytes"], 19 + sum(11 + n // 2 for n in range(101)))
        last = find(sort="largest", offset=100)
        self.assertEqual(paths(last), ["test-001.mp4", self.target.name, self.reference.name])
        resume = {key: last["items"][1][key] for key in ("id", "revision", "seek")}
        self.assertEqual(find(sort="largest", resume=resume)["offset"], 100)
        self.assertEqual(
            paths(find(collection="sorted"))[:2], [self.target.name, self.reference.name]
        )
        for sort in ("newest", "shortest", "smallest"):
            self.assertEqual(paths(find(sort=sort))[:2], [self.reference.name, self.target.name])
        for sort in ("oldest", "longest"):
            self.assertEqual(paths(find(sort=sort))[:2], [self.target.name, self.reference.name])
        with library.connect(self.home) as db:
            (reference,) = library.records(self.db, db, {"path": self.reference.name})
            data = library.edit(reference, {"rating": 5, "choice": "keep"})
            library.save(self.db, self.home, db, [(reference, data)], "manual", apply=True)
        self.assertEqual(paths(find(sort="top-rated"))[0], self.reference.name)
        self.assertEqual(paths(find(sort="undecided", offset=100))[-1], self.reference.name)
        with self.assertRaisesRegex(ValueError, "sort"):
            find(sort=[])

    def test_storage_bounds_report_and_uses_current_complete_volume(self):
        browser = Library(self.session)
        payload = {"action": "storage", "goal": "1MiB", "evidence": "exact"}
        private = str(self.root)
        report = {
            "errors": [
                {"path": "a.mp4", "error": f"[Errno 5] Input/output error: '{private}/a.mp4'"},
                {"error": f"No space left on device: '{self.home}'"},
            ],
            "warnings": [private],
            "excluded": {f"{n:03}.mp4": ["locked", "hold marker"] for n in range(120)},
            "queue": [],
        }
        with patch("pyvidsort.priority.run", return_value=report) as run:
            shown = browser.request(payload)
            place = f" --work-dir {self.home.resolve()}"
            self.assertNotIn(str(self.home.parent), json.dumps(shown).replace(place, ""))
            self.assertEqual(
                shown["errors"],
                {
                    "total": 2,
                    "rows": [
                        {"path": "a.mp4", "reason": "[Errno 5] Input/output error: 'a.mp4'"},
                        {"path": None, "reason": "No space left on device: 'the folder'"},
                    ],
                },
            )
            self.assertEqual(shown["warnings"], {"total": 1, "rows": ["the folder"]})
            self.assertEqual(
                (shown["excluded"]["total"], len(shown["excluded"]["rows"])), (120, 50)
            )
            self.assertEqual(
                shown["excluded"]["rows"][0], {"path": "000.mp4", "reason": "locked, hold marker"}
            )
            self.assertEqual(shown["queue"], [])
            command = "pyvidsort review --volume Test --list --goal 1MiB --evidence exact"
            self.assertEqual(shown["command"], command + place)
            args = run.call_args.args[3]
            self.assertEqual((args.volume, args.goal, args.evidence), ("Test", "1MiB", "exact"))
            self.assertEqual((args.list, args.limit, args.max_seconds), (True, 500, 120))
            self.assertEqual(run.call_args.args[4], {"volume": "Test"})
            self.session.workspace_limits = {"max_bytes": 5000, "max_seconds": 13, "duty": 20}
            browser.request({**payload, "goal": "1B"})
            args = run.call_args.args[3]
            self.assertEqual((args.max_bytes, args.max_seconds, args.duty), (5000, 13, 20))
            for changes in (
                {"goal": "0"},
                {"goal": "1025TiB"},
                {"evidence": "other"},
                {"apply": True},
            ):
                with self.assertRaises(ValueError):
                    browser.request({**payload, **changes})
            with self.db:
                self.db.execute("UPDATE roots SET complete=0 WHERE name='Test'")
            with self.assertRaises(Stale):
                browser.request(payload)
            self.session.root["complete"] = 0
            with self.assertRaisesRegex(Stale, "Finish a scan"):
                browser.request(payload)
            self.assertEqual(run.call_count, 2)
