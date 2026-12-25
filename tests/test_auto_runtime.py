"""Exercise auto routing with synthetic clips and isolated protocol workers."""

import errno
import hashlib
import json
import os
import shutil
import signal
import sqlite3
import subprocess
import sys
from contextlib import closing, contextmanager, redirect_stderr, redirect_stdout
from io import StringIO
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from pyvidsort import catalog, flush, library, local_model, mlx_runtime, routing, suggestions
from pyvidsort.cli import main, parser, run
from pyvidsort.resources import BYTES_REACHED, TIME_REACHED
from tests.test_mlx_runtime import STAND_IN
from tests.test_web import ReviewFixture

WORKER = "import base64\n" + (
    STAND_IN.replace(
        'assert request["schema"] == EXPECTED_SCHEMA',
        'assert request["schema"] == EXPECTED_SCHEMA\n'
        '    image = base64.b64decode(request["image"]).decode("ascii")\n'
        '    assert image in {"abc", "abd", "abe"}\n'
        '    with open(REQUEST_LOG, "a") as log:\n'
        '        print(json.dumps([root, request["prompt"], image]), file=log)',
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
    if RESPONSES:
        labels = RESPONSES[request["prompt"], image]
        if labels is not None:
            labels = dict.fromkeys(EXPECTED_SCHEMA["required"], []) | labels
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
        self.combined = [*self.args, "--auto-policy", "clip-combined-v5"]
        self.modes = {self.fast: "ok", self.slow: "empty"}
        self.responses = {}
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
                            f"REQUEST_LOG = {str(self.requests)!r}\n"
                            f"RESPONSES = {self.responses.get(weights)!r}\n" + WORKER,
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

    def two_clips(self):
        with self.db:
            self.db.execute("UPDATE clips SET protections='[]'")
        clips = [item["id"] for item in self.invoke("find")["items"]]
        for uid in clips:
            self.invoke("decide", uid, "--keep")
        return clips

    def commands(self):
        """Return the arguments of a job with one model and of a job with both models."""
        both = [arg for arg in self.args if arg not in ("--clip", self.uid)]
        return [routing.FAST if arg == routing.AUTO else arg for arg in both[:-2]], both

    def report(self, *args):
        """Run a command as in the terminal. Return its exit status and its report."""
        with redirect_stdout(StringIO()) as out:
            code = main([str(arg) for arg in (*args, "--json", "--work-dir", self.home)])
        return code, json.loads(out.getvalue())

    def check_repeat(self, args, clips, finished):
        """A repeated job reuses the finished clips and asks only for the others."""
        code, again = self.report(*args, "--apply")
        self.assertEqual((code, again["errors"]), (0, []))
        self.assertEqual(again["reused_clips"], finished)
        self.assertEqual({c["id"] for c in again["analyzed_clips"]}, set(clips) - set(finished))
        self.assertEqual(again["unfinished_clips"], [])

    def restore(self, rows):
        marks = ",".join("?" * len(rows[0]))
        with self.db:
            self.db.executemany(f"INSERT OR REPLACE INTO clips VALUES ({marks})", rows)

    def request_log(self):
        return [json.loads(line) for line in self.requests.read_text().splitlines()]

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
                self.assertNotIn("terrain_frames", report)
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
                    self.request_log(),
                    [
                        [str(root), prompt, frame]
                        for root in (self.fast, self.slow)
                        for frame in ("abc", "abd")
                    ],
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
            ("clip-combined-v5", "visible-mlx-v3+v4"),
        ):
            with (
                self.subTest(policy=policy),
                patch.object(suggestions, "candidates", return_value=[]),
            ):
                report = self.invoke(*self.args, "--auto-policy", policy, "--preview")
                self.assertEqual(report["selected"], 0)
                self.assertEqual(report["policy"], policy)
                self.assertEqual(report["prompt_version"], version)
                if policy == "clip-combined-v5":
                    self.assertEqual(report["terrain_frames"], 0)
                else:
                    self.assertNotIn("terrain_frames", report)
        self.assertEqual(routing.TERRAIN_POLICY, "clip-terrain-v4")
        self.assertEqual(self.children, [])
        self.frames.assert_not_called()

    def test_combined_fast_producer_preserves_labels_and_attributes_each_moment(self):
        v3, v4 = mlx_runtime.EVIDENCE_PROMPT, mlx_runtime.TERRAIN_PROMPT
        common = {
            "setting": ["coast"],
            "actions": ["standing"],
            "shot_type": ["wide shot", "landscape"],
        }
        self.responses[self.fast] = {
            (v3, "abc"): {**common, "subjects": ["boat", "sky", "water"]},
            (v3, "abd"): {**common, "subjects": ["boat", "sky", "car"]},
            (v4, "abc"): {
                "subjects": ["water", "trail", "road"],
                "shot_type": ["landscape", "point of view"],
                "setting": ["countryside"],
                "actions": ["walking"],
            },
            (v4, "abd"): {"subjects": ["water", "trail", "boat"]},
        }
        baseline = self.invoke(*self.args, "--apply")
        old_rows = {row["label"]: row for row in self.proposals()}
        self.requests.unlink()

        preview = self.invoke(*self.combined, "--preview")
        self.assertEqual(preview["terrain_frames"], 0)
        self.assertFalse(self.requests.exists())
        report = self.invoke(*self.combined, "--apply")
        self.assertEqual(report["prompt_version"], "visible-mlx-v3+v4")
        self.assertEqual(report["digest"], preview["digest"])
        self.assertNotEqual(report["digest"], baseline["digest"])
        self.assertEqual(report["digests"], baseline["digests"])
        self.assertEqual(report["analyzed_clips"][0]["producer"], routing.FAST)
        self.assertEqual(report["analyzed_clips"][0]["reasons"], [])
        self.assertEqual(report["terrain_frames"], 2)
        self.assertEqual(
            self.request_log(),
            [[str(self.fast), p, image] for p in (v3, v4) for image in ("abc", "abd")],
        )
        self.assertEqual({root for _, _, root in self.children}, {self.fast})

        rows = {row["label"]: row for row in self.proposals()}
        self.assertEqual(
            {word: row["category"] for word, row in rows.items()},
            {word: row["category"] for word, row in old_rows.items()} | {"trail": "subjects"},
        )
        expected_moments = {
            word: [{**m, "prompt": "visible-mlx-v3"} for m in row["evidence"]["moments"]]
            for word, row in old_rows.items()
        }
        expected_moments["landscape"] = [
            {"source": "lrf", "at": 1.5, "prompt": "visible-mlx-v3+v4"}
        ]
        expected_moments["water"].append({"source": "lrf", "at": 2.5, "prompt": "visible-mlx-v4"})
        expected_moments["trail"] = [
            {"source": "lrf", "at": at, "prompt": "visible-mlx-v4"} for at in (1.5, 2.5)
        ]
        for word, row in rows.items():
            with self.subTest(label=word):
                evidence = row["evidence"]
                self.assertEqual(row["state"], "pending")
                self.assertEqual(evidence["policy"], "clip-combined-v5")
                self.assertEqual(evidence["prompt"], "visible-mlx-v3+v4")
                self.assertEqual(evidence["model"], routing.FAST)
                self.assertEqual(evidence["digest"], report["digests"][routing.FAST])
                self.assertEqual(evidence["moments"], expected_moments[word])
        self.assertEqual(self.invoke("find")["items"][0]["data"]["keywords"], [])

        self.requests.unlink()
        warm = self.invoke(*self.combined, "--apply")
        self.assertEqual(warm["reused"], 1)
        self.assertEqual(warm["terrain_frames"], 0)
        self.assertFalse(self.requests.exists())
        self.assertEqual(self.frames.call_count, 2)

    def test_combined_slow_producer_restores_v3_before_each_clip(self):
        second = self.root / "take.mp4"
        second.write_bytes(b"synthetic second clip")
        with self.db:
            self.db.execute(
                """INSERT INTO clips
                (root,path,generation,size,stamp,protections,companions,metadata,lrf)
                SELECT root,?,generation,?,?,protections,companions,metadata,lrf
                FROM clips WHERE path=?""",
                (
                    second.name,
                    second.stat().st_size,
                    catalog.stamp(second.stat()),
                    self.target.name,
                ),
            )
        second_uid = next(i["id"] for i in self.invoke("find")["items"] if i["path"] == second.name)
        self.invoke("decide", second_uid, "--keep")

        v3, v4 = mlx_runtime.EVIDENCE_PROMPT, mlx_runtime.TERRAIN_PROMPT
        self.responses[self.fast] = {
            (v3, "abc"): {"subjects": ["car"], "setting": ["coast"], "shot_type": ["wide shot"]},
            (v3, "abd"): {"subjects": ["car"]},
            (v3, "abe"): {"subjects": ["car"]},
        }
        self.responses[self.slow] = {
            (v3, "abc"): {"subjects": ["boat", "trail"], "shot_type": ["landscape"]},
            (v3, "abd"): {"subjects": ["boat"], "setting": ["coast"]},
            (v3, "abe"): {
                "subjects": ["boat"],
                "setting": ["outdoors"],
                "shot_type": ["wide shot"],
            },
            (v4, "abc"): {"subjects": ["trail"]},
            (v4, "abd"): {"subjects": ["water"], "shot_type": ["landscape"]},
        }
        self.frames.return_value = [*self.frames.return_value, ("lrf", 3.5, b"abe")]
        result = self.invoke(*self.combined, "--clip", second_uid, "--frames", 3, "--apply")
        self.assertEqual(result["analyzed"], 2)
        self.assertEqual(result["escalated"], 2)
        self.assertEqual(result["terrain_frames"], 4)
        for clip in result["analyzed_clips"]:
            self.assertEqual(clip["producer"], routing.SLOW)
            self.assertEqual(clip["reasons"], ["missing_category", "shot_type", "low_overlap"])
        slow_v3 = [[str(self.slow), v3, image] for image in ("abc", "abd", "abe")]
        slow_v4 = [[str(self.slow), v4, image] for image in ("abc", "abd")]
        self.assertEqual(
            self.request_log(),
            [[str(self.fast), v3, image] for image in ("abc", "abd", "abe")] * 2
            + (slow_v3 + slow_v4) * 2,
        )
        self.assertEqual(self.frames.call_count, 2)
        proposals = self.proposals()
        for uid in (self.uid, second_uid):
            with self.subTest(clip=uid):
                rows = {row["label"]: row["evidence"] for row in proposals if row["clip"] == uid}
                self.assertEqual(
                    set(rows), {"boat", "coast", "outdoors", "wide shot", "trail", "water"}
                )
                self.assertEqual({e["model"] for e in rows.values()}, {routing.SLOW})
                for word, at, prompt in (
                    ("trail", 1.5, "visible-mlx-v3"),
                    ("water", 2.5, "visible-mlx-v4"),
                    ("coast", 2.5, "visible-mlx-v3"),
                    ("outdoors", 3.5, "visible-mlx-v3"),
                    ("wide shot", 3.5, "visible-mlx-v3"),
                ):
                    self.assertEqual(
                        rows[word]["moments"],
                        [
                            {"source": "lrf", "at": at, "prompt": prompt},
                        ],
                    )
                self.assertEqual(
                    rows["boat"]["moments"],
                    [
                        {"source": "lrf", "at": at, "prompt": "visible-mlx-v3"}
                        for at in (1.5, 2.5, 3.5)
                    ],
                )

    def test_combined_no_trigger_reports_zero_terrain_checks(self):
        v3 = mlx_runtime.EVIDENCE_PROMPT
        outdoors = {"subjects": ["boat"], "setting": ["outdoors"], "shot_type": ["wide shot"]}
        for model in (self.fast, self.slow):
            self.responses[model] = {(v3, image): outdoors for image in ("abc", "abd")}
        report = self.invoke(*self.combined, "--apply")
        self.assertEqual(report["analyzed"], 1)
        self.assertEqual(report["terrain_frames"], 0)
        self.assertEqual(report["analyzed_clips"][0]["reasons"], ["sparse_context"])
        self.assertEqual(
            self.request_log(),
            [[str(root), v3, image] for root in (self.fast, self.slow) for image in ("abc", "abd")],
        )
        self.assertEqual({r["label"] for r in self.proposals()}, {"boat", "outdoors", "wide shot"})

    def test_failed_combined_terrain_pass_preserves_prior_proposals_and_can_retry(self):
        self.modes[self.fast] = "confident"
        self.invoke(*self.args, "--apply")
        previous = self.proposals()
        self.assertTrue(previous)
        self.requests.unlink()
        v3, v4 = mlx_runtime.EVIDENCE_PROMPT, mlx_runtime.TERRAIN_PROMPT
        coast = {"subjects": ["boat"], "setting": ["coast"], "shot_type": ["wide shot"]}
        self.responses[self.fast] = {
            (v3, "abc"): coast,
            (v3, "abd"): coast,
            (v4, "abc"): {"subjects": ["water"]},
            (v4, "abd"): None,
        }
        failed = self.invoke(*self.combined, "--apply")
        self.assertEqual(failed["analyzed_clips"], [])
        self.assertEqual(failed["proposed"], 0)
        self.assertEqual(len(failed["errors"]), 1)
        self.assertEqual(failed["errors"][0]["clip"], self.uid)
        self.assertEqual(self.proposals(), previous)
        self.assertEqual(
            self.request_log(),
            [[str(self.fast), p, image] for p in (v3, v4) for image in ("abc", "abd")],
        )

        self.responses[self.fast][v4, "abd"] = {"subjects": ["trail"]}
        retried = self.invoke(*self.combined, "--apply")
        self.assertEqual(retried["reused"], 0)
        self.assertEqual(retried["analyzed"], 1)
        self.assertEqual(retried["terrain_frames"], 2)
        self.assertEqual(
            {row["label"] for row in self.proposals()},
            {
                "boat",
                "coast",
                "wide shot",
                "water",
                "trail",
            },
        )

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

    def test_budget_stop_has_the_same_report_and_exit_code_in_both_modes(self):
        first, second = clips = self.two_clips()
        frames = self.frames.return_value

        def read(index, item, proxy, count, budget, report):
            if item["id"] == second and limit == TIME_REACHED:
                budget.start -= 1000
            budget.check(10)
            return frames

        single, both = self.commands()
        # With the mode "ok" the first clip waits for the second model when the job stops.
        for args, mode, finished in (
            (single, "ok", [first]),
            (both, "confident", [first]),
            (both, "ok", []),
        ):
            self.modes[self.fast] = mode
            for limit in (BYTES_REACHED, TIME_REACHED):
                with (
                    self.subTest(model=args[2], mode=mode, limit=limit),
                    patch.object(suggestions, "images", side_effect=read),
                ):
                    self.invoke("suggestions", "clear", "--volume", "Test", "--apply")
                    budget = ["--max-bytes", "15"] if limit == BYTES_REACHED else []
                    code, report = self.report(*args, "--apply", *budget)
                    self.assertEqual((code, report["status"]), (1, "partial"))
                    self.assertEqual(report["skipped"], limit)
                    self.assertEqual(report["errors"], [{"error": limit}])
                    self.assertEqual([c["id"] for c in report["analyzed_clips"]], finished)
                    left = [uid for uid in clips if uid not in finished]
                    self.assertEqual(report["unfinished_clips"], left)
                    self.assertTrue(report["runtime_released"])
                    self.assertGreaterEqual(report["metrics"]["charged_bytes"], 10)
                    self.assertEqual({p["clip"] for p in self.proposals()}, set(finished))
            limit = None
            with patch.object(suggestions, "images", side_effect=read):
                again = self.invoke(*args, "--apply")
            self.assertEqual(again["reused"], len(finished))
            self.assertEqual({c["id"] for c in again["analyzed_clips"]}, set(clips) - set(finished))
            self.assertEqual(again["unfinished_clips"], [])

    def test_stop_with_unfinished_clips_ends_with_status_1_in_both_modes(self):
        first, second = clips = self.two_clips()
        frames = self.frames.return_value
        shard = self.fast / "model.safetensors"
        used = [1]

        def end():
            self.children[-1][0].kill()
            self.children[-1][0].wait()

        stops = (
            ("changed", lambda: shard.write_bytes(b"another model"), "changed during tagging"),
            ("removed", shard.unlink, "Incomplete or unsupported"),
            ("memory", lambda: used.append(1 << 50), "memory limit (--max-mib)"),
            ("ended", end, "Local runtime exited."),
        )

        def read(index, item, *args):
            if item["id"] == second and stop:
                stop()
            return frames

        single, both = self.commands()
        # With the mode "ok" the first clip waits for the second model when the job stops.
        for args, mode, finished in (
            (single, "ok", [first]),
            (both, "confident", [first]),
            (both, "ok", []),
        ):
            self.modes[self.fast] = mode
            for name, action, reason in stops:
                shard.write_bytes(b"synthetic")
                stop = action
                with (
                    self.subTest(model=args[2], mode=mode, stop=name),
                    patch.object(suggestions, "images", side_effect=read),
                    patch.object(local_model, "group_rss", side_effect=lambda pid: used[-1]),
                ):
                    self.invoke("suggestions", "clear", "--volume", "Test", "--apply")
                    code, report = self.report(*args, "--apply")
                    self.assertEqual((code, report["status"]), (1, "partial"))
                    self.assertIn(reason, report["skipped"])
                    self.assertEqual(report["errors"], [{"error": report["skipped"]}])
                    self.assertEqual([c["id"] for c in report["analyzed_clips"]], finished)
                    left = [uid for uid in clips if uid not in finished]
                    self.assertEqual(report["unfinished_clips"], left)
                    self.assertTrue(report["runtime_released"])
                    self.assertEqual({p["clip"] for p in self.proposals()}, set(finished))
                    stop = None
                    used[:] = [1]
                    if name in ("memory", "ended"):
                        self.check_repeat(args, clips, finished)

    def test_failed_second_model_leaves_a_partial_job(self):
        clips = self.two_clips()
        _, both = self.commands()
        for mode, reason in (("online", "startup"), ("memory", "allocation limit")):
            with self.subTest(mode=mode):
                self.modes[self.slow] = mode
                code, report = self.report(*both, "--apply")
                self.assertEqual(code, 1)
                self.assertIn(reason, report["skipped"])
                self.assertEqual(report["errors"], [{"error": report["skipped"]}])
                self.assertEqual((report["escalated"], report["analyzed"]), (2, 0))
                self.assertEqual(report["unfinished_clips"], clips)

    def test_text_report_of_a_stopped_job_names_the_reason_and_the_clips(self):
        clips = self.two_clips()
        self.modes[self.fast] = "memory"
        for args in self.commands():
            with (
                self.subTest(model=args[2]),
                redirect_stdout(StringIO()) as out,
                redirect_stderr(StringIO()) as errors,
            ):
                code = main([str(arg) for arg in (*args, "--apply", "--work-dir", self.home)])
            report = json.loads(out.getvalue())
            self.assertEqual((code, report["unfinished_clips"]), (1, clips))
            self.assertIn("allocation limit", report["skipped"])
            self.assertEqual(errors.getvalue().count(report["skipped"]), 1)

    def test_memory_stop_before_the_first_clip_is_a_stop(self):
        clips = self.two_clips()
        for args in self.commands():
            with (
                self.subTest(model=args[2]),
                patch.object(local_model, "group_rss", return_value=1 << 50),
            ):
                code, report = self.report(*args, "--apply")
                self.assertTrue(report["fits"])
                self.assertEqual((code, report["unfinished_clips"]), (1, clips))
                self.assertEqual(report["errors"], [{"error": report["skipped"]}])
                code, preview = self.report(*args, "--preview")
                self.assertEqual((code, preview["errors"]), (1, []))
                self.assertIn("memory limit", preview["skipped"])
                self.assertEqual(preview["warnings"], [preview["skipped"]])
        self.frames.assert_not_called()

    def test_job_that_never_started_ends_with_status_1_and_the_reason(self):
        clips = self.two_clips()
        for args in self.commands():
            for options, reason, fits in (
                (["--max-mib", 1], "admission limit", False),
                (["--mlx-python", self.home], "unavailable", None),
            ):
                for action in ("--preview", "--apply"):
                    with self.subTest(model=args[2], options=options[0], action=action):
                        code, report = self.report(*args, *options, action)
                        self.assertEqual((code, report["status"]), (1, "partial"))
                        self.assertIn(reason, report["skipped"])
                        self.assertEqual(report["warnings"], [report["skipped"]])
                        self.assertEqual((report["errors"], report["applied"]), ([], False))
                        self.assertEqual(report.get("fits"), fits)
                        left = clips if action == "--apply" else None
                        self.assertEqual(report.get("unfinished_clips"), left)
        self.frames.assert_not_called()

    def test_unverified_shutdown_is_a_stop_only_with_unfinished_clips(self):
        clips = self.two_clips()
        single, both = self.commands()
        # A clip over the limit belongs to the next job.
        for args, mode, status, left in (
            (single, "ok", 0, []),
            ([*single, "--limit", 1], "ok", 0, []),
            (both, "confident", 0, []),
            ([*both, "--limit", 1], "confident", 0, []),
            (both, "ok", 1, clips),
        ):
            self.modes[self.fast] = mode
            with (
                self.subTest(args=args[2:], mode=mode),
                patch.object(mlx_runtime, "_released", return_value=False),
            ):
                self.invoke("suggestions", "clear", "--volume", "Test", "--apply")
                code, report = self.report(*args, "--apply")
                self.assertEqual((code, report["unfinished_clips"]), (status, left))
                self.assertIn("process group shutdown", report["skipped"])
                self.assertFalse(report["runtime_released"])
                self.assertEqual(len(report["errors"]), status)

    def test_clip_that_leaves_the_catalog_or_breaks_there_fails_alone(self):
        first, second = clips = self.two_clips()
        frames = self.frames.return_value
        self.modes[self.slow] = "review"
        rows = [tuple(row) for row in self.db.execute("SELECT * FROM clips")]
        left, damaged = "left the catalog", "Damaged catalog entry of 'master.mp4'"
        changes = (
            ("DELETE FROM clips WHERE path='master.mp4'", left),
            ("UPDATE clips SET lrf='{' WHERE path='master.mp4'", damaged),
            ("UPDATE clips SET lrf='5' WHERE path='master.mp4'", damaged),
            ("UPDATE clips SET protections='null' WHERE path='master.mp4'", damaged),
        )

        def read(index, item, *args):
            if item["id"] == trigger:
                with self.db:
                    self.db.execute(change)
            return frames

        single, both = self.commands()
        for args, mode in ((single, "ok"), (both, "confident"), (both, "ok")):
            self.modes[self.fast] = mode
            for change, reason in changes:
                # The entry changes before the clip is read, or while its pictures are read.
                for trigger in clips:
                    own = trigger == second
                    with (
                        self.subTest(model=args[2], mode=mode, change=change, own=own),
                        patch.object(suggestions, "images", side_effect=read),
                    ):
                        self.invoke("suggestions", "clear", "--volume", "Test", "--apply")
                        code, report = self.report(*args, "--apply")
                        self.assertEqual((code, report["status"]), (1, "partial"))
                        (error,) = report["errors"]
                        self.assertEqual(error["clip"], second)
                        self.assertIn(reason, error["error"])
                        self.assertNotIn("skipped", report)
                        self.assertEqual([c["id"] for c in report["analyzed_clips"]], [first])
                        self.assertEqual(report["unfinished_clips"], [])
                    self.restore(rows)
                    self.assertEqual({p["clip"] for p in self.proposals()}, {first})
            self.check_repeat(args, clips, [first])

    def test_clip_that_loses_its_eligibility_during_a_job_is_left_out_in_both_modes(self):
        first, second = self.two_clips()
        self.modes[self.slow] = "review"
        frames = self.frames.return_value
        publish = suggestions.publish
        clips = [tuple(row) for row in self.db.execute("SELECT * FROM clips")]
        review = sqlite3.connect(self.home / "review.sqlite")
        self.addCleanup(review.close)
        labels = review.execute("SELECT * FROM library").fetchall()

        query = "SELECT stamp FROM clips WHERE path='master.mp4'"
        stamp = json.loads(self.db.execute(query).fetchone()[0])
        stamp[-1] += 1
        lrf = json.dumps({"path": "master.lrf", "stamp": json.dumps(stamp)})

        def decide(choice):
            with review:
                review.execute(
                    "UPDATE library SET revision=revision+1, data=json_set(data,'$.choice',?) "
                    "WHERE id=?",
                    (choice, second),
                )

        def store(text):
            with self.db:
                self.db.execute(text)

        changes = {
            "is now protected: lock marker": lambda: store(
                "UPDATE clips SET protections='[\"lock marker\"]' WHERE path='master.mp4'"
            ),
            "source changed. Rescan": lambda: store(
                f"UPDATE clips SET stamp='{json.dumps(stamp)}' WHERE path='master.mp4'"
            ),
            # Before the clip is read, the job looks for the new LRF, which does not exist.
            "Rescan before retrying.": lambda: store(
                f"UPDATE clips SET lrf='{lrf}' WHERE path='master.mp4'"
            ),
            "no longer marked Keep": lambda: decide("reject"),
            "Review state changed": lambda: decide("keep"),
        }

        def change_at(moment, uid):
            if moment == when and uid == second:
                change()

        def read(index, item, *args):
            # The first clip comes before the second one is looked at.
            change_at("before", second if item["id"] == first else None)
            change_at("read", item["id"])
            return frames

        def save(db, item, *args):
            change_at("save", item["id"])
            return publish(db, item, *args)

        single, both = self.commands()
        for args, mode in ((single, "ok"), (both, "confident"), (both, "ok")):
            self.modes[self.fast] = mode
            for when in ("before", "read", "save"):
                for reason, change in changes.items():
                    with (
                        self.subTest(model=args[2], mode=mode, when=when, reason=reason),
                        patch.object(suggestions, "images", side_effect=read),
                        patch.object(suggestions, "publish", side_effect=save),
                    ):
                        self.invoke("suggestions", "clear", "--volume", "Test", "--apply")
                        code, report = self.report(*args, "--apply")
                        self.assertEqual((code, report["status"]), (1, "partial"))
                        (error,) = report["errors"]
                        self.assertEqual(error["clip"], second)
                        self.assertIn(reason, error["error"])
                        self.assertEqual(
                            report["left_out"], {"clips": 1, "reasons": {error["error"]: 1}}
                        )
                        self.assertEqual([c["id"] for c in report["analyzed_clips"]], [first])
                        self.assertEqual(report["unfinished_clips"], [])
                        self.assertNotIn("skipped", report)
                    self.restore(clips)
                    with review:
                        marks = ",".join("?" * len(labels[0]))
                        review.executemany(
                            f"INSERT OR REPLACE INTO library VALUES ({marks})", labels
                        )
                    self.assertEqual({p["clip"] for p in self.proposals()}, {first})
                    runs = review.execute("SELECT DISTINCT clip FROM model_runs").fetchall()
                    self.assertEqual(runs, [(first,)])
            self.check_repeat(args, [first, second], [first])

    def test_clip_whose_labels_become_damaged_is_left_out_in_both_modes(self):
        first, second = self.two_clips()
        self.modes[self.slow] = "review"
        frames = self.frames.return_value
        publish = suggestions.publish
        review = sqlite3.connect(self.home / "review.sqlite")
        self.addCleanup(review.close)
        query = "SELECT path,data FROM library WHERE id=?"
        path, labels = review.execute(query, (second,)).fetchone()
        labels = json.loads(labels)
        values = ["[]", "{}", "5", "null", "{", "", '{"choice":"keep"}', b"\xff"]
        values += [json.dumps({**labels, "keywords": 5}), json.dumps({**labels, "choice": []})]
        values = [("data", value) for value in values] + [("path", b"\xff.mp4")]

        def write(column, value):
            with review:
                review.execute(f"UPDATE library SET {column}=? WHERE id=?", (value, second))

        def change_at(moment, uid):
            if moment == when and uid == second:
                write(column, value)

        def read(index, item, *args):
            change_at("read", item["id"])
            return frames

        def save(db, item, *args):
            change_at("save", item["id"])
            return publish(db, item, *args)

        single, both = self.commands()
        for args, mode in ((single, "ok"), (both, "confident"), (both, "ok")):
            self.modes[self.fast] = mode
            for column, value in values:
                for when in ("read", "save"):
                    with (
                        self.subTest(model=args[2], mode=mode, value=value, when=when),
                        patch.object(suggestions, "images", side_effect=read),
                        patch.object(suggestions, "publish", side_effect=save),
                    ):
                        self.invoke("suggestions", "clear", "--volume", "Test", "--apply")
                        code, report = self.report(*args, "--apply")
                        self.assertEqual((code, report["status"]), (1, "partial"))
                        reason = library.damaged_labels(["master.mp4"])
                        self.assertEqual(report["errors"], [{"clip": second, "error": reason}])
                        self.assertEqual(report["left_out"], {"clips": 1, "reasons": {reason: 1}})
                        self.assertEqual([c["id"] for c in report["analyzed_clips"]], [first])
                        self.assertEqual(report["unfinished_clips"], [])
                    write("data", json.dumps(labels))
                    write("path", path)
                    self.assertEqual({p["clip"] for p in self.proposals()}, {first})
                    runs = review.execute("SELECT DISTINCT clip FROM model_runs").fetchall()
                    self.assertEqual(runs, [(first,)])

    def test_unconfirmed_save_counts_the_clip_as_analyzed(self):
        first, second = self.two_clips()
        self.modes[self.slow] = "review"
        real = suggestions.publish

        def publish(db, *args):
            with patch.object(db, "folder", self.home / "none"):
                real(db, *args)

        single, both = self.commands()
        combined = [*both, "--auto-policy", "clip-combined-v5"]
        terrain = {
            (mlx_runtime.EVIDENCE_PROMPT, "abc"): {
                "setting": ["coast"],
                "actions": ["standing"],
                "shot_type": ["wide shot", "landscape"],
                "subjects": ["boat", "sky", "water"],
            },
            (mlx_runtime.TERRAIN_PROMPT, "abc"): {"subjects": ["water", "trail"]},
        }
        for prompt in (mlx_runtime.EVIDENCE_PROMPT, mlx_runtime.TERRAIN_PROMPT):
            terrain[prompt, "abd"] = terrain[prompt, "abc"]
        for args, mode in ((single, "ok"), (both, "confident"), (both, "ok"), (combined, "ok")):
            self.modes[self.fast] = mode
            if args is combined:
                self.responses[self.fast] = terrain
            with self.subTest(args=args[2:], mode=mode):
                self.invoke("suggestions", "clear", "--volume", "Test", "--apply")
                with patch.object(suggestions, "publish", publish):
                    code, report = self.report(*args, "--apply")
                self.assertEqual((code, report["errors"]), (1, [{"error": flush.UNSTORED}]))
                (clip,) = report["analyzed_clips"]
                self.assertEqual((clip["id"], report["unfinished_clips"]), (first, [second]))
                self.assertEqual(report["proposed"], len(clip["proposal_ids"]))
                self.assertEqual({p["id"] for p in self.proposals()}, set(clip["proposal_ids"]))
                if args is combined:
                    self.assertEqual(report["terrain_frames"], 2)

    def test_left_out_counts_each_clip_for_its_reason(self):
        first, second = self.two_clips()
        frames = self.frames.return_value

        def read(index, item, *args):
            with self.db:
                for uid, path in ((first, "edit.mp4"), (second, "master.mp4")):
                    if item["id"] == uid:
                        text = json.dumps([marks[uid]])
                        self.db.execute("UPDATE clips SET protections=? WHERE path=?", (text, path))
            return frames

        for args in self.commands():
            for names in (("lock marker", "lock marker"), ("lock marker", "span")):
                marks = dict(zip((first, second), names))
                with (
                    self.subTest(model=args[2], names=names),
                    patch.object(suggestions, "images", side_effect=read),
                ):
                    code, report = self.report(*args, "--apply")
                    self.assertEqual((code, report["analyzed"]), (1, 0))
                    self.assertEqual(report["left_out"]["clips"], 2)
                    counts = report["left_out"]["reasons"]
                    for name in set(names):
                        (found,) = [n for text, n in counts.items() if text.endswith(f"{name}.")]
                        self.assertEqual(found, names.count(name))
                with self.db:
                    self.db.execute("UPDATE clips SET protections='[]'")

    def test_damaged_clip_stays_in_the_warnings_of_a_job_that_cannot_run(self):
        self.two_clips()
        with self.db:
            self.db.execute("UPDATE clips SET lrf='{' WHERE path='master.mp4'")
        for args in self.commands():
            for options, others in (([], []), (["--max-mib", 1], ["admission limit"])):
                with self.subTest(model=args[2], options=options):
                    code, report = self.report(*args, *options, "--preview")
                    self.assertEqual((code, report["selected"]), (1, 1))
                    reasons = ["master.mp4", *others]
                    self.assertEqual(len(report["warnings"]), len(reasons))
                    for text, reason in zip(report["warnings"], reasons):
                        self.assertIn(reason, text)

    def test_no_picture_of_a_clip_is_sent_after_it_becomes_protected(self):
        frames = self.frames.return_value

        def read(*args):
            with self.db:
                self.db.execute("UPDATE clips SET protections='[\"lock marker\"]'")
            return frames

        for args in self.commands():
            self.requests.write_text("")
            with (
                self.subTest(model=args[2]),
                patch.object(suggestions, "images", side_effect=read),
            ):
                with self.db:
                    self.db.execute("UPDATE clips SET protections='[]'")
                code, report = self.report(*args, "--apply")
                self.assertEqual((code, report["analyzed"], len(report["errors"])), (1, 0, 1))
                self.assertEqual(self.request_log(), [])

    def test_finished_clip_that_becomes_protected_is_not_counted_as_reused(self):
        local = mlx_runtime.local

        def start(*args, **kwargs):
            with self.db:
                self.db.execute("UPDATE clips SET protections='[\"lock marker\"]'")
            return local(*args, **kwargs)

        self.modes[self.fast] = "confident"
        for args in self.commands():
            with self.subTest(model=args[2]):
                with self.db:
                    self.db.execute("UPDATE clips SET protections='[]'")
                code, report = self.report(*args, "--clip", self.uid, "--apply")
                self.assertEqual((code, report["analyzed"]), (0, 1))
                self.assertNotIn("left_out", report)
                with patch.object(mlx_runtime, "local", start):
                    code, report = self.report(*args, "--clip", self.uid, "--apply")
                self.assertEqual((code, report["reused"], report["left_out"]["clips"]), (1, 0, 1))

    def test_refused_model_names_its_need_and_the_limit(self):
        for args in self.commands():
            with self.subTest(model=args[2]):
                _, report = self.report(*args, "--max-mib", 100, "--preview")
                need = report["estimated_mib"]
                self.assertIn(f"about {need} MiB, and --max-mib allows 100.", report["skipped"])
                self.assertTrue(report["skipped"].endswith(f"add: --max-mib {need}"))
                with patch.object(local_model, "available_mib", return_value=50):
                    _, report = self.report(*args, "--max-mib", 9000, "--preview")
                self.assertIn("reports only 50 MiB", report["skipped"])
                self.assertNotIn("add: --max-mib", report["skipped"])

    def test_first_clip_that_left_the_catalog_does_not_stop_the_job(self):
        first, second = self.two_clips()
        local = mlx_runtime.local

        def start(*args, **kwargs):
            with self.db:
                self.db.execute("DELETE FROM clips WHERE path='edit.mp4'")
            return local(*args, **kwargs)

        rows = [tuple(row) for row in self.db.execute("SELECT * FROM clips")]
        for args in self.commands():
            with self.subTest(model=args[2]), patch.object(mlx_runtime, "local", start):
                code, report = self.report(*args, "--apply")
                self.assertEqual(code, 1)
                self.assertEqual([e.get("clip") for e in report["errors"]], [first])
                self.assertEqual([c["id"] for c in report["analyzed_clips"]], [second])
            self.restore(rows)

    def test_time_that_ends_in_the_last_read_is_named(self):
        first, second = self.two_clips()
        frames = self.frames.return_value
        budgets = []
        failure = {"clip": second, "error": "Could not decode the sampled picture."}

        def spend(*args):
            budgets[-1].start -= 1000
            raise suggestions.Stale(failure["error"])

        def read(index, item, proxy, count, budget, report):
            budgets.append(budget)
            return spend() if item["id"] == second else frames

        single, both = self.commands()
        for args, mode, finished in (
            (single, "ok", [first]),
            (both, "confident", [first]),
            (both, "ok", []),
        ):
            self.modes[self.fast] = mode
            with (
                self.subTest(model=args[2], mode=mode),
                patch.object(suggestions, "images", side_effect=read),
            ):
                self.invoke("suggestions", "clear", "--volume", "Test", "--apply")
                code, report = self.report(*args, "--apply")
                self.assertEqual((code, report["skipped"]), (1, TIME_REACHED))
                self.assertEqual(report["errors"], [failure, {"error": TIME_REACHED}])
                self.assertEqual([c["id"] for c in report["analyzed_clips"]], finished)
                self.assertEqual({p["clip"] for p in self.proposals()}, set(finished))

        # The second model reads the stored pictures again.
        failure["clip"] = first
        with (
            patch.object(suggestions, "replay_frames", side_effect=spend),
            patch.object(
                suggestions, "images", side_effect=lambda *args: budgets.append(args[4]) or frames
            ),
        ):
            code, report = self.report(*both, "--clip", first, "--apply")
        self.assertEqual((code, report["escalated"]), (1, 1))
        self.assertEqual(report["errors"], [failure, {"error": TIME_REACHED}])

    def test_failed_clip_with_time_left_names_no_limit(self):
        self.two_clips()
        self.frames.side_effect = ValueError("bad picture")
        for args in self.commands():
            with self.subTest(model=args[2]):
                code, report = self.report(*args, "--apply")
                self.assertEqual((code, len(report["errors"])), (1, 2))
                self.assertTrue(all("clip" in error for error in report["errors"]))
                self.assertNotIn("skipped", report)

    def test_database_error_keeps_the_report_and_the_saved_suggestions(self):
        first, second = clips = self.two_clips()
        self.modes[self.fast] = "confident"
        self.invoke("suggestions", "list")
        with closing(sqlite3.connect(self.home / "review.sqlite")) as review:
            for args in self.commands():
                with self.subTest(model=args[2]):
                    self.invoke("suggestions", "clear", "--volume", "Test", "--apply")
                    review.executescript(
                        f"""CREATE TRIGGER stop BEFORE INSERT ON model_runs
                        WHEN NEW.clip='{second}' BEGIN SELECT RAISE(ABORT, 'no space'); END"""
                    )
                    code, report = self.report(*args, "--apply")
                    self.assertEqual((code, report["skipped"]), (1, "no space"))
                    self.assertEqual(report["errors"], [{"error": "no space"}])
                    self.assertEqual([c["id"] for c in report["analyzed_clips"]], [first])
                    self.assertEqual(report["unfinished_clips"], [second])
                    self.assertEqual({p["clip"] for p in self.proposals()}, {first})
                    review.executescript("DROP TRIGGER stop")
                    self.check_repeat(args, clips, [first])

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
