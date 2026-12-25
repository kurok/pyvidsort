"""Private, loopback-only playback and segment decisions."""

import io
import json
import mimetypes
import os
import re
import secrets
import select
import socket
import sqlite3
import subprocess
import tempfile
import threading
import time
from contextlib import ExitStack, contextmanager
from functools import lru_cache
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from . import catalog, commands, flush, inspection, needs
from .cleanup import Cleanup
from .commands import Lines
from .library_web import Library
from .purge import Purge
from .resources import MediaBusy, media_job, usage
from .review import Stale
from .web_plans import Basket
from .workspace import Workspace

STATIC = Path(__file__).with_name("static")
WORK_FOLDER = (
    '<p class="workFolder" role="note">The commands on this page do not name your work directory. '
    "Add <code>--work-dir</code> and its folder to each command that you copy.</p>"
)
ASSETS = {
    "/text.js": ("text.js", "text/javascript"),
    "/workspace.js": ("workspace.js", "text/javascript"),
    "/workspace-nav.js": ("workspace-nav.js", "text/javascript"),
    "/workspace.css": ("workspace.css", "text/css"),
    "/storage.js": ("storage.js", "text/javascript"),
    "/storage.css": ("storage.css", "text/css"),
    "/": ("index.html", "text/html; charset=utf-8"),
    "/library.js": ("library.js", "text/javascript"),
    "/basket.js": ("basket.js", "text/javascript"),
    "/inspect.js": ("inspect.js", "text/javascript"),
    "/inspect.css": ("inspect.css", "text/css"),
    "/library.css": ("library.css", "text/css"),
    "/purge.js": ("purge.js", "text/javascript"),
    "/app.js": ("app.js", "text/javascript"),
    "/style.css": ("style.css", "text/css"),
}
PREVIEW_SECONDS = 12


def byte_range(header, size):
    """A single inclusive RFC byte range, including open ends and suffixes."""
    if header is None:
        return 0, size - 1
    match = re.fullmatch(r"bytes=(\d{0,20})-(\d{0,20})", header.strip())
    if not match or not any(match.groups()):
        raise ValueError("Unsupported byte range")
    left, right = match.groups()
    start = int(left) if left else max(0, size - int(right))
    end = min(int(right), size - 1) if left and right else size - 1
    if not 0 <= start <= end < size:
        raise ValueError("Unsatisfiable byte range")
    return start, end


