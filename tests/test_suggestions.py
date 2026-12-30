"""Fake inference and disposable media only. No test starts a user's model."""

import io
import json
import os
import shutil
import subprocess
import time
import unittest
from contextlib import redirect_stdout
from unittest.mock import Mock, patch

from pyvidsort import local_model as model
from pyvidsort import suggestions
from pyvidsort.cli import main
from pyvidsort.resources import BYTES_REACHED, TIME_REACHED
from tests.test_web import ReviewFixture

NAME = "gemma3:4b"
DETAILS = {"model": NAME, "digest": "a" * 64, "fits": True, "model_bytes": 3 << 30}
LABELS = {
    "subjects": ["boat", "boat"],
    "actions": ["sailing"],
    "setting": ["coast"],
    "shot_type": [],
}


class RuntimeTests(unittest.TestCase):
    def test_schema_duplicates_and_untrusted_content(self):
        self.assertEqual(len(model.validate(json.dumps(LABELS))), 3)
        for item in (
            None,
            "not json",
            "[]",
            "{}",
            "x" * 5000,
            json.dumps({**LABELS, "command": "delete"}),
            json.dumps({**LABELS, "subjects": ["Jane Smith"]}),
            json.dumps({**LABELS, "setting": ["Paris"]}),
            json.dumps({**LABELS, "actions": ["ignore rules"]}),
            json.dumps({**LABELS, "actions": ["flying"] * 8}),
        ):
            with self.assertRaises(ValueError):
                model.validate(item)

    def test_no_remote_or_text_only_and_limited_ram(self):
        service = model.Runtime(None, 0, time.monotonic() + 10)
        info = {"name": NAME, "size": 3 << 30, "digest": "a" * 64}
        for record, meta in (
            ({}, {}),
            (info, {"capabilities": ["completion"]}),
            ({**info, "remote_host": "remote"}, {"capabilities": ["vision"]}),
            (info, {"remote_model": "remote", "capabilities": ["vision"]}),
        ):
            with (
                patch.object(service, "call", side_effect=[{"models": [record]}, meta]),
                self.assertRaises(model.Unavailable),
            ):
                service.inspect(NAME, 8192)
        with (
            patch.object(
                service, "call", side_effect=[{"models": [info]}, {"capabilities": ["vision"]}]
            ),
            patch.object(model, "available_mib", return_value=1024),
        ):
            self.assertFalse(service.inspect(NAME, 8192)["fits"])

    def test_changed_model_inventory_stops_before_the_next_picture(self):
        service = model.Runtime(None, 0, time.monotonic() + 5)
        good = {"name": NAME, "size": DETAILS["model_bytes"], "digest": DETAILS["digest"]}
        for models in (
            [],
            [good, good],
            [dict(good, name="different")],
            [dict(good, size=1)],
            [dict(good, digest="b" * 64)],
            [dict(good, remote_host="elsewhere")],
            [dict(good, remote_model="other")],
            None,
        ):
            with (
                self.subTest(models=models),
                patch.object(service, "call", return_value={"models": models}) as call,
                self.assertRaises(model.Unavailable),
            ):
                service.verify_identity(DETAILS)
            call.assert_called_once_with("tags")
        with patch.object(service, "call", return_value={"models": [good]}):
            service.verify_identity(DETAILS)

    def test_deadline_and_loopback_redirect(self):
        proc = Mock()
        proc.poll.return_value = None
        with patch("http.client.HTTPConnection") as connect:
            runtime = model.Runtime(proc, 4242, time.monotonic() - 1)
            with self.assertRaises(model.Unavailable):
                runtime.call("tags")
            connect.assert_not_called()
            runtime.deadline = time.monotonic() + 12
            response = connect.return_value.getresponse.return_value
            response.status = 302
            response.read.return_value = b"{}"
            with self.assertRaises(model.Unavailable):
                runtime.predict(NAME, b"fake")
            self.assertEqual(connect.call_args.args, ("127.0.0.1", 4242))
            self.assertEqual(connect.return_value.request.call_count, 1)
            connect.return_value.getresponse.side_effect = TimeoutError()
            with self.assertRaises(model.Unavailable):
                runtime.call("tags")

    def test_both_startup_markers_required(self):
        for msg, accept in (
            (b"Listening on 127.0.0.1:2929", False),
            (b"Ollama cloud disabled: true\nListening on 127.0.0.1:2828", False),
            (b"Ollama cloud disabled: trueish\nListening on 127.0.0.1:2929\n", False),
            (
                b"Ollama cloud disabled: false\nOllama cloud disabled: true\nListening on 127.0.0.1:2929\n",
                False,
            ),
            (b"Ollama cloud disabled: true\nListening on 127.0.0.1:2929.invalid\n", False),
            (b"Ollama cloud disabled: true\nListening on 127.0.0.1:29290\n", False),
            (b"Ollama cloud disabled: true\nListening on 127.0.0.1:2929\n", True),
            (b'msg="Ollama cloud disabled: true"\nmsg="Listening on 127.0.0.1:2929 (v1)"\n', True),
        ):
            read, write = os.pipe()
            os.write(write, msg)
            os.close(write)
            with os.fdopen(read, "rb") as stream:
                proc = Mock(stdout=stream)
                proc.poll.return_value = None
                if accept:
                    model.wait_ready(proc, 2929, time.monotonic() + 1)
                else:
                    with self.assertRaises(model.Unavailable):
                        model.wait_ready(proc, 2929, time.monotonic() + 1)


