import io
import json
import sys
import unicodedata
import unittest
from contextlib import closing, redirect_stdout
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from pyvidsort import batch, catalog, cli, quarantine
from pyvidsort.review import Decisions, Session
from tests.test_inventory import snapshot


def spelled(alias):
    """Keep the typed path of a link, as macOS keeps the typed letter case of a folder.

    So a link stands for a second spelling, also on a drive that respects case.
    """
    resolve = Path.resolve

    def keep(path, strict=False):
        return path.absolute() if alias in (path, *path.parents) else resolve(path, strict)

    return patch.object(Path, "resolve", keep)


class BatchTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name).resolve()
        self.root = self.base / "旅行"
        self.root.mkdir()
        self.work = self.base / "work"
        (self.root / "a.mp4").write_bytes(b"identical")
        (self.root / "b.mp4").write_bytes(b"identical")
        self.job = self.base / "job.json"
        self.spec = {
            "schema": 1,
            "roots": [{"name": "Trip", "path": self.root.name}],
            "stages": ["scan", "exact", "tags"],
        }

    def invoke(self, *options, code=0, mode="run"):
        if self.job.suffix == ".json":
            self.job.write_text(json.dumps(self.spec))
        args = ["batch", mode, str(self.job), "--work-dir", str(self.work), *map(str, options)]
        buf = io.StringIO()
        with redirect_stdout(buf):
            status = cli.main(args if "--redact" in options else [*args, "--json"])
        self.assertEqual(status, code, buf.getvalue())
        return json.loads(buf.getvalue()) if status != 130 else None

    def test_aligned_is_a_separate_resumable_visual_stage(self):
        self.spec["stages"] = ["scan", "similar", "aligned"]
        self.invoke(code=2)
        self.spec["roots"][0]["profile"] = "light"
        with (
            patch("pyvidsort.media.tool", return_value="version fd"),
            patch("pyvidsort.media.probe", return_value={"duration": 6, "streams": []}),
            patch(
                "pyvidsort.visual.sample", side_effect=lambda f, t, b, **kw: (t, str(int(t)) * 64)
            ) as seek,
        ):
            first = self.invoke()["stages"]
            self.assertFalse(first[1]["report"]["aligned"])
            self.assertTrue(first[2]["report"]["aligned"])
            self.assertEqual(seek.call_count, 12)
            again = self.invoke("--resume")["stages"]
            self.assertTrue(again[2]["report"]["aligned"])
            self.assertEqual(seek.call_count, 12)

    def test_old_visual_checkpoints_recompute_without_decoding_or_repeating_exact(self):
        self.spec["stages"] = ["scan", "exact", "similar", "aligned"]
        self.spec["roots"][0]["profile"] = "light"
        live = cli.run

        def previous_version(args):
            result = live(args)
            if args.command == "duplicates" and args.similar:
                result["pairs"] = [{"paths": ["old", "recommendation"]}]
                if args.aligned:
                    result["comparison_version"] = 1
                else:
                    result.pop("comparison_version", None)
            return result

        with (
            patch("pyvidsort.media.tool", return_value="version fd"),
            patch("pyvidsort.media.probe", return_value={"duration": 6, "streams": []}),
            patch.object(catalog, "coarse_stamp", return_value=False),
            patch(
                "pyvidsort.visual.sample", side_effect=lambda f, t, b, **kw: (t, str(int(t)) * 64)
            ) as seek,
        ):
            with patch.object(cli, "run", side_effect=previous_version):
                first = self.invoke()
            self.assertIn("recommendation", json.dumps(first))
            self.assertEqual(seek.call_count, 12)
            pending = self.invoke(mode="status", code=1)
            self.assertEqual(
                [s["state"] for s in pending["stages"]], ["ok", "ok", "pending", "pending"]
            )
            self.assertNotIn("recommendation", json.dumps(pending))
            with patch("pyvidsort.cli.duplicates", side_effect=AssertionError):
                refreshed = self.invoke("--resume")["stages"]
            self.assertTrue(refreshed[1]["resumed"])
            self.assertNotIn("recommendation", json.dumps(refreshed))
            for stage in refreshed[2:]:
                self.assertEqual(stage["attempts"], 1)
                self.assertEqual(stage["report"]["reused"], 2)
                self.assertEqual(stage["report"]["comparison_version"], 2)
            for stage in self.invoke("--resume")["stages"][2:]:
                self.assertTrue(stage["resumed"])
            self.assertEqual(seek.call_count, 12)

    def test_exact_checkpoint_of_an_earlier_version_is_not_used(self):
        live = cli.run
        self.spec["stages"] = ["scan", "exact", "quality"]

        def previous_version(args):
            if args.command == "quality":
                return {"clips": [], "errors": [], "warnings": []}
            result = live(args)
            if args.command == "duplicates":
                # An earlier version could list a clip with a Keep mark as a copy.
                self.assertIsNotNone(result.pop("comparison_version", None))
                result["groups"][0]["copies"] = ["held clip"]
            return result

        with (
            patch.object(catalog, "coarse_stamp", return_value=False),
            patch.object(cli, "run", side_effect=previous_version),
        ):
            self.assertIn("held clip", json.dumps(self.invoke()))
            pending = self.invoke(mode="status", code=1)
            self.assertEqual([s["state"] for s in pending["stages"]], ["ok", "pending", "ok"])
            self.assertNotIn("held clip", json.dumps(pending))
        with patch.object(catalog, "coarse_stamp", return_value=False):
            resumed = self.invoke("--resume")["stages"]
            self.assertNotIn("held clip", json.dumps(resumed))
            self.assertEqual(resumed[1]["attempts"], 1)
            # The other checkpoints stay, and the new one can be used again.
            self.assertTrue(resumed[2]["resumed"])
            self.assertTrue(self.invoke("--resume")["stages"][1]["resumed"])

    def test_resume_rechecks_roster_and_skips_unchanged_exact(self):
        before = snapshot(self.root)
        first = self.invoke()
        self.assertEqual(first["stages"][1]["report"]["logical_potential_bytes"], 9)
        self.assertEqual(self.invoke(mode="status")["stages"], first["stages"])
        again = self.invoke("--resume")
        if next(self.root.iterdir()).stat().st_mtime_ns % 1_000_000_000:
            self.assertTrue(again["stages"][1]["resumed"])
        self.assertEqual(before, snapshot(self.root))
        (self.root / "b.mp4").write_bytes(b"changed")
        after = self.invoke("--resume")["stages"][1]
        self.assertEqual(after["attempts"], 1)
        self.assertFalse(after["report"]["groups"])

    def test_recorded_edit_default_exclusion_and_opt_in(self):
        self.invoke()
        # An edit follows a decision, so a journal without one means lost labels.
        Decisions(self.work).save("segment", 0, "delete", None, {"root": {"name": "Trip"}})
        path = self.root / "a.review-fedcba98.mp4"
        path.write_bytes(b"identical")
        before = snapshot(self.root)
        with closing(catalog.connect(self.work)) as db, path.open("rb") as f:
            journal = quarantine.Journal(Session.recovery(db, self.work, "Trip"))
            journal.save(
                {"id": "fedcba98", "output": path.name, "edited": quarantine.fingerprint(f)},
                "purged",
            )
        default = self.invoke("--resume")["stages"]
        self.assertEqual(default[0]["report"]["excluded_edits"], 1)
        self.assertEqual(default[1]["report"]["logical_potential_bytes"], 9)
        self.spec["roots"][0]["include_edits"] = True
        opt_in = self.invoke()["stages"]
        self.assertEqual(opt_in[0]["report"]["files"], 3)
        self.assertIn("generated review edit", opt_in[1]["report"]["excluded"][path.name])
        self.assertEqual(opt_in[1]["report"]["logical_potential_bytes"], 9)
        self.spec["roots"][0]["include_edits"] = "true"
        self.invoke(code=2)
        self.assertEqual(snapshot(self.root), before)

    def test_explicit_rescan_and_coarse_preview_disable_resume(self):
        (self.root / "a.LRF").write_bytes(b"proxy")
        self.invoke()
        with redirect_stdout(io.StringIO()):
            result = cli.main(
                [
                    "scan",
                    str(self.root),
                    "--volume",
                    "Trip",
                    "--force",
                    "--work-dir",
                    str(self.work),
                ]
            )
        self.assertEqual(result, 0)
        self.assertEqual(self.invoke("--resume")["stages"][1]["attempts"], 1)
        with patch(
            "pyvidsort.catalog.coarse_stamp", side_effect=lambda stamp: json.loads(stamp)[2] == 5
        ):
            self.assertEqual(self.invoke("--resume")["stages"][1]["attempts"], 1)

    def test_offline_root_other_work_and_redacted_output(self):
        self.spec["roots"].insert(0, {"name": "private", "path": "not-mounted"})
        self.spec["retries"] = 1
        result = self.invoke(code=1)
        self.assertEqual(result["stages"][0]["attempts"], 2)
        self.assertEqual(result["stages"][1]["state"], "skipped")
        self.assertEqual(result["stages"][-1]["state"], "ok")
        report = self.base / "safe.json"
        data = self.invoke("--redact", "--report", report, code=1)
        self.assertEqual(data, json.loads(report.read_text()))
        for s in ("Trip", "private", "a.mp4", "not-mounted"):
            self.assertNotIn(s, report.read_text())
        self.invoke("--report", report, code=2)
        self.invoke("--report", self.root / "report.json", code=2)
        self.assertFalse((self.root / "report.json").exists())

    def test_job_names_files_that_look_like_part_of_a_clip(self):
        (self.root / "aM01 2.XML").touch()
        (self.root / "a.mp4.pyvidsort.json").touch()
        result = self.invoke()
        self.assertEqual(result["stages"][0]["report"]["unmatched"], ["aM01 2.XML"])
        out = io.StringIO()
        with redirect_stdout(out):
            args = ["batch", "status", str(self.job), "--work-dir", str(self.work)]
            self.assertEqual(cli.main(args), 0)
        self.assertIn("1 file looks like part of a clip", out.getvalue())
        self.assertIn("not moved or copied: 'aM01 2.XML'.", out.getvalue())
        self.assertNotIn("aM01", json.dumps(self.invoke("--redact")))
        # A saved report from an earlier version has no such list.
        with patch("pyvidsort.batch.execute") as saved, redirect_stdout(io.StringIO()):
            saved.return_value = {**result, "stages": [{**result["stages"][0], "report": {}}]}
            self.assertEqual(cli.main(args), 0)

    def test_refuses_unsafe_unknown_and_malformed_fields_before_scan(self):
        for field, value in (
            ("purge", True),
            ("stages", ["scan", "purge"]),
            ("stages", ["scan", "decide"]),
            ("schema", 2),
            ("roots", [{"name": "V", "path": "somewhere", "apply": True}]),
            ("budget", {"duty": 0}),
            ("roots", [{"name": "A", "path": "work/source"}]),
        ):
            good = self.spec
            self.spec = {**good, field: value}
            self.invoke(code=2)
            self.assertFalse(self.work.exists())
            self.spec = good

    def refused_as_repeated(self, *paths):
        self.spec["roots"] = [{"name": f"V{n}", "path": str(p)} for n, p in enumerate(paths)]
        for mode in ("run", "status"):
            data = self.invoke(code=2, mode=mode)
            self.assertEqual(data["errors"], [{"error": "Use distinct real roots."}])
        self.assertFalse(self.work.exists())

    def test_same_folder_under_another_spelling_is_refused_before_scan(self):
        alias = self.base / "again"
        alias.symlink_to(self.base, target_is_directory=True)
        other = self.base / "other"
        other.mkdir()
        for paths in (
            (self.root.name, f"again/{self.root.name}"),
            (f"again/{self.root.name}", self.root.name),
            (self.root, "other", f"again/other/../{self.root.name}"),
        ):
            with self.subTest(paths=paths), spelled(alias):
                self.refused_as_repeated(*paths)
        # Without the stand-in, resolve() already follows the link.
        self.refused_as_repeated(self.root.name, f"again/{self.root.name}")
        # A link is no real folder, also when it is alone in the job.
        self.refused_as_repeated("again")

    def test_letter_case_and_accents_follow_the_drive(self):
        name = unicodedata.normalize("NFC", "Café")
        (self.base / name).mkdir()
        (self.base / name / "c.mp4").write_bytes(b"other")
        for other in (unicodedata.normalize("NFD", name), name.upper()):
            with self.subTest(other=other):
                if (self.base / other).exists():
                    self.refused_as_repeated(name, other)
                    continue
                # This drive keeps both names apart, so they are two folders.
                (self.base / other).mkdir()
                self.spec["roots"] = [{"name": n, "path": n} for n in (name, other)]
                self.assertEqual(self.invoke()["status"], "ok")

    def test_different_folders_with_similar_names_are_accepted(self):
        names = [self.root.name, self.root.name + " 2", self.root.name + "/" + self.root.name]
        for name in names[1:]:
            (self.base / name).mkdir()
            (self.base / name / "a.mp4").write_bytes(b"identical")
        self.spec["roots"] = [{"name": f"V{n}", "path": p} for n, p in enumerate(names)]
        result = self.invoke()
        self.assertEqual([r["state"] for r in result["stages"]], ["ok"] * 9)

    def test_folders_with_one_number_on_two_drives_are_accepted(self):
        """Two cards that were formatted in the same way give their folders the same numbers."""
        (self.base / "other").mkdir()
        self.spec["roots"] = [{"name": n, "path": n} for n in (self.root.name, "other")]
        self.job.write_text(json.dumps(self.spec))
        with patch.object(catalog, "numbers", side_effect=[(1, 5), (2, 5)]):
            self.assertEqual(len(batch.load(self.job)["roots"]), 2)
        with (
            patch.object(catalog, "numbers", side_effect=[(1, 5), (1, 5)]),
            self.assertRaisesRegex(ValueError, "Use distinct real roots."),
        ):
            batch.load(self.job)

    def test_missing_folders_are_compared_by_their_text(self):
        self.refused_as_repeated("gone", "gone")
        self.refused_as_repeated(self.root.name, "gone", f"{self.root.name}/../gone")
        # Nothing shows that these are the same folder. Each one fails when it is scanned.
        self.spec["roots"] = [{"name": n, "path": n} for n in ("gone", "GONE", self.root.name)]
        result = self.invoke(code=1)
        states = [r["state"] for r in result["stages"] if r["stage"] == "scan"]
        self.assertEqual(states, ["error", "error", "ok"])

    def test_interrupt_pause_and_budget(self):
        run = cli.run

        def interrupted(args):
            if args.command == "duplicates":
                raise KeyboardInterrupt
            return run(args)

        with patch("pyvidsort.cli.run", interrupted):
            self.invoke(code=130)
        status = self.invoke(mode="status", code=1)
        self.assertEqual([r["state"] for r in status["stages"]], ["ok", "interrupted", "pending"])
        self.assertEqual(self.invoke("--resume")["status"], "ok")
        (self.work / "pause").touch()
        self.assertEqual(self.invoke(code=1)["stages"][0]["state"], "error")
        (self.work / "pause").unlink()
        self.spec["budget"] = {"max_bytes": 0}
        self.assertEqual(self.invoke(code=1)["stages"][1]["state"], "partial")

    @unittest.skipIf(sys.version_info < (3, 11), "TOML requires Python 3.11")
    def test_toml_exclusions(self):
        self.job = self.base / "job.toml"
        self.job.write_text('schema=1\n[[roots]]\nname="Test"\npath="旅行"\nexclude=["b*"]\n')
        self.assertEqual(self.invoke()["stages"][0]["report"]["files"], 1)
