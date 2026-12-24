"""Generated recordings, real FFmpeg and a simulated local vision service."""

import hashlib
import io
import json
import os
import shutil
import subprocess
import sys
import time
import unittest
from contextlib import closing, redirect_stderr, redirect_stdout
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from pyvidsort import catalog, local_model, suggestions
from pyvidsort.cli import main
from tests.test_inventory import snapshot
from tests.test_suggestions import DETAILS, NAME


@unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "requires FFmpeg")
class SharedSampleTests(unittest.TestCase):
    def invoke(self, *args, code=0, redact=False):
        out = io.StringIO()
        with redirect_stdout(out):
            rc = main(
                [*map(str, args), "--work-dir", str(self.home), "--redact" if redact else "--json"]
            )
        self.assertEqual(rc, code, out.getvalue())
        return json.loads(out.getvalue())

    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.home = Path(folder.name).resolve() / "work"
        self.root = self.home.parent / "clips"
        self.root.mkdir()
        self.proxy = self.root / "clip.LRF"
        for path, size in ((self.root / "clip.mp4", "480x270"), (self.proxy, "224x126")):
            subprocess.run(
                [
                    "ffmpeg",
                    "-nostdin",
                    "-v",
                    "error",
                    "-n",
                    "-f",
                    "lavfi",
                    "-i",
                    f"testsrc2=s={size}:r=10:d=4",
                    "-c:v",
                    "libx264",
                    "-threads",
                    "1",
                    "-g",
                    "100",
                    "-f",
                    "mp4",
                    str(path),
                ],
                check=True,
            )
        self.scan = ["scan", self.root, "--volume", "Trial", "--profile", "light"]
        self.invoke(*self.scan)
        self.uid = self.invoke("find")["items"][0]["id"]
        self.invoke("decide", self.uid, "--keep")
        self.analyze = ["analyze", "--volume", "Trial"]
        self.apply = ["suggest-tags", "--model", NAME, "--clip", self.uid, "--apply"]
        self.service = patch.object(local_model, "local")
        self.runtime = self.service.start().return_value.__enter__.return_value
        self.addCleanup(self.service.stop)
        self.runtime.inspect.return_value = DETAILS
        self.runtime.predict.return_value = {"boat": "subjects"}

    def stopped_by_bytes(self, *command):
        report = self.invoke(*command, "--max-bytes", 0, code=1)
        self.assertEqual(report["errors"], [{"error": "Media byte budget reached"}])
        self.assertEqual(report["analyzed_clips"], [])
        self.assertEqual(report["unfinished_clips"], [self.uid])
        self.assertEqual(report["metrics"]["charged_bytes"], 0)

    def test_opt_in_same_seek_count_reused_by_tagger_and_matcher(self):
        before = snapshot(self.root)

        def measurements():
            with closing(catalog.connect(self.home)) as db:
                return db.execute("SELECT features FROM signatures WHERE mode='auto'").fetchone()[0]

        plain = self.invoke(*self.analyze)
        fingerprints = measurements()
        self.assertEqual(plain["cache_bytes"], 0)
        self.assertFalse((self.home / "previews").exists())
        cached = self.invoke(*self.analyze, "--cache-samples", "--cache-mib", 1)
        self.assertEqual(cached["coverage"], plain["coverage"])
        self.assertEqual(measurements(), fingerprints)
        self.assertEqual(cached["metrics"]["sampled_frames"], plain["metrics"]["sampled_frames"])
        self.assertEqual(cached["cached_samples"], 3)
        files = list((self.home / "previews").glob("sample-*.preview"))
        self.assertEqual(len(files), 3)
        self.assertEqual(sum(f.stat().st_size for f in files), cached["cache_bytes"])
        self.assertTrue(all(f.stat().st_mode & 0o077 == 0 for f in files))
        self.assertTrue(all(f.read_bytes().startswith(b"\xff\xd8") for f in files))
        self.assertFalse(self.runtime.predict.called)
        with (
            patch("pyvidsort.media.probe", side_effect=AssertionError),
            patch.object(suggestions, "picture", side_effect=AssertionError),
        ):
            warm = self.invoke(*self.analyze, "--cache-samples", "--max-bytes", "0", redact=True)
            self.assertNotIn("clip.mp4", json.dumps(warm))
            self.assertEqual(warm["reused"], 1)
            self.assertEqual(warm["metrics"]["sampled_frames"], 0)
            self.assertEqual(
                self.invoke("duplicates", "--similar", "--volume", "Trial", "--max-bytes", 0)[
                    "reused"
                ],
                1,
            )
            report = self.invoke(*self.apply, "--max-bytes", 0)
        self.assertEqual(report["analyzed"], 1)
        self.assertEqual(report["reused_frames"], 2)
        self.assertEqual(report["metrics"]["charged_bytes"], 0)
        self.assertEqual(report["metrics"]["sampled_frames"], 0)
        self.assertEqual(self.runtime.predict.call_count, 2)
        for args in self.runtime.predict.call_args_list:
            self.assertIn(args.args[1], [f.read_bytes() for f in files])
        moments = self.invoke("suggestions", "list")["proposals"][0]["evidence"]["moments"]
        used = [p["time"] for p in plain["coverage"]["clip.mp4"]["samples"] if p["state"] == "used"]
        self.assertEqual(moments, [{"source": "lrf", "at": at} for at in (used[0], used[-1])])
        self.assertEqual(snapshot(self.root), before)
        self.assertEqual(self.invoke(*self.apply)["reused"], 1)
        self.assertEqual(self.runtime.predict.call_count, 2)

    def test_private_loopback_preflight_then_one_cached_image_per_request(self):
        self.invoke(*self.analyze, "--cache-samples")
        expected = {
            hashlib.sha256(f.read_bytes()).hexdigest()
            for f in (self.home / "previews").glob("sample-*.preview")
        }
        self.service.stop()
        launch = subprocess.Popen
        trace = self.home / "trace"
        children = []

        def serve(args, **kwargs):
            self.assertEqual(args, [sys.executable, "serve"])
            child = launch([sys.executable, "-I", "-c", LOCAL_API, str(trace)], **kwargs)
            children.append(child)
            return child

        with (
            patch.dict(os.environ, OLLAMA_MODELS=str(self.home), HTTP_PROXY="http://127.0.0.1:1"),
            patch.object(local_model.shutil, "which", return_value=sys.executable),
            patch.object(local_model.subprocess, "Popen", side_effect=serve),
            patch.object(local_model, "available_mib", return_value=4096),
        ):
            info = self.invoke(*self.apply[:-1], "--preview")
            self.assertTrue(info["fits"])
            self.assertGreater(info["runtime_memory"]["peak_rss_bytes"], 0)
            self.assertEqual(info["model_bytes"], 1048576)
            self.assertEqual(info["estimated_mib"], 1537)
            self.assertEqual(trace.read_text().splitlines(), ["/api/tags", "/api/show"])
            with patch.object(local_model, "group_rss", return_value=2049 << 20):
                stopped = self.invoke(*self.apply, "--max-mib", 2048, code=1)
            self.assertTrue(stopped["fits"])
            self.assertEqual(stopped["errors"], [{"error": stopped["skipped"]}])
            self.assertFalse(stopped["applied"])
            self.assertIn("--max-mib", stopped["skipped"])
            self.assertEqual(stopped["reused_frames"], 0)
            self.assertTrue(stopped["runtime_memory"]["limit_exceeded"])
            self.assertEqual(trace.read_text().splitlines(), ["/api/tags", "/api/show"] * 2)
            result = self.invoke(*self.apply, "--max-bytes", 0)
        self.assertEqual(result["reused_frames"], 2)
        self.assertFalse(result["runtime_memory"]["limit_exceeded"])
        self.assertGreaterEqual(result["runtime_memory"]["samples"], 4)
        self.assertGreater(result["runtime_memory"]["peak_rss_bytes"], 0)
        self.assertEqual(result["proposed"], 1)
        self.assertTrue(all(p.returncode is not None for p in children))
        lines = trace.read_text().splitlines()
        self.assertEqual(lines[:6], ["/api/tags", "/api/show"] * 3)
        self.assertEqual(len(lines), 11)
        self.assertEqual(lines[6::2], ["/api/tags"] * 3)
        sent = set(lines[7::2])
        self.assertEqual(len(sent), 2)
        self.assertTrue(sent <= {"/api/generate " + digest for digest in expected})

    def test_corrupt_frame_and_links_never_become_prompts(self):
        self.invoke(*self.analyze, "--cache-samples")
        files = sorted((self.home / "previews").glob("sample-*.preview"))
        bad = b"\xff\xd8wrong\xff\xd9"
        files[0].write_bytes(bad)
        files[1].unlink()
        files[1].symlink_to(files[2])
        command = self.apply + ["--frames", 3]
        self.stopped_by_bytes(*command)
        self.runtime.predict.assert_not_called()
        run = self.invoke(*command)
        self.assertEqual(run["reused_frames"], 1)
        self.assertEqual(run["reused_frame_bytes"], files[2].stat().st_size)
        self.assertEqual(run["metrics"]["sampled_frames"], 2)
        self.assertEqual(run["metrics"]["probes"], 1)
        self.assertEqual(self.runtime.predict.call_count, 3)
        self.assertNotIn(bad, [a.args[1] for a in self.runtime.predict.call_args_list])
        self.invoke("cache", "prune", "--max-mib", 0)
        self.assertTrue(files[1].is_symlink())
        self.assertFalse(files[0].exists())

    def test_prune_refresh_and_original_only(self):
        self.proxy.unlink()
        self.invoke(*self.scan, "--force")
        # An earlier auto pass without pictures must not hide a prepared original.
        self.invoke(*self.analyze)
        report = self.invoke(*self.analyze, "--cache-samples", "--originals")
        self.assertEqual(report["sources"], {"original": 1})
        self.invoke(*self.analyze, "--cache-samples", "--cache-mib", 0, code=2)
        self.assertEqual(self.invoke("catalog", "stats")["cache_bytes"], report["cache_bytes"])
        self.assertEqual(self.invoke(*self.apply, "--max-bytes", 0)["reused_frames"], 2)
        self.invoke("suggestions", "clear", "--volume", "Trial", "--apply")
        self.invoke(*self.scan, "--force")
        self.stopped_by_bytes(*self.apply)
        self.assertEqual(self.runtime.predict.call_count, 2)
        self.invoke(*self.analyze, "--cache-samples")
        self.invoke("cache", "prune", "--max-mib", 0)
        self.assertEqual(self.invoke("catalog", "stats")["cache_bytes"], 0)
        self.assertEqual(self.invoke(*self.analyze, "--max-bytes", 0)["reused"], 1)
        run = self.invoke(*self.apply)
        self.assertEqual(run["reused_frames"], 0)
        self.assertEqual(run["metrics"]["sampled_frames"], 2)

    def test_batch_rechecks_evicted_frames_without_model_calls(self):
        job = self.home.parent / "samples.json"
        spec = {
            "schema": 1,
            "roots": [{"name": "Trial", "path": "clips", "profile": "light"}],
            "budget": {"cache_mib": 1},
            "stages": ["scan", "cache-samples", "similar"],
        }
        job.write_text(json.dumps(spec))
        command = ["batch", "run", job]
        result = self.invoke(*command)["stages"]
        self.assertEqual(result[1]["report"]["cached_samples"], 3)
        self.assertEqual(result[2]["report"]["reused"], 1)
        self.invoke("cache", "prune", "--max-mib", 0)
        refreshed = self.invoke(*command, "--resume")["stages"][1]
        self.assertEqual(refreshed["report"]["cached_samples"], 3)
        self.assertGreater(refreshed["report"]["metrics"]["sampled_frames"], 0)
        spec["budget"]["cache_mib"] = 0
        job.write_text(json.dumps(spec))
        self.invoke(*command, code=2)
        self.assertGreater(self.invoke("catalog", "stats")["cache_bytes"], 0)
        spec["budget"]["cache_mib"] = 1
        spec["roots"][0]["profile"] = "inventory"
        job.write_text(json.dumps(spec))
        self.invoke(*command, code=2)
        self.runtime.inspect.assert_not_called()
        self.runtime.predict.assert_not_called()

    def fill(self, room):
        """Leave this many bytes under a limit of 1 MiB. A saved frame uses the rest."""
        frame = self.home / "previews" / ("reference-" + "f" * 32 + ".preview")
        frame.parent.mkdir(exist_ok=True)
        frame.write_bytes(bytes((1 << 20) - room))
        return frame

    def terminal(self, *args):
        out = io.StringIO()
        with redirect_stdout(out), redirect_stderr(out):
            self.assertEqual(main([*map(str, args), "--work-dir", str(self.home)]), 0)
        return out.getvalue()

    def test_samples_without_room_never_cost_the_analysis(self):
        command = [*self.analyze, "--cache-samples", "--cache-mib", 1]
        for room in (100, 0):
            with self.subTest(room=room):
                frame = self.fill(room)
                other = frame.with_name("sample-" + "b" * 64 + ".preview")
                other.write_bytes(bytes(room))
                self.invoke(*self.scan, "--force")
                report = self.invoke(*command)
                self.assertEqual(report["errors"], [])
                self.assertGreater(report["metrics"]["sampled_frames"], 0)
                self.assertEqual((report["cached_samples"], report["missing_samples"]), (0, 3))
                # A picture that cannot fit pushes nothing out.
                self.assertTrue(other.exists())
                self.assertEqual(report["pruned_samples"], 0)
                # The fingerprints are complete, so a comparison reads nothing.
                stored = self.invoke(*self.analyze, "--max-bytes", 0)
                self.assertEqual((stored["reused"], stored["errors"]), (1, []))
                self.assertNotIn("missing_samples", stored)
                self.assertEqual(self.invoke(*command, redact=True)["missing_samples"], 3)
                text = self.terminal(*command)
                self.assertEqual(text.count("3 of 3 pictures were not kept"), 1)
                self.assertIn("use --cache-mib 2 or more", text)
                # A higher limit is enough, so nobody has to delete a saved frame.
                self.assertNotIn("prune", text)
        # The advice works.
        report = self.invoke(*self.analyze, "--cache-samples", "--cache-mib", 2)
        self.assertEqual((report["cached_samples"], report["missing_samples"]), (3, 0))
        self.assertNotIn("samples_advice", report)
        self.assertTrue(frame.exists())

    def test_samples_of_other_volumes_make_room_first(self):
        def clip(path, effect):
            path.parent.mkdir(exist_ok=True)
            source = f"testsrc2=s=224x126:r=10:d=4,{effect}"
            command = ["ffmpeg", "-nostdin", "-v", "error", "-n", "-f", "lavfi", "-i", source]
            codec = ["-c:v", "libx264", "-threads", "1", "-g", "10", str(path)]
            subprocess.run([*command, *codec], check=True)

        self.proxy.unlink()
        other = self.home.parent / "other"
        clip(other / "other.mp4", "negate")
        self.invoke(*self.scan, "--force")
        self.invoke("scan", other, "--volume", "Other", "--profile", "light")
        folder = self.home / "previews"
        samples = lambda: set(folder.glob("sample-*.preview"))
        size = lambda paths: sum(p.stat().st_size for p in paths)
        limit = ["--cache-samples", "--cache-mib", 1]
        self.invoke(*self.analyze, *limit)
        first = samples()
        self.invoke("analyze", "--volume", "Other", *limit)
        second = samples() - first
        clip(self.root / "later.mp4", "hflip")
        self.invoke(*self.scan)
        self.invoke(*self.analyze, "--cache-samples", "--cache-mib", 9)
        third = samples() - first - second
        self.assertEqual([len(s) for s in (first, second, third)], [3, 3, 3])
        # Return to the state before the last command, with room for two of the three sets.
        room = size(first) + max(size(second), size(third))
        for path in third:
            path.unlink()
        for age, group in ((3000, first), (2000, second)):
            for path in group:
                os.utime(path, (time.time() - age, 500))
        frame = self.fill(room)
        report = self.invoke(*self.analyze, *limit)
        self.assertEqual((report["cached_samples"], report["missing_samples"]), (6, 0))
        self.assertEqual(report["reused"], 1)
        self.assertNotIn("samples_advice", report)
        self.assertTrue(first | third <= samples())
        self.assertTrue(frame.exists())

    def test_pictures_pushed_out_by_later_ones_are_counted(self):
        self.invoke(*self.analyze, "--cache-samples")
        sizes = [f.stat().st_size for f in (self.home / "previews").glob("sample-*.preview")]
        self.invoke("cache", "prune", "--max-mib", 0)
        self.fill(max(sizes))
        command = [*self.analyze, "--cache-samples", "--cache-mib", 1]
        report = self.invoke(*command)
        self.assertEqual((report["cached_samples"], report["missing_samples"]), (1, 2))
        self.assertEqual(report["errors"], [])
        # Space that older samples used before the job is not part of the advice.
        stale = self.home / "previews" / ("sample-" + "b" * 64 + ".preview")
        stale.write_bytes(bytes(3 << 20))
        text = self.terminal(*command)
        self.assertFalse(stale.exists())
        self.assertIn("2 of 3 pictures were not kept", text)
        self.assertIn("use --cache-mib 2 or more", text)

    def test_batch_goes_on_when_saved_frames_fill_the_limit(self):
        self.fill(0)
        job = self.home.parent / "samples.json"
        spec = {
            "schema": 1,
            "roots": [{"name": "Trial", "path": "clips", "profile": "light"}],
            "budget": {"cache_mib": 1},
            "stages": ["scan", "cache-samples", "exact", "similar"],
        }
        job.write_text(json.dumps(spec))
        stages = self.invoke("batch", "run", job)["stages"]
        self.assertEqual([s["state"] for s in stages], ["ok"] * 4)
        self.assertEqual(stages[1]["report"]["missing_samples"], 3)
        self.assertEqual(stages[3]["report"]["reused"], 1)
        text = self.terminal("batch", "run", job)
        self.assertEqual(text.count("3 of 3 pictures were not kept"), 1)
        self.assertIn("2 or more (cache_mib in a batch job)", text)
        spec["budget"]["cache_mib"] = 2
        job.write_text(json.dumps(spec))
        stages = self.invoke("batch", "run", job)["stages"]
        self.assertEqual(stages[1]["report"]["missing_samples"], 0)

    def test_changed_preview_between_cached_requests_stops_and_allows_retry(self):
        self.invoke(*self.analyze, "--cache-samples")
        original = self.proxy.read_bytes()

        def replace(*args):
            self.proxy.write_bytes(b"new recording")
            return {"boat": "subjects"}

        self.runtime.predict.side_effect = replace
        result = self.invoke(*self.apply, "--max-bytes", 0, code=1)
        self.assertEqual(result["reused_frames"], 2)
        self.assertEqual(self.runtime.predict.call_count, 1)
        self.assertEqual(result["analyzed_clips"], [])
        self.assertEqual(self.invoke("suggestions", "list")["proposals"], [])
        self.proxy.write_bytes(original)
        self.invoke(*self.scan)
        self.runtime.predict.side_effect = None
        retried = self.invoke(*self.apply)
        self.assertEqual(retried["proposed"], 1)
        self.assertEqual(retried["reused"], 0)

    def test_disappearing_preview_after_last_reply_cannot_mark_empty_run_complete(self):
        def remove(*args):
            self.proxy.unlink()
            return {}

        self.runtime.predict.side_effect = remove
        result = self.invoke(*self.apply, "--frames", 1, code=1)
        self.assertEqual(self.runtime.predict.call_count, 1)
        self.assertEqual(result["analyzed"], 0)
        self.assertEqual(len(result["errors"]), 1)
        self.assertEqual(self.invoke("suggestions", "list")["proposals"], [])
        # A missing LRF on retry can still use the unchanged master.
        self.runtime.predict.side_effect = None
        retried = self.invoke(*self.apply, "--frames", 1)
        self.assertEqual(retried["reused"], 0)
        self.assertEqual(retried["proposed"], 1)
        row = self.invoke("suggestions", "list")["proposals"][0]
        self.assertEqual(row["evidence"]["moments"][0]["source"], "original")

    def test_replaced_preview_checks_online_source_before_reuse(self):
        self.invoke(*self.analyze, "--cache-samples")
        self.proxy.write_bytes(b"changed")
        run = self.invoke(*self.apply)
        self.assertEqual(run["reused_frames"], 0)
        self.assertEqual(run["metrics"]["sampled_frames"], 2)
        evidence = self.invoke("suggestions", "list")["proposals"][0]["evidence"]
        self.assertEqual({m["source"] for m in evidence["moments"]}, {"original"})
        self.invoke("suggestions", "clear", "--volume", "Trial", "--apply")
        self.runtime.predict.reset_mock()
        (self.root / "clip.mp4").write_bytes(b"changed original")
        self.invoke(*self.apply, code=1)
        self.runtime.predict.assert_not_called()