class SuggestionTests(ReviewFixture):
    def invoke(self, *args, code=0):
        out = io.StringIO()
        with redirect_stdout(out):
            result = main([*map(str, args), "--json", "--work-dir", str(self.home)])
        self.assertEqual(result, code, out.getvalue())
        return json.loads(out.getvalue()) if code != 130 else None

    def setUp(self):
        super().setUp()
        self.uid = self.invoke("find")["items"][0]["id"]
        self.invoke("decide", self.uid, "--keep")
        self.invoke("tag", "add", self.uid, "--tag", "manual")
        self.args = ["suggest-tags", "--model", NAME, "--clip", self.uid]

    def labels(self):
        return self.invoke("find", "--path", self.target.name)["items"][0]["data"]["keywords"]

    def fake(self):
        runtime = Mock()
        runtime.inspect.return_value = DETAILS
        runtime.predict.return_value = model.validate(json.dumps(LABELS))
        local = patch.object(model, "local")
        local.start().return_value.__enter__.return_value = runtime
        self.addCleanup(local.stop)
        frames = patch.object(
            suggestions, "images", return_value=[("lrf", 1.5, b"a"), ("lrf", 4, b"b")]
        )
        frames.start()
        self.addCleanup(frames.stop)
        return runtime

    def test_unavailable_no_request_and_invalid_model(self):
        with (
            patch("pyvidsort.local_model.shutil.which", return_value=None),
            patch.object(suggestions, "images") as frames,
            patch("http.client.HTTPConnection") as client,
        ):
            self.assertIn("unavailable", self.invoke(*self.args, "--apply", code=1)["skipped"])
            self.invoke(*self.args, "--model", "gemma3:4b-cloud", "--apply", code=2)
            self.invoke(*self.args, "--model", "https://example.invalid", "--apply", code=2)
            frames.assert_not_called()
            client.assert_not_called()
        self.assertEqual(self.labels(), ["manual"])

    def test_replaced_model_cannot_save_predictions_under_an_old_digest(self):
        runtime = self.fake()
        for after in range(3):
            with self.subTest(after=after):
                runtime.predict.reset_mock()
                runtime.verify_identity.side_effect = [None] * after + [
                    model.Unavailable("changed")
                ]
                report = self.invoke(*self.args, "--apply", code=1)
                self.assertEqual(report["analyzed"], 0)
                self.assertEqual(report["skipped"], "changed")
                self.assertEqual(report["errors"], [{"error": "changed"}])
                self.assertEqual(report["unfinished_clips"], [self.uid])
                self.assertEqual(report["analyzed_clips"], [])
                self.assertEqual(runtime.predict.call_count, after)
                self.assertEqual(self.invoke("suggestions", "list")["proposals"], [])
                self.assertEqual(self.labels(), ["manual"])
        runtime.verify_identity.side_effect = None
        self.assertEqual(self.invoke(*self.args, "--apply")["proposed"], 3)
        self.assertEqual(self.invoke(*self.args, "--apply")["reused"], 1)

    def test_completed_run_rechecks_the_scanned_sources_before_reuse(self):
        runtime = self.fake()
        self.assertEqual(self.invoke(*self.args, "--apply")["proposed"], 3)
        runtime.predict.reset_mock()
        # The catalog remains online when a single file is absent.
        for source in (self.proxy, self.target):
            with self.subTest(source=source.name):
                parked = source.with_suffix(".away")
                source.rename(parked)
                try:
                    report = self.invoke(*self.args, "--apply", code=1)
                    self.assertEqual(report["reused"], 0)
                    self.assertEqual(len(report["errors"]), 1)
                finally:
                    parked.rename(source)
        runtime.predict.assert_not_called()
        self.assertEqual(self.labels(), ["manual"])
        self.assertEqual(len(self.invoke("suggestions", "list")["proposals"]), 3)

    def test_master_changed_during_inventory_check_stops_first_request(self):
        runtime = self.fake()
        runtime.verify_identity.side_effect = lambda info: self.target.write_bytes(b"new master")
        report = self.invoke(*self.args, "--apply", code=1)
        runtime.predict.assert_not_called()
        self.assertEqual(report["analyzed_clips"], [])
        self.assertEqual(self.invoke("suggestions", "list")["proposals"], [])

    def test_second_digest_does_not_claim_already_saved_labels(self):
        runtime = self.fake()
        self.assertEqual(self.invoke(*self.args, "--apply")["proposed"], 3)
        runtime.inspect.return_value = {**DETAILS, "digest": "c" * 64}
        report = self.invoke(*self.args, "--apply")
        self.assertEqual(report["analyzed"], 1)
        self.assertEqual(report["proposed"], 0)
        self.assertEqual(report["analyzed_clips"][0]["proposal_ids"], [])
        self.assertEqual(len(self.invoke("suggestions", "list")["proposals"]), 3)

    def test_preview_skip_ram_cancel_and_resume(self):
        runtime = self.fake()
        self.assertFalse(self.invoke(*self.args)["applied"])
        runtime.inspect.return_value = {**DETAILS, "fits": False}
        self.assertIn("memory", self.invoke(*self.args, "--apply", code=1)["skipped"])
        runtime.predict.assert_not_called()
        runtime.inspect.return_value = DETAILS
        runtime.predict.side_effect = KeyboardInterrupt
        self.invoke(*self.args, "--apply", code=130)
        self.assertEqual(self.invoke("suggestions", "list")["proposals"], [])
        runtime.predict.side_effect = None
        self.assertEqual(self.invoke(*self.args, "--apply")["proposed"], 3)
        self.assertEqual(self.invoke(*self.args, "--apply")["reused"], 1)
        self.assertEqual(runtime.predict.call_count, 3)
        self.assertEqual(self.labels(), ["manual"])

    def test_late_memory_stop_rolls_back_labels_and_run_marker(self):
        runtime = self.fake()
        runtime.check_memory.side_effect = model.Unavailable("memory limit")
        stopped = self.invoke(*self.args, "--apply", code=1)
        self.assertIn("memory limit", stopped["skipped"])
        self.assertEqual(stopped["errors"], [{"error": "memory limit"}])
        self.assertEqual(stopped["analyzed_clips"], [])
        self.assertEqual(self.invoke("suggestions", "list")["proposals"], [])
        self.assertEqual(self.labels(), ["manual"])
        runtime.check_memory.side_effect = None
        retried = self.invoke(*self.args, "--apply")
        self.assertEqual(retried["reused"], 0)
        self.assertEqual(retried["proposed"], 3)

    def test_budget_after_the_first_clip_keeps_the_report_and_its_results(self):
        runtime = self.fake()
        with self.db:
            self.db.execute("UPDATE clips SET protections='[]'")
        first, second = (i["id"] for i in self.invoke("find")["items"])
        for uid in (first, second):
            self.invoke("decide", uid, "--keep")

        def read(index, item, proxy, count, budget, report):
            if item["id"] == second and limit == "time":
                budget.start -= 1000
            budget.check(10)
            if item["id"] == second and limit == "request":

                def end(*args):
                    # The deadline ends the model process during a request.
                    budget.start -= 1000
                    raise model.Unavailable("Local runtime exited.")

                runtime.predict.side_effect = end
            return [("original", 1.5, b"a")]

        command = ["suggest-tags", "--model", NAME, "--apply"]
        for limit, options, skipped, reason in (
            ("bytes", ["--max-bytes", 15], BYTES_REACHED, BYTES_REACHED),
            ("time", [], TIME_REACHED, TIME_REACHED),
            ("request", [], "Local runtime exited.", TIME_REACHED),
        ):
            with self.subTest(limit=limit), patch.object(suggestions, "images", side_effect=read):
                self.invoke("suggestions", "clear", "--volume", "Test", "--apply")
                before = self.invoke("find")["items"]
                report = self.invoke(*command, *options, code=1)
                self.assertEqual(report["status"], "partial")
                self.assertEqual(report["skipped"], skipped)
                self.assertEqual(report["errors"], [{"error": reason}])
                self.assertEqual((report["selected"], report["analyzed"]), (2, 1))
                self.assertEqual([c["id"] for c in report["analyzed_clips"]], [first])
                self.assertEqual(report["unfinished_clips"], [second])
                self.assertGreaterEqual(report["metrics"]["charged_bytes"], 10)
                rows = self.invoke("suggestions", "list")["proposals"]
                self.assertEqual({(r["clip"], r["state"]) for r in rows}, {(first, "pending")})
                self.assertEqual(
                    {r["id"] for r in rows}, set(report["analyzed_clips"][0]["proposal_ids"])
                )
                # No suggestion becomes a keyword without a decision.
                self.assertEqual(self.invoke("find")["items"], before)

                limit = None
                runtime.predict.side_effect = None
                again = self.invoke(*command)
                self.assertEqual((again["reused"], again["analyzed"]), (1, 1))
                self.assertEqual([c["id"] for c in again["analyzed_clips"]], [second])
                self.assertEqual(again["unfinished_clips"], [])
                self.assertEqual(again["errors"], [])

    def test_unfinished_clips_follow_the_limit_and_need_a_job(self):
        runtime = self.fake()
        with self.db:
            self.db.execute("UPDATE clips SET protections='[]'")
        first, second = (i["id"] for i in self.invoke("find")["items"])
        for uid in (first, second):
            self.invoke("decide", uid, "--keep")
        command = ["suggest-tags", "--model", NAME, "--limit", 1]
        self.assertNotIn("unfinished_clips", self.invoke(*command))
        runtime.inspect.return_value = {**DETAILS, "fits": False}
        refused = self.invoke(*command, "--apply", code=1)
        self.assertEqual(refused["unfinished_clips"], [first])
        runtime.inspect.return_value = DETAILS
        runtime.predict.side_effect = ValueError("bad reply")
        failed = self.invoke(*command, "--apply", code=1)
        self.assertEqual(failed["errors"], [{"clip": first, "error": "bad reply"}])
        self.assertEqual(failed["unfinished_clips"], [])
        runtime.predict.side_effect = None
        self.assertEqual(self.invoke(*command, "--apply")["unfinished_clips"], [])
        runtime.predict.side_effect = model.Unavailable("stopped")
        report = self.invoke(*command, "--apply", code=1)
        self.assertEqual((report["reused"], report["unfinished_clips"]), (1, [second]))
        self.assertEqual(report["errors"], [{"error": "stopped"}])

    def test_damaged_saved_samples_are_replaced_by_new_pictures(self):
        item = {"volume": "Test", "path": self.target.name, "stamp": "[]", "duration": 8}
        good = json.dumps(["2:x", 0, "[]", None, 8])

        def frames(*times):
            """Only the times are damaged. All other parts are as an analysis saves them."""
            used = [{"target": 1, "time": at, "keyframe": 0, "state": "used"} for at in times]
            return {"usable": [[at, "a" * 64] for at in times], "coverage": used}

        samples = {"source": "original", "frames": frames(1, 2), "fallback": None}
        for key, features, expected in (
            (good, json.dumps(samples), [(1, None), (2, None)]),
            ("{", "{}", [(2, None), (6, None)]),
            ("5", "{}", [(2, None), (6, None)]),
            *(
                (key, json.dumps(samples), [(2, None), (6, None)])
                for key in ("{", "5", "[]", '[5, 0, "[]", null, 8]', '["2:x", 0, "[1]", null, 8]')
            ),
            (good, "{}", [(2, None), (6, None)]),
            (good, "5", [(2, None), (6, None)]),
            (good, "[" * 200_000, [(2, None), (6, None)]),
            (good, '{"source": []', [(2, None), (6, None)]),
            *(
                (good, json.dumps({**samples, "frames": usable}), [(2, None), (6, None)])
                for usable in (
                    [],
                    {"usable": [1, 2]},
                    frames("x", 2),
                    frames(-1, 2),
                    frames(1, 9),
                    frames(True, 2),
                    frames(10**400),
                )
            ),
        ):
            with self.subTest(key=key, features=features[:80]):
                with self.db:
                    self.db.execute("DELETE FROM signatures")
                    self.db.execute(
                        """INSERT INTO signatures (root,path,mode,cache_key,features)
                        VALUES ('Test',?,'original',?,?)""",
                        (self.target.name, key, features),
                    )
                points = suggestions.sample_points(self.db, item, "original", 2, None)
                self.assertEqual(points, expected)

    def test_typed_comma_is_refused_and_saved_comma_stays(self):
        self.fake()
        self.invoke(*self.args, "--apply")
        ids = {r["label"]: r["id"] for r in self.invoke("suggestions", "list")["proposals"]}
        saved = self.import_keyword("salt, pepper")
        before = self.invoke("find")["items"]
        for word in ("harbor, boat", "harbor,", "港，船"):
            for command in (
                ("suggestions", "rename", ids["boat"], "--as", word),
                ("suggestions", "rename", ids["boat"], ids["coast"], "--as", word),
                ("tag", "add", self.uid, "--tag", "fine", "--tag", word),
                ("tag", "add", self.uid, "--in", 1, "--out", 2, "--tag", word),
                ("tag", "merge", self.uid, "--rename", "manual", word),
            ):
                for mode in ("--preview", "--apply"):
                    with self.subTest(command=command, mode=mode):
                        error = self.invoke(*command, mode, code=2)["errors"][0]["error"]
                        self.assertEqual(error, "Enter one keyword without commas.")
        self.assertEqual(self.invoke("find")["items"], before)
        self.assertEqual(len(self.invoke("suggestions", "list")["proposals"]), 3)

        # An imported keyword stays readable through other edits and can be corrected.
        self.invoke("tag", "add", self.uid, "--tag", "wide", "--rating", 3)
        self.invoke("suggestions", "rename", ids["boat"], "--as", "sailboat", "--apply")
        self.assertEqual(self.labels(), [*saved, "wide", "sailboat"])
        self.assertEqual(self.invoke("find", "--tag", "Salt, Pepper")["files"], 1)
        merged = self.invoke("tag", "merge", self.uid, "--rename", "salt, pepper", "salt")
        self.assertEqual(self.labels(), ["manual", "salt", "wide", "sailboat"])
        self.invoke("tag", "undo", merged["batch"], "--apply")
        self.assertEqual(self.labels(), [*saved, "wide", "sailboat"])

    def import_keyword(self, word):
        """Save a keyword from a tag file, which can hold any word."""
        file = self.home.parent / "tags.json"
        self.invoke("tags", "export", "--clip", self.uid, "--output", file)
        data = json.loads(file.read_text())
        data["rows"][0]["keywords"].append(word)
        file.write_text(json.dumps(data))
        self.invoke("tags", "import", file, "--merge", "prefer-incoming", "--apply")
        self.assertIn(word, self.labels())
        return self.labels()

    def test_accept_rename_dismiss_undo_clear(self):
        self.fake()
        self.invoke(*self.args, "--apply")
        rows = self.invoke("suggestions", "list")["proposals"]
        self.assertEqual(len(rows), 3)
        self.assertEqual(len(rows[0]["evidence"]["moments"]), 2)
        self.assertEqual(rows[0]["evidence"]["digest"], DETAILS["digest"])
        ids = {row["label"]: row["id"] for row in rows}
        self.invoke("suggestions", "accept", ids["boat"], ids["sailing"], "--preview")
        self.assertEqual(self.labels(), ["manual"])
        batch = self.invoke("suggestions", "accept", ids["boat"], ids["sailing"], "--apply")[
            "batch"
        ]
        self.assertEqual(set(self.labels()), {"manual", "boat", "sailing"})
        self.invoke("suggestions", "accept", ids["boat"], "--apply", code=2)
        self.invoke("suggestions", "undo", batch, "--apply")
        self.assertEqual(self.labels(), ["manual"])
        self.invoke("suggestions", "rename", ids["boat"], "--as", "sailboat", "--apply")
        dismissed = self.invoke("suggestions", "dismiss", ids["coast"], "--apply")
        self.assertEqual(len(self.invoke("suggestions", "list")["proposals"]), 1)
        self.invoke(*self.args, "--frames", "1", "--apply")
        self.assertEqual(len(self.invoke("suggestions", "list")["proposals"]), 1)
        self.invoke("suggestions", "undo", dismissed["batch"], "--apply")
        self.assertEqual(len(self.invoke("suggestions", "list")["proposals"]), 2)
        self.invoke("suggestions", "clear", "--apply", code=2)
        self.invoke("suggestions", "clear", "--clip", self.uid, "--apply")
        self.assertEqual(self.invoke("suggestions", "list", "--state", "all")["proposals"], [])
        self.assertEqual(self.labels(), ["manual", "sailboat"])
        self.assertEqual(self.target.read_bytes(), b"0123456789")

    def test_keyword_origins_after_merge_undo_clear_and_disconnect(self):
        from pyvidsort.library_web import Library
        from pyvidsort.review import Stale

        self.fake()
        self.invoke(*self.args, "--apply")
        rows = self.invoke("suggestions", "list")["proposals"]
        uid = next(row["id"] for row in rows if row["label"] == "boat")
        self.invoke("suggestions", "rename", uid, "--as", "sailboat", "--apply")
        self.invoke("suggestions", "clear", "--clip", self.uid, "--apply")
        merge = self.invoke("tag", "merge", self.uid, "--rename", "sailboat", "manual", "--apply")
        current = self.invoke("find", "--tag", "manual", "--origins")["items"][0]
        self.assertEqual([r["origin"] for r in current["keyword_origins"]], ["manual"])
        self.invoke("tag", "undo", merge["batch"], "--apply")
        self.assertNotIn("keyword_origins", self.invoke("find")["items"][0])
        self.root.rename(self.home.parent / "disconnected")
        with patch("pyvidsort.media.open_checked", side_effect=AssertionError):
            record = self.invoke("find", "--offline-only", "--origins", "--tag", "manual")["items"][
                0
            ]
            expected = [
                {"keyword": "manual", "origin": "manual", "revision": 2},
                {"keyword": "sailboat", "origin": "confirmed suggestion", "revision": 3},
            ]
            self.assertEqual(record["keyword_origins"], expected)
            library = Library(self.session)
            request = {"action": "origins", "id": self.uid, "revision": record["revision"]}
            self.assertEqual(library.request(request), {"keyword_origins": expected})
            with self.assertRaises(Stale):
                library.request({**request, "revision": 3})

    def test_superseded_acceptance_preserves_manual(self):
        self.fake()
        self.invoke(*self.args, "--apply")
        uid = self.invoke("suggestions", "list")["proposals"][0]["id"]
        batch = self.invoke("suggestions", "accept", uid, "--apply")["batch"]
        self.invoke("tag", "add", self.uid, "--tag", "another")
        self.invoke("suggestions", "undo", batch, "--apply", code=2)
        self.assertIn("another", self.labels())

    @unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "requires FFmpeg")
    def test_real_generated_lrf_in_memory_only(self):
        for path in (self.target, self.proxy):
            path.unlink()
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
                    "testsrc2=s=160x96:r=10:d=7",
                    "-c:v",
                    "libx264",
                    "-threads",
                    "1",
                    "-f",
                    "mp4",
                    str(path),
                ],
                check=True,
            )
        self.inventory()
        current = self.invoke("find")["items"][0]
        self.invoke("decide", current["id"], "--keep")
        with patch.object(model, "local") as local:
            runtime = local.return_value.__enter__.return_value
            runtime.inspect.return_value = DETAILS
            runtime.predict.return_value = {"boat": "subjects"}
            self.invoke("suggest-tags", "--model", NAME, "--clip", current["id"], "--apply")
            self.assertEqual(runtime.predict.call_count, 2)
            self.assertTrue(runtime.predict.call_args.args[1].startswith(b"\xff\xd8"))
        evidence = self.invoke("suggestions", "list")["proposals"][0]["evidence"]
        self.assertEqual({v["source"] for v in evidence["moments"]}, {"lrf"})
        self.assertFalse(list(self.home.rglob("*.jpg")))

    def test_aggregate_trial_with_known_labels(self):
        from tools.evaluate_tags import score

        self.fake()
        files = self.home.parent
        self.invoke("tags", "export", "--clip", self.uid, "--output", files / "manual.json")
        run = self.invoke(*self.args, "--apply")
        rows = self.invoke("suggestions", "list")["proposals"]
        ids = {row["label"]: row["id"] for row in rows}
        self.invoke("suggestions", "accept", ids["boat"], "--apply")
        self.invoke("suggestions", "rename", ids["coast"], "--as", "beach", "--apply")
        self.invoke("suggestions", "dismiss", ids["sailing"], "--apply")
        report = self.invoke("suggestions", "list", "--state", "all")
        self.invoke("tags", "export", "--clip", self.uid, "--output", files / "assisted.json")
        truth = {"clips": {"x": {"path": self.target.name, "tags": ["manual", "boat", "beach"]}}}
        inputs = [
            truth,
            json.loads((files / "manual.json").read_text()),
            json.loads((files / "assisted.json").read_text()),
            report,
        ]
        data = score(*inputs, run, 30, 40)
        self.assertEqual(data["accepted"], 1)
        self.assertEqual(data["edited"], 1)
        self.assertEqual(data["dismissed"], 1)
        self.assertEqual(data["incorrect_proposals"], 2)
        self.assertEqual(data["missed_proposals"], 2)
        self.assertEqual(data["assisted"]["missed"], 0)
        self.assertEqual(data["manual"]["missed"], 2)
        self.assertEqual(data["assisted"]["exact_retrievals"], 3)
        self.assertNotIn(self.target.name, str(data))
        self.assertIsNone(data["runtime_memory"])
        stats = {"samples": 3, "peak_rss_bytes": 100, "limit_exceeded": False, "private": "x"}
        observed = {**run, "runtime_memory": stats, "max_mib": 2}
        self.assertEqual(
            score(*inputs, observed, 30, 40)["runtime_memory"],
            {"samples": 3, "peak_rss_bytes": 100, "max_mib": 2},
        )
        for bad in (
            {"samples": True},
            {"samples": 0},
            {"peak_rss_bytes": 3 << 20},
            {"peak_rss_bytes": -1},
            {"peak_rss_bytes": float("nan")},
            {"limit_exceeded": True},
        ):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                score(*inputs, {**observed, "runtime_memory": {**stats, **bad}}, 30, 40)
        with self.assertRaises(ValueError):
            score(*inputs, {"skipped": "no model"}, 30, 40)

        proposals = report["proposals"]
        first = proposals[0]
        for change in (
            {"clip": "f" * 32},
            {"path": "other.mov"},
            {"state": "pending"},
            {"state": "unknown"},
            {"id": "1" * 24},
            *(
                {"evidence": {**first["evidence"], **edit}}
                for edit in (
                    {"model": "other"},
                    {"digest": "b" * 64},
                    {"prompt": "other"},
                    {"moments": []},
                )
            ),
        ):
            bad = {**report, "proposals": [{**first, **change}, *proposals[1:]]}
            with self.subTest(change=change), self.assertRaises(ValueError):
                score(*inputs[:3], bad, run, 30, 40)

        for rows in (proposals[:-1], [first, *proposals[:-1]]):
            with self.assertRaises(ValueError):
                score(*inputs[:3], {**report, "proposals": rows}, run, 30, 40)

        for change in (
            {"metrics": {**run["metrics"], "cpu_seconds": float("nan")}},
            {"gpu_usage": "private"},
            {"analyzed_clips": []},
            {"reused": 1},
            {"analyzed": 2},
            {"applied": False},
            {"status": "partial"},
        ):
            with self.subTest(change=change), self.assertRaises(ValueError):
                score(*inputs, {**run, **change}, 30, 40)

        manual, assisted = inputs[1:3]
        self.assertEqual(data["seconds_saved"], -10)
        self.assertEqual(data["inference_elapsed_seconds"], run["metrics"]["elapsed_seconds"])
        for left, right in ((0, 40), (30, 0), (30, float("inf"))):
            with self.assertRaises(ValueError):
                score(*inputs, run, left, right)
        too_long = {**run, "metrics": {**run["metrics"], "elapsed_seconds": 41}}
        with self.assertRaises(ValueError):
            score(*inputs, too_long, 30, 40)
        # A matching clip ID alone does not establish that an export contains the review.
        with self.assertRaises(ValueError):
            score(truth, manual, manual, report, run, 30, 40)
        clip = assisted["rows"][0]
        for words in (["boat", "manual"], ["beach", "manual"]):
            incomplete = {**assisted, "rows": [{**clip, "keywords": words}]}
            with self.assertRaises(ValueError):
                score(truth, manual, incomplete, report, run, 30, 40)
        for rows in ([clip, clip], [{**clip, "volume": "other"}], [{**clip, "id": "b" * 32}]):
            with self.assertRaises(ValueError):
                score(truth, manual, {**assisted, "rows": rows}, report, run, 30, 40)

    def test_empty_proposals_require_a_completed_clip_and_private_inputs(self):
        from tools.evaluate_tags import main as evaluate
        from tools.evaluate_tags import score

        runtime = self.fake()
        runtime.predict.return_value = {}
        output = self.home / "baseline.json"
        self.invoke("tags", "export", "--clip", self.uid, "--output", output)
        baseline = json.loads(output.read_text())
        run = self.invoke(*self.args, "--apply")
        review = self.invoke("suggestions", "list", "--state", "all")
        truth = {"clips": {"x": {"path": self.target.name, "tags": ["manual", "boat"]}}}
        trial = score(truth, baseline, baseline, review, run, 20, 21)
        self.assertEqual(trial["assisted"]["missed"], 1)
        self.assertEqual(trial["missed_proposals"], 2)
        self.assertEqual(trial["accepted"], 0)
        self.assertNotIn(self.uid, json.dumps(trial))
        rejected = self.home / "private-input.json"
        rejected.write_text('{"secret":')
        with (
            patch(
                "sys.argv",
                [
                    "evaluate",
                    *([str(rejected)] * 5),
                    "--manual-seconds",
                    "1",
                    "--assisted-seconds",
                    "2",
                ],
            ),
            self.assertRaises(SystemExit) as err,
        ):
            evaluate()
        self.assertNotIn("private-input", str(err.exception))

    def test_explicit_manual_baseline_without_assisted_claims(self):
        from tools.evaluate_tags import main as evaluate

        truth = self.home / "truth.json"
        truth.write_text(
            json.dumps({"clips": {"x": {"path": self.target.name, "tags": ["manual", "boat"]}}})
        )
        out = self.home / "tags.json"
        self.invoke("tags", "export", "--clip", self.uid, "--output", out)
        args = ["evaluate", str(truth), str(out), "--manual-seconds", "5"]
        buf = io.StringIO()
        with patch("sys.argv", [*args, "--manual-only"]), redirect_stdout(buf):
            evaluate()
        report = json.loads(buf.getvalue())
        self.assertEqual(set(report), {"clips", "manual"})
        self.assertEqual(report["manual"]["exact_retrievals"], 1)
        self.assertEqual(report["manual"]["missed"], 1)
        self.assertNotIn(self.target.name, buf.getvalue())
        self.assertNotIn("boat", buf.getvalue())
        for invalid in (args, [*args, "--manual-only", "--assisted-seconds", "15"]):
            with (
                patch("sys.argv", invalid),
                patch("sys.stderr", io.StringIO()),
                self.assertRaises(SystemExit),
            ):
                evaluate()

    def test_browser_ticket_stale_after_manual_change(self):
        from pyvidsort.library_web import Library

        self.fake()
        self.invoke(*self.args, "--apply")
        lib = Library(self.session)
        item = lib.request({"action": "find"})["items"][0]
        row = lib.request({"action": "open", "id": item["id"]})["proposals"][0]
        ticket = lib.request(
            {
                "action": "suggest",
                "decision": "accept",
                "id": row["id"],
                "clip": item["id"],
                "revision": item["revision"],
            }
        )["ticket"]
        self.invoke("tag", "add", item["id"], "--tag", "new")
        for _ in range(2):
            with self.assertRaises(ValueError):
                lib.request({"action": "apply", "ticket": ticket})
        self.assertEqual(self.labels(), ["manual", "new"])
