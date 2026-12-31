"""Find clips by the presence of saved whole-clip or range keywords."""

from pyvidsort import catalog, library, suggestions
from pyvidsort.library_web import Library
from pyvidsort.review import Stale
from tests.test_searches import SearchFixture


class KeywordStatusTests(SearchFixture):
    def setUp(self):
        super().setUp()
        self.browser = Library(self.session)

    def find(self, **fields):
        return self.browser.request({"action": "find", **fields})

    def add_clip(self, name):
        path = self.root / name
        path.write_bytes(b"test")
        stamp = catalog.stamp(path.stat())
        with self.db:
            self.db.execute(
                """INSERT INTO clips(root,path,generation,size,stamp,protections,companions,metadata)
                VALUES ('Test',?,1,4,?,'[]','[]','{"duration":7}')""",
                (name, stamp),
            )
        return library.clip_id(self.session.root, name, stamp)

    def test_cli_counts_saved_clip_and_range_keywords_before_limit(self):
        clip, saved_range = (item["id"] for item in self.invoke("find")["items"])
        empty = self.add_clip("notes.mp4")
        self.invoke("tag", "add", clip, "--tag", "coast")
        self.invoke("tag", "add", saved_range, "--in", 1, "--out", 2, "--tag", "coast")
        self.invoke("tag", "add", empty, "--notes", "coast")
        self.invoke("tag", "add", empty, "--in", 2, "--out", 3, "--notes", "coast")

        present = self.invoke("find", "--keyword-status", "present", "--limit", 1)
        self.assertEqual(present["files"], 2)
        self.assertEqual([item["id"] for item in present["items"]], [clip])
        present = self.invoke("find", "--keyword-status", "present", "--tag", "coast")
        self.assertEqual([item["id"] for item in present["items"]], [clip, saved_range])
        missing = self.invoke("find", "--keyword-status", "missing", "--search", "coast")
        self.assertEqual(missing["files"], 1)
        self.assertEqual([item["id"] for item in missing["items"]], [empty])

    def test_damage_is_unclassified_but_still_warns(self):
        self.invoke("tag", "add", self.find()["items"][0]["id"], "--tag", "coast")
        with library.connect(self.home) as db, db:
            db.execute("UPDATE library SET data='null' WHERE path=?", (self.target.name,))
        broken = "unknown.mp4"
        self.add_clip(broken)
        with self.db:
            self.db.execute("UPDATE clips SET stamp='unreadable' WHERE path=?", (broken,))

        for status, paths in (("present", []), ("missing", [self.reference.name])):
            with self.subTest(status=status):
                for result in (
                    self.find(keyword_status=status),
                    self.invoke("find", "--keyword-status", status, code=1),
                ):
                    self.assertEqual(result["files"], len(paths))
                    self.assertEqual([item["path"] for item in result["items"]], paths)
                    warnings = " ".join(result["warnings"])
                    self.assertIn("damaged labels", warnings)
                    self.assertIn(self.target.name, warnings)
                    self.assertIn("damaged catalog entry", warnings)
                    self.assertIn(broken, warnings)
        ordinary = self.find()
        self.assertEqual(self.find(keyword_status="any"), ordinary)
        self.assertEqual(ordinary["files"], 3)

    def test_web_filters_counts_paging_pending_and_reconnect(self):
        for n in range(101):
            self.add_clip(f"shore-{n:03d}.mp4")
        clip = self.find()["items"][0]["id"]
        self.invoke("tag", "add", clip, "--tag", "shore")
        with library.connect(self.home) as db, db:
            db.executescript(suggestions.SCHEMA)
            empty = self.find(search=self.reference.name)["items"][0]["id"]
            db.executemany(
                "INSERT INTO suggestions(id,clip,label,category,evidence) VALUES(?,?,?,?,?)",
                [("1", clip, "tree", "scene", "{}"), ("2", empty, "tree", "scene", "{}")],
            )

        present = self.find(keyword_status="present", offset=100)
        self.assertEqual((present["files"], present["bytes"], present["offset"]), (1, 10, 0))
        self.assertEqual([item["id"] for item in present["items"]], [clip])

        missing = {"keyword_status": "missing"}
        page = self.find(**missing, offset=100)
        self.assertEqual((page["files"], page["bytes"], page["pending_clips"]), (102, 413, 1))
        self.assertEqual(
            [item["path"] for item in page["items"]], ["shore-099.mp4", "shore-100.mp4"]
        )
        pending = self.find(**missing, pending=True)
        self.assertEqual([item["id"] for item in pending["items"]], [empty])

        moved = self.root.rename(self.root.with_name("disconnected"))
        try:
            item = self.find(**missing, offline=True, offset=100)["items"][-1]
            self.assertEqual(item["path"], "shore-100.mp4")
            self.assertFalse(item["editable"])
        finally:
            moved.rename(self.root)
        resume = {key: item[key] for key in ("id", "revision", "seek")}
        current = self.find(**missing, resume=resume)
        self.assertEqual(current["offset"], 100)
        self.assertTrue(current["items"][-1]["editable"])
        with self.assertRaisesRegex(Stale, "missing from this search"):
            self.find(keyword_status="present", resume=resume)

    def test_invalid_status_and_saving_temporary_filter_are_refused(self):
        for status in (None, [], {}, True, 1, "", "Present", "unknown"):
            with self.subTest(status=status), self.assertRaises(ValueError):
                self.find(keyword_status=status)
        before = self.dump()
        for status in ("present", "missing"):
            with self.subTest(status=status), self.assertRaisesRegex(ValueError, "temporary"):
                self.find(keyword_status=status, save="status")
            error = self.refused("find", "--keyword-status", status, "--save-as", "status")
            self.assertIn("temporary", error)
        self.assertEqual(self.dump(), before)
        self.assertEqual(self.find(keyword_status="any", save="ordinary")["files"], 2)
        self.assertEqual(self.saved(), {"ordinary": {"volume": "Test", "include_offline": True}})
        self.assertEqual(self.find(collection="ordinary", keyword_status="present")["files"], 0)
        self.assertEqual(self.find(collection="ordinary")["files"], 2)
