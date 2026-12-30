"""Local HTTP and decision boundary tests using a disposable library."""

import array
import http.client
import json
import select
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

from pyvidsort import catalog, visual
from pyvidsort.resources import Budget
from pyvidsort.review import Session, Stale
from pyvidsort.web import Handler, Server, byte_range


class WatchedHandler(Handler):
    def handle_one_request(self):
        try:
            # Only look. Chrome also opens connections that it may never use.
            self.connection.recv(1, socket.MSG_PEEK)
        except OSError:
            return
        self.server.move(self.connection, self.server.working)
        super().handle_one_request()

    def stream(self, *args):
        # The work is done, and a paused player can leave the rest of its file unread.
        self.server.move(self.connection)
        super().stream(*args)


class WatchedServer(Server):
    """Know the requests at work. One goes on, and keeps its locks, after its page is closed."""

    # server_close joins these workers before the fixture removes the catalog.
    daemon_threads = False

    def __init__(self, *args, **options):
        self.changed = threading.Condition()
        self.silent, self.working = set(), set()
        super().__init__(*args, **options)
        self.RequestHandlerClass = WatchedHandler

    def move(self, connection, place=None):
        with self.changed:
            self.silent.discard(connection)
            self.working.discard(connection)
            if place is not None:
                place.add(connection)
            self.changed.notify_all()

    def process_request(self, request, client_address):
        self.move(request, self.silent)
        super().process_request(request, client_address)

    def shutdown_request(self, request):
        self.move(request)
        super().shutdown_request(request)

    def idle(self):
        # A silent connection with something to read is a request that is about to start.
        return not self.working and not select.select(self.silent, [], [], 0)[0]


