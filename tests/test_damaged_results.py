"""Damage saved analysis results. Each command must analyze such a clip again, not stop."""

import base64
import copy
import functools
import importlib.util
import io
import json
import shutil
import sqlite3
import subprocess
import unittest
import zlib
from contextlib import closing, redirect_stderr, redirect_stdout
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from pyvidsort import catalog, edits, library, library_web, previews, suggestions, visual
from pyvidsort.cli import main
from pyvidsort.review import Session
from tests import test_auto_runtime, test_shared_samples, test_suggestions
from tests.test_damaged_state import ANY

SOUND = importlib.util.find_spec("silero_vad_lite") is not None
NUMPY = importlib.util.find_spec("numpy") is not None
# Damage in every kind of saved result. "Any" also has text that is not JSON and not UTF-8.
WHOLE = (*ANY, "{}", '{"source": "lrf"}', '{"source": 5, "frames": 5, "fallback": 5}')
# Only the check of each kind of result finds this one.
WHOLE = (*WHOLE, '{"source": "lrf", "frames": 5, "fallback": null}')
WRONG = (None, True, 5, -1, 1e999, float("nan"), "x", [], {}, [None], 10**400)


def nodes(value, path=()):
    """Yield the place of each value inside a JSON value."""
    yield path
    items = value.items() if isinstance(value, dict) else ()
    items = enumerate(value) if isinstance(value, list) else items
    for key, part in items:
        yield from nodes(part, (*path, key))


def broken(value):
    """Yield copies of a JSON value with one wrong or missing part."""
    for path in nodes(value):
        if not path:
            continue
        for wrong in (*WRONG, ...):
            changed = copy.deepcopy(value)
            place = changed
            for key in path[:-1]:
                place = place[key]
            if wrong is ...:
                del place[path[-1]]
            elif type(place[path[-1]]) is type(wrong) and place[path[-1]] == wrong:
                continue
            else:
                place[path[-1]] = wrong
            yield (*path, "missing" if wrong is ... else repr(wrong)[:20]), changed


@unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "requires FFmpeg")
class DamagedResultTests(unittest.TestCase):
    """Two equal recordings: 12 seconds of one picture, then 12 seconds of motion."""

    @classmethod
    def setUpClass(cls):
        folder = TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        cls.root = Path(folder.name).resolve() / "camera"
        cls.root.mkdir()
        picture = "smptebars=size=320x180:rate=8:d=12[a];testsrc2=size=320x180:rate=8:d=12[b];"
        args = ["ffmpeg", "-nostdin", "-v", "error", "-filter_complex"]
        args += [picture + "[a][b]concat=n=2:v=1[v];anullsrc=r=48000:cl=mono:d=24[s]"]
        args += ["-map", "[v]", "-map", "[s]", "-threads", "1", "-g", "8"]
        args += ["-c:v", "mpeg4", "-c:a", "aac", str(cls.root / "a.mp4")]
        subprocess.run(args, check=True)
        for name in ("b.mp4", "a.lrf"):
            shutil.copyfile(cls.root / "a.mp4", cls.root / name)
        cls.home = cls.root.parent / "work"
        cls.command("scan", cls.root, "--profile", "light")
        cls.ready = (cls.home / "catalog.sqlite").read_bytes()

    @classmethod
    def command(cls, *args):
        out = io.StringIO()
        args = [*map(str, args), "--volume", "Trial", "--work-dir", str(cls.home), "--json"]
        with redirect_stdout(out), redirect_stderr(io.StringIO()):
            code = main(args)
        report = json.loads(out.getvalue())
        if code:
            raise AssertionError((code, args[0], report.get("errors"), report.get("warnings")))
        return report

    def setUp(self):
        (self.home / "catalog.sqlite").write_bytes(self.ready)
        shutil.rmtree(self.home / "previews", ignore_errors=True)

    def rows(self):
        with closing(sqlite3.connect(self.home / "catalog.sqlite")) as db:
            db.text_factory = bytes
            sql = "SELECT path,mode,cache_key,features FROM signatures ORDER BY path,mode"
            return [
                (path.decode(), mode.decode(), key, features)
                for path, mode, key, features in db.execute(sql)
            ]

    def damage(self, path, mode, value, column="features"):
        with closing(sqlite3.connect(self.home / "catalog.sqlite")) as db, db:
            if isinstance(value, bytes):
                value = memoryview(value)
            sql = f"UPDATE signatures SET {column}=CAST(? AS TEXT) WHERE path=? AND mode=?"
            self.assertEqual(db.execute(sql, (value, path, mode)).rowcount, 1)

    def result(self, *args):
        report = self.command(*args)
        for name in ("metrics", "analysis_id"):
            report.pop(name, None)
        text = json.dumps(report, sort_keys=True)
        self.assertNotIn("NaN", text)
        return report

    def check(self, *args, modes, values=WHOLE):
        """A damaged result gives the same report as a new analysis, and the result is saved."""
        self.result(*args)
        warm, saved = self.result(*args), self.rows()
        self.assertLessEqual({("a.mp4", mode) for mode in modes}, {row[:2] for row in saved})
        for mode in modes:
            for value in values:
                with self.subTest(command=args, mode=mode, value=repr(value)[:60]):
                    self.damage("a.mp4", mode, value)
                    self.assertNotEqual(self.rows(), saved)
                    report = self.result(*args)
                    self.assertEqual(self.rows(), saved)
                    for one in (report, warm):
                        self.assertEqual(one["errors"], [])
                    known = {"reused", "audio_summary", "edit_checks", "cached_samples"}
                    # New pictures replace the earlier ones.
                    known |= {"cache_bytes", "pruned_bytes", "pruned_samples"}
                    self.assertEqual(
                        {k: v for k, v in report.items() if k not in known},
                        {k: v for k, v in warm.items() if k not in known},
                    )

    def test_sampled_pictures(self):
        self.check("analyze", modes=["auto"])
        self.check("duplicates", "--similar", modes=["auto"])
        self.check("duplicates", "--similar", "--aligned", modes=["aligned:auto"])

    def test_one_new_analysis_only(self):
        commands = [("analyze",), ("duplicates", "--similar")]
        commands += [("quality",), ("redundancy",)] if NUMPY else []
        for args in commands:
            self.result(*args)
            self.assertEqual(self.result(*args)["reused"], 2)
            (mode,) = {m for path, m, *_ in self.rows() if path == "a.mp4"} - {"auto"} or {"auto"}
            self.damage("a.mp4", mode, "{")
            self.assertEqual(self.result(*args)["reused"], 1)
            self.assertEqual(self.result(*args)["reused"], 2)
            self.setUp()

    @unittest.skipUnless(NUMPY, "requires NumPy")
    def test_limits_of_a_moment(self):
        """The time of a part is inside the recording, and each fingerprint has its full length."""
        from pyvidsort import redundancy, segments

        rows = self.each_result()
        windows = rows["segments:auto"]["frames"]
        self.assertTrue(segments.readable(windows, 24.0))
        self.assertFalse(segments.readable(windows, windows[-1][1] - 0.1))
        frames = rows["redundancy:auto"]["frames"]
        self.assertTrue(redundancy.readable(frames, 24.0))
        code = next(base64.b64decode(code) for _, code in frames if code)
        for wrong in (code[:-1], code + b"x", b""):
            with self.subTest(length=len(wrong)):
                changed = [[at, base64.b64encode(wrong).decode()] for at, _ in frames]
                self.assertFalse(redundancy.readable(changed, 24.0))

    @unittest.skipUnless(NUMPY, "requires NumPy")
    def test_overlap_reads_the_fingerprints_with_the_check(self):
        """The check of another kind of result would refuse each good one."""
        args = "compare", "a.mp4", "b.mp4", "--overlap"
        self.assertEqual(self.result(*args)["reused"], 0)
        self.assertEqual(self.result(*args)["reused"], 2)
        ((*_, text),) = [r for r in self.rows() if r[:2] == ("a.mp4", "redundancy:auto")]
        value = json.loads(text)
        value["frames"] = [[at, "AAAA"] for at, _ in value["frames"]]
        self.check(*args, modes=["redundancy:auto"], values=[json.dumps(value)])

    def test_name_of_a_saved_picture(self):
        """The name leads to a file, so only the form of a checksum is possible."""
        with patch.object(previews, "sample_key", return_value=()):
            for digest in ("a" * 63, "a" * 65, "A" * 64, "g" * 64, "../" + "a" * 61, 5, None):
                text = json.dumps([digest])
                with (
                    self.subTest(digest=digest),
                    patch.object(previews, "saved_result", return_value=text),
                ):
                    self.assertEqual(previews.checksums(None, None, None), [])
            with patch.object(previews, "saved_result", return_value=json.dumps(["a" * 64])):
                self.assertEqual(previews.checksums(None, None, None), ["a" * 64])

    def test_edit_checks(self):
        modes = ["aligned:auto", "edit-windows:lrf"]
        self.check("duplicates", "--similar", "--check-edits", modes=modes)
        self.check("duplicates", "--similar", "--adaptive", modes=["aligned:auto", "adaptive:1"])

    @unittest.skipUnless(NUMPY, "requires NumPy")
    def test_quality_and_segments(self):
        self.check("quality", modes=["quality:auto"])
        self.check("quality", "--segments", modes=["segments:auto"])

    @unittest.skipUnless(NUMPY, "requires NumPy")
    def test_redundancy(self):
        self.check("redundancy", modes=["redundancy:auto"])
        self.check("compare", "a.mp4", "b.mp4", "--overlap", modes=["redundancy:auto"])

    @unittest.skipUnless(SOUND, "requires the audio extra")
    def test_sound(self):
        # Alone, the clip has a hold: one picture for 12 seconds. The sound is checked there.
        one = "--clip", "a.mp4"
        self.check("redundancy", "--audio", *one, modes=["redundancy:auto", "audio:holds"])
        self.setUp()
        self.check("rank", *one, modes=["redundancy:auto", "segments:auto", "audio:holds"])

    def test_saved_pictures(self):
        lists = ['["x"]', "[5]", "[null, null, null]", json.dumps(["a" * 64] * 9)]
        args = "analyze", "--cache-samples"
        self.result(*args)
        ((*_, good),) = [r for r in self.rows() if r[:2] == ("a.mp4", "pictures:auto")]
        lists.append(json.dumps(json.loads(good) + ["a" * 64]))
        lists.append(json.dumps(json.loads(good) + [5]))
        self.check(*args, modes=["auto", "pictures:auto"], values=(*WHOLE, *lists))

    def test_result_of_another_source(self):
        """The saved source selects the file that a command opens."""
        args = "analyze", "--originals"
        self.result(*args)
        ((*_, good),) = [r for r in self.rows() if r[:2] == ("a.mp4", "original")]
        values = [json.dumps({**json.loads(good), "source": name}) for name in ("lrf", "x", None)]
        self.check(*args, modes=["original"], values=values)

    def test_each_part_of_each_result(self):
        """Run the readers alone, because every part of a result can be damaged."""
        rows = self.each_result()
        # A shorter result has all kinds of parts too.
        for mode in rows.keys() & {"redundancy:auto", "segments:auto", "quality:auto"}:
            del rows[mode]["frames"][2:]
        readers = self.readers()
        for mode, good in rows.items():
            read = readers[mode]
            self.assertEqual(read(json.dumps(good)), good, mode)
            accepted = []
            for place, value in broken(good):
                with self.subTest(mode=mode, place=place):
                    found = read(json.dumps(value))
                    if found is not None:
                        accepted.append(place)
                        self.assertEqual(found, value)
            with self.subTest(mode=mode):
                self.assertEqual(self.unexpected(mode, accepted), [])

    def test_unknown_state_of_a_picture(self):
        """The report explains each state, so it cannot use a result with another one."""
        good, read = self.each_result()["auto"], self.readers()["auto"]
        for state in ("", "Used", "low", 5, None, ["used"], {}):
            with self.subTest(state=state):
                damaged = json.loads(json.dumps(good))
                # A new attempt without a picture, so that the used times still fit.
                attempt = {**damaged["frames"]["coverage"][-1], "state": state}
                damaged["frames"]["coverage"].append(attempt)
                self.assertIsNone(read(json.dumps(damaged)))
        for state in visual.CAUSES:
            damaged["frames"]["coverage"][-1]["state"] = state
            self.assertEqual(read(json.dumps(damaged)), damaged)

    def test_unknown_picture_rate(self):
        """The reason for a clip without enough pictures needs no rate."""
        samples = [{"state": "used"}, {"state": "repeated timestamp"}]
        for rate in (None, "", "0/0", "fast", {"a": 1}, [5], "nan", float("inf"), 0):
            with self.subTest(rate=rate):
                found = visual.shortage(samples, 24.0, rate, 3, aligned=False)
                self.assertEqual((found["usable"], found["aligned_can_help"]), (1, False))

    def test_moments_in_another_order(self):
        rows, readers = self.each_result(), self.readers()
        for mode in rows.keys() - {"edit-windows:lrf", "quality:auto"}:
            with self.subTest(mode=mode):
                self.assertIsNotNone(readers[mode](json.dumps(rows[mode])))
                frames = rows[mode]["frames"]
                for moments in frames.values() if isinstance(frames, dict) else [frames]:
                    self.assertGreater(len(moments), 2)
                    moments[:2] = moments[1::-1]
                self.assertIsNone(readers[mode](json.dumps(rows[mode])))

    def each_result(self):
        commands = [("analyze",), ("duplicates", "--similar", "--check-edits")]
        if NUMPY:
            commands += [("quality",), ("quality", "--segments"), ("redundancy",)]
        for args in commands:
            self.result(*args)
        rows = {mode: json.loads(text) for path, mode, _, text in self.rows() if path == "a.mp4"}
        self.assertEqual(len(rows), 6 if NUMPY else 3)
        return rows

    def readers(self):
        def reader(check):
            return lambda text: visual.saved_entry(text, {"lrf", "original"}, check, 24.0)

        checks = {
            "auto": visual.readable,
            "aligned:auto": visual.readable,
            "edit-windows:lrf": edits.readable,
        }
        if NUMPY:
            from pyvidsort import quality, redundancy, segments

            checks["quality:auto"] = quality.readable
            checks["segments:auto"] = segments.readable
            checks["redundancy:auto"] = redundancy.readable
        return {mode: reader(check) for mode, check in checks.items()}

    def unexpected(self, mode, accepted):
        """Leave out the changes that also a new analysis can save."""
        found = []
        for place in accepted:
            *parts, name, value = place
            number = value in ("5", "-1")
            attempt = parts[1:2] == ["coverage"]
            measured = mode in ("quality:auto", "segments:auto")
            if number and (measured or (attempt and name in ("target", "keyframe"))):
                continue  # Another number is possible too.
            if number and mode == "redundancy:auto" and name == 0:
                continue  # Another time in the right order.
            if value == "None" and (
                (mode == "quality:auto" and name in ("shake", "change"))
                or (mode == "segments:auto" and name in (9, 11))
                or (mode == "redundancy:auto" and name == 1)
            ):
                continue  # Unknown movement, or a picture without detail.
            if value == "missing" and (
                (attempt and name in ("keyframe", "accurate"))
                or (parts == ["frames"] and mode not in ("auto", "aligned:auto"))
            ):
                continue  # An optional field, or one moment less.
            found.append(place)
        return found

    @unittest.skipUnless(SOUND, "requires the audio extra")
    def test_each_part_of_the_sound(self):
        from pyvidsort import audio

        self.result("redundancy", "--audio", "--clip", "a.mp4")
        ((*_, text),) = [r for r in self.rows() if r[:2] == ("a.mp4", "audio:holds")]
        good = json.loads(text)
        spans = [[regions[0]["start"], regions[-1]["end"]] for regions in good]
        self.assertEqual(audio.saved_regions(text.decode(), spans), good)
        for place, value in broken(good):
            level = place[-2] in ("max_rms_dbfs", "peak_dbfs", "voice_score")
            if level and place[-1] in ("5", "-1"):
                continue  # Another number looks the same as a measurement.
            with self.subTest(place=place):
                self.assertIsNone(audio.saved_regions(json.dumps(value), spans))

    def test_damaged_key_is_a_missing_result(self):
        self.result("analyze")
        for value in ("", "{", "null", b"\xff"):
            with self.subTest(value=value):
                self.damage("a.mp4", "auto", value, "cache_key")
                self.assertEqual(self.result("analyze")["reused"], 1)


