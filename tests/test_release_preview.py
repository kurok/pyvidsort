"""A release preview describes the quarantine entries that the saved protection can block."""

import re
import unittest

from tests import test_holds, test_purge_other_path


class ReleasePreviewTests(unittest.TestCase):
    def fixture(self):
        clips = test_purge_other_path.OtherPathTests()
        clips.setUp()
        self.addCleanup(clips.doCleanups)
        return clips

    def test_saved_range_at_reused_path(self):
        clips = self.fixture()
        uid = clips.plain()
        clips.clip.write_bytes(b"new take")
        clips.scan()
        clips.set_duration()
        clips.kinds("v/b.mp4")["saved range"]()
        self.assertIn("saved range", clips.purge(uid))
        report = clips.invoke("find", "--path=v/b.mp4")
        (clip,) = report["items"]
        revised = clips.invoke("tag", "release", clip["id"])
        self.assertFalse(revised["items"][0]["data"]["range_hold"])
        self.assertTrue(clips.invoke("find", "--path=v/b.mp4")["items"][0]["data"]["range_hold"])
        self.assertEqual(
            revised.get("quarantine"),
            [{"id": uid, "volume": "T", "path": "v/b.mp4", "state": "applied"}],
        )

    def test_earlier_hold_at_path_of_damaged_entry(self):
        clips = test_holds.HoldTests()
        clips.setUp()
        self.addCleanup(clips.doCleanups)
        old = clips.replaced()
        batch = clips.end(old, "--apply")["batch"]
        clips.reject()
        plan = clips.base / "plan.json"
        clips.report("plan", "--volume", "SHOOT", "--clip", "a.mp4", "--out", plan)
        clips.approve("quarantine", "--plan", plan, "--apply")
        clips.report("tag", "undo", batch, "--apply")
        clips.scan()
        clips.sql(
            "UPDATE operations SET data=json_remove(data, '$.original')", name="cleanup.sqlite"
        )
        result = clips.end(old)["earlier_hold"]
        self.assertFalse(result["quarantine_checked"])
        self.assertEqual(result["quarantine"], [])

    def test_saved_range_on_listed_alias_of_quarantined_clip(self):
        clips = self.fixture()
        uid = clips.plain()
        clips.show(clips.stored(uid))
        clips.scan(linked="other.mp4")
        clips.set_duration()
        with clips.readable(clips.stored(uid)):
            clips.kinds("w/other.mp4")["saved range"]()
        (clip,) = clips.invoke("find", "--path=w/other.mp4")["items"]
        with clips.readable(clips.stored(uid)):
            report = clips.invoke("tag", "release", clip["id"])
        self.assertTrue(report["quarantine_checked"])
        self.assertEqual(
            report["quarantine"],
            [{"id": uid, "volume": "T", "path": "v/b.mp4", "state": "applied"}],
        )

    def test_mark_of_archived_edit_at_second_path(self):
        clips = self.fixture()
        clips.start()
        clips.hide()
        clips.scan()
        uid = clips.trim()
        clips.restore(uid)
        (edit,) = clips.root.glob(f"*/{uid}/edit.mp4")
        clips.show(edit)
        clips.scan(linked="other.mp4")
        clips.set_duration()
        with clips.readable(edit):
            clips.mark("keep", "w/other.mp4")
        clips.hide()
        clips.scan()
        (mark,) = re.findall(r"tag release (mark-\w{32})", clips.purge(uid))
        result = clips.invoke("tag", "release", mark)["mark"]
        self.assertEqual(result["quarantine"], [uid])

    def test_mark_of_missing_master_still_blocks_its_lrf(self):
        clips = self.fixture()
        master, lrf = clips.pair()
        taken = clips.root.with_name("taken.mp4")
        clips.lose(master, taken)
        clips.link.mkdir()
        taken.rename(clips.link / "other.mp4")
        clips.scan()
        clips.set_duration()
        clips.mark("keep", "w/other.mp4")
        clips.scan("--exclude", "w")
        (mark,) = re.findall(r"tag release (mark-\w{32})", clips.purge(lrf))
        result = clips.invoke("tag", "release", mark)["mark"]
        self.assertEqual(result["quarantine"], [lrf])
