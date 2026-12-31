"""Saved-shot length filters through the CLI and Library request boundary."""

import csv
import io
from contextlib import redirect_stderr
from unittest.mock import patch

from pyvidsort.cli import parser
from pyvidsort.library_web import Library
from pyvidsort.review import Stale
from tests.test_searches import SearchFixture

FLAGS = ("--min-range-seconds", "0.2", "--max-range-seconds", "0.2")
BOUNDS = {"min_range_seconds": 0.2, "max_range_seconds": 0.2}


class RangeDurationTests(SearchFixture):
    def setUp(self):
        super().setUp()
        self.browser = Library(self.session)
        self.clip, self.other = [item["id"] for item in self.invoke("find")["items"]]
        for clip, start, end, name, tag in (
            (self.clip, 1, 2, "Bay long", "wide"),
            (self.clip, 3, 3.1999999999999997, "Bay shorter", "near"),
            (self.clip, 4.1, 4.3, "Bay short", "tight"),
            (self.clip, 5, 5.200000000000001, "Bay longer", "far"),
            (self.other, 2.1, 2.3, "Dock", "boat"),
        ):
            self.invoke(
                "tag", "add", clip, "--in", start, "--out", end, "--name", name, "--tag", tag
            )

    def find(self, **fields):
        return self.browser.request({"action": "find", **fields})

    def test_find_applies_length_to_the_same_shot_before_counts_and_limit(self):
        args = ("find", "--same-range", "--keyword-counts", *FLAGS)
        result = self.invoke(*args, "--limit", 1)
        self.assertEqual(result["files"], 2)
        (item,) = result["items"]
        self.assertEqual((item["id"], item["seek"], item["matching_ranges"]), (self.clip, 4.1, [2]))
        self.assertEqual(
            result["keyword_counts"]["items"],
            [{"keyword": "boat", "clips": 1}, {"keyword": "tight", "clips": 1}],
        )
        self.assertEqual(self.invoke(*args, "--search", "bay", "--tag", "tight")["files"], 1)
        self.assertEqual(self.invoke(*args, "--search", "bay", "--tag", "wide")["files"], 0)
        self.assertEqual(self.invoke(*args, "--max-duration", 0.2)["files"], 0)
        self.assertEqual(self.invoke("find", "--same-range", "--max-range-seconds", 0)["files"], 0)
        self.invoke("find", "--tag", "tight", "--save-as", "Closeups")
        self.assertEqual(self.invoke(*args, "--collection", "Closeups")["files"], 1)

    def test_export_uses_saved_length_before_handles(self):
        output = self.home / "length.csv"
        self.invoke("export", "selects", *FLAGS, "--handles", 1, "--output", output)
        rows = list(csv.DictReader(io.StringIO(output.read_text())))
        self.assertEqual({row["name"] for row in rows}, {"Bay short", "Dock"})
        bay = next(row for row in rows if row["name"] == "Bay short")
        self.assertAlmostEqual(float(bay["with_handle_in"]), 3.1)
        self.assertAlmostEqual(float(bay["with_handle_out"]), 5.3)
        output = self.home / "matching.csv"
        args = ("export", "selects", *FLAGS, "--range-search", "bay", "--output", output)
        self.invoke(*args, "--range-tag", "wide", code=2)
        self.assertFalse(output.exists())
        self.invoke(*args, "--range-tag", "tight")
        (row,) = list(csv.DictReader(io.StringIO(output.read_text())))
        self.assertEqual(row["name"], "Bay short")

    def test_web_filters_offline_reconnect_and_matching_export(self):
        filters = {"same_range": True, "search": "bay", "keyword_counts": True, **BOUNDS}
        moved = self.root.rename(self.root.with_name("unplugged"))
        try:
            with patch("pyvidsort.media.open_checked", side_effect=AssertionError):
                offline = self.find(offline=True, **filters)
            (item,) = offline["items"]
            self.assertFalse(item["editable"])
            self.assertEqual(item["matching_ranges"], [2])
            self.assertEqual(offline["keyword_counts"]["items"], [{"keyword": "tight", "clips": 1}])
        finally:
            moved.rename(self.root)
        resume = {key: item[key] for key in ("id", "revision", "seek")}
        (reconnected,) = self.find(resume=resume, **filters)["items"]
        self.assertEqual((reconnected["editable"], reconnected["seek"]), (True, 4.1))
        with self.assertRaisesRegex(Stale, "missing from this search"):
            self.find(resume=resume, **{**filters, "min_range_seconds": 0, "max_range_seconds": 0})
        result = self.browser.request(
            {
                "action": "selects-matching",
                "ids": {self.clip: reconnected["revision"]},
                "range_indices": {self.clip: reconnected["matching_ranges"]},
            }
        )
        (row,) = list(csv.DictReader(io.StringIO(result["csv"])))
        self.assertEqual(row["name"], "Bay short")

    def test_invalid_or_inapplicable_bounds_do_not_broaden_search(self):
        self.invoke("find", *FLAGS, code=2)
        self.invoke("find", "--same-range", *FLAGS, "--save-as", "Short", code=2)
        with redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as missing:
            parser().parse_args(["find", "--same-range", "--min-range-seconds"])
        self.assertEqual(missing.exception.code, 2)
        for bounds in (
            ("--min-range-seconds", "-1"),
            ("--max-range-seconds", "nan"),
            ("--min-range-seconds", "inf"),
            ("--min-range-seconds", "1", "--max-range-seconds", "0.2"),
        ):
            with self.subTest(bounds=bounds):
                self.invoke("find", "--same-range", *bounds, code=2)
                output = self.home / "invalid.csv"
                self.invoke("export", "selects", *bounds, "--output", output, code=2)
                self.assertFalse(output.exists())
        for value in (True, False, None, "0.2", -1, float("nan"), float("inf"), []):
            with self.subTest(value=value), self.assertRaises(ValueError):
                self.find(same_range=True, min_range_seconds=value)
        with self.assertRaises(ValueError):
            self.find(same_range=True, min_range_seconds=1, max_range_seconds=0.2)
        with self.assertRaises(ValueError):
            self.find(**BOUNDS)
        with self.assertRaises(ValueError):
            self.find(same_range=True, save="Short", **BOUNDS)
        self.assertEqual(self.find()["collections"], [])
