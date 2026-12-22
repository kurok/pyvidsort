"""Exercise the live RSS guard using two disposable Python processes and no model."""

import fcntl
import json
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from unittest.mock import patch

from pyvidsort import local_model as model

WORKER = """
import fcntl, sys, time
with open(sys.argv[1], 'w') as lock:
    fcntl.flock(lock, fcntl.LOCK_EX)
    print('ready', flush=True)
    if sys.stdin.readline():
        block = b'w' * (20 << 20)
        time.sleep(8)
"""

SERVER = """
import os, subprocess, sys, time
from http.server import BaseHTTPRequestHandler, HTTPServer
worker = subprocess.Popen(
    [sys.executable, '-I', '-c', sys.argv[1], sys.argv[2]],
    stdin=subprocess.PIPE, stdout=subprocess.PIPE,
)
assert worker.stdout.readline().strip() == b'ready'

class Handler(BaseHTTPRequestHandler):
    def do_POST(self):
        assert self.path == '/api/generate'
        block = b's' * (20 << 20)
        worker.stdin.write(b'grow\\n')
        worker.stdin.flush()
        time.sleep(7)

host, port = os.environ['OLLAMA_HOST'].split(':')
with HTTPServer((host, int(port)), Handler) as server:
    print('Ollama cloud disabled: true')
    print('Listening on ' + os.environ['OLLAMA_HOST'], flush=True)
    server.handle_request()
"""


def trial(hold_seconds=2):
    # Only substitute the executable. Exercise the private group, request,
    # background sampler, interruption reason and cleanup used by the CLI.
    launch = subprocess.Popen
    with tempfile.TemporaryDirectory() as home:
        lock = Path(home) / "worker.lock"

        def serve(command, **kwargs):
            assert command == [sys.executable, "serve"]
            return launch([sys.executable, "-I", "-c", SERVER, WORKER, str(lock)], **kwargs)

        report = {}
        with (
            patch.dict(os.environ, OLLAMA_MODELS=home),
            patch.object(model.shutil, "which", return_value=sys.executable),
            patch.object(model.subprocess, "Popen", side_effect=serve),
        ):
            try:
                with model.local(home, time.monotonic() + 15) as runtime:
                    before = model.group_rss(runtime.process.pid)
                    limit = (before + model.MIB - 1) // model.MIB + 30
                    runtime.monitor(limit, report)
                    start = time.monotonic()
                    cpu = time.process_time()
                    time.sleep(hold_seconds)
                    idle_cpu = time.process_time() - cpu
                    elapsed = time.monotonic() - start
                    samples = report["runtime_memory"]["samples"]
                    started = time.monotonic()
                    runtime.call("generate", {"stream": False})
            except model.Unavailable as exc:
                if "--max-mib" not in str(exc):
                    raise
            else:
                raise AssertionError("Runtime did not stop on aggregate memory pressure.")
        shutdown = time.monotonic() - started
        stats = report["runtime_memory"]
        assert stats["limit_exceeded"] and stats["peak_rss_bytes"] > limit * model.MIB
        assert runtime.process.returncode is not None
        assert list(Path(home).iterdir()) == [lock]
        with lock.open() as probe:
            until = time.monotonic() + 1
            while True:
                try:
                    fcntl.flock(probe, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    break
                except BlockingIOError:
                    if time.monotonic() >= until:
                        raise AssertionError("Runner survived the memory stop.") from None
                    time.sleep(0.01)
        return {
            "baseline_rss_bytes": before,
            "max_mib": limit,
            "idle_elapsed_seconds": round(elapsed, 6),
            "idle_controller_cpu_seconds": round(idle_cpu, 6),
            "idle_samples_including_initial": samples,
            "request_to_shutdown_seconds": round(shutdown, 6),
            **stats,
        }


if __name__ == "__main__":
    print(json.dumps([trial() for _ in range(3)], indent=2))
