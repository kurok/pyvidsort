"""Focused checks for the opt-in local workspace and its authority boundaries."""

import json
import os
import time
from unittest.mock import patch

from pyvidsort import library, quarantine, web
from pyvidsort.cli import parser, run
from tests.test_web import ReviewFixture


class WorkspaceTests(ReviewFixture):
    def start(self, *args):
        self.session = run(
            parser().parse_args(
                ["web", "--volume", "Test", "--work-dir", str(self.home), "--workspace", *args]
            )
        )
        self.launch()

    def post(self, body, path="/api/workspace"):
        headers = {**self.auth, "Origin": self.server.origin, "Content-Type": "application/json"}
        code, _, data = self.request(path, headers, json.dumps(body), "POST")
        return code, json.loads(data)

    def test_preview_workflow_stays_scoped_and_closes_write_paths(self):
        original = self.target.read_bytes()
        with library.connect(self.home) as db:
            item = library.records(self.db, db, {"path": self.target.name})[0]
            library.save(
                self.db,
                self.home,
                db,
                [(item, library.edit(item, {"choice": "reject"}))],
                "test",
                acknowledge=True,
            )
        self.start()
        self.assertEqual(self.request("/api/workspace")[0], 403)
        self.assertEqual(self.post({"action": "scan", "profile": "light"})[0], 409)
        self.assertEqual(self.post({"action": "rank", "path": "other"})[0], 400)
        self.assertEqual(self.post({"action": "apply"}, "/api/batch")[0], 403)
        self.assertEqual(self.post({}, "/api/cleanup")[0], 403)
        self.assertEqual(self.post({}, "/api/purge/confirm")[0], 403)
        row = self.post({"action": "list"}, "/api/batch")[1]["rows"][0]
        code, preview = self.post({"action": "preview", "ids": [row["id"]]}, "/api/batch")
        self.assertEqual(code, 200)
        self.assertTrue(preview["preview_only"])
        self.assertNotIn("revision", preview)
        self.assertIsNone(self.server.basket.ticket)
        self.assertEqual(self.post({"action": "apply"}, "/api/batch")[0], 403)
        self.assertEqual(self.target.read_bytes(), original)
        self.assertFalse((self.root / quarantine.VAULT).exists())
        self.assertEqual(self.post({"action": "find"}, "/api/library")[1]["files"], 2)
        self.assertEqual(self.request("/api/queue", self.auth)[0], 200)

    def test_a_scan_works_with_an_empty_variable_for_the_work_directory(self):
        """The page has its folder from --work-dir, so its scan must not refuse the variable."""
        for value in ("", "  "):
            with self.subTest(value=value), patch.dict(os.environ, {"PYVIDSORT_HOME": value}):
                self.start("--scan-folder", str(self.root))
                self.session.work(self.server, {"action": "scan", "profile": "inventory"})
                self.assertEqual(self.session.error, "")
                self.assertIn("Scanned 2 clips.", self.session.message)

    def test_standalone_library_respects_analysis_limits(self):
        args = parser().parse_args(
            [
                "web",
                "--library",
                "--work-dir",
                str(self.home),
                "--volume",
                "Test",
                "--max-bytes",
                "1024",
                "--max-seconds",
                "10",
                "--duty",
                "50",
            ]
        )
        self.assertEqual(
            run(args).workspace_limits, {"max_bytes": 1024, "max_seconds": 10, "duty": 50}
        )

    def test_scan_is_pinned_to_the_authorized_folder(self):
        bad = self.root / "misplaced-work"
        with self.assertRaises(ValueError):
            self.start("--scan-folder", str(self.root), "--work-dir", str(bad))
        self.assertFalse(bad.exists())
        self.start("--scan-folder", str(self.root))
        self.assertEqual(
            self.post({"action": "scan", "profile": "light", "root": "elsewhere"})[0], 400
        )
        self.root.rename(self.root.with_name("away"))
        self.root.mkdir()
        self.assertEqual(self.post({"action": "scan", "profile": "inventory"})[0], 409)
        self.assertEqual(self.db.execute("SELECT generation FROM roots").fetchone()[0], 1)

    def test_scan_and_preview_name_files_that_look_like_part_of_a_clip(self):
        self.reference.write_bytes(self.target.read_bytes())
        self.inventory()
        with library.connect(self.home) as db:
            item = library.records(self.db, db, {"path": self.target.name})[0]
            changes = [(item, library.edit(item, {"choice": "reject"}))]
            library.save(self.db, self.home, db, changes, "test")
        (self.root / "editM01 2.XML").touch()
        (self.root / "edit.mp4.pyvidsort.xmp").touch()
        self.start("--scan-folder", str(self.root))
        row = self.post({"action": "list"}, "/api/batch")[1]["rows"][0]
        _, preview = self.post({"action": "preview", "ids": [row["id"]]}, "/api/batch")
        self.assertEqual(preview["unmatched"], ["editM01 2.XML"])
        self.session.work(self.server, {"action": "scan", "profile": "inventory"})
        self.assertIn("1 file looks like part of a clip", self.session.message)
        self.assertIn("editM01 2.XML", self.session.message)
        self.assertIn("\0" + "1 file looks", web.for_page(self.session.message))

    def test_failed_scan_cannot_adopt_another_volume_mapping(self):
        self.start("--scan-folder", str(self.root), "--allow-cleanup")
        other = self.root.parent / "other"
        other.mkdir()
        with self.db:
            self.db.execute(
                "UPDATE roots SET path=?,inode=?", (str(other), str(other.stat().st_ino))
            )
        self.session.work(self.server, {"action": "scan", "profile": "inventory"})
        self.assertIsNone(self.session.current)
        self.assertEqual(self.post({"action": "find"}, "/api/library")[0], 409)
        self.assertEqual(self.request("/api/cleanup", self.auth)[0], 409)

    def test_rebuild_keeps_ranked_media_separate_from_library_cache(self):
        ranked = self.session
        self.start()
        with patch("pyvidsort.cli.run", return_value=ranked):
            self.assertEqual(self.post({"action": "rank"})[0], 200)
            for _ in range(100):
                status = json.loads(self.request("/api/workspace", self.auth)[2])
                if not status["busy"]:
                    break
                time.sleep(0.01)
        self.assertTrue(status["ranked"])
        self.assertEqual(status["segments"], 1)
        item = self.post({"action": "find"}, "/api/library")[1]["items"][0]
        code, opened = self.post({"action": "open", "id": item["id"]}, "/api/library")
        self.assertEqual(code, 200)
        self.assertNotIn(opened["media"], ranked.sources)
        self.assertEqual(self.request("/media/" + opened["media"] + "/original")[0], 200)
        self.assertEqual(self.request(self.media + "original")[0], 200)