class DamagedStepTests(unittest.TestCase):
    """A batch job saves the report of each stage."""

    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.base = Path(folder.name).resolve()
        self.home = self.base / "home"
        root = self.base / "camera"
        root.mkdir()
        for name in ("a.mp4", "b.mp4"):
            (root / name).write_bytes(b"equal")
        self.job = self.base / "job.json"
        roots = [{"name": "Trial", "path": str(root), "profile": "inventory"}]
        self.job.write_text(json.dumps({"schema": 1, "stages": ["scan", "exact"], "roots": roots}))

    def batch(self, *args):
        out = io.StringIO()
        with redirect_stdout(out), redirect_stderr(io.StringIO()):
            code = main(["batch", *args, str(self.job), "--work-dir", str(self.home), "--json"])
        return code, json.loads(out.getvalue())

    def test_damaged_step_runs_again(self):
        code, report = self.batch("run")
        self.assertEqual((code, report["status"]), (0, "ok"), report)
        self.assertTrue(self.batch("run", "--resume")[1]["stages"][1]["resumed"])
        packed = [zlib.compress(v if isinstance(v, bytes) else str(v).encode()) for v in WHOLE]
        place = {"stage": "exact", "volume": "Trial"}
        parts = [{"state": "ok"}, {**place, "state": 5}, {**place, "state": "ok"}]
        parts += [{**report["stages"][1], "report": 5}, {**report["stages"][1], "state": "x"}]
        # A good report at the wrong place.
        parts += [{**report["stages"][1], "stage": "scan"}, {**report["stages"][1], "volume": "X"}]
        packed += [zlib.compress(json.dumps(part).encode()) for part in parts]
        for value in (b"", b"x", 5, "text", zlib.compress(b"{}")[:-3], *packed):
            with self.subTest(value=repr(value)[:60]):
                with closing(sqlite3.connect(self.home / "batches.sqlite")) as db, db:
                    db.execute("UPDATE steps SET data=? WHERE stage='exact'", (value,))
                states = [stage["state"] for stage in self.batch("status")[1]["stages"]]
                self.assertEqual(states, ["ok", "pending"])
                code, again = self.batch("run", "--resume")
                self.assertEqual((code, again["status"]), (0, "ok"))
                self.assertNotIn("resumed", again["stages"][1])
                self.assertEqual(self.batch("status")[1]["status"], "ok")


