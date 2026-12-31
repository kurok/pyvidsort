"""Browse the saved keywords in a filtered catalog result."""

from unittest.mock import patch

from pyvidsort import catalog, library, references, suggestions
from pyvidsort.library_web import Library
from tests.test_searches import SearchFixture


def counts(total, *entries):
    return {
        "total": total,
        "items": [{"keyword": word, "clips": clips} for word, clips in entries],
    }


class KeywordCountsTests(SearchFixture):
    def setUp(self):
        super().setUp()
        self.browser = Library(self.session)
        self.clip, self.other = (item["id"] for item in self.invoke("find")["items"])

    def find(self, **fields):
        return self.browser.request({"action": "find", **fields})

    def test_cli_counts_each_clip_once_and_includes_matches_beyond_limit(self):
        self.invoke("tag", "add", self.clip, "--tag", "Café", "--tag", "Zebra")
        self.invoke("tag", "add", self.clip, "--in", 1, "--out", 2, "--tag", "Ｃａｆé")
        self.invoke("tag", "add", self.other, "--tag", "CAFÉ", "--tag", "apple")
        self.invoke("tag", "add", self.other, "--notes", "not a keyword")

        self.assertNotIn("keyword_counts", self.invoke("find"))
        result = self.invoke("find", "--limit", 1, "--keyword-counts")
        self.assertEqual((result["files"], len(result["items"])), (2, 1))
        self.assertEqual(
            result.get("keyword_counts"), counts(3, ("CAFÉ", 2), ("apple", 1), ("Zebra", 1))
        )
        self.assertIn("'CAFÉ' · 2 clips", self.terminal("find", "--keyword-counts"))
        redacted = self.terminal("find", "--keyword-counts", "--redact")
        self.assertNotIn("CAFÉ", redacted)

        fragment = "ＦＥ\u0301"
        found = self.invoke("find", "--keyword-counts-containing", fragment)
        self.assertEqual(found["keyword_counts"], counts(1, ("CAFÉ", 2)))
        self.assertIn(
            "1 matching saved keyword",
            self.terminal("find", "--keyword-counts-containing", fragment),
        )
        redacted = self.terminal("find", "--keyword-counts-containing", fragment, "--redact")
        self.assertNotIn("keyword_counts", redacted)
        self.assertNotIn("CAFÉ", redacted)

    def test_same_range_uses_only_the_keywords_of_matching_ranges(self):
        self.invoke("tag", "add", self.clip, "--tag", "clip word")
        for start, word, name in ((1, "near", "cove"), (3, "far", "cove"), (5, "skip", "bay")):
            self.invoke(
                "tag",
                "add",
                self.clip,
                "--in",
                start,
                "--out",
                start + 1,
                "--tag",
                word,
                "--tag",
                "wide",
                "--name",
                name,
            )
        expected = counts(3, ("far", 1), ("near", 1), ("wide", 1))
        for result in (
            self.invoke("find", "--keyword-counts", "--same-range", "--search", "cove"),
            self.find(keyword_counts=True, same_range=True, search="cove"),
        ):
            self.assertEqual(result.get("keyword_counts"), expected)
        for result in (
            self.invoke(
                "find", "--keyword-counts-containing", "skip", "--same-range", "--search", "cove"
            ),
            self.find(
                keyword_counts=True,
                keyword_counts_containing="skip",
                same_range=True,
                search="cove",
            ),
        ):
            self.assertEqual(result["files"], 1)
            self.assertEqual(result.get("keyword_counts"), counts(0))

    def test_count_cap_and_excluded_damage(self):
        words = [(f"word {n:02}", 1) for n in range(25)]
        names = [name for name, _ in reversed(words)]
        self.invoke("tag", "add", self.clip, *(arg for name in names for arg in ("--tag", name)))
        self.invoke("tag", "add", self.other, "--tag", "damaged")
        with self.db:
            self.db.execute(
                "UPDATE clips SET metadata='unreadable' WHERE path=?", (self.reference.name,)
            )
        for result in (
            self.find(keyword_counts=True),
            self.invoke("find", "--keyword-counts", code=1),
        ):
            self.assertEqual(result.get("keyword_counts"), counts(25, *words[:20]))
            self.assertIn("damaged catalog entry", " ".join(result["warnings"]))

        for fragment, expected in (
            ("ＯＲＤ 24", counts(1, ("word 24", 1))),
            ("damaged", counts(0)),
        ):
            for found, unfiltered in (
                (self.find(keyword_counts=True, keyword_counts_containing=fragment), self.find()),
                (
                    self.invoke("find", "--keyword-counts-containing", fragment, code=1),
                    self.invoke("find", code=1),
                ),
            ):
                self.assertEqual(found.pop("keyword_counts"), expected)
                self.assertEqual(found, unfiltered)

    def test_web_counts_after_pending_and_saved_frame_filters_and_before_paging(self):
        self.invoke("tag", "add", self.clip, "--tag", "shore")
        self.invoke("tag", "add", self.other, "--tag", "forest")
        # Fill the first page with rows that have no labels.
        with self.db:
            self.db.executemany(
                """INSERT INTO clips(root,path,generation,size,stamp,protections,companions,metadata)
                VALUES ('Test',?,1,4,?,'[]','[]','{"duration":7}')""",
                [(f"a{n:03}.mp4", catalog.stamp(self.target.stat())) for n in range(100)],
            )
        with library.connect(self.home) as db, db:
            db.executescript(suggestions.SCHEMA)
            db.executemany(
                "INSERT INTO suggestions(id,clip,label,category,evidence) VALUES(?,?,?,?,?)",
                [
                    ("1", self.clip, "unsaved", "scene", "{}"),
                    ("2", self.other, "unsaved", "scene", "{}"),
                ],
            )
        previews = self.home / "previews"
        previews.mkdir(exist_ok=True)
        (previews / references.filename(self.clip)).write_bytes(b"synthetic")

        with patch("pyvidsort.media.open_checked", side_effect=AssertionError("media was opened")):
            first = self.find(keyword_counts=True)
            self.assertEqual((first["files"], len(first["items"])), (102, 100))
            self.assertEqual(first.get("keyword_counts"), counts(2, ("forest", 1), ("shore", 1)))
            self.assertEqual(
                self.find(keyword_counts=True, offset=100).get("keyword_counts"),
                first["keyword_counts"],
            )
            combined = self.find(keyword_counts=True, pending=True, saved_frame="present")
            self.assertEqual(combined["files"], 1)
            self.assertEqual(combined.get("keyword_counts"), counts(1, ("shore", 1)))
            saved = self.invoke("find", "--keyword-counts", "--saved-frame", "present")
            self.assertEqual(saved.get("keyword_counts"), counts(1, ("shore", 1)))

    def test_web_option_is_boolean_and_does_not_become_a_collection_filter(self):
        self.assertNotIn("keyword_counts", self.find())
        self.assertEqual(self.find(keyword_counts=False), self.find())
        for invalid in (None, 1, [], "true"):
            with self.subTest(invalid=invalid), self.assertRaisesRegex(ValueError, "true or false"):
                self.find(keyword_counts=invalid)

        self.assertEqual(
            self.find(keyword_counts=True, keyword_counts_containing="cove", save="Web").get(
                "keyword_counts"
            ),
            counts(0),
        )
        cli = self.invoke("find", "--keyword-counts-containing", "cove", "--save-as", "CLI")
        self.assertEqual(cli.get("keyword_counts"), counts(0))
        for filters in self.saved().values():
            self.assertNotIn("keyword_counts", filters)
            self.assertNotIn("keyword_counts_containing", filters)
        self.assertNotIn("keyword_counts", self.find(collection="web"))

    def test_keyword_count_fragment_must_be_bounded_nonblank_text(self):
        for fragment in ("", "  ", "shore\nwaves", "x" * 101, None, 1, []):
            with self.subTest(fragment=fragment), self.assertRaises(ValueError):
                self.find(keyword_counts=True, keyword_counts_containing=fragment)
        for fragment in ("", "  ", "shore\nwaves", "x" * 101):
            with self.subTest(fragment=fragment):
                self.refused(
                    "find", "--keyword-counts-containing", fragment, "--save-as", "Invalid"
                )
