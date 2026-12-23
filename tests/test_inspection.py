"""No personal media or external listeners in browser inspection tests."""

import json
import shutil
import socket
import subprocess
import sys
import time
import unittest
from unittest.mock import patch

from pyvidsort import library
from pyvidsort.review import Session
from tests.test_web import ReviewFixture


class InspectionTests(ReviewFixture):
    def send(self, **body):
        headers = {**self.auth, "Content-Type": "application/json", "Origin": self.server.origin}
        code, _, out = self.request("/api/inspect", headers, json.dumps(body), "POST")
        return code, json.loads(out)

    def test_choice_reload_undo_and_stale(self):
        self.launch()
        token = self.item["cards"][0]["id"]
        args = {"action": "choice", "tokens": [token], "revision": 0, "choice": "later"}
        code, body = self.send(**args)
        self.assertEqual(code, 200)
        self.assertEqual(self.send(**args)[0], 409)
        self.assertEqual(self.send(**dict(args, revision=1, choice="reject", unique=True))[0], 409)
        self.assertEqual(library.held_paths(self.home, "Test"), {self.target.name})
        queue = json.loads(self.request("/api/queue", self.auth)[2])
        self.assertGreater(queue["total"], 0)
        self.assertEqual(queue["items"][0]["cards"][0]["choice"], "later")
        self.assertEqual(self.send(action="undo-choice", batch=body["batch"])[0], 200)
        self.assertEqual(self.send(action="undo-choice", batch=body["batch"])[0], 409)
        self.assertFalse(library.held_paths(self.home, "Test"))
        self.assertEqual(self.send(**dict(args, revision=2, choice="reject"))[0], 409)
        self.assertEqual(self.send(**dict(args, revision=2, choice="reject", unique=True))[0], 200)
        self.assertEqual(self.target.read_bytes(), b"0123456789")

    def test_guarded_inspection(self):
        self.launch()
        tokens = [card["id"] for card in self.item["cards"]]
        self.assertFalse(self.send(action="verify", tokens=tokens)[1]["identical"])
        self.assertEqual(self.send(action="verify", tokens=[tokens[0], "../master.mp4"])[0], 404)
        self.assertEqual(self.send(action="pair", ids=tokens)[0], 403)
        self.assertEqual(
            self.send(action="choice", tokens=tokens, choice="keep", revision=0)[0], 400
        )
        self.assertEqual(
            self.send(
                action="choice", tokens=[tokens[1]], choice="reject", revision=0, unique=True
            )[0],
            409,
        )
        self.target.write_bytes(b"new")
        self.assertEqual(self.send(action="verify", tokens=tokens)[0], 409)

    def test_exact_check_for_selected_pair(self):
        self.reference.write_bytes(self.target.read_bytes())
        self.inventory()
        self.session = Session(self.db, self.home, self.result)
        self.launch()
        status, result = self.send(action="verify", tokens=list(self.session.sources))
        self.assertEqual(status, 200)
        self.assertEqual(result, {"identical": True, "read": 20})
        self.assertFalse(next(iter(self.session.store.read(self.session.items).values()))["choice"])

    def test_decoder_stops_on_disconnect(self):
        self.launch()
        a, b = socket.socketpair()
        with a, b:
            self.server.peer.socket = a
            b.close()
            start = time.monotonic()
            with self.assertRaises(BrokenPipeError):
                self.server.run_decoder(
                    [sys.executable, "-c", "import time; time.sleep(15)"], (), 8
                )
            self.assertLess(time.monotonic() - start, 3)

    def test_late_large_range(self):
        with self.target.open("r+b") as stream:
            stream.seek(6 << 30)
            stream.write(b"end")
        self.inventory()
        self.session = Session(self.db, self.home, self.result)
        self.launch()
        token = next(iter(self.session.sources))
        code, headers, body = self.request(
            "/media/" + token + "/original", {"Range": f"bytes={6 << 30}-"}
        )
        self.assertEqual((code, body), (206, b"end"))
        self.assertEqual(headers["Content-Length"], "3")

    @unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "Requires FFmpeg")
    def test_hevc_cropped_recording_context_and_original_audio(self):
        encoders = subprocess.run(
            ["ffmpeg", "-hide_banner", "-encoders"], capture_output=True, check=True
        )
        if b"libx265" not in encoders.stdout:
            self.skipTest("Requires libx265")
        subprocess.run(
            [
                "ffmpeg",
                "-v",
                "error",
                "-nostdin",
                "-y",
                "-f",
                "lavfi",
                "-i",
                "testsrc2=size=160x96:rate=10:duration=14",
                "-f",
                "lavfi",
                "-i",
                "sine=duration=14",
                "-vf",
                "crop=144:88",
                "-threads",
                "1",
                "-c:v",
                "libx265",
                "-x265-params",
                "pools=none:frame-threads=1:log-level=error",
                "-c:a",
                "aac",
                self.home / "landscape.mp4",
            ],
            check=True,
        )
        subprocess.run(
            [
                "ffmpeg",
                "-v",
                "error",
                "-nostdin",
                "-y",
                "-display_rotation:v:0",
                "90",
                "-i",
                self.home / "landscape.mp4",
                "-c",
                "copy",
                self.target,
            ],
            check=True,
        )
        self.inventory()
        with self.db:
            meta = {
                "duration": "14",
                "streams": [
                    {"codec_type": "video", "codec_name": "hevc", "rotation": 90},
                    {"codec_type": "audio"},
                ],
            }
            self.db.execute(
                "UPDATE clips SET metadata=? WHERE path=?", (json.dumps(meta), self.target.name)
            )
        self.session = Session(self.db, self.home, self.result)
        self.launch()
        url = "/media/" + next(iter(self.session.sources)) + "/context/"
        # The fixture has an unusable LRF. Context must come from the original.
        for chunk, length in enumerate([12, 2]):
            status, _, payload = self.request(url + str(chunk))
            self.assertEqual(status, 200)
            decoded = subprocess.run(
                [
                    "ffprobe",
                    "-v",
                    "error",
                    "-show_entries",
                    "stream=codec_name,width,height:stream_side_data=rotation:format=duration",
                    "-of",
                    "json",
                    "pipe:0",
                ],
                input=payload,
                capture_output=True,
                check=True,
            )
            result = json.loads(decoded.stdout)
            self.assertEqual([s["codec_name"] for s in result["streams"]], ["h264", "aac"])
            video = result["streams"][0]
            self.assertGreater(video["height"], video["width"])
            self.assertFalse(any(s.get("rotation") for s in video.get("side_data_list", [])))
            self.assertAlmostEqual(float(result["format"]["duration"]), length, delta=0.11)
        self.assertEqual(self.request(url + "2")[0], 404)
        self.target.write_bytes(b"changed")
        self.assertEqual(self.request(url + "0")[0], 409)

    def test_unauthorized_and_recovery_sessions(self):
        self.launch(restore_only=True)
        self.assertEqual(self.send(action="choice", tokens=[], choice="keep")[0], 403)
        with patch("pyvidsort.inspection.decide") as mutate:
            self.assertEqual(self.request("/api/inspect", self.auth, "{}", "POST")[0], 403)
            mutate.assert_not_called()