class CacheBoundaryTests(unittest.TestCase):
    def test_shared_limit_prunes_samples_and_keeps_saved_frames_and_neighbors(self):
        from pyvidsort import previews, references

        with TemporaryDirectory() as d:
            home = Path(d)
            folder = home / "previews"
            folder.mkdir()
            old = folder / references.filename("b" * 32)
            old.write_bytes(b"\xff\xd8OLD!\xff\xd9")
            neighbor = folder / "sample-holiday.preview"
            neighbor.write_bytes(b"private")
            with previews.samples(home, 16) as cache:
                first = cache.put(b"\xff\xd8one!\xff\xd9")
                self.assertEqual(cache.size, 16)
                second = cache.put(b"\xff\xd8two!\xff\xd9")
                self.assertFalse((folder / previews.sample_name(first)).exists())
                self.assertEqual(cache.size, 16)
                cache.put(b"\xff\xd8last\xff\xd9")
                self.assertFalse((folder / previews.sample_name(second)).exists())
                self.assertTrue(old.exists())
                report = cache.report()
                self.assertEqual((report["cache_bytes"], report["pruned_bytes"]), (16, 16))
                self.assertEqual((report["pruned_frames"], report["pruned_samples"]), (0, 2))
                self.assertEqual((report["saved_frames"], report["saved_frame_bytes"]), (1, 8))
                with self.assertRaises(OSError):
                    cache.put(b"\xff\xd8" + bytes(32) + b"\xff\xd9")
                kept = cache.put(b"\xff\xd8kept\xff\xd9")
                # The frame leaves 8 bytes. A larger sample pushes neither it nor a sample out.
                large = cache.put(b"\xff\xd8large\xff\xd9")
                self.assertEqual(cache.count({"previews": [kept, large]}), 1)
            self.assertTrue(old.exists())
            self.assertTrue((folder / previews.sample_name(kept)).exists())
            self.assertFalse((folder / previews.sample_name(large)).exists())
            with previews.samples(home, 8) as cache:
                self.assertEqual(cache.count({"previews": [cache.put(b"\xff\xd8full\xff\xd9")]}), 0)
                self.assertEqual(cache.report()["pruned_samples"], 1)
            self.assertTrue(old.exists())
            self.assertEqual(catalog.cache(home, 0, frames=True)["pruned_frames"], 1)
            self.assertEqual(neighbor.read_bytes(), b"private")
            # Samples alone can fill the limit. Older ones make room.
            for text in (b"one!", b"two!", b"last"):
                with previews.samples(home, 16) as cache:
                    cache.put(b"\xff\xd8" + text + b"\xff\xd9")
            self.assertEqual(catalog.cache(home)["cache_bytes"], 16)

    def test_suggested_limits_are_enough_and_no_higher(self):
        from pyvidsort import previews

        mib = 1 << 20
        for size, limit in ((mib - 1, 1), (mib, 1), (mib + 1, 2), (128 * mib + 9, 129)):
            self.assertEqual(previews.enough(size), f"use --cache-mib {limit} or more")

    def test_advice_counts_the_pictures_of_this_job_once(self):
        from pyvidsort import previews

        def picture(letter):
            return b"\xff\xd8" + letter * (300 << 10) + b"\xff\xd9"

        with TemporaryDirectory() as d:
            home = Path(d)
            folder = home / "previews"
            folder.mkdir()
            frame = folder / ("reference-" + "f" * 32 + ".preview")
            frame.write_bytes(bytes(400 << 10))
            with previews.samples(home, 4 << 20) as cache:
                names = [cache.put(picture(c)) for c in (b"a", b"b", b"c")]
            with previews.samples(home, 4 << 20) as cache:
                # Identical clips share a picture. The samples of other jobs do not count.
                for _ in range(5):
                    cache.put(picture(b"d"))
                cache.put(picture(b"e"))
                self.assertIn("use --cache-mib 1 or more", cache.advice(1, 6))
            with previews.samples(home, 4 << 20) as cache:
                cache.put(picture(b"a"))
                self.assertIn("use --cache-mib 1 or more", cache.advice(1, 6))
                # Reused pictures need space too.
                cache.use({"previews": names})
                self.assertIn("use --cache-mib 2 or more", cache.advice(1, 6))
                self.assertNotIn("prune", cache.advice(1, 6))

    def test_reused_samples_are_the_last_to_go(self):
        from pyvidsort import previews

        with TemporaryDirectory() as d:
            home = Path(d)
            pictures = [b"\xff\xd8" + c + b"\xff\xd9" for c in (b"old!", b"last")]
            with previews.samples(home, 16) as cache:
                old, last = map(cache.put, pictures)
            paths = [home / "previews" / previews.sample_name(n) for n in (old, last)]
            for index, path in enumerate(paths):
                os.utime(path, (1000 + index, 500))
            # Another job sees the use as well.
            with previews.samples(home, 16) as cache:
                cache.use({"previews": [old]})
                self.assertEqual(cache.count({"previews": [old, last]}), 2)
            self.assertEqual(paths[0].stat().st_mtime, 500)
            with previews.samples(home, 16) as cache:
                cache.put(b"\xff\xd8new!\xff\xd9")
            self.assertEqual([p.exists() for p in paths], [True, False])
            # The order also holds if the file times cannot change.
            newest = max(p.stat().st_atime_ns for p in (home / "previews").iterdir())
            os.utime(paths[0], ns=(newest - 10**12, 500))
            with previews.samples(home, 16) as cache:
                with patch("os.utime", side_effect=PermissionError):
                    cache.use({"previews": [old]})
                cache.put(b"\xff\xd8more\xff\xd9")
            self.assertTrue(paths[0].exists())
            # A replaced file is neither touched nor evicted.
            with previews.samples(home, 16) as cache:
                paths[0].unlink()
                paths[0].write_bytes(pictures[0])
                os.utime(paths[0], (2000, 500))
                cache.use({"previews": [old]})
                with self.assertRaisesRegex(OSError, "changed during pruning"):
                    cache.prune(0)
            self.assertEqual(paths[0].stat().st_atime, 2000)
            # A reused sample can still make room later in the same job.
            with previews.samples(home, 16) as cache:
                cache.use({"previews": [old]})
                cache.prune(0)
            self.assertFalse(paths[0].exists())


