"""Exercise auto routing with synthetic clips and isolated protocol workers."""

import errno
import hashlib
import json
import os
import shutil
import signal
import subprocess
import sys
from contextlib import contextmanager, redirect_stderr
from io import StringIO
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from pyvidsort import local_model, mlx_runtime, routing, suggestions
from pyvidsort.cli import parser, run
from test_mlx_runtime import STAND_IN
from test_web import ReviewFixture

WORKER = (
    STAND_IN.replace(
        'assert request["schema"] == EXPECTED_SCHEMA',
        'assert request["schema"] == EXPECTED_SCHEMA\n'
        '    assert request["image"] in {"YWJj", "YWJk"}\n'
        '    with open(REQUEST_LOG, "a") as log:\n'
        '        print(json.dumps([root, request["prompt"]]), file=log)',
    )
    .replace(' and request["image"]=="YWJj"', "")
    .replace(
        'if mode=="bad":',
        """
    if mode=="confident":
        labels.update(setting=["coast"], shot_type=["wide shot"])
    if mode in {"sparse", "motion"}:
        labels.update(setting=["coast"], actions=["sailing"], shot_type=["wide shot"])
    if mode=="motion":
        labels["subjects"] += ["sky", "water"]
    if mode=="review":
        labels["subjects"]=["ship"]
    if mode=="empty":
        labels["subjects"]=[]
    if mode=="bad":""",
    )
)