# Evidence of a suggestion: the model, its digest, the prompt and the moments.
GOOD = {"model": "m", "digest": "a" * 64, "prompt": "p", "moments": [{"source": "lrf", "at": 1.5}]}
EVIDENCE = (
    *ANY,
    "{}",
    # Another text, another positive number or one moment less is no visible damage.
    *(
        json.dumps(v)
        for place, v in broken(GOOD)
        if place[-2:] != ("at", "5") and place[-1] != "'x'" and v.get("moments") != []
    ),
    '{"model": "m", "digest": "a", "prompt": "p", "moments": "x"}',
    '{"model": "\\ud800", "digest": "a", "prompt": "p", "moments": [{"source": "x", "at": 1}]}',
)


class SavedEvidenceTests(unittest.TestCase):
    def test_evidence_that_exceeds_the_json_encoder_stack_is_damaged(self):
        raw = json.dumps(GOOD)
        # The decoder and encoder can hit their stack limits at different depths.
        with patch.object(json, "dumps", side_effect=RecursionError):
            self.assertIsNone(suggestions.saved_evidence(raw))


class DamagedEvidenceTests(test_suggestions.ReviewFixture):
    """Use one clip with three suggestions. No test starts a model."""

    invoke = test_suggestions.SuggestionTests.invoke
    fake = test_suggestions.SuggestionTests.fake

    def setUp(self):
        super().setUp()
        self.uid = self.invoke("find")["items"][0]["id"]
        self.invoke("decide", self.uid, "--keep")
        self.args = ["suggest-tags", "--model", test_suggestions.NAME, "--clip", self.uid]
        self.fake()
        self.invoke(*self.args, "--apply")

    def damage(self, value, label="boat"):
        with library.connect(self.home) as db, db:
            if isinstance(value, bytes):
                value = memoryview(value)
            sql = "UPDATE suggestions SET evidence=CAST(? AS TEXT) WHERE label=?"
            self.assertEqual(db.execute(sql, (value, label)).rowcount, 1)

    def proposals(self, code=0):
        report = self.invoke("suggestions", "list", code=code)
        return {row["label"]: row for row in report["proposals"]}, report.get("warnings", [])

    def test_list_names_the_clip_and_goes_on(self):
        good, _ = self.proposals()
        for value in EVIDENCE:
            with self.subTest(value=repr(value)[:80]):
                self.damage(value)
                rows, (warning,) = self.proposals(code=1)
                self.assertEqual(rows.keys(), good.keys())
                self.assertIsNone(rows["boat"]["evidence"])
                self.assertEqual(rows["coast"], good["coast"])
                self.assertIn(f"damaged suggestion: '{self.target.name}'", warning)
                self.assertIn("suggest-tags again", warning)

    def test_only_a_readable_suggestion_becomes_a_keyword(self):
        rows, _ = self.proposals()
        for value in EVIDENCE[::7]:
            with self.subTest(value=repr(value)[:80]):
                self.damage(value)
                for action in (("accept",), ("rename", "--as", "ship")):
                    command = "suggestions", action[0], rows["boat"]["id"], *action[1:]
                    for mode in ("--preview", "--apply"):
                        error = self.invoke(*command, mode, code=2)["errors"][0]["error"]
                        self.assertIn(f"Damaged suggestion of '{self.target.name}'", error)
                        self.assertIn("suggest-tags again", error)
        self.assertEqual(self.invoke("find")["items"][0]["data"]["keywords"], [])
        self.invoke("suggestions", "accept", rows["coast"]["id"], "--apply")
        self.assertEqual(self.invoke("find")["items"][0]["data"]["keywords"], ["coast"])
        self.invoke("suggestions", "dismiss", rows["boat"]["id"], "--apply")
        self.assertNotIn("boat", self.proposals()[0])

    def test_clip_is_analyzed_again_without_force(self):
        good, _ = self.proposals()
        self.assertEqual(self.invoke(*self.args, "--apply")["reused"], 1)
        for value in EVIDENCE:
            with self.subTest(value=repr(value)[:80]):
                self.damage(value)
                report = self.invoke(*self.args, "--apply")
                self.assertEqual((report["reused"], report["analyzed"]), (0, 1))
                rows, warnings = self.proposals()
                self.assertEqual(warnings, [])
                self.assertEqual(rows["boat"]["evidence"], good["boat"]["evidence"])

    def test_library_page_opens_the_clip(self):
        with closing(catalog.connect(self.home)) as index, library.connect(self.home) as db:
            page = library_web.Library(Session.recovery(index, self.home, "Test"))
            (item,) = library.records(index, db, {"path": self.target.name})
            good = {p["label"]: p for p in page.open(index, db, item["id"])["proposals"]}
            self.assertTrue(good["boat"]["evidence"])
            for value in EVIDENCE:
                with self.subTest(value=repr(value)[:80]):
                    self.damage(value)
                    report = page.open(index, db, item["id"])
                    shown = {p["label"]: p for p in report["proposals"]}
                    self.assertIsNone(shown.pop("boat")["evidence"])
                    self.assertEqual(shown, {k: v for k, v in good.items() if k != "boat"})


@unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "requires FFmpeg")
class DamagedSampleTests(unittest.TestCase):
    """Tag two clips with the saved pictures of an analysis. No test starts a model."""

    invoke = test_shared_samples.SharedSampleTests.invoke

    def setUp(self):
        test_shared_samples.SharedSampleTests.setUp(self)
        shutil.copyfile(self.root / "clip.mp4", self.root / "other.mp4")
        self.invoke(*self.scan)
        for item in self.invoke("find")["items"]:
            self.invoke("decide", item["id"], "--keep")
        self.invoke(*self.analyze, "--cache-samples")
        self.ready = {
            name: (self.home / name).read_bytes() for name in ("catalog.sqlite", "review.sqlite")
        }

    def damage(self, change, pictures=3, path="clip.mp4"):
        """Change the saved key and text of one clip. Its list of pictures still fits them."""
        for name, data in self.ready.items():
            (self.home / name).write_bytes(data)
        with closing(sqlite3.connect(self.home / "catalog.sqlite")) as db, db:
            where = f"WHERE path='{path}' AND mode=?"
            sql = "SELECT cache_key,features FROM signatures " + where
            saved = change(*db.execute(sql, ("auto",)).fetchone())
            raw = [v if isinstance(v, bytes) else v.encode() for v in saved]
            sql = "UPDATE signatures SET cache_key=CAST(? AS TEXT),features=CAST(? AS TEXT) "
            db.execute(sql + where, (*raw, "auto"))
            key, text = (v.decode(errors="replace") for v in raw)
            *_, digest = previews.sample_key(("Trial", path, "auto", key), text)
            sql = "SELECT features FROM signatures " + where
            names = json.loads(db.execute(sql, ("pictures:auto",)).fetchone()[0])
            self.assertEqual(len(names), 3)
            sql = "UPDATE signatures SET cache_key=?,features=? " + where
            db.execute(sql, (digest, json.dumps(names[:pictures]), "pictures:auto"))

    def tag(self, reused):
        """Both clips get suggestions, from saved or new pictures at possible times."""
        report = self.invoke("suggest-tags", "--model", test_suggestions.NAME, "--apply")
        self.assertEqual((report["errors"], report["analyzed"]), ([], 2))
        self.assertEqual(report["reused_frames"], reused)
        rows = self.invoke("suggestions", "list")["proposals"]
        times = [moment["at"] for row in rows for moment in row["evidence"]["moments"]]
        self.assertEqual(len(times), 4)
        self.assertEqual({type(at) for at in times}, {float})
        self.assertTrue(0 <= min(times) <= max(times) <= 4, times)

    def test_saved_pictures_of_both_clips(self):
        self.damage(lambda key, text: (key, text))
        self.tag(reused=4)

    def test_damaged_samples_cost_new_pictures(self):
        for value in WHOLE:
            with self.subTest(value=repr(value)[:80]):
                self.damage(lambda key, text, value=value: (key, value))
                self.tag(reused=2)

    def test_damaged_times_cost_new_pictures(self):
        def moved(times, key, text):
            """Save these times as good ones, so only the times themselves are damaged."""
            data = json.loads(text)
            frames = data["frames"]
            code = frames["usable"][0][1]
            frames["usable"] = [[at, code] for at in times]
            used = {"target": 1.0, "keyframe": 0.0, "state": "used"}
            frames["coverage"] = [{**used, "time": 1.0 if at is True else at} for at in times]
            return key, json.dumps(data)

        huge = 10**400
        for times in (
            (True, 2, 3),
            (0, 1, huge),
            (huge,),
            (-1, 1, 2),
            (0, 1, 9),
            (float("nan"), 1, 2),
            ("0", 1, 2),
            (None, 1, 2),
        ):
            # The other clip has no LRF, so a failed picture is an error of the clip.
            for path, pictures in (("clip.mp4", len(times)), ("other.mp4", 0)):
                with self.subTest(times=str(times)[:40], path=path):
                    change = functools.partial(moved, times)
                    self.damage(change, pictures, path)
                    self.tag(reused=2)
        for part in (("usable",), ("usable", 0), ("usable", 0, 0)):
            with self.subTest(true=part):

                def change(key, text, part=part):
                    data = json.loads(text)
                    place = data["frames"]
                    for name in part[:-1]:
                        place = place[name]
                    place[part[-1]] = True
                    return key, json.dumps(data)

                self.damage(change)
                self.tag(reused=2)

    def test_damaged_key_costs_new_pictures(self):
        for value in (*WHOLE, "[]", "5", "[5, 3, 5, null, 4]", '["2:"]'):
            with self.subTest(value=repr(value)[:80]):
                self.damage(lambda key, text, value=value: (value, text))
                self.tag(reused=2)
        for place, value in enumerate((5, None, "[]", 5, 5)):
            if place == 1:
                continue  # The number of samples does not matter here.
            with self.subTest(place=place):

                def change(key, text, place=place, value=value):
                    parts = json.loads(key)
                    parts[place] = value
                    return json.dumps(parts), text

                self.damage(change)
                self.tag(reused=2)


