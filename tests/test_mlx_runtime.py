"""Generated inputs and a disposable stdio worker. Never start an installed model."""

import errno
import json
import os
import signal
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from pyvidsort import local_model, mlx_runtime, suggestions
from pyvidsort.cli import parser, run
from tests.test_web import ReviewFixture

STAND_IN = (
    f"EXPECTED_SCHEMA = {local_model.SCHEMA!r}\n"
    + """
import json, os, sys, time
from pathlib import Path
mode, root = sys.argv[1:]
assert os.environ["HF_HUB_OFFLINE"] == os.environ["TRANSFORMERS_OFFLINE"] == "1"
assert os.environ["HOME"] == os.environ["TMPDIR"] == os.getcwd()
assert "HF_TOKEN" not in os.environ
print(json.dumps({"offline":mode!="online", "version":"0.8.6", "structured":mode!="no-schema"}),flush=True)
for line in sys.stdin:
    request=json.loads(line)
    assert set(request)=={"prompt","image","schema"} and request["image"]=="YWJj"
    if "EXPECTED_PROMPT" in globals():
        assert request["prompt"] == EXPECTED_PROMPT
    assert request["schema"] == EXPECTED_SCHEMA
    if mode=="late":
        time.sleep(10)
    if mode=="replace":
        (Path(root)/"model.safetensors").write_bytes(b"different")
    labels={"subjects":["boat"],"setting":[],"actions":[],"shot_type":[]}
    if mode=="bad":
        labels["subjects"]=["unknown name"]
    peak=1<<35 if mode=="memory" else 25000000
    print(json.dumps({"text":json.dumps(labels),"peak_bytes":peak}),flush=True)
"""
)