class AutoTests(ReviewFixture):
    def invoke(self, *args):
        return run(parser().parse_args([*map(str, args), "--work-dir", str(self.home)]))

    def setUp(self):
        super().setUp()
        self.uid = self.invoke("find")["items"][0]["id"]
        self.invoke("decide", self.uid, "--keep")
        self.fast = self.home.parent / "fast"
        self.fast.mkdir()
        for name in ("tokenizer.json", "tokenizer_config.json", "processor_config.json"):
            (self.fast / name).write_text("{}")
        (self.fast / "config.json").write_text(
            json.dumps(
                {
                    "model_type": "gemma4",
                    "architectures": ["Gemma4ForConditionalGeneration"],
                    "text_config": {"hidden_size": 2560, "num_hidden_layers": 42},
                    "vision_config": {"example": True},
                }
            )
        )
        (self.fast / "model.safetensors").write_bytes(b"synthetic")
        (self.fast / "model.safetensors.index.json").write_text(
            json.dumps(
                {
                    "weight_map": {
                        "vision_tower.layer": "model.safetensors",
                        "language_model.layer": "model.safetensors",
                    },
                }
            )
        )
        self.slow = self.home.parent / "slow"
        shutil.copytree(self.fast, self.slow)
        config = json.loads((self.slow / "config.json").read_text())
        config["text_config"] = {"hidden_size": 5376, "num_hidden_layers": 60}
        (self.slow / "config.json").write_text(json.dumps(config))
        self.args = [
            "suggest-tags",
            "--model",
            routing.AUTO,
            "--clip",
            self.uid,
            "--mlx-python",
            sys.executable,
            "--mlx-model-dir",
            self.fast,
            "--mlx-review-dir",
            self.slow,
        ]
        self.modes = {self.fast: "ok", self.slow: "empty"}
        self.children = []
        self.buffers = []
        self.requests = self.home.parent / "worker-requests.jsonl"
        launch = subprocess.Popen

        def serve(cmd, **kwargs):
            self.assertIn("(deny network*)", cmd[2])
            self.buffers.append(kwargs["env"].get("MLX_MAX_MB_PER_BUFFER"))
            if self.children:
                self.assertIsNotNone(self.children[-1][0].poll())
            weights = Path(cmd[-1])
            self.children.append(
                (
                    launch(
                        [
                            sys.executable,
                            "-I",
                            "-B",
                            "-u",
                            "-c",
                            f"REQUEST_LOG = {str(self.requests)!r}\n" + WORKER,
                            self.modes[weights],
                            str(weights),
                        ],
                        **kwargs,
                    ),
                    Path(kwargs["cwd"]),
                    weights,
                )
            )
            return self.children[-1][0]

        for mock in (
            patch.object(mlx_runtime, "sys", SimpleNamespace(platform="darwin")),
            patch.object(mlx_runtime, "SANDBOX", sys.executable),
            patch.object(local_model, "available_mib", return_value=8192),
            patch.object(local_model, "local", side_effect=AssertionError("Ollama fallback")),
            patch.dict(os.environ, HF_TOKEN="unrelated"),
            patch.object(mlx_runtime.subprocess, "Popen", side_effect=serve),
        ):
            mock.start()
            self.addCleanup(mock.stop)
        frames = patch.object(
            suggestions,
            "images",
            return_value=[
                ("lrf", 1.5, b"abc"),
                ("lrf", 2.5, b"abd"),
            ],
        )
        self.frames = frames.start()
        self.addCleanup(frames.stop)
        self.addCleanup(self.verify_release)

    def verify_release(self):
        for child, work, _ in self.children:
            self.assertIsNotNone(child.poll())
            self.assertFalse(work.exists())

    def proposals(self):
        return self.invoke("suggestions", "list")["proposals"]

    def test_auto_buffer_needs_room_in_both_budgets_and_preserves_reuse(self):
        with (
            patch.dict(os.environ, MLX_MAX_MB_PER_BUFFER="999"),
            patch.object(local_model, "available_mib", return_value=24576),
        ):
            small = self.invoke(*self.args, "--max-mib", 24575, "--preview")
            full = self.invoke(*self.args, "--max-mib", 24576, "--apply")
            warm = self.invoke(*self.args, "--max-mib", 24575, "--apply")
        self.assertEqual(self.buffers, [None, "128", "128", None])
        self.assertEqual(full["metal_buffer_mib"], 128)
        self.assertEqual(full["estimated_mib"], small["estimated_mib"] + 1536)
        self.assertEqual(full["digest"], small["digest"])
        self.assertEqual(warm["reused"], 1)
        for capacity in (None, 24575):
            with patch.object(local_model, "available_mib", return_value=capacity):
                report = self.invoke(*self.args, "--max-mib", 24576, "--preview")
                self.assertIsNone(self.buffers[-1])
                self.assertNotIn("metal_buffer_mib", report)

    def test_larger_review_bundle_keeps_native_buffer_when_headroom_is_tight(self):
        fast = mlx_runtime.Installation(sys.executable, self.fast, (100, {}))
        slow = mlx_runtime.Installation(sys.executable, self.slow, (21505 * local_model.MIB, {}))
        args = parser().parse_args([*map(str, self.args), "--max-mib", "24576", "--preview"])
        with (
            patch.object(mlx_runtime, "prepare", side_effect=[fast, slow]),
            patch.object(local_model, "available_mib", return_value=65536),
        ):
            self.assertEqual(mlx_runtime.prepare_pair(args), (fast, slow))

    def test_swapped_model_paths_are_refused_before_starting_a_worker(self):
        args = self.args.copy()
        args[-1], args[-3] = args[-3], args[-1]
        result = self.invoke(*args, "--apply")
        self.assertIn("gemma4-fast", result["skipped"])
        self.assertEqual(self.children, [])
        self.frames.assert_not_called()

    def test_shared_weight_shards_cannot_count_as_a_second_model(self):
        shard = self.slow / "model.safetensors"
        shard.unlink()
        os.link(self.fast / shard.name, shard)
        result = self.invoke(*self.args, "--apply")
        self.assertIn("shared", result["skipped"])
        self.assertEqual(self.children, [])
        self.frames.assert_not_called()

    def test_preview_and_warm_runs_avoid_the_second_worker(self):
        preview = self.invoke(*self.args)
        self.assertFalse(preview["applied"])
        self.assertEqual(preview["policy"], routing.POLICY)
        self.assertEqual(preview["prompt_version"], "visible-mlx-v3")
        self.assertEqual(set(preview["digests"]), {routing.FAST, routing.SLOW})
        self.frames.assert_not_called()
        self.assertNotIn(self.slow, [root for _, _, root in self.children])
        self.invoke(*self.args, "--apply")
        launched = len(self.children)
        warm = self.invoke(*self.args, "--apply")
        self.assertEqual(warm["reused"], 1)
        self.assertNotIn(self.slow, [root for _, _, root in self.children[launched:]])
        self.frames.assert_called_once()

    def test_explicit_policy_is_only_available_with_auto_model(self):
        for model in (routing.FAST, routing.SLOW, "gemma4:local"):
            with (
                self.subTest(model=model),
                self.assertRaisesRegex(ValueError, "--auto-policy requires"),
            ):
                self.invoke(
                    "suggest-tags", "--model", model, "--auto-policy", routing.LEGACY_POLICY
                )
        self.assertEqual(self.children, [])

    def test_unknown_auto_policy_is_rejected(self):
        errors = StringIO()
        with redirect_stderr(errors), self.assertRaises(SystemExit) as raised:
            self.invoke(*self.args, "--auto-policy", "unknown")
        self.assertEqual(raised.exception.code, 2)
        self.assertIn("invalid choice: 'unknown'", errors.getvalue())

    def test_switching_auto_policy_reanalyzes_and_matching_policy_reuses(self):
        self.modes[self.fast] = "sparse"
        self.modes[self.slow] = "review"
        legacy = [*self.args, "--auto-policy", "clip-disagreement-v1"]
        coverage = [*self.args, "--auto-policy", "clip-coverage-v2"]
        preview = self.invoke(*legacy, "--preview")
        self.assertEqual(preview["policy"], "clip-disagreement-v1")
        self.assertEqual(preview["prompt_version"], "visible-mlx-v2")
        self.assertEqual(
            preview["digest"],
            hashlib.sha256(
                json.dumps(
                    [
                        "clip-disagreement-v1",
                        "visible-mlx-v2",
                        preview["digests"][routing.FAST],
                        preview["digests"][routing.SLOW],
                    ]
                ).encode()
            ).hexdigest(),
        )
        self.frames.assert_not_called()

        old = self.invoke(*legacy, "--apply")
        self.assertEqual(old["digest"], preview["digest"])
        self.assertEqual(old["analyzed_clips"][0]["producer"], routing.FAST)
        self.assertEqual(old["analyzed_clips"][0]["reasons"], [])
        self.assertEqual({row["evidence"]["policy"] for row in self.proposals()}, {old["policy"]})
        self.assertEqual(self.invoke(*legacy, "--apply")["reused"], 1)
        self.assertNotIn(self.slow, [root for _, _, root in self.children])

        report = self.invoke(*coverage, "--apply")
        self.assertEqual(report["reused"], 0)
        self.assertEqual(report["policy"], "clip-coverage-v2")
        self.assertNotEqual(report["digest"], old["digest"])
        self.assertEqual(report["digests"], old["digests"])
        self.assertEqual(report["analyzed_clips"][0]["reasons"], ["sparse_context"])
        self.assertEqual(report["analyzed_clips"][0]["producer"], routing.SLOW)
        self.assertEqual([row["label"] for row in self.proposals()], ["ship"])
        self.assertEqual(self.proposals()[0]["evidence"]["policy"], "clip-coverage-v2")
        explicit = self.invoke(*coverage, "--apply")
        self.assertEqual(explicit["reused"], 1)
        self.assertEqual(explicit["digest"], report["digest"])

        switched_back = self.invoke(*legacy, "--apply")
        self.assertEqual(switched_back["reused"], 0)
        self.assertEqual(switched_back["digest"], old["digest"])
        self.assertEqual(switched_back["analyzed_clips"][0]["producer"], routing.FAST)
        self.assertEqual(self.invoke(*legacy, "--apply")["reused"], 1)
        self.assertEqual(self.frames.call_count, 3)

    def test_policy_switch_binds_the_prompt_in_both_workers_and_reuse(self):
        self.modes[self.fast] = "sparse"
        self.modes[self.slow] = "review"
        coverage = [*self.args, "--auto-policy", "clip-coverage-v2"]
        evidence = [*self.args, "--auto-policy", "clip-evidence-v3"]
        terrain = [*self.args, "--auto-policy", "clip-terrain-v4"]
        for args, version, prompt_name in (
            (coverage, "visible-mlx-v2", "PROMPT"),
            (evidence, "visible-mlx-v3", "EVIDENCE_PROMPT"),
            (terrain, "visible-mlx-v4", "TERRAIN_PROMPT"),
            (evidence, "visible-mlx-v3", "EVIDENCE_PROMPT"),
            (coverage, "visible-mlx-v2", "PROMPT"),
        ):
            with self.subTest(policy=args[-1]):
                self.requests.unlink(missing_ok=True)
                launched = len(self.children)
                preview = self.invoke(*args, "--preview")
                self.assertEqual(preview["policy"], args[-1])
                self.assertEqual(preview["prompt_version"], version)
                self.assertEqual([root for _, _, root in self.children[launched:]], [self.fast])
                self.assertFalse(self.requests.exists())
                report = self.invoke(*args, "--apply")
                self.assertEqual(report["prompt_version"], version)
                self.assertEqual(report["digest"], preview["digest"])
                self.assertEqual(report["reused"], 0)
                self.assertEqual(report["analyzed_clips"][0]["producer"], routing.SLOW)
                (row,) = self.proposals()
                self.assertEqual(row["label"], "ship")
                proposal = row["evidence"]
                self.assertEqual(proposal["prompt"], version)
                self.assertEqual(proposal["policy"], args[-1])
                self.assertEqual(
                    report["digest"],
                    hashlib.sha256(
                        json.dumps(
                            [
                                args[-1],
                                version,
                                report["digests"][routing.FAST],
                                report["digests"][routing.SLOW],
                            ]
                        ).encode()
                    ).hexdigest(),
                )
                prompt = getattr(mlx_runtime, prompt_name)
                self.assertEqual(
                    [json.loads(line) for line in self.requests.read_text().splitlines()],
                    [[str(self.fast), prompt]] * 2 + [[str(self.slow), prompt]] * 2,
                )
                self.requests.unlink()
                launched = len(self.children)
                warm = self.invoke(*args, "--apply")
                self.assertEqual(warm["reused"], 1)
                self.assertEqual(warm["prompt_version"], version)
                self.assertEqual([root for _, _, root in self.children[launched:]], [self.fast])
                self.assertFalse(self.requests.exists())

    def test_policies_report_their_prompts_without_selected_clips(self):
        for policy, version in (
            ("clip-evidence-v3", "visible-mlx-v3"),
            ("clip-terrain-v4", "visible-mlx-v4"),
        ):
            with (
                self.subTest(policy=policy),
                patch.object(suggestions, "candidates", return_value=[]),
            ):
                report = self.invoke(*self.args, "--auto-policy", policy, "--preview")
                self.assertEqual(report["selected"], 0)
                self.assertEqual(report["policy"], policy)
                self.assertEqual(report["prompt_version"], version)
        self.assertEqual(routing.TERRAIN_POLICY, "clip-terrain-v4")
        self.assertEqual(self.children, [])
        self.frames.assert_not_called()

    def test_handoff_waits_for_group_exit_after_denied_cleanup_and_probe(self):
        killpg = os.killpg
        checks = []

        def teardown(group, sig):
            fast = self.children[0][0]
            if group == fast.pid and sig in (signal.SIGKILL, 0):
                self.assertIsNotNone(fast.returncode)
                self.assertEqual(len(self.children), 1)
                checks.append(sig)
                if sig == signal.SIGKILL or checks.count(0) == 1:
                    raise PermissionError(errno.EPERM, "private")
                if checks.count(0) == 2:
                    return  # A descendant may still be exiting.
                raise ProcessLookupError(errno.ESRCH, "gone")
            return killpg(group, sig)

        self.modes[self.slow] = "review"
        with patch.object(os, "killpg", teardown):
            report = self.invoke(*self.args, "--apply")
        self.assertNotIn("skipped", report)
        self.assertEqual(checks, [signal.SIGKILL, 0, 0, 0])
        self.assertTrue(report["runtime_released"])
        self.assertEqual([root for _, _, root in self.children], [self.fast, self.slow])
        self.assertEqual(report["analyzed_clips"][0]["producer"], routing.SLOW)

    def test_unverified_group_blocks_review_and_leaves_no_completion(self):
        killpg = os.killpg
        for denied in (True, False):
            probes = []

            def teardown(group, sig, denied=denied, probes=probes):
                if sig:
                    return killpg(group, sig)
                probes.append(group)
                if denied:
                    raise PermissionError(errno.EPERM, "private")
                return  # Still present.

            with self.subTest(denied=denied), patch.object(os, "killpg", teardown):
                report = self.invoke(*self.args, "--apply")
                self.assertIn("MLX process group shutdown", report["skipped"])
                self.assertNotIn("private", report["skipped"])
                self.assertFalse(report["runtime_released"])
                self.assertGreater(len(probes), 1)
                self.assertEqual(set(report["stages"]), {routing.FAST})
                self.assertEqual(report["analyzed_clips"], [])
                self.assertEqual(self.proposals(), [])
        self.assertEqual(self.invoke(*self.args, "--apply")["analyzed"], 1)

    def test_motion_scale_handoff_uses_review_worker_evidence(self):
        self.modes[self.fast] = "motion"
        self.modes[self.slow] = "review"
        report = self.invoke(*self.args, "--apply")
        self.assertTrue(report["runtime_released"])
        self.assertEqual(report["escalated"], 1)
        self.assertEqual(report["analyzed_clips"][0]["reasons"], ["motion_scale_only"])
        self.assertEqual(report["analyzed_clips"][0]["producer"], routing.SLOW)
        self.assertEqual([root for _, _, root in self.children], [self.fast, self.slow])
        (row,) = self.proposals()
        self.assertEqual(row["label"], "ship")
        self.assertEqual(row["evidence"]["digest"], report["digests"][routing.SLOW])
        self.assertEqual(
            row["evidence"]["moments"],
            [{"source": "lrf", "at": 1.5}, {"source": "lrf", "at": 2.5}],
        )
        self.frames.assert_called_once()

    def test_empty_second_stage_replaces_existing_pending_proposals(self):
        self.invoke(
            "suggest-tags",
            "--model",
            routing.FAST,
            "--clip",
            self.uid,
            "--mlx-python",
            sys.executable,
            "--mlx-model-dir",
            self.fast,
            "--apply",
        )
        self.assertEqual([row["label"] for row in self.proposals()], ["boat"])
        report = self.invoke(*self.args, "--apply")
        self.assertTrue(report["runtime_released"])
        self.assertEqual(report["escalated"], 1)
        self.assertEqual(report["stages"][routing.FAST]["clips"], 1)
        self.assertEqual(report["stages"][routing.SLOW]["clips"], 1)
        self.assertEqual(
            report["analyzed_clips"],
            [
                {
                    "id": self.uid,
                    "proposal_ids": [],
                    "producer": routing.SLOW,
                    "reasons": ["missing_category"],
                }
            ],
        )
        self.assertEqual(self.proposals(), [])
        self.assertEqual(self.frames.call_count, 2)

    def test_failed_second_stage_leaves_previous_pending_and_can_retry(self):
        single = self.args[:-2]
        single = [routing.FAST if arg == routing.AUTO else arg for arg in single]
        self.invoke(*single, "--apply")
        previous = self.proposals()
        self.modes[self.slow] = "memory"
        failed = self.invoke(*self.args, "--apply")
        self.assertIn("allocation limit", failed["skipped"])
        self.assertEqual(failed["analyzed_clips"], [])
        self.assertTrue(failed["runtime_released"])
        self.assertEqual(self.proposals(), previous)
        self.modes[self.slow] = "ok"
        report = self.invoke(*self.args, "--apply")
        (row,) = self.proposals()
        self.assertEqual(report["reused"], 0)
        self.assertEqual(row["evidence"]["model"], routing.SLOW)
        self.assertEqual(row["evidence"]["digest"], report["digests"][routing.SLOW])
        self.assertEqual(row["evidence"]["policy"], routing.POLICY)
        self.assertEqual(
            row["evidence"]["moments"],
            [
                {"source": "lrf", "at": 1.5},
                {"source": "lrf", "at": 2.5},
            ],
        )

    def test_confident_only_reports_fast_evidence_without_launching_review(self):
        self.modes[self.fast] = "confident"
        result = self.invoke(*self.args, "--apply")
        self.assertEqual([root for _, _, root in self.children], [self.fast])
        self.assertEqual(result["escalated"], 0)
        self.assertEqual(result["stages"][routing.FAST]["clips"], 1)
        self.assertEqual(result["analyzed_clips"][0]["producer"], routing.FAST)
        self.assertEqual(result["analyzed_clips"][0]["reasons"], [])
        self.assertEqual({r["evidence"]["model"] for r in self.proposals()}, {routing.FAST})

    def test_standalone_run_invalidates_auto_completion(self):
        self.invoke(*self.args, "--apply")
        standalone = [routing.FAST if arg == routing.AUTO else arg for arg in self.args[:-2]]
        self.assertEqual(self.invoke(*standalone, "--apply")["proposed"], 1)
        self.assertEqual(len(self.proposals()), 1)
        rerun = self.invoke(*self.args, "--apply")
        self.assertEqual(rerun["reused"], 0)
        self.assertEqual(self.proposals(), [])

    def test_undo_restoring_old_pending_evidence_invalidates_auto_completion(self):
        standalone = [routing.FAST if arg == routing.AUTO else arg for arg in self.args[:-2]]
        self.invoke(*standalone, "--apply")
        (row,) = self.proposals()
        dismissed = self.invoke("suggestions", "dismiss", row["id"], "--apply")
        self.invoke(*self.args, "--apply")
        self.assertEqual(self.proposals(), [])
        self.assertEqual(self.invoke(*self.args, "--apply")["reused"], 1)
        self.invoke("suggestions", "undo", dismissed["batch"], "--apply")
        self.assertEqual(len(self.proposals()), 1)
        result = self.invoke(*self.args, "--apply")
        self.assertEqual(result["reused"], 0)
        self.assertEqual(self.proposals(), [])

    def test_changed_unused_model_stops_before_first_picture_is_sent(self):
        def change_model(*args):
            (self.slow / "model.safetensors").write_bytes(b"changed model")
            return self.frames.return_value

        self.frames.side_effect = change_model
        result = self.invoke(*self.args, "--apply")
        self.assertIn("changed", result["skipped"])
        self.assertNotIn("mlx_peak_bytes", result)
        self.assertTrue(result["runtime_released"])
        self.assertEqual(self.proposals(), [])

    def test_changed_sources_during_sparse_handoff_leave_no_completion(self):
        self.modes[self.fast] = "sparse"

        def change_source():
            self.proxy.write_bytes(b"changed preview")

        # Modify the source as soon as the fast worker closes, before replay.
        local = mlx_runtime.local

        @contextmanager
        def handoff(home, deadline, args, report, *, installation):
            with local(home, deadline, args, report, installation=installation) as runtime:
                yield runtime
            if installation.root == self.fast:
                change_source()

        with patch.object(mlx_runtime, "local", handoff):
            result = self.invoke(*self.args, "--apply")
        self.assertEqual(result["escalated"], 1)
        self.assertEqual(result["analyzed_clips"], [])
        self.assertEqual(len(result["errors"]), 1)
        self.assertIn("paired LRF changed", result["errors"][0]["error"])
        self.assertEqual(self.proposals(), [])

    def test_undo_of_superseded_auto_evidence_invalidates_same_input_signature(self):
        self.modes[self.fast] = "confident"
        first = self.invoke(*self.args, "--apply")
        boat = next(row for row in self.proposals() if row["label"] == "boat")
        dismissed = self.invoke("suggestions", "dismiss", boat["id"], "--apply")

        standalone = [routing.FAST if arg == routing.AUTO else arg for arg in self.args[:-2]]
        self.invoke(*standalone, "--apply")
        self.modes[self.fast] = "ok"
        second = self.invoke(*self.args, "--apply")
        self.assertEqual(second["digest"], first["digest"])
        self.assertEqual(second["analyzed_clips"][0]["producer"], routing.SLOW)
        self.assertEqual(self.proposals(), [])

        self.invoke("suggestions", "undo", dismissed["batch"], "--apply")
        self.assertEqual([row["label"] for row in self.proposals()], ["boat"])
        refreshed = self.invoke(*self.args, "--apply")
        self.assertEqual(refreshed["reused"], 0)
        self.assertEqual(self.proposals(), [])

    def test_undo_of_current_auto_evidence_keeps_completion_reusable(self):
        self.modes[self.fast] = "confident"
        self.invoke(*self.args, "--apply")
        boat = next(row for row in self.proposals() if row["label"] == "boat")
        dismissed = self.invoke("suggestions", "dismiss", boat["id"], "--apply")
        self.invoke("suggestions", "undo", dismissed["batch"], "--apply")
        self.assertEqual(self.invoke(*self.args, "--apply")["reused"], 1)
        self.frames.assert_called_once()

    def test_replay_does_not_leave_named_jpegs_during_worker_handoff(self):
        local = mlx_runtime.local
        checks = []
        initial = set(self.home.rglob("*"))

        @contextmanager
        def handoff(home, deadline, args, report, *, installation):
            with local(home, deadline, args, report, installation=installation) as runtime:
                yield runtime
            if installation.root == self.fast:
                checks.append(set(home.rglob("*")) - initial)

        with patch.object(mlx_runtime, "local", handoff):
            result = self.invoke(*self.args, "--apply")
        self.assertEqual(result["analyzed"], 1)
        self.assertEqual(checks, [set()])

    def test_changed_replay_bytes_are_rejected_before_second_worker_receives_an_image(self):
        scratch_files = []
        temporary_file = suggestions.tempfile.TemporaryFile
        local = mlx_runtime.local

        def capture(*args, **kwargs):
            scratch = temporary_file(*args, **kwargs)
            scratch_files.append(scratch)
            return scratch

        @contextmanager
        def handoff(home, deadline, args, report, *, installation):
            with local(home, deadline, args, report, installation=installation) as runtime:
                yield runtime
            if installation.root == self.fast:
                (scratch,) = scratch_files
                scratch.seek(0)
                scratch.write(b"abd")

        with (
            patch.object(mlx_runtime, "local", handoff),
            patch.object(suggestions.tempfile, "TemporaryFile", side_effect=capture),
        ):
            result = self.invoke(*self.args, "--apply")
        self.assertTrue(result["errors"])
        self.assertIn("staged picture changed", result["errors"][0]["error"])
        self.assertEqual(result["analyzed_clips"], [])
        self.assertNotIn("mlx_peak_bytes", result["stages"][routing.SLOW])
        self.assertEqual(self.proposals(), [])
        self.assertTrue(scratch_files[0].closed)