class DamagedAutoEvidenceTests(test_auto_runtime.AutoTests):
    """Run only the new test with the fixture of the automatic model selection."""

    def test_repeated_job_analyzes_the_clip_again(self):
        self.modes[self.fast] = "confident"
        self.assertEqual(self.invoke(*self.args, "--apply")["reused"], 0)
        self.assertEqual(self.invoke(*self.args, "--apply")["reused"], 1)

        def proposals():
            # Each run has its own signature.
            rows = {row["label"]: dict(row["evidence"]) for row in self.proposals()}
            return rows, [evidence.pop("signature") for evidence in rows.values()]

        good, _ = proposals()
        for value in ANY:
            with self.subTest(value=repr(value)[:60]):
                with library.connect(self.home) as db, db:
                    if isinstance(value, bytes):
                        value = memoryview(value)
                    sql = "UPDATE suggestions SET evidence=CAST(? AS TEXT) WHERE label='boat'"
                    self.assertEqual(db.execute(sql, (value,)).rowcount, 1)
                self.assertEqual(self.invoke(*self.args, "--apply")["reused"], 0)
                self.assertEqual(proposals()[0], good)
                self.assertEqual(self.invoke(*self.args, "--apply")["reused"], 1)


def load_tests(loader, tests, pattern):
    """The fixture of the automatic model selection has tests of its own. They run elsewhere."""
    suite = unittest.TestSuite()
    cases = DamagedResultTests, DamagedStepTests, DamagedEvidenceTests, DamagedSampleTests
    for case in cases:
        suite.addTests(loader.loadTestsFromTestCase(case))
    suite.addTest(DamagedAutoEvidenceTests("test_repeated_job_analyzes_the_clip_again"))
    return suite


if __name__ == "__main__":
    unittest.main()
