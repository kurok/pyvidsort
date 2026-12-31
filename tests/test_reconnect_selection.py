"""Reconnect the exact offline selection through the Library request boundary."""

import json
from unittest.mock import patch

from pyvidsort import catalog, library, references, suggestions
from pyvidsort.library_web import Library
from pyvidsort.review import Stale
from tests.test_web import ReviewFixture


class ReconnectSelectionTests(ReviewFixture):
    def setUp(self):
        super().setUp()
        self.browser = Library(self.session)

    def find(self, **fields):
        return self.browser.request({"action": "find", **fields})

    def reconnect(self, resume, **fields):
        return self.find(**{"offline": False, "resume": resume, **fields})

    def offline_selection(self, path, **filters):
        moved = self.root.rename(self.root.with_name("unplugged"))
        try:
            item = next(i for i in self.find(offline=True, **filters)["items"] if i["path"] == path)
            self.assertFalse(item["editable"])
            return {k: item[k] for k in ("id", "revision", "seek")}
        finally:
            moved.rename(self.root)

    def save_ranges(self):
        with library.connect(self.home) as db:
            (item,) = library.records(self.db, db, {"path": self.target.name})
            data = library.edit(item, {}, start=1.25, end=2, name="landmark")
            library.save(self.db, self.home, db, [(item, data)], "manual", apply=True)
            (item,) = library.records(self.db, db, {"path": self.target.name})
            data = library.edit(item, {}, start=3.25, end=4, name="alternate")
            library.save(self.db, self.home, db, [(item, data)], "manual", apply=True)

    def test_reconnect_finds_the_exact_item_after_search_and_pending_filters(self):
        with self.db, library.connect(self.home) as db, db:
            db.executescript(suggestions.SCHEMA)
            for n in range(103):
                path = self.root / f"subject-{n:03d}.mp4"
                path.write_bytes(b"test")
                stamp = catalog.stamp(path.stat())
                self.db.execute(
                    """INSERT INTO clips(root,path,generation,size,stamp,protections,companions)
                    VALUES ('Test',?,1,4,?,'[]','[]')""",
                    (path.name, stamp),
                )
                if n:
                    uid = library.clip_id(self.session.root, path.name, stamp)
                    db.execute(
                        "INSERT INTO suggestions(id,clip,label,category,evidence) VALUES(?,?,?,?,?)",
                        (str(n), uid, "subject", "scene", "{}"),
                    )
        path = "subject-101.mp4"
        filters = {"search": "subject", "pending": True, "offset": 100}
        resume = self.offline_selection(path, **filters)
        sources = self.session.sources.copy()
        result = self.reconnect(resume, **{**filters, "offset": 0})
        self.assertEqual(result["offset"], 100)
        self.assertEqual(result["files"], 102)
        self.assertEqual([i["path"] for i in result["items"]], [path, "subject-102.mp4"])
        self.assertEqual(result["items"][0]["id"], resume["id"])
        self.assertTrue(result["items"][0]["editable"])
        self.assertEqual(self.session.sources, sources)

    def test_reference_sheet_reads_only_current_cache_entries_while_offline(self):
        first, second = [item["id"] for item in self.find()["items"]]
        stale = "a" * 32
        folder = self.home / "previews"
        folder.mkdir()
        for uid in (first, stale):
            (folder / references.filename(uid)).write_bytes(b"\xff\xd8\xff\xd9")
        (folder / references.filename(second)).write_bytes(b"damaged")
        self.root.rename(self.root.with_name("disconnected"))
        with (
            patch("pyvidsort.library_web.Library.check_volume", side_effect=AssertionError),
            patch("pyvidsort.catalog.online", side_effect=AssertionError),
            patch("pyvidsort.media.open_checked", side_effect=AssertionError),
            patch.object(library, "records", wraps=library.records) as records,
            patch.object(references, "read", wraps=references.read) as read,
        ):
            result = self.browser.request(
                {"action": "reference-sheet", "ids": [second, stale, first]}
            )
        self.assertEqual(result, {"images": {second: None, stale: None, first: "/9j/2Q=="}})
        records.assert_called_once()
        self.assertFalse(records.call_args.kwargs["look"])
        self.assertEqual({call.args[1] for call in read.call_args_list}, {first, second})

    def test_reference_sheet_bounds_and_validates_ids_before_any_read(self):
        ids = [f"{i:032x}" for i in range(10)]
        with patch.object(references, "read", side_effect=AssertionError):
            for bad in (None, [], ids, ids[0], ids[:1] * 2, [{}], ["bad"], ["A" * 32]):
                with self.subTest(bad=bad), self.assertRaisesRegex(ValueError, "clip IDs"):
                    self.browser.request({"action": "reference-sheet", "ids": bad})
            result = self.browser.request({"action": "reference-sheet", "ids": ids[:9]})
            self.assertEqual(result["images"], dict.fromkeys(ids[:9]))

    def test_saved_frame_filter_applies_before_paging_pending_and_reconnect(self):
        previews = self.home / "previews"
        previews.mkdir()
        with self.db, library.connect(self.home) as db, db:
            db.executescript(suggestions.SCHEMA)
            for n in range(103):
                path = self.root / f"saved-{n:03d}.mp4"
                path.write_bytes(b"test")
                stamp = catalog.stamp(path.stat())
                self.db.execute(
                    """INSERT INTO clips(root,path,generation,size,stamp,protections,companions)
                    VALUES ('Test',?,1,4,?,'[]','[]')""",
                    (path.name, stamp),
                )
                uid = library.clip_id(self.session.root, path.name, stamp)
                if n:
                    (previews / references.filename(uid)).touch()
                if n != 1:
                    db.execute(
                        "INSERT INTO suggestions(id,clip,label,category,evidence) VALUES(?,?,?,?,?)",
                        (str(n), uid, "subject", "scene", "{}"),
                    )
        filtered = {"search": "saved-", "saved_frame": "present"}
        first = self.find(**filtered)
        self.assertEqual((first["files"], first["bytes"], first["pending_clips"]), (102, 408, 101))
        self.assertEqual(first["items"][0]["path"], "saved-001.mp4")
        self.assertEqual(len(first["items"]), 100)
        self.assertEqual(first["saved_frames"], [row["id"] for row in first["items"]])
        last = self.find(**filtered, pending=True, offset=100)
        self.assertEqual((last["files"], last["bytes"], last["offset"]), (101, 404, 100))
        self.assertEqual([row["path"] for row in last["items"]], ["saved-102.mp4"])
        resume = self.offline_selection("saved-101.mp4", **filtered, offset=100)
        self.assertEqual(self.reconnect(resume, **filtered)["offset"], 100)
        self.assertEqual(self.reconnect(resume, **filtered, pending=True)["offset"], 0)
        (previews / references.filename(resume["id"])).unlink()
        (previews / references.filename(last["items"][0]["id"])).unlink()
        self.assertEqual(self.find(**filtered, offset=100)["offset"], 0)
        with self.assertRaisesRegex(Stale, "missing from this search"):
            self.reconnect(resume, **filtered)

    def test_results_distinguish_a_matching_select_from_default_playback(self):
        self.save_ranges()
        item = self.find(search="alternate")["items"][0]
        self.assertEqual(item["data"]["ranges"][item["matched_range"]]["name"], "alternate")
        self.assertNotIn("matching_ranges", item)
        by_name = self.find(search=self.target.name)["items"][0]
        self.assertEqual(by_name["seek"], 1.25)
        self.assertNotIn("matched_range", by_name)

    def test_same_range_uses_offline_labels_and_verifies_the_match_on_reconnect(self):
        self.save_ranges()
        target = self.find(search=self.target.name)["items"][0]
        previews = self.home / "previews"
        previews.mkdir()
        (previews / references.filename(target["id"])).touch()
        with library.connect(self.home) as db, db:
            db.executescript(suggestions.SCHEMA)
            db.execute(
                "INSERT INTO suggestions(id,clip,label,category,evidence) VALUES(?,?,?,?,?)",
                ("pending-1", target["id"], "alternate", "scene", "{}"),
            )
        filters = {"same_range": True, "search": "alternate", "saved_frame": "present"}
        with patch("pyvidsort.media.open_checked", side_effect=AssertionError):
            resume = self.offline_selection(self.target.name, **filters)
        self.assertEqual(resume["seek"], 3.25)
        result = self.reconnect(resume, **filters, pending=True)
        (item,) = result["items"]
        self.assertEqual(
            (result["pending_clips"], item["matched_range"], item["seek"]), (1, 1, 3.25)
        )
        self.assertEqual(item.get("matching_ranges"), [1])
        self.assertEqual(result["saved_frames"], [target["id"]])
        with self.assertRaisesRegex(Stale, "missing from this search"):
            self.reconnect(resume, **{**filters, "search": self.target.name})
        with self.assertRaisesRegex(Stale, "matching range changed"):
            self.reconnect(resume, **{**filters, "search": ""})
        (any_range,) = self.find(same_range=True)["items"]
        self.assertEqual((any_range["matched_range"], any_range["seek"]), (0, 1.25))
        self.assertEqual(self.find(same_range=False)["files"], 2)

    def test_same_range_can_reconnect_to_a_later_match_selected_offline(self):
        self.save_ranges()
        moved = self.root.rename(self.root.with_name("unplugged"))
        try:
            with patch("pyvidsort.media.open_checked", side_effect=AssertionError):
                result = self.find(offline=True, same_range=True)
            (item,) = result["items"]
            self.assertEqual((result["files"], result["bytes"]), (1, 10))
            self.assertFalse(item["editable"])
            self.assertEqual(item.get("matching_ranges"), [0, 1])
            self.assertEqual((item["matched_range"], item["seek"]), (0, 1.25))
            index = item["matching_ranges"][1]
            later = item["data"]["ranges"][index]
            resume = {k: item[k] for k in ("id", "revision", "seek")}
            resume["range"] = {"index": index, "start": later["start"], "end": later["end"]}
        finally:
            moved.rename(self.root)

        (item,) = self.reconnect(resume, same_range=True)["items"]
        self.assertTrue(item["editable"])
        self.assertEqual(item.get("matching_ranges"), [0, 1])
        self.assertEqual((item["matched_range"], item["seek"], item["resume_at"]), (0, 1.25, 3.25))

    def test_same_range_requires_a_boolean_and_cannot_save_a_collection(self):
        for value in (None, "", "false", 0, 1, [], {}):
            with self.subTest(value=value), self.assertRaises(ValueError):
                self.find(same_range=value)
        with self.assertRaises(ValueError):
            self.find(same_range=True, save="Ranges")
        self.assertEqual(self.find()["collections"], [])

    def test_reconnect_rejects_stale_revision_or_changed_matching_seek(self):
        self.save_ranges()
        resume = self.offline_selection(self.target.name, search="alternate")
        self.assertEqual(resume["seek"], 3.25)
        self.assertEqual(self.reconnect(resume, search="alternate")["items"][0]["seek"], 3.25)
        with self.assertRaises(Stale):
            self.reconnect(resume, search="landmark")
        with library.connect(self.home) as db, db:
            db.execute("UPDATE library SET revision=revision+1 WHERE id=?", (resume["id"],))
        with self.assertRaises(Stale):
            self.reconnect(resume, search="alternate")

    def test_reconnect_uses_an_explicit_select_without_changing_the_ranked_match(self):
        self.save_ranges()
        resume = self.offline_selection(self.target.name, search="alternate")
        selected = {"index": 0, "start": 1.25, "end": 2}
        index_before = list(self.db.iterdump())
        with library.connect(self.home) as db:
            library_before = list(db.iterdump())

        (item,) = self.reconnect({**resume, "range": selected}, search="alternate")["items"]
        self.assertEqual(item["resume_at"], 1.25)
        self.assertEqual(item["seek"], 3.25)
        self.assertEqual(item["matched_range"], 1)
        self.assertTrue(item["editable"])

        # A general search can return multiple items. Only the selected one gets a resume point.
        resume = self.offline_selection(self.target.name)
        selected = {"index": 1, "start": 3.25, "end": 4}
        target, other = self.reconnect({**resume, "range": selected})["items"]
        self.assertEqual(target["resume_at"], 3.25)
        self.assertEqual(target["seek"], 1.25)
        self.assertNotIn("matched_range", target)
        self.assertNotIn("resume_at", other)
        self.assertNotIn("resume_at", self.reconnect(resume)["items"][0])
        self.assertEqual(list(self.db.iterdump()), index_before)
        with library.connect(self.home) as db:
            self.assertEqual(list(db.iterdump()), library_before)
        self.assertEqual(self.target.read_bytes(), b"0123456789")

    def test_reconnect_requires_an_exact_saved_select(self):
        self.save_ranges()
        resume = self.offline_selection(self.target.name, search="alternate")
        selected = {"index": 0, "start": 1.25, "end": 2}
        for changed in [
            {**selected, "index": 1},
            {**selected, "index": 2},
            {**selected, "start": 1.5},
            {**selected, "end": 2.5},
        ]:
            with self.subTest(changed=changed), self.assertRaises(Stale):
                self.reconnect({**resume, "range": changed}, search="alternate")
        with self.assertRaises(Stale):
            self.reconnect({**resume, "range": selected}, search="landmark")
        with library.connect(self.home) as db, db:
            db.execute("UPDATE library SET revision=revision+1 WHERE id=?", (resume["id"],))
        with self.assertRaises(Stale):
            self.reconnect({**resume, "range": selected}, search="alternate")

    def test_reconnect_rejects_an_explicit_select_without_current_duration_bounds(self):
        self.save_ranges()
        resume = self.offline_selection(self.target.name)
        selected = {"index": 1, "start": 3.25, "end": 4}
        for metadata in ({"duration": 3.5}, {}):
            with self.db:
                self.db.execute(
                    "UPDATE clips SET metadata=? WHERE path=?",
                    (json.dumps(metadata), self.target.name),
                )
            with self.subTest(metadata=metadata), self.assertRaises(Stale):
                self.reconnect({**resume, "range": selected})

    def test_reconnect_rejects_malformed_explicit_selects(self):
        self.save_ranges()
        resume = self.offline_selection(self.target.name)
        selected = {"index": 0, "start": 1.25, "end": 2}
        bad = [
            None,
            [],
            {**selected, "extra": 0},
            {**selected, "index": -1},
            {**selected, "index": 0.0},
            {**selected, "index": False},
            {**selected, "start": False},
            {**selected, "start": "1.25"},
            {**selected, "start": -1},
            {**selected, "start": float("nan")},
            {**selected, "end": True},
            {**selected, "end": float("inf")},
            {**selected, "end": 1.25},
        ]
        bad.extend({k: v for k, v in selected.items() if k != missing} for missing in selected)
        for malformed in bad:
            with (
                self.subTest(malformed=malformed),
                self.assertRaisesRegex(ValueError, "Invalid reconnect range"),
            ):
                self.reconnect({**resume, "range": malformed})

    def test_reconnect_requires_exact_typed_fields_and_cannot_save(self):
        resume = self.offline_selection(self.target.name)
        bad = [
            None,
            [],
            {},
            {**resume, "extra": 0},
            {**resume, "id": 1},
            {**resume, "id": " " + resume["id"]},
            {**resume, "revision": True},
            {**resume, "revision": -1},
            {**resume, "seek": "0"},
            {**resume, "seek": False},
            {**resume, "seek": -1},
            {**resume, "seek": float("inf")},
        ]
        bad.extend({k: v for k, v in resume.items() if k != missing} for missing in resume)
        for malformed in bad:
            with self.subTest(malformed=malformed), self.assertRaises(ValueError):
                self.reconnect(malformed)
        with self.assertRaises(ValueError):
            self.reconnect(resume, save="never save")
        self.assertEqual(self.find()["collections"], [])

    def test_reconnect_explains_offline_only_saved_collections(self):
        resume = self.offline_selection(self.target.name)
        self.find(offline=True, save="offline selects")
        with self.assertRaisesRegex(Stale, "offline-only collection"):
            self.reconnect(resume, collection="offline selects")
        with self.assertRaises(Stale):
            self.reconnect(resume, offline=True)

    def test_reconnect_rejects_a_clip_missing_from_filtered_results(self):
        resume = self.offline_selection(self.target.name)
        self.assertEqual(
            [i["path"] for i in self.find(search=self.reference.name)["items"]],
            [self.reference.name],
        )
        with self.assertRaises(Stale):
            self.reconnect(resume, search=self.reference.name)
        with self.assertRaises(Stale):
            self.reconnect(resume, pending=True)
        with self.db:
            self.db.execute("DELETE FROM clips WHERE path=?", (self.target.name,))
        with self.assertRaises(Stale):
            self.reconnect(resume)

    def test_reconnect_rejects_a_different_volume_in_an_all_volume_search(self):
        other = self.root.with_name("other")
        other.mkdir()
        path = other / self.target.name
        path.write_bytes(self.target.read_bytes())
        catalog.begin(self.db, "Other", other, False)
        with self.db:
            self.db.execute("UPDATE roots SET complete=1 WHERE name='Other'")
            self.db.execute(
                """INSERT INTO clips(root,path,generation,size,stamp,protections,companions)
                VALUES ('Other',?,1,10,?,'[]','[]')""",
                (path.name, catalog.stamp(path.stat())),
            )
        moved = other.rename(other.with_name("unplugged-other"))
        (item,) = self.find(all=True, offline=True)["items"]
        moved.rename(other)
        self.assertEqual(item["volume"], "Other")
        resume = {k: item[k] for k in ("id", "revision", "seek")}
        with self.assertRaises(Stale):
            self.reconnect(resume, all=True)

    def test_reconnect_rejects_offline_and_wrong_disk_at_the_same_path(self):
        resume = self.offline_selection(self.target.name)
        self.root.rename(self.root.with_name("unplugged"))
        with self.assertRaises(Stale):
            self.reconnect(resume)
        self.root.mkdir()
        self.target.write_bytes(b"0123456789")
        with self.assertRaises(Stale):
            self.reconnect(resume)

    def test_reconnect_rejects_a_clip_from_an_incomplete_generation(self):
        resume = self.offline_selection(self.target.name)
        with self.db:
            self.db.execute("UPDATE clips SET generation=0 WHERE path=?", (self.target.name,))
        with self.assertRaises(Stale):
            self.reconnect(resume)
        with self.db:
            self.db.execute("UPDATE roots SET complete=0 WHERE name='Test'")
        with self.assertRaises(Stale):
            self.reconnect(resume)

    def test_reconnect_rejects_a_browser_session_from_before_a_rescan(self):
        resume = self.offline_selection(self.target.name)
        with self.db:
            self.db.execute("UPDATE roots SET generation=2 WHERE name='Test'")
            self.db.execute("UPDATE clips SET generation=2 WHERE root='Test'")
        self.assertTrue(self.find()["items"][0]["editable"])
        with self.assertRaisesRegex(Stale, "catalog was rescanned"):
            self.reconnect(resume)

    def test_reconnect_checks_file_identity_while_ordinary_find_stays_metadata_only(self):
        resume = self.offline_selection(self.target.name)
        self.target.unlink()
        self.target.write_bytes(b"abcdefghij")
        with patch("pyvidsort.media.open_checked", side_effect=AssertionError("opened media")):
            self.assertTrue(self.find()["items"][0]["editable"])
        with self.assertRaises(OSError):
            self.reconnect(resume)

    def test_open_can_refuse_a_revision_changed_since_reconnect(self):
        self.save_ranges()
        resume = self.offline_selection(self.target.name)
        self.reconnect(resume)
        with library.connect(self.home) as db, db:
            db.execute("UPDATE library SET revision=revision+1 WHERE id=?", (resume["id"],))
        body = {"action": "open", "id": resume["id"]}
        with self.assertRaises(Stale):
            self.browser.request({**body, "revision": resume["revision"]})
        with self.assertRaises(ValueError):
            self.browser.request({**body, "revision": False})
        self.assertIn("media", self.browser.request({**body, "revision": resume["revision"] + 1}))
        self.assertIn("media", self.browser.request(body))