# This test subprocess never loads weights. Record only API paths and image digests.
LOCAL_API = """
import base64, hashlib, json, os, sys
from http.server import BaseHTTPRequestHandler, HTTPServer

assert os.environ["OLLAMA_NO_CLOUD"] == "1"
assert os.environ["OLLAMA_NUM_PARALLEL"] == os.environ["OLLAMA_MAX_QUEUE"] == "1"
assert "HTTP_PROXY" not in os.environ
name = "gemma3:4b"
class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        payload = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))) or b"{}")
        entry = self.path
        if self.path == "/api/tags":
            assert self.command == "GET"
            result = {"models": [{"name": name, "size": 1048576, "digest": "a"*64}]}
        elif self.path == "/api/show":
            assert self.command == "POST" and payload == {"model": name}
            result = {"capabilities": ["vision"]}
        else:
            assert self.path == "/api/generate" and self.command == "POST"
            assert set(payload) == {"model","stream","format","prompt","images","keep_alive","options"}
            assert payload["model"] == name and payload["stream"] is False
            assert payload["options"]["num_thread"] == 1 and payload["options"]["num_gpu"] == 0
            assert payload["format"]["additionalProperties"] is False
            image, = payload["images"]
            entry += " " + hashlib.sha256(base64.b64decode(image, validate=True)).hexdigest()
            labels = {"subjects":["boat"],"actions":[],"setting":[],"shot_type":[]}
            result = {"model": name, "done": True, "response": json.dumps(labels)}
        with open(sys.argv[1], "a") as log:
            print(entry, file=log)
        self.send_response(200)
        self.end_headers()
        self.wfile.write(json.dumps(result).encode())
    do_POST = do_GET

host, port = os.environ["OLLAMA_HOST"].split(":")
assert host == "127.0.0.1"
with HTTPServer((host, int(port)), Handler) as server:
    print("Ollama cloud disabled: true")
    print("Listening on " + os.environ["OLLAMA_HOST"], flush=True)
    server.serve_forever()
"""