class ReviewFixture(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.home = Path(folder.name).resolve() / "work"
        self.root = self.home.parent / "media"
        self.root.mkdir()
        self.db = catalog.connect(self.home)
        self.addCleanup(self.db.close)
        catalog.begin(self.db, "Test", self.root, False)
        self.target = self.root / "edit.mp4"
        self.reference = self.root / "master.mp4"
        self.proxy = self.root / "edit.LRF"
        self.target.write_bytes(b"0123456789")
        self.reference.write_bytes(b"reference")
        self.proxy.write_bytes(b"preview")
        self.row = {
            "rank": 1,
            "path": self.target.name,
            "interval": [1.0, 3.5],
            "kind": "repeat",
            "source": "lrf",
            "reference": {
                "path": self.reference.name,
                "source": "original",
                "interval": [4, 6.5],
                "protected": True,
            },
        }
        self.result = {
            "volume": "Test",
            "analyzed": 2,
            "potential_bytes": 0,
            "version_bytes": 10,
            "complete": True,
            "skipped": [],
            "errors": [],
            "warnings": [],
            "excluded": [],
            "queue": [self.row],
        }
        self.inventory()
        self.session = Session(self.db, self.home, self.result)
        self.item = self.session.snapshot()["items"][0]
        self.media = "/media/" + self.item["cards"][0]["id"] + "/"
        self.body = {"key": self.item["key"], "revision": 0, "choice": "keep", "trim": None}

    def inventory(self):
        meta = {"duration": "7", "streams": [{"codec_type": "video"}, {"codec_type": "audio"}]}
        proxy = {"path": self.proxy.name, "stamp": catalog.stamp(self.proxy.stat())}
        with self.db:
            self.db.execute("UPDATE roots SET complete=1")
            for f in (self.target, self.reference):
                self.db.execute(
                    """INSERT OR REPLACE INTO clips
                    (root,path,generation,size,stamp,protections,companions,metadata,lrf)
                    VALUES ('Test',?,1,?,?,?,'[]',?,?)""",
                    (
                        f.name,
                        f.stat().st_size,
                        catalog.stamp(f.stat()),
                        '["locked"]' if f == self.reference else "[]",
                        json.dumps(meta),
                        json.dumps(proxy) if f == self.target else None,
                    ),
                )

    def launch(self, **options):
        self.server = WatchedServer(self.session, **options)
        self.addCleanup(self.server.server_close)
        t = threading.Thread(target=self.server.serve_forever, args=(0.02,), daemon=True)
        t.start()
        self.addCleanup(t.join, 3)
        self.addCleanup(self.server.shutdown)
        self.auth = {"X-Review-Token": self.server.token}
        self.servers = [*getattr(self, "servers", ()), self.server]
        self.addCleanup(self.servers.clear)

    def settle(self):
        """Wait until no request is at work. A command does not wait for the catalog.

        An open page can still send a request, so first wait for what it shows at the end.
        """
        for server in getattr(self, "servers", ()):
            # The server accepts in order, so after this answer it knows each earlier request.
            with socket.create_connection(server.server_address, 30) as last:
                last.sendall(f"GET /favicon.ico HTTP/1.0\r\nHost: {server.host}\r\n\r\n".encode())
                self.assertTrue(last.makefile("rb").read())
            with server.changed:
                self.assertTrue(server.changed.wait_for(server.idle, 60), "A request hangs.")

    def request(self, path, headers=None, body=None, method="GET"):
        conn = http.client.HTTPConnection(*self.server.server_address, timeout=30)
        try:
            conn.request(method, path, body=body, headers=headers or {})
            response = conn.getresponse()
            return response.status, dict(response.getheaders()), response.read()
        finally:
            conn.close()


class ReviewTests(ReviewFixture):
    def test_cleanup_drains_a_request_whose_page_is_closed(self):
        self.launch(library_only=True)
        began, release = threading.Event(), threading.Event()
        finished, workers = [], []

        def slow(body):
            worker = threading.current_thread()
            join = worker.join

            def release_and_join():
                release.set()
                join(10)

            # Hold the request until teardown joins its worker, even though the client has gone.
            with patch.object(worker, "join", release_and_join):
                workers.append((worker, join))
                began.set()
                if release.wait(10):
                    finished.append(body)
            return {}

        self.server.library.request = slow
        page = http.client.HTTPConnection(*self.server.server_address, timeout=10)
        try:
            page.request(
                "POST",
                "/api/library",
                "{}",
                {**self.auth, "Origin": self.server.origin, "Content-Type": "application/json"},
            )
            page.close()
            self.assertTrue(began.wait(10))
            self.assertTrue(self.doCleanups())
            self.assertEqual(finished, [{}])
            self.assertFalse(workers[0][0].is_alive())
        finally:
            release.set()
            page.close()
            for worker, join in workers:
                join(10)
                self.assertFalse(worker.is_alive())

    def test_settle_waits_for_a_request_whose_page_is_closed(self):
        self.launch(library_only=True)
        began, finish, done = threading.Event(), threading.Event(), []

        def slow(body):
            began.set()
            finish.wait(10)
            done.append(body)
            return {}

        self.server.library.request = slow
        # A connection without a request does not count.
        silent = socket.create_connection(self.server.server_address)
        self.addCleanup(silent.close)
        self.settle()
        page = http.client.HTTPConnection(*self.server.server_address)
        headers = {"Origin": self.server.origin, "Content-Type": "application/json"}
        page.request("POST", "/api/library", "{}", {**self.auth, **headers})
        page.close()
        command = threading.Thread(target=self.settle, daemon=True)
        command.start()
        self.assertTrue(began.wait(10))
        command.join(0.1)
        self.assertTrue(command.is_alive())
        finish.set()
        command.join(10)
        self.assertFalse(command.is_alive())
        self.assertEqual(done, [{}])

    @unittest.skipUnless(shutil.which("ffmpeg"), "Requires FFmpeg")
    def test_missing_duration_hint(self):
        def hint(metadata):
            self.db.execute("UPDATE clips SET metadata=?", (metadata,))
            _, report = visual.collect_features(
                self.db,
                "Test",
                Budget(self.home),
                samples=1,
                extractor=None,
                namespace="",
                version_prefix="",
            )
            result = dict(self.result, queue=[], warnings=report["warnings"])
            return Session(self.db, self.home, result).summary["review_hint"]

        self.assertIn("light scan", hint(None))
        advice = hint(json.dumps({"duration": None, "streams": []}))
        self.assertNotIn("light scan", advice)
        self.assertIn("remuxed copy", advice)

    def test_local_origin_and_private_queue(self):
        self.launch()
        self.assertEqual(self.server.server_address[0], "127.0.0.1")
        code, headers, shell = self.request("/")
        self.assertEqual(code, 200)
        self.assertNotIn(self.server.token.encode(), shell)
        self.assertNotIn(self.target.name.encode(), shell)
        self.assertIn("frame-ancestors 'none'", headers["Content-Security-Policy"])
        for asset in ("/style.css", "/app.js"):
            self.assertEqual(self.request(asset)[0], 200)
        for headers in (
            {},
            {**self.auth, "Origin": "https://example.org"},
            {**self.auth, "Host": "example.org"},
            {**self.auth, "Sec-Fetch-Site": "cross-site"},
        ):
            self.assertEqual(self.request("/api/queue", headers)[0], 403)
        status, headers, payload = self.request("/api/queue", self.auth)
        self.assertEqual(status, 200)
        self.assertEqual(headers["Cache-Control"], "no-store")
        self.assertNotIn(str(self.root).encode(), payload)
        cards = json.loads(payload)["items"][0]["cards"]
        self.assertTrue(cards[0]["audio"] and cards[0]["preview"] and cards[1]["protected"])
        self.assertEqual(self.request("/media/" + "a" * 32 + "/original")[0], 404)
        self.assertEqual(self.request(self.media + "../../work/catalog.sqlite", self.auth)[0], 404)
        self.assertEqual(self.request("/api/metrics")[0], 403)
        self.server.expires = 0
        self.assertEqual(self.request(self.media + "lrf")[0], 410)

    def test_seek_and_head(self):
        self.launch()
        original = self.media + "original"
        code, headers, data = self.request(original, {"Range": "bytes=2-4"})
        self.assertEqual((code, data, headers["Content-Range"]), (206, b"234", "bytes 2-4/10"))
        self.assertEqual(self.request(original, {"Range": "bytes=-2"})[2], b"89")
        self.assertEqual(self.request(original, {"Range": "bytes=7-"})[2], b"789")
        self.assertEqual(byte_range("bytes=0-99", 10), (0, 9))
        code, headers, data = self.request(original, method="HEAD")
        self.assertEqual((code, headers["Content-Length"], data), (200, "10", b""))
        self.assertEqual(self.request(self.media + "lrf")[2], b"preview")
        for bad in ("bytes=10-", "bytes=4-1", "bytes=-0", "bytes=1-2,6-7", "bytes=-"):
            status, headers, data = self.request(original, {"Range": bad})
            self.assertEqual((status, headers["Content-Range"], data), (416, "bytes */10", b""))

    def test_mark_authorization_history_and_reopen(self):
        self.launch()
        headers = {**self.auth, "Content-Type": "application/json", "Origin": self.server.origin}

        def post(h=headers):
            return self.request("/api/mark", h, json.dumps(self.body), "POST")

        for key in headers:
            self.assertEqual(post({k: v for k, v in headers.items() if k != key})[0], 403)
        self.assertEqual(post()[0], 200)
        self.assertEqual(post()[0], 409)
        for n, choice in enumerate(("trim", "delete", None), 1):
            self.body.update(
                choice=choice, revision=n, trim=[1.2, 2.75] if choice == "trim" else None
            )
            self.assertEqual(post()[0], 200)
            new = Session(self.db, self.home, self.result).snapshot()["items"][0]
            self.assertNotEqual(new["cards"][0]["id"], self.item["cards"][0]["id"])
            self.assertEqual(
                new["decision"], {"revision": n + 1, "choice": choice, "trim": self.body["trim"]}
            )
        self.assertEqual(self.target.read_bytes(), b"0123456789")
        self.assertEqual(self.reference.read_bytes(), b"reference")
        self.assertEqual(self.proxy.read_bytes(), b"preview")

    def test_bad_ranges_unknown_targets_and_protection(self):
        for bad in (
            {"key": self.item["cards"][1]["id"]},
            {"revision": True},
            {"choice": "apply"},
            {"trim": [1, 2]},
            {"path": "../extra.mp4"},
        ):
            with self.assertRaises(ValueError):
                self.session.mark({**self.body, **bad})
        for bad in ([], None, [0, 2], [2, 4], [2, 2], [3, 2], [True, 3], [1, float("nan")]):
            with self.assertRaises(ValueError):
                self.session.mark(dict(self.body, choice="trim", trim=bad))
        self.row["path"] = self.reference.name
        with self.assertRaises(Stale):
            Session(self.db, self.home, self.result)

    def test_change_rejects_playback_and_marks(self):
        self.launch()
        self.proxy.unlink()
        self.proxy.symlink_to(self.target)
        self.assertEqual(self.request(self.media + "lrf")[0], 409)
        with self.assertRaises(OSError):
            self.session.mark(self.body)
        self.target.write_bytes(b"replaced")
        self.assertEqual(self.request(self.media + "original")[0], 409)
        self.assertEqual(self.session.snapshot()["items"][0]["decision"]["revision"], 0)

    def test_rescan_and_shifted_reference(self):
        self.session.mark(self.body)
        self.row["reference"]["interval"] = [5, 7.5]
        changed = Session(self.db, self.home, self.result)
        self.assertIsNone(changed.snapshot()["items"][0]["decision"]["choice"])
        catalog.begin(self.db, "Test", self.root, False)
        with self.assertRaises(Stale):
            self.session.snapshot()
        with self.assertRaises(Stale):
            changed.mark(dict(self.body, key=next(iter(changed.items))))

    @unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "FFmpeg unavailable")
    def test_synthetic_preview_with_audio(self):
        subprocess.run(
            [
                "ffmpeg",
                "-v",
                "error",
                "-y",
                "-f",
                "lavfi",
                "-i",
                "testsrc2=size=160x90:rate=24:duration=4",
                "-f",
                "lavfi",
                "-i",
                "sine=frequency=440:duration=4",
                "-f",
                "lavfi",
                "-i",
                "sine=frequency=880:duration=4",
                "-map",
                "0:v",
                "-map",
                "1:a",
                "-map",
                "2:a",
                "-threads",
                "1",
                "-c:v",
                "libx264",
                "-c:a",
                "aac",
                self.target,
            ],
            check=True,
        )
        subprocess.run(
            [
                "ffmpeg",
                "-v",
                "error",
                "-y",
                "-i",
                self.target,
                "-an",
                "-c:v",
                "copy",
                "-f",
                "mp4",
                self.proxy,
            ],
            check=True,
        )
        self.inventory()
        meta = {
            "duration": "4",
            "streams": [{"codec_type": "video"}, {"codec_type": "audio"}, {"codec_type": "audio"}],
        }
        with self.db:
            self.db.execute(
                "UPDATE clips SET metadata=? WHERE path=?", (json.dumps(meta), self.target.name)
            )
        self.session = Session(self.db, self.home, self.result)
        self.launch()
        url = "/media/" + next(iter(self.session.sources)) + "/"
        self.assertTrue(self.request(url + "poster")[2].startswith(b"\xff\xd8"))
        status, _, data = self.request(url + "clip/0")
        self.assertEqual(status, 200)
        check = subprocess.run(
            [
                "ffprobe",
                "-v",
                "error",
                "-show_entries",
                "stream=codec_name:format=duration",
                "-of",
                "json",
                "pipe:0",
            ],
            input=data,
            capture_output=True,
            check=True,
        )
        info = json.loads(check.stdout)
        self.assertEqual([s["codec_name"] for s in info["streams"]], ["h264", "aac"])
        self.assertAlmostEqual(float(info["format"]["duration"]), 2.5, delta=0.1)
        self.assertEqual(self.request(url + "clip/1")[0], 404)

        def frequency(suffix):
            status, _, video = self.request(url + suffix)
            self.assertEqual(status, 200)
            audio = subprocess.check_output(
                [
                    "ffmpeg",
                    "-v",
                    "error",
                    "-i",
                    "pipe:0",
                    "-map",
                    "0:a:0",
                    "-ac",
                    "1",
                    "-ar",
                    "8000",
                    "-f",
                    "s16le",
                    "pipe:1",
                ],
                input=video,
                timeout=10,
            )
            samples = array.array("h", audio)
            if sys.byteorder != "little":
                samples.byteswap()
            # Count upward zero crossings in one second, away from codec priming.
            self.assertGreaterEqual(len(samples), 12001)
            return sum(x <= 0 < y for x, y in zip(samples[4000:12000], samples[4001:12001]))

        self.assertAlmostEqual(frequency("clip/0/track/2"), 880, delta=2)
        self.assertAlmostEqual(frequency("clip/0/track/1"), 440, delta=2)
        self.assertAlmostEqual(frequency("clip/0/track/2"), 880, delta=2)
        self.assertAlmostEqual(frequency("context/0/track/2"), 880, delta=2)
        for bad in (
            "clip/0/track/0",
            "clip/0/track/3",
            "clip/0/track/-1",
            "original/track/1",
            "poster/track/1",
        ):
            self.assertEqual(self.request(url + bad, self.auth)[0], 404, bad)
        moved = self.root.rename(self.home.parent / "disconnected")
        try:
            self.assertEqual(self.request(url + "context/0/track/2")[0], 409)
            self.assertEqual(self.request(url + "original")[0], 409)
            self.assertEqual(self.request("/api/queue", self.auth)[0], 409)
        finally:
            moved.rename(self.root)
        self.assertAlmostEqual(frequency("context/0/track/2"), 880, delta=2)
        self.target.write_bytes(b"changed")
        self.assertEqual(self.request(url + "clip/0")[0], 409)
        self.assertEqual(self.request(url + "context/0/track/2")[0], 409)
        self.assertEqual(self.request(url + "poster")[0], 409)
