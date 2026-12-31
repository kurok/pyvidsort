import csv
import io
import json
import shutil
import subprocess
from contextlib import redirect_stdout
from unittest import skipUnless
from unittest.mock import patch

from pyvidsort import exchange
from pyvidsort.cli import main
from pyvidsort.library_web import Library
from tests.test_web import ReviewFixture


class ExchangeTests(ReviewFixture):
    def invoke(self, *args, code=0, work=None, redact=False):
        buf = io.StringIO()
        with redirect_stdout(buf):
            rc = main(
                [
                    *map(str, args),
                    "--redact" if redact else "--json",
                    "--work-dir",
                    str(work or self.home),
                ]
            )
        self.assertEqual(rc, code, buf.getvalue())
        return json.loads(buf.getvalue()) if code != 130 else None

    def setUp(self):
        super().setUp()
        self.uid = self.invoke("find")["items"][0]["id"]
        self.invoke(
            "tag",
            "add",
            self.uid,
            "--tag",
            "夕日",
            "--tag",
            "café",
            "--client",
            "Private",
            "--notes",
            "secret",
            "--rating",
            5,
        )
        for n in [1, 2]:
            self.invoke(
                "tag",
                "add",
                self.uid,
                "--in",
                n,
                "--out",
                3.5,
                "--tag",
                "blue",
                "--notes",
                "hidden",
            )

    def test_export_tags_and_two_ranges_round_trip(self):
        for fmt in ("json", "csv"):
            dst = self.home / ("tags." + fmt)
            self.invoke("tags", "export", "--format", fmt, "--clip", self.uid, "--output", dst)
            self.assertNotIn("hidden", dst.read_text())
            self.assertNotIn("Private", dst.read_text())
            self.assertNotIn("secret", dst.read_text())
            self.assertNotIn("choice", dst.read_text())
            fresh = self.home / ("clean" + fmt)
            fresh.mkdir()
            shutil.copyfile(self.home / "catalog.sqlite", fresh / "catalog.sqlite")
            self.assertFalse(self.invoke("tags", "import", dst, "--preview", work=fresh)["applied"])
            self.invoke("tags", "import", dst, "--apply", work=fresh)
            item = self.invoke("find", "--tag", "夕日", "--origins", work=fresh)["items"][0]
            self.assertEqual(
                [x["origin"] for x in item["keyword_origins"]], ["imported", "imported"]
            )
            self.assertEqual(item["data"]["keywords"], ["夕日", "café"])
            self.assertEqual(len(item["data"]["ranges"]), 2)
            self.assertEqual(item["data"]["ranges"][0]["origin"], "imported")
            self.assertTrue(item["data"]["range_hold"])
            self.assertEqual(item["data"]["choice"], "undecided")
            self.assertEqual(self.target.read_bytes(), b"0123456789")

    def test_editor_selects_clip_handles(self):
        target = self.home / "edit.csv"
        self.invoke("export", "selects", "--handles", 5, "--output", target)
        with target.open() as f:
            rows = list(csv.DictReader(f))
        self.assertEqual(len(rows), 2)
        self.assertEqual(rows[0]["time_base"], "seconds")
        self.assertEqual(float(rows[0]["with_handle_in"]), 0)
        self.assertEqual(float(rows[0]["with_handle_out"]), 7)

    def test_cli_selects_require_filters_on_the_same_range(self):
        self.invoke(
            "tag",
            "add",
            self.uid,
            "--in",
            4,
            "--out",
            5,
            "--tag",
            "BLUE",
            "--tag",
            "boat",
            "--name",
            "Harbor",
            "--notes",
            "private cue",
        )
        target = self.home / "matching.json"
        self.invoke(
            "export",
            "selects",
            "--clip",
            self.uid,
            "--range-tag",
            "blue",
            "--range-tag",
            "boat",
            "--range-search",
            "PRIVATE CUE",
            "--handles",
            1,
            "--format",
            "json",
            "--output",
            target,
        )
        text = target.read_text()
        self.assertNotIn("private cue", text)
        rows = json.loads(text)["rows"]
        self.assertEqual([(r["name"], r["in"], r["out"]) for r in rows], [("Harbor", 4, 5)])
        self.assertEqual((rows[0]["with_handle_in"], rows[0]["with_handle_out"]), (3, 6))
        split_match = self.home / "split-match.json"
        self.invoke(
            "export",
            "selects",
            "--clip",
            self.uid,
            "--range-tag",
            "boat",
            "--range-search",
            "hidden",
            "--output",
            split_match,
            code=2,
        )
        self.assertFalse(split_match.exists())

    def test_cli_selects_any_tags_and_no_matches(self):
        target = self.home / "matching.csv"
        args = ("export", "selects", "--range-tag", "blue", "--range-tag", "unknown")
        self.invoke(*args, "--output", target, code=2)
        self.assertFalse(target.exists())
        self.invoke(*args, "--any-range-tag", "--output", target)
        rows = list(csv.DictReader(io.StringIO(target.read_text())))
        self.assertEqual([float(r["in"]) for r in rows], [1, 2])
        invalid = self.home / "invalid.csv"
        for flags in (
            ("--any-range-tag",),
            ("--range-tag", " "),
            ("--range-search", "\t"),
            ("--range-search", "not found"),
            ("--range-tag", "café"),
        ):
            with self.subTest(flags=flags):
                self.invoke("export", "selects", *flags, "--output", invalid, code=2)
                self.assertFalse(invalid.exists())

    def test_cli_selects_redacted_summary_only_counts_matching_clips(self):
        uid = self.invoke("find")["items"][1]["id"]
        self.invoke("tag", "add", uid, "--in", 4, "--out", 5, "--tag", "orange")
        target = self.home / "summary.json"
        args = ("export", "selects", "--range-tag", "blue")
        report = self.invoke(*args, "--output", target, redact=True)
        self.assertEqual(report["files"], 1)
        self.assertNotIn("blue", json.dumps(report))
        self.assertNotIn(str(target), json.dumps(report))
        self.assertEqual(
            json.loads(target.read_text()), {"schema": 1, "kind": "summary", "files": 1}
        )
        missing = self.home / "missing.json"
        self.invoke(*args, "--range-tag", "orange", "--output", missing, code=2, redact=True)
        self.assertFalse(missing.exists())

    def test_web_selects_matching_checks_indices_and_revision(self):
        lib = Library(self.session)
        revision = self.invoke("find", "--tag", "blue")["items"][0]["revision"]
        body = {"action": "selects-matching", "ids": {self.uid: revision}}
        data = lib.request({**body, "range_indices": {self.uid: [1]}})
        rows = list(csv.DictReader(io.StringIO(data["csv"])))
        self.assertEqual([float(r["in"]) for r in rows], [2])
        self.assertNotIn("hidden", data["csv"])
        data = lib.request({**body, "range_indices": {self.uid: [1, 0]}})
        self.assertEqual([float(r["in"]) for r in csv.DictReader(io.StringIO(data["csv"]))], [1, 2])
        uid = self.invoke("find")["items"][1]["id"]
        self.invoke("tag", "add", uid, "--in", 4, "--out", 5, "--tag", "blue", "--name", "=Dock")
        other_revision = next(
            item["revision"] for item in self.invoke("find")["items"] if item["id"] == uid
        )
        batch = {**body, "ids": {self.uid: revision, uid: other_revision}}
        data = lib.request({**batch, "range_indices": {self.uid: [1], uid: [0]}})
        rows = list(csv.DictReader(io.StringIO(data["csv"])))
        self.assertEqual(
            {r["id"]: (float(r["in"]), r["name"]) for r in rows},
            {
                self.uid: (2, ""),
                uid: (4, "'=Dock"),
            },
        )
        for ranges in (
            None,
            {},
            {self.uid: []},
            {self.uid: 1},
            {self.uid: [0, 0]},
            {self.uid: [True]},
            {self.uid: [0.0]},
            {self.uid: ["0"]},
            {self.uid: [-1]},
            {self.uid: [2]},
            {self.uid: [1], uid: [0]},
        ):
            with self.subTest(ranges=ranges), self.assertRaises(ValueError):
                lib.request({**body, "range_indices": ranges})
        with self.assertRaises(ValueError):
            lib.request(body)
        with self.assertRaises(ValueError):
            lib.request({**batch, "range_indices": {self.uid: [1]}})
        with self.assertRaises(ValueError):
            lib.request({**body, "ids": {self.uid: revision - 1}, "range_indices": {self.uid: [1]}})

    def test_missing_sidecar_consent_existing_file_and_xmp(self):
        target = self.root / "edit.mp4.pyvidsort.xmp"
        args = ["tags", "export", "--format", "xmp", "--clip", self.uid, "--output", target]
        self.invoke(*args, code=2)
        self.assertFalse(target.exists())
        self.invoke(*args, "--adjacent")
        saved = target.read_bytes()
        self.invoke(*args, "--adjacent", code=2)
        self.assertEqual(target.read_bytes(), saved)
        self.assertEqual(exchange.read_xmp(target), (["夕日", "café"], 5))
        uid = self.invoke("find")["items"][1]["id"]
        self.invoke("tag", "add", uid, "--tag", "CAFÉ")
        preview = self.invoke("tags", "inspect", uid, "--xmp", target)
        self.assertEqual(preview["origin"], "xmp")
        self.assertFalse(preview["applied"])
        self.invoke("tags", "inspect", uid, "--xmp", target, "--apply")
        found = self.invoke("find", "--tag", "café", "--origins")
        self.assertEqual(found["files"], 2)
        second = next(i for i in found["items"] if i["id"] == uid)
        self.assertEqual(
            second["keyword_origins"],
            [
                {"keyword": "CAFÉ", "origin": "manual", "revision": 1},
                {"keyword": "夕日", "origin": "xmp", "revision": 2},
            ],
        )
        self.assertEqual(target.read_bytes(), saved)
        bad = self.home / "bad.xmp"
        bad.write_text("<!DOCTYPE document><bad/>")
        self.invoke("tags", "inspect", uid, "--xmp", bad, code=2)

    def test_csv_escapes_and_rejects_formula_rows(self):
        dst = self.home / "decisions.csv"
        self.invoke("tag", "add", self.uid, "--notes", "=formula")
        self.invoke("decisions", "export", "--format", "csv", "--output", dst)
        raw = dst.read_text()
        self.assertIn("'=formula", raw)
        self.invoke("decisions", "import", dst, "--preview")
        dst.write_text(raw.replace("'=formula", "=formula"))
        self.invoke("decisions", "import", dst, "--apply", code=2)

    def test_refuse_stale_unknown_duplicate_and_unsafe_decisions(self):
        target = self.home / "edits.json"
        self.invoke("decisions", "export", "--output", target)
        doc = json.loads(target.read_text())
        original = doc["rows"][0]
        for rows in (
            [original, original],
            [{**original, "id": "1" * 32}],
            [{**original, "choice": "reject"}],
            [{**original, "evidence": []}],
            [{**original, "purge": True}],
        ):
            target.write_text(json.dumps({**doc, "rows": rows}))
            self.invoke("decisions", "import", target, "--apply", code=2)
        target.write_text(json.dumps(doc))
        self.invoke("tag", "add", self.uid, "--tag", "later")
        self.invoke("decisions", "import", target, "--apply", code=2)
        self.assertTrue(self.target.is_file())

    def test_interrupted_transaction_preserves_revisions(self):
        target = self.home / "reviewed.json"
        self.invoke("decisions", "export", "--output", target)
        doc = json.loads(target.read_text())
        for row in doc["rows"]:
            row["choice"] = "keep"
        target.write_text(json.dumps(doc))
        from pyvidsort import library

        count = 0
        checked = library.checked

        def interrupt(*args):
            nonlocal count
            count += 1
            if count == 4:
                raise KeyboardInterrupt
            return checked(*args)

        with patch.object(library, "checked", interrupt):
            self.invoke("decisions", "import", target, "--apply", code=130)
        self.assertEqual(self.invoke("find", "--choice", "keep")["files"], 0)
        self.invoke("decisions", "import", target, "--apply")
        self.assertEqual(self.invoke("find", "--choice", "keep")["files"], 2)

    def test_portable_rename_relink_and_conflict(self):
        target = self.home / "portable.json"
        self.invoke("tags", "export", "--clip", self.uid, "--portable", "--output", target)
        self.target = self.target.rename(self.root / "renamed.mp4")
        self.db.execute("DELETE FROM clips WHERE path='edit.mp4'")
        self.inventory()
        self.invoke("tags", "import", target, "--apply", code=2)
        self.invoke("tags", "import", target, "--match-by-content", "--apply")
        item = self.invoke("find", "--tag", "夕日")["items"][0]
        self.assertEqual(item["path"], "renamed.mp4")
        self.invoke("tag", "add", item["id"], "--rating", 2, "--tag", "new")
        self.invoke("tags", "import", target, "--match-by-content", code=2)
        self.invoke(
            "tags", "import", target, "--match-by-content", "--merge", "keep-local", "--apply"
        )
        self.assertEqual(self.invoke("find", "--tag", "new")["items"][0]["data"]["rating"], 2)
        self.reference.write_bytes(self.target.read_bytes())
        self.inventory()
        self.invoke("tags", "import", target, "--match-by-content", "--apply", code=2)

    def range_notes(self, work=None):
        """Notes of the saved selects from 2 to 3.5 seconds, in saved order."""
        item = next(i for i in self.invoke("find", work=work)["items"] if i["id"] == self.uid)
        return [s["notes"] for s in item["data"]["ranges"] if s["start"] == 2]

    def private_tags(self, *notes):
        """Export private tags with one select from 2 to 3.5 seconds per supplied note."""
        target = self.home / "private.json"
        target.unlink(missing_ok=True)
        self.invoke("tags", "export", "--private", "--clip", self.uid, "--output", target)
        doc = json.loads(target.read_text())
        ranges = doc["rows"][0]["ranges"]
        doc["rows"][0]["ranges"] = [ranges[0], *({**ranges[1], "notes": n} for n in notes)]
        target.write_text(json.dumps(doc))
        return target

    def test_different_range_note_needs_a_merge_choice(self):
        target = self.private_tags("incoming")
        failed = self.invoke("tags", "import", target, "--private", "--apply", code=2)
        error = failed["errors"][0]["error"]
        self.assertTrue(error.startswith(f"Nothing was imported. Clip {self.uid} "), error)
        text = "Metadata conflict. Choose --merge keep-local or prefer-incoming."
        self.assertTrue(error.endswith(text), error)
        self.assertEqual(self.range_notes(), ["hidden"])
        merge = ("tags", "import", target, "--private", "--apply", "--merge")
        self.invoke(*merge, "keep-local")
        self.assertEqual(self.range_notes(), ["hidden"])
        self.invoke("tag", "release", self.uid, "--apply")
        batch = self.invoke(*merge, "prefer-incoming")["batch"]
        self.assertEqual(self.range_notes(), ["incoming"])
        item = self.invoke("find", "--tag", "夕日")["items"][0]
        self.assertEqual([s["notes"] for s in item["data"]["ranges"]], ["hidden", "incoming"])
        self.assertEqual([s["origin"] for s in item["data"]["ranges"]], ["manual", "manual"])
        self.assertFalse(item["data"]["range_hold"])
        self.invoke("tag", "undo", batch, "--apply")
        self.assertEqual(self.range_notes(), ["hidden"])

    def test_range_notes_stay_private_and_can_be_added_later(self):
        fresh = self.home / "fresh"
        fresh.mkdir()
        shutil.copyfile(self.home / "catalog.sqlite", fresh / "catalog.sqlite")
        target = self.private_tags("hidden")
        self.invoke("tags", "import", target, "--apply", work=fresh)
        self.assertEqual(self.range_notes(fresh), [""])
        self.invoke(
            "tags", "import", target, "--private", "--merge", "keep-local", "--apply", work=fresh
        )
        self.assertEqual(self.range_notes(fresh), ["hidden"])

        target = self.private_tags("incoming")
        result = self.invoke("tags", "import", target, "--apply")
        self.assertNotIn("incoming", json.dumps(result))
        self.assertEqual(self.range_notes(), ["hidden"])
        self.invoke("tags", "import", target, "--merge", "prefer-incoming", "--apply")
        self.assertEqual(self.range_notes(), ["hidden"])

    def test_ranges_that_differ_only_in_notes_all_survive(self):
        target = self.private_tags("first", "second")
        for name, merge in (("plain", ()), ("merged", ("--merge", "prefer-incoming"))):
            fresh = self.home / name
            fresh.mkdir()
            shutil.copyfile(self.home / "catalog.sqlite", fresh / "catalog.sqlite")
            self.invoke("tags", "import", target, "--private", *merge, "--apply", work=fresh)
            self.assertEqual(self.range_notes(fresh), ["first", "second"])
        merge = ("--private", "--merge", "prefer-incoming", "--apply")
        self.invoke("tags", "import", target, *merge)
        self.assertEqual(self.range_notes(), ["first", "second"])
        self.invoke("tags", "import", self.private_tags("second", "third"), *merge)
        self.assertEqual(self.range_notes(), ["third", "second"])
        # Neither saved note is the obvious one to replace.
        self.invoke("tags", "import", self.private_tags("fourth"), *merge)
        self.assertEqual(self.range_notes(), ["third", "second", "fourth"])
        self.invoke("tags", "import", self.private_tags("fourth"), *merge)
        self.assertEqual(self.range_notes(), ["third", "second", "fourth"])

    @skipUnless(shutil.which("ffprobe") and shutil.which("ffmpeg"), "FFmpeg required")
    def test_embedded_suggestions(self):
        subprocess.run(
            [
                "ffmpeg",
                "-v",
                "error",
                "-y",
                "-f",
                "lavfi",
                "-i",
                "color=size=32x32:duration=1",
                "-metadata",
                "keywords=船;water",
                "-movflags",
                "use_metadata_tags",
                self.target,
            ],
            check=True,
        )
        self.inventory()
        uid = self.invoke("find")["items"][0]["id"]
        preview = self.invoke("tags", "inspect", uid)
        self.assertEqual(preview["items"][0]["data"]["keywords"], ["船", "water"])
        self.assertFalse(self.invoke("find", "--tag", "water")["files"])
        before = self.target.read_bytes()
        self.invoke("tags", "inspect", uid, "--apply")
        item = self.invoke("find", "--tag", "water", "--origins")["items"][0]
        self.assertEqual([e["origin"] for e in item["keyword_origins"]], ["embedded"] * 2)
        self.assertEqual(self.target.read_bytes(), before)
