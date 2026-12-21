"""Exercise a dedicated server and runner without Ollama, weights or images."""

import fcntl
import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from pyvidsort import local_model as model

# The worker takes a lock before reporting readiness. It ignores graceful
# shutdown and expires on its own if a regression leaves it behind.
RUNNER = """
import fcntl, signal, sys, time
signal.signal(signal.SIGTERM, signal.SIG_IGN)
with open(sys.argv[1], 'w') as witness:
    fcntl.flock(witness, fcntl.LOCK_EX)
    print('ready', flush=True)
    time.sleep(8)
"""
SERVER = """
import os, subprocess, sys, time
worker = subprocess.Popen(
    [sys.executable, '-I', '-c', sys.argv[1], sys.argv[2]],
    stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
)
assert worker.stdout.readline() == b'ready\\n'
assert os.environ['OLLAMA_NO_CLOUD'] == '1'
print('Ollama cloud disabled: true')
print('Listening on ' + os.environ['OLLAMA_HOST'], flush=True)
time.sleep(12)
"""


class ModelShutdownTests(unittest.TestCase):
    def check_shutdown(self, early_exit):
        with tempfile.TemporaryDirectory() as folder:
            witness = Path(folder) / "worker.lock"
            launch = subprocess.Popen

            def start_server(args, **kwargs):
                self.assertEqual(args, [sys.executable, "serve"])
                return launch([sys.executable, "-I", "-c", SERVER, RUNNER, str(witness)], **kwargs)

            with (
                patch.dict(os.environ, OLLAMA_MODELS=folder),
                patch.object(model.shutil, "which", return_value=sys.executable),
                patch.object(model.subprocess, "Popen", side_effect=start_server),
                self.assertRaises(KeyboardInterrupt),
                model.local(folder, time.monotonic() + 10) as runtime,
            ):
                with witness.open() as probe, self.assertRaises(BlockingIOError):
                    fcntl.flock(probe, fcntl.LOCK_EX | fcntl.LOCK_NB)
                if early_exit:
                    runtime.process.terminate()
                    runtime.process.wait(timeout=2)
                    with self.assertRaises(model.Unavailable):
                        runtime.call("tags")
                raise KeyboardInterrupt

            self.assertIsNotNone(runtime.process.returncode)
            self.assertEqual(list(Path(folder).iterdir()), [witness])
            # The OS may still be delivering SIGKILL to the remaining runner.
            until = time.monotonic() + 1
            with witness.open() as probe:
                while True:
                    try:
                        fcntl.flock(probe, fcntl.LOCK_EX | fcntl.LOCK_NB)
                        break
                    except BlockingIOError:
                        if time.monotonic() >= until:
                            self.fail("The runner still holds its lock after shutdown")
                        time.sleep(0.01)

    def test_cancel_stops_runner_ignoring_termination(self):
        self.check_shutdown(early_exit=False)

    def test_cleanup_after_server_already_exited(self):
        self.check_shutdown(early_exit=True)