class MLXTests(ReviewFixture):
    def invoke(self, *args):
        return run(parser().parse_args([*map(str, args), "--work-dir", str(self.home)]))

    def setUp(self):
        super().setUp()
        self.uid = self.invoke("find")["items"][0]["id"]
        self.invoke("decide", self.uid, "--keep")
        self.weights = self.home.parent / "local"
        self.weights.mkdir()
        for f in ("processor_config.json", "tokenizer_config.json", "tokenizer.json"):
            (self.weights / f).write_text("{}")
        self.config = self.weights / "config.json"
        self.config.write_text(
            json.dumps(
                {
                    "model_type": "gemma4",
                    "architectures": ["Gemma4ForConditionalGeneration"],
                    "vision_config": {"example": True},
                }
            )
        )
        self.shard = self.weights / "model.safetensors"
        self.shard.write_bytes(b"local")
        (self.weights / "model.safetensors.index.json").write_text(
            json.dumps(
                {
                    "weight_map": {
                        "vision_tower.layer": self.shard.name,
                        "language_model.layer": self.shard.name,
                    }
                }
            )
        )
        self.args = [
            "suggest-tags",
            "--model",
            "gemma4-fast",
            "--mlx-python",
            sys.executable,
            "--mlx-model-dir",
            self.weights,
            "--clip",
            self.uid,
            "--frames",
            1,
        ]
        self.mode = "ok"
        self.children = []
        self.homes = []
        launch = subprocess.Popen

        def serve(cmd, **kw):
            self.assertIn("(deny network*)", cmd[2])
            self.assertNotIn("MLX_MAX_MB_PER_BUFFER", kw["env"])
            self.assertEqual(cmd[-1], str(self.weights))
            self.assertEqual(cmd[4:7], ["-I", "-B", "-u"])
            self.assertTrue(kw["start_new_session"])
            self.homes.append(Path(kw["cwd"]))
            worker = f"EXPECTED_PROMPT = {mlx_runtime.PROMPT!r}\n" + STAND_IN
            child = launch(
                [sys.executable, "-I", "-B", "-u", "-c", worker, self.mode, str(self.weights)],
                **kw,
            )
            self.children.append(child)
            return child

        for item in (
            patch.object(mlx_runtime, "sys", SimpleNamespace(platform="darwin")),
            patch.object(mlx_runtime, "SANDBOX", sys.executable),
            patch.object(local_model, "available_mib", return_value=8192),
            patch.object(local_model, "local", side_effect=AssertionError("Ollama fallback")),
            patch.dict(os.environ, HF_TOKEN="unrelated"),
            patch("subprocess.Popen", side_effect=serve),
        ):
            item.start()
            self.addCleanup(item.stop)
        frames = patch.object(suggestions, "images", return_value=[("lrf", 1.5, b"abc")])
        self.frames = frames.start()
        self.addCleanup(frames.stop)
        self.addCleanup(self.released)

    def released(self):
        for child, home in zip(self.children, self.homes):
            self.assertIsNotNone(child.poll())
            self.assertFalse(home.exists())

    def test_private_preview_inference_and_reuse(self):
        preview = self.invoke(*self.args)
        self.assertFalse(preview["applied"])
        self.assertTrue(preview["runtime_released"])
        self.assertEqual(preview["runtime_version"], "0.8.6")
        self.frames.assert_not_called()
        result = self.invoke(*self.args, "--apply")
        self.assertTrue(result["runtime_released"])
        self.assertEqual(result["proposed"], 1)
        self.assertEqual(result["mlx_peak_bytes"], 25000000)
        self.assertGreater(result["runtime_memory"]["samples"], 0)
        self.assertNotIn(str(self.weights), json.dumps(result))
        (row,) = self.invoke("suggestions", "list")["proposals"]
        self.assertEqual(row["evidence"]["moments"], [{"source": "lrf", "at": 1.5}])
        self.assertEqual(row["evidence"]["digest"], preview["digest"])
        self.assertEqual(row["evidence"]["prompt"], mlx_runtime.PROMPT_VERSION)
        self.assertEqual(row["state"], "pending")
        self.assertEqual(self.invoke("find")["items"][0]["data"]["keywords"], [])
        again = self.invoke(*self.args, "--apply")
        self.assertEqual(again["reused"], 1)
        self.assertNotIn("mlx_peak_bytes", again)
        self.frames.assert_called_once()

    def test_missing_schema_support_refuses_before_sampling(self):
        self.mode = "no-schema"
        report = self.invoke(*self.args, "--apply")
        self.assertIn("schema", report["skipped"])
        self.assertTrue(report["runtime_released"])
        self.frames.assert_not_called()

    def test_wrong_runtime_missing_bundle_and_text_only_fail_before_launch(self):
        with self.assertRaises(ValueError):
            self.invoke(*self.args, "--model", "gemma3:4b")
        with patch.object(mlx_runtime.sys, "platform", "linux"):
            self.assertIn("macOS", self.invoke(*self.args, "--apply")["skipped"])
        self.assertIn(
            "unavailable", self.invoke(*self.args, "--mlx-python", self.home, "--apply")["skipped"]
        )
        cfg = json.loads(self.config.read_text())
        self.config.write_text(json.dumps({**cfg, "vision_config": {}}))
        self.assertIn("vision", self.invoke(*self.args, "--apply")["skipped"])
        self.config.write_text(json.dumps(cfg))
        self.shard.unlink()
        self.assertIn("incomplete", self.invoke(*self.args, "--apply")["skipped"].lower())
        self.shard.symlink_to(self.target)
        self.assertIn("vision", self.invoke(*self.args, "--apply")["skipped"])
        self.assertFalse(self.children)
        self.frames.assert_not_called()

    def test_must_pass_offline_and_memory_checks_before_sampling(self):
        self.mode = "online"
        self.assertIn("Offline", self.invoke(*self.args, "--apply")["skipped"])
        self.mode = "ok"
        limited = self.invoke(*self.args, "--max-mib", 1, "--apply")
        self.assertFalse(limited["fits"])
        self.assertTrue(limited["runtime_released"])
        self.frames.assert_not_called()

    def test_memory_identity_and_invalid_labels_leave_no_completion_marker(self):
        for self.mode in ("memory", "replace", "bad"):
            with self.subTest(mode=self.mode):
                result = self.invoke(*self.args, "--apply")
                self.assertEqual(result["analyzed_clips"], [])
                self.assertTrue(result["runtime_released"])
                self.assertTrue(result.get("skipped") or result["errors"])
                self.assertFalse(self.invoke("suggestions", "list")["proposals"])
        self.mode = "ok"
        self.assertEqual(self.invoke(*self.args, "--apply")["proposed"], 1)

    def test_denied_post_wait_kill_preserves_worker_failure_and_cancellation(self):
        killpg = os.killpg

        def teardown(group, sig):
            if sig == signal.SIGKILL:
                self.assertIsNotNone(self.children[-1].returncode)
                raise PermissionError(errno.EPERM, "private")
            if sig == 0 and self.mode == "ok":
                raise PermissionError(errno.EPERM, "still denied")
            return killpg(group, sig)

        with patch.object(os, "killpg", teardown):
            self.mode = "memory"
            result = self.invoke(*self.args, "--apply")
            self.assertIn("allocation limit", result["skipped"])
            self.assertTrue(result["runtime_released"])
            self.mode = "ok"
            self.frames.side_effect = KeyboardInterrupt
            with self.assertRaises(KeyboardInterrupt):
                self.invoke(*self.args, "--apply")

    def test_denied_live_kill_is_an_error(self):
        # Simulate a timed-out wait. Closing the pipes might still let the worker exit.
        process = SimpleNamespace(pid=12345, returncode=None)
        runtime = mlx_runtime.MLXRuntime(process, 10, None, None, {})
        with (
            patch.object(os, "killpg", side_effect=PermissionError(errno.EPERM, "private")),
            self.assertRaisesRegex(local_model.Unavailable, "MLX process group") as error,
        ):
            runtime.kill_remaining()
        self.assertNotIn("private", str(error.exception))

    def test_release_requires_reaped_leader_and_respects_remaining_deadline(self):
        process = SimpleNamespace(pid=12345, returncode=None)
        with patch.object(os, "killpg", side_effect=ProcessLookupError):
            self.assertFalse(mlx_runtime._released(process, 1))
        process.returncode = 0
        now = 0

        def sleep(delay):
            nonlocal now
            now += delay
            self.assertLessEqual(now, 0.003)

        clock = SimpleNamespace(monotonic=lambda: now, sleep=sleep)
        with patch.object(mlx_runtime, "time", clock), patch.object(os, "killpg"):
            self.assertFalse(mlx_runtime._released(process, 0.003))
            self.assertEqual(now, 0.003)

    def test_deadline_and_cancellation_release_the_worker(self):
        self.mode = "late"
        result = self.invoke(*self.args, "--apply", "--max-seconds", 1)
        self.assertTrue(result["runtime_released"])
        self.assertIn("skipped", result)
        self.assertEqual(result["errors"], [{"error": "Time budget reached"}])
        self.assertEqual(result["unfinished_clips"], [self.uid])
        self.frames.side_effect = KeyboardInterrupt
        with self.assertRaises(KeyboardInterrupt):
            self.invoke(*self.args, "--apply")
        self.assertFalse(self.invoke("suggestions", "list")["proposals"])
