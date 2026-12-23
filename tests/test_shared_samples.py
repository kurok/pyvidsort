"""Generated recordings, real FFmpeg and a simulated local vision service."""

import hashlib
import io
import json
import os
import shutil
import subprocess
import sys
import unittest
from contextlib import closing, redirect_stdout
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
                stopped = self.invoke(*self.apply, "--max-mib", 2048)
            self.assertTrue(stopped["fits"])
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
        self.invoke(*command, "--max-bytes", 0, code=2)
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
        self.invoke(*self.apply, "--max-bytes", 0, code=2)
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
    def test_shared_limit_prunes_oldest_across_types_and_keeps_neighbors(self):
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
                cache.put(b"\xff\xd8two!\xff\xd9")
                self.assertFalse(old.exists())
                self.assertEqual(cache.size, 16)
                cache.put(b"\xff\xd8last\xff\xd9")
                self.assertFalse((folder / previews.sample_name(first)).exists())
                self.assertEqual(cache.report(), {"cache_bytes": 16, "pruned_bytes": 16})
                with self.assertRaises(OSError):
                    cache.put(b"\xff\xd8" + bytes(32) + b"\xff\xd9")
            self.assertEqual(catalog.cache(home, 0)["pruned_bytes"], 16)
            self.assertEqual(neighbor.read_bytes(), b"private")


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
