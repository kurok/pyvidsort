"""Saved-shot keyword status through the CLI and Library request boundary."""

import csv
import io
from contextlib import redirect_stderr
from unittest.mock import patch

from pyvidsort import library
from pyvidsort.cli import parser
from pyvidsort.library_web import Library
from pyvidsort.review import Stale
from tests.test_searches import SearchFixture


class RangeKeywordStatusTests(SearchFixture):
    def setUp(self):
        super().setUp()
        self.browser = Library(self.session)
        self.clip, self.other = [item["id"] for item in self.invoke("find")["items"]]
        self.invoke("tag", "add", self.clip, "--tag", "whole clip", "--camera", "Osmo")
        self.invoke("tag", "add", self.clip, "--in", 4, "--out", 5, "--name", "Bay close")
        self.invoke(
            "tag", "add", self.clip, "--in", 1, "--out", 3, "--name", "Bay wide", "--tag", "wide"
        )
        self.invoke(
            "tag", "add", self.other, "--in", 1, "--out", 2, "--name", "Dock", "--tag", "boat"
        )
        self.invoke("tag", "add", self.clip, "--in", 5, "--out", 7, "--name", "Bay long")

    def find(self, **fields):
        return self.browser.request({"action": "find", "same_range": True, **fields})

    def test_cli_and_web_filter_saved_shots_before_count_limit_and_seek(self):
        for status, expected in (
            ("present", [(self.clip, 1, [1]), (self.other, 1, [0])]),
            ("missing", [(self.clip, 4, [0, 2])]),
        ):
            with self.subTest(status=status):
                cli = self.invoke(
                    "find",
                    "--same-range",
                    "--range-keyword-status",
                    status,
                    "--limit",
                    1,
                    "--keyword-counts",
                )
                web = self.find(range_keyword_status=status, keyword_counts=True, offset=100)
                self.assertEqual(cli["files"], len(expected))
                self.assertEqual(web["files"], len(expected))
                self.assertEqual(web["offset"], 0)
                for report, matches in ((cli, expected[:1]), (web, expected)):
                    self.assertEqual(
                        [
                            (item["id"], item["seek"], item["matching_ranges"])
                            for item in report["items"]
                        ],
                        matches,
                    )
                self.assertEqual(cli["keyword_counts"], web["keyword_counts"])
                self.assertEqual(web["keyword_counts"]["total"], 2 if status == "present" else 0)

    def test_other_filters_keep_their_clip_or_range_scope(self):
        flags = ("find", "--same-range", "--range-keyword-status", "missing")
        self.invoke("find", "--camera", "Osmo", "--save-as", "Bay clips")
        (item,) = self.invoke(
            *flags,
            "--collection",
            "Bay clips",
            "--keyword-status",
            "present",
            "--search",
            "bay",
            "--max-range-seconds",
            1,
        )["items"]
        self.assertEqual(item["matching_ranges"], [0])
        for filters in (
            ("--search", "bay wide"),
            ("--search", "bay close", "--min-range-seconds", 2),
            ("--tag", "wide"),
            ("--tag", "wide", "--any-tag"),
            ("--exclude-tag", "wide"),
            ("--keyword-status", "missing"),
        ):
            with self.subTest(filters=filters):
                self.assertEqual(self.invoke(*flags, *filters)["files"], 0)

    def test_offline_reconnect_and_matching_export_preserve_the_filter(self):
        filters = {"range_keyword_status": "missing", "max_range_seconds": 1}
        moved = self.root.rename(self.root.with_name("disconnected"))
        try:
            with patch("pyvidsort.media.open_checked", side_effect=AssertionError):
                (item,) = self.find(offline=True, **filters)["items"]
            self.assertFalse(item["editable"])
            self.assertEqual(item["matching_ranges"], [0])
        finally:
            moved.rename(self.root)
        resume = {key: item[key] for key in ("id", "revision", "seek")}
        (current,) = self.find(resume=resume, **filters)["items"]
        self.assertEqual(
            (current["editable"], current["seek"], current["matching_ranges"]), (True, 4, [0])
        )
        with self.assertRaises(Stale):
            self.find(resume=resume, range_keyword_status="present", max_range_seconds=1)
        export = self.browser.request(
            {
                "action": "selects-matching",
                "ids": {self.clip: current["revision"]},
                "range_indices": {self.clip: current["matching_ranges"]},
            }
        )
        self.assertEqual(
            [row["name"] for row in csv.DictReader(io.StringIO(export["csv"]))], ["Bay close"]
        )

    def test_export_uses_the_same_shot_for_keyword_status_text_length_and_tags(self):
        target = self.home / "selects.csv"
        args = (
            "export",
            "selects",
            "--range-keyword-status",
            "missing",
            "--range-search",
            "bay",
            "--max-range-seconds",
            1,
            "--output",
            target,
        )
        self.invoke(*args, "--range-tag", "wide", code=2)
        self.assertFalse(target.exists())
        self.invoke(*args, "--handles", 1)
        (row,) = list(csv.DictReader(io.StringIO(target.read_text())))
        self.assertEqual((row["name"], float(row["with_handle_in"])), ("Bay close", 3))
        tagged = self.home / "tagged.csv"
        self.invoke(
            "export",
            "selects",
            "--range-keyword-status",
            "present",
            "--range-tag",
            "wide",
            "--output",
            tagged,
        )
        self.assertEqual(
            [row["name"] for row in csv.DictReader(io.StringIO(tagged.read_text()))], ["Bay wide"]
        )

    def test_invalid_or_inapplicable_status_never_broadens_search_or_saves(self):
        flags = ("--range-keyword-status", "missing")
        self.assertIn("--same-range", self.refused("find", *flags))
        self.assertIn(
            "temporary", self.refused("find", "--same-range", *flags, "--save-as", "Unlabeled")
        )
        for command in (["find", "--same-range"], ["export", "selects"]):
            for value in ([], ["Present"], ["any"], ["unknown"]):
                with self.subTest(command=command, value=value), redirect_stderr(io.StringIO()):
                    with self.assertRaises(SystemExit) as error:
                        parser().parse_args([*command, "--range-keyword-status", *value])
                    self.assertEqual(error.exception.code, 2)
        for value in (None, [], {}, True, 1, "", "Present", "any", "unknown"):
            with self.subTest(value=value), self.assertRaisesRegex(ValueError, "range keyword"):
                self.find(range_keyword_status=value)
        with self.assertRaisesRegex(ValueError, "Match within one saved range"):
            self.find(same_range=False, range_keyword_status="missing")
        with self.assertRaisesRegex(ValueError, "temporary"):
            self.find(range_keyword_status="missing", save="Unlabeled")
        self.assertEqual(self.find()["collections"], [])

    def test_damaged_ranges_do_not_count_as_missing_keywords(self):
        with library.connect(self.home) as db, db:
            db.execute("UPDATE library SET data='null' WHERE path=?", (self.target.name,))
        result = self.find(range_keyword_status="missing")
        self.assertEqual(result["items"], [])
        self.assertIn("damaged labels", " ".join(result["warnings"]))