def for_page(value):
    """Mark the real lines of messages with a zero character, which no file name can hold.

    Any other text can contain a line break of a file name. The page writes that one out.
    """
    if isinstance(value, Lines):
        # A page with this hint has its own one at the top.
        lines = [for_page(line) for line in value.lines if line != commands.ADD_PLACE]
        text = "\0".join(lines)
        for words, instead in commands.PAGE_WORDS.items():
            text = text.replace(words, instead)
        return text
    if isinstance(value, str):
        return value.replace("\0", r"\u0000")
    if isinstance(value, dict):
        return {key: for_page(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [for_page(item) for item in value]
    return value


class Server(ThreadingHTTPServer):
    daemon_threads = True
    request_queue_size = 32

    def __init__(
        self,
        session,
        port=0,
        allow_cleanup=False,
        restore_only=False,
        allow_purge=False,
        library_only=False,
    ):
        if not 0 <= port <= 65535:
            raise ValueError("Port must be between 0 and 65535")
        self.workspace = session if isinstance(session, Workspace) else None
        if allow_purge and (allow_cleanup or restore_only):
            raise ValueError("Purge requires its own session.")
        if library_only and (allow_cleanup or restore_only or allow_purge):
            raise ValueError("Library requires its own session.")
        if self.workspace and (library_only or allow_purge or restore_only):
            raise ValueError("Workspace requires its own session.")
        self.token = secrets.token_urlsafe(32)
        self.expires = time.monotonic() + 8 * 3600
        self.decoder = threading.Lock()
        self.preview_slots = threading.BoundedSemaphore(8)
        self.peer = threading.local()
        self.poster = lru_cache(maxsize=64)(self._render)
        self.clip = lru_cache(maxsize=2)(self._render)
        if self.workspace:
            self.install_workspace()
        else:
            self.session = session
            self.library = Library(session) if library_only else None
            self.inspector = (
                None if library_only or allow_purge or restore_only else Library(session)
            )
            self.purge = Purge(session) if allow_purge else None
            self.cleanup = Cleanup(session, allow_cleanup, restore_only)
            self.basket = Basket(self.cleanup) if allow_cleanup else None
        super().__init__(("127.0.0.1", port), Handler)
        self.host = "127.0.0.1:" + str(self.server_port)
        self.origin = "http://" + self.host

    def install_workspace(self):
        self.poster.cache_clear()
        self.clip.cache_clear()
        self.session = self.workspace.current
        self.library = self.inspector = self.purge = self.cleanup = self.basket = None
        if self.session:
            self.library = Library(self.workspace.library_session())
            self.inspector = Library(self.session)
            self.cleanup = Cleanup(self.session, self.workspace.args.allow_cleanup)
            self.basket = Basket(self.cleanup, preview_only=not self.cleanup.enabled)

    def media_session(self, token):
        if self.workspace and token in self.library.session.sources:
            return self.library.session
        return self.session

    @contextmanager
    def preview_slot(self, connection):
        if not self.preview_slots.acquire(blocking=False):
            raise MediaBusy("Preview queue is full. Retry in a moment.")
        try:
            deadline = min(time.monotonic() + 12, self.expires)
            while True:
                if select.select([connection], [], [], 0)[0] and not connection.recv(
                    1, socket.MSG_PEEK
                ):
                    raise BrokenPipeError
                if time.monotonic() >= deadline:
                    raise MediaBusy("Preview queue timed out. Retry the preview.")
                if self.decoder.acquire(timeout=0.075):
                    break
            self.peer.socket = connection
            try:
                yield
            finally:
                del self.peer.socket
                self.decoder.release()
        finally:
            self.preview_slots.release()

    def run_decoder(self, command, descriptors, timeout):
        with subprocess.Popen(
            command, pass_fds=descriptors, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL
        ) as child:
            try:
                limit = time.monotonic() + timeout
                while child.poll() is None:
                    connection = getattr(self.peer, "socket", None)
                    if (
                        connection
                        and select.select([connection], [], [], 0)[0]
                        and not connection.recv(1, socket.MSG_PEEK)
                    ):
                        raise BrokenPipeError
                    if time.monotonic() >= min(limit, self.expires):
                        raise subprocess.TimeoutExpired(command, timeout)
                    try:
                        child.wait(timeout=0.075)
                    except subprocess.TimeoutExpired:
                        continue
                if child.returncode:
                    raise subprocess.CalledProcessError(child.returncode, command)
            finally:
                if child.poll() is None:
                    child.kill()
                    child.wait()

    def _render(self, token, chunk, context=False, track=None):
        session = self.media_session(token)
        source = session.sources[token]
        start, end = source["interval"]
        if context:
            start, end = 0, source.get("duration", end)
        poster = chunk is None
        seek = (start + end) / 2 if poster else start + chunk * PREVIEW_SECONDS
        if seek >= end:
            raise KeyError(token)
        with (
            media_job(wait=1),
            ExitStack() as stack,
            tempfile.TemporaryDirectory(dir=self.session.home) as temp,
        ):
            output = Path(temp) / ("frame.jpg" if poster else "clip.mp4")
            # Decode the validated low-resolution picture when possible, but
            # always take compatibility audio from the camera original.
            preview = bool(source["lrf"]) and not context
            inputs = [stack.enter_context(session.opened(token, preview))]
            if preview and not poster:
                inputs.append(stack.enter_context(session.opened(token)))
            args = ["ffmpeg", "-nostdin", "-v", "error", "-filter_threads", "1"]
            for stream in inputs:
                args += [
                    "-threads",
                    "1",
                    "-ss",
                    str(seek),
                    "-protocol_whitelist",
                    "fd",
                    "-fd",
                    str(stream.fileno()),
                    "-i",
                    "fd:",
                ]
            args += [
                "-map",
                "0:V:0",
                "-sn",
                "-dn",
                "-map_metadata",
                "-1",
                "-map_chapters",
                "-1",
                "-threads",
                "1",
            ]
            if poster:
                args += [
                    "-an",
                    "-frames:v",
                    "1",
                    "-vf",
                    "scale=192:108:force_original_aspect_ratio=decrease",
                    "-q:v",
                    "5",
                ]
            else:
                args += [
                    "-map",
                    f"{len(inputs) - 1}:a:{track - 1}" if track else f"{len(inputs) - 1}:a:0?",
                    "-t",
                    str(min(end - seek, PREVIEW_SECONDS)),
                    "-vf",
                    "fps=24,scale=960:540:force_original_aspect_ratio=decrease:force_divisible_by=2",
                    "-pix_fmt",
                    "yuv420p",
                    "-c:v",
                    "libx264",
                    "-preset",
                    "veryfast",
                    "-crf",
                    "23",
                    "-maxrate",
                    "3M",
                    "-bufsize",
                    "6M",
                    "-c:a",
                    "aac",
                    "-b:a",
                    "128k",
                    "-movflags",
                    "+faststart",
                ]
            self.run_decoder(
                [*args, output], tuple(s.fileno() for s in inputs), 12 if poster else 45
            )
            if not output.exists() or not 0 < output.stat().st_size <= 8 * 1024 * 1024:
                raise ValueError("No playable preview")
            return output.read_bytes()

    def handle_error(self, request, client_address):
        # Never leak source paths or capabilities via default request diagnostics.
        print("Local review request interrupted.", flush=True)


class Handler(BaseHTTPRequestHandler):
    server_version = "pyvidsort"
    sys_version = ""
    timeout = 20

    def log_message(self, *args):
        pass

    def headers_for(self, status, kind, size, extra=None):
        self.started = True
        self.send_response(status)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(size))
        self.send_header("Cache-Control", "no-store")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Cross-Origin-Resource-Policy", "same-origin")
        self.send_header(
            "Content-Security-Policy",
            "default-src 'self'; frame-ancestors 'none'; base-uri 'none'; object-src 'none'; form-action 'none'",
        )
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()

    @property
    def home(self):
        return (self.server.workspace or self.server.session).home

    def html(self, name):
        """Return a page. It says once if its commands need the option for the work folder."""
        page = (STATIC / name).read_text(encoding="utf-8")
        if commands.place(self.home):
            page = page.replace("</header>", "</header>" + WORK_FOLDER, 1)
            # The cleanup plan covers the page and has most of its commands.
            body = '<div id="basketBody">'
            page = page.replace(body, WORK_FOLDER + body, 1)
        return page.encode()

    def respond(self, status, body, kind="application/json", extra=None):
        payload = body
        if not isinstance(body, bytes):
            payload = json.dumps(for_page(body))
            # A page does not show where the work folder is, so no command on it names that folder.
            # The path of a link can be the start of the real one, so begin with the longer path.
            for home in sorted({str(self.home), str(self.home.resolve())}, key=len, reverse=True):
                if place := commands.shell(["--work-dir", home]):
                    payload = payload.replace(json.dumps(" " + place)[1:-1], "")
                payload = payload.replace(json.dumps(repr(home))[1:-1], "the work directory")
            payload = payload.encode()
        self.headers_for(status, kind, len(payload), extra)
        if self.command != "HEAD":
            self.wfile.write(payload)

    def stream(self, f, size, kind):
        header = self.headers.get("Range")
        try:
            start, end = byte_range(header, size)
        except ValueError:
            self.respond(416, b"", kind, {"Content-Range": f"bytes */{size}"})
            return
        length = end - start + 1
        extra = {"Accept-Ranges": "bytes"}
        if header:
            extra["Content-Range"] = f"bytes {start}-{end}/{size}"
        self.headers_for(206 if header else 200, kind, length, extra)
        if self.command == "HEAD":
            return
        f.seek(start)
        while length:
            part = f.read(min(length, 128 * 1024))
            if not part:
                break
            self.wfile.write(part)
            length -= len(part)

    def serve_media(self, token, kind, chunk, track):
        srv = self.server
        session = srv.media_session(token)
        source = session.sources[token]
        if track is not None:
            track = int(track)
            if not 1 <= track <= source.get("audio_tracks", 0):
                raise KeyError(token)
        if kind in ("original", "lrf"):
            mime = (
                "video/mp4"
                if kind == "lrf"
                else mimetypes.guess_type("clip" + catalog.suffix(source["path"]))[0]
                or "application/octet-stream"
            )
            with session.opened(token, kind == "lrf") as f:
                self.stream(f, os.fstat(f.fileno()).st_size, mime)
            return
        # A cache hit still requires current, checked media.
        context = kind.startswith("context/")
        with (
            srv.preview_slot(self.connection),
            session.opened(token, bool(source["lrf"]) and not context),
        ):
            data = (
                srv.poster(token, None)
                if kind == "poster"
                else srv.clip(token, int(chunk), context, track)
            )
        if kind == "poster":
            self.respond(200, data, "image/jpeg")
        else:
            self.stream(io.BytesIO(data), len(data), "video/mp4")

    def dispatch(self):
        srv = self.server
        origin = self.headers.get("Origin")
        if self.headers.get_all("Host") != [srv.host] or (origin and origin != srv.origin):
            return self.respond(403, {"error": "Local session only"})
        if time.monotonic() >= srv.expires:
            return self.respond(410, {"error": "Session expired. Restart review."})
        if self.command == "GET" and self.path == "/favicon.ico":
            return self.respond(204, b"")
        if (
            srv.workspace
            and self.command != "POST"
            and self.path in ("/", "/library", "/storage", "/review", "/cleanup")
        ):
            page = {
                "/": "workspace.html",
                "/library": "library.html",
                "/storage": "library.html",
            }.get(self.path, "index.html")
            return self.respond(200, self.html(page), "text/html; charset=utf-8")
        if self.command != "POST" and self.path in ASSETS:
            filename, kind = ASSETS[self.path]
            if self.path == "/" and srv.library:
                filename = "library.html"
            if filename.endswith(".html"):
                return self.respond(200, self.html(filename), kind)
            return self.respond(200, (STATIC / filename).read_bytes(), kind)
        if self.headers.get("Sec-Fetch-Site", "same-origin") not in ("same-origin", "none"):
            return self.respond(403, {"error": "Cross-origin request refused"})
        if srv.workspace and self.path == "/api/workspace":
            if not secrets.compare_digest(
                self.headers.get("X-Review-Token", "").encode(), srv.token.encode()
            ):
                return self.respond(403, {"error": "Open the private workspace link."})
            if self.command == "GET":
                return self.respond(200, srv.workspace.request(srv))
            if (
                self.command != "POST"
                or origin != srv.origin
                or self.headers.get_content_type() != "application/json"
            ):
                return self.respond(403, {"error": "Local JSON requests only"})
            length = int(self.headers.get("Content-Length", "0"))
            if not 0 < length <= 512 or self.headers.get("Transfer-Encoding"):
                return self.respond(413, {"error": "Invalid request size"})
            body = json.loads(self.rfile.read(length))
            if not isinstance(body, dict):
                raise ValueError("Expected an object.")
            return self.respond(200, srv.workspace.request(srv, body))
        if srv.workspace:
            with srv.workspace.using_session():
                return self.session_request(srv, origin)
        return self.session_request(srv, origin)

    def session_request(self, srv, origin):
        route = re.fullmatch(
            r"/media/([A-Za-z0-9_-]{32})/(original|lrf|poster|(?:clip|context)/(\d{1,6})(?:/track/([1-9]\d{0,3}))?)",
            self.path,
        )
        if route and self.command != "POST":
            return self.serve_media(*route.groups())
        if not secrets.compare_digest(
            self.headers.get("X-Review-Token", "").encode(), srv.token.encode()
        ):
            return self.respond(403, {"error": "Open the private link printed by pyvidsort."})
        if self.command == "GET" and self.path == "/api/metrics":
            cpu, rss = usage()
            return self.respond(200, {"cpu_seconds": cpu, "peak_rss_bytes": rss})
        if srv.library and (not srv.workspace or self.path == "/api/library"):
            if self.command != "POST" or self.path != "/api/library":
                return self.respond(403, {"error": "Library session only."})
            if origin != srv.origin or self.headers.get_content_type() != "application/json":
                return self.respond(403, {"error": "Local JSON requests only"})
            length = int(self.headers.get("Content-Length", "0"))
            if not 0 < length <= 32768 or self.headers.get("Transfer-Encoding"):
                return self.respond(413, {"error": "Invalid request size"})
            return self.respond(200, srv.library.request(json.loads(self.rfile.read(length))))
        if self.path == "/api/batch":
            if (
                self.command != "POST"
                or not srv.basket
                or origin != srv.origin
                or self.headers.get_content_type() != "application/json"
            ):
                return self.respond(403, {"error": "Requires an explicit cleanup session."})
            length = int(self.headers.get("Content-Length", "0"))
            if not 0 < length <= 4096 or self.headers.get("Transfer-Encoding"):
                return self.respond(413, {"error": "Invalid request size"})
            body = json.loads(self.rfile.read(length))
            if not srv.cleanup.enabled and (
                not isinstance(body, dict)
                or body.get("action") not in ("list", "preview", "cancel")
            ):
                return self.respond(403, {"error": "Cleanup is in preview mode."})
            return self.respond(200, srv.basket.request(body))
        if self.command == "GET" and self.path == "/api/queue":
            return self.respond(
                200,
                {
                    **inspection.queue(srv.session, srv.session.snapshot()),
                    "chunk": PREVIEW_SECONDS,
                    "restore_only": srv.cleanup.restore_only,
                    "purge_only": bool(srv.purge),
                },
            )
        if self.command == "GET" and self.path == "/api/purge" and srv.purge:
            return self.respond(200, srv.purge.listing())
        if self.command == "GET" and self.path == "/api/cleanup":
            report = srv.cleanup.preview()
            batch = srv.basket.running if srv.basket else None
            if report.get("busy") and batch:
                report["batch"] = batch[0]
            return self.respond(200, report)
        if self.command == "GET" and self.path == "/api/progress":
            return self.respond(200, {"busy": srv.cleanup.progress})
        purge_paths = ("/api/purge/preview", "/api/purge/confirm", "/api/purge/cancel")
        if self.command == "POST" and self.path in (
            "/api/mark",
            "/api/cleanup",
            "/api/inspect",
            *purge_paths,
        ):
            if (self.path in purge_paths) != bool(srv.purge):
                return self.respond(403, {"error": "This action requires a separate session."})
            if self.path == "/api/cleanup" and not (
                srv.cleanup.enabled or srv.cleanup.restore_only
            ):
                return self.respond(403, {"error": "Cleanup is in preview mode."})
            if origin != srv.origin or self.headers.get_content_type() != "application/json":
                return self.respond(403, {"error": "Local JSON requests only"})
            length = int(self.headers.get("Content-Length", "0"))
            if not 0 < length <= 2048 or self.headers.get("Transfer-Encoding"):
                return self.respond(413, {"error": "Invalid request size"})
            body = json.loads(self.rfile.read(length))
            if srv.purge:
                handle = dict(
                    zip(purge_paths, (srv.purge.preview, srv.purge.commit, srv.purge.cancel))
                )
                return self.respond(200, handle[self.path](body))
            if self.path == "/api/inspect":
                if (
                    not srv.inspector
                    or not isinstance(body, dict)
                    or body.get("action") not in ("choice", "undo-choice", "verify")
                ):
                    return self.respond(403, {"error": "Unavailable in this session."})
                return self.respond(200, srv.inspector.request(body))
            if self.path == "/api/cleanup":
                return self.respond(200, srv.cleanup.commit(body))
            return self.respond(200, srv.session.mark(body))
        raise KeyError(self.path)

    def do_GET(self):
        self.started = False
        try:
            self.dispatch()
        except (BrokenPipeError, ConnectionResetError, TimeoutError):
            return
        except KeyError:
            if not self.started:
                self.respond(404, {"error": "Unknown resource"})
        except MediaBusy as exc:
            if not self.started:
                self.respond(409, {"error": str(exc)})
        except sqlite3.Error as exc:
            if not self.started:
                text = str(exc)
                if not isinstance(exc, flush.Unstored):
                    text = "Local catalog or decision store unavailable" + (
                        flush.damaged(exc, self.home) + "."
                    )
                self.respond(503, {"error": text})
        except (OSError, Stale) as exc:
            if not self.started:
                self.respond(
                    409,
                    {
                        "error": str(exc)
                        if isinstance(exc, Stale)
                        else needs.explain(exc, "Media unavailable or changed. Rescan and restart.")
                    },
                )
        except (ValueError, subprocess.SubprocessError):
            if not self.started:
                self.respond(400, {"error": "Invalid request or unavailable preview"})

    do_HEAD = do_GET
    do_POST = do_GET


def serve(
    session, port, allow_cleanup=False, restore_only=False, allow_purge=False, library_only=False
):
    with Server(session, port, allow_cleanup, restore_only, allow_purge, library_only) as server:
        print(
            "Workspace. Cleanup requires confirmation."
            if server.workspace and allow_cleanup
            else "Workspace. Cleanup preview only."
            if server.workspace
            else "Library session. Changes affect local metadata only."
            if library_only
            else "Permanent purge session. Each removal needs fresh confirmation."
            if allow_purge
            else "Restore only."
            if restore_only
            else "Cleanup enabled. Confirm each action in the browser."
            if allow_cleanup
            else "Cleanup preview only."
        )
        print(
            (
                "Workspace"
                if server.workspace
                else "Library"
                if library_only
                else "Purge"
                if allow_purge
                else f"Review {len(session.items)} segments"
            )
            + f" at {server.origin}/#{server.token}",
            flush=True,
        )
        print(
            "Private session · expires in 8 hours · Ctrl-C to stop. Marks never edit media.",
            flush=True,
        )
        try:
            server.timeout = 2
            while time.monotonic() < server.expires:
                server.handle_request()
            print("Review expired.")
        except KeyboardInterrupt:
            print("Review stopped.")
    return 0
