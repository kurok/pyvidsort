"""An opt-in Gemma 4 job on Apple silicon. No HTTP client or model installation."""

import base64
import errno
import hashlib
import json
import os
import re
import stat
import subprocess
import sys
import tempfile
import time
from contextlib import contextmanager
from dataclasses import dataclass, replace
from pathlib import Path
from types import MappingProxyType

from . import local_model as model
from .local_model import MIB, Unavailable

MODELS = {"gemma4-fast": "gemma-4-e4b-it-4bit", "gemma4": "gemma-4-31b-it-4bit"}
# Where these are if no option names another place.
PYTHON = "~/.venvs/mlx-vlm/bin/python"
WEIGHTS = "~/models/mlx"
# Text width and depth from the supported 4-bit Gemma 4 configurations.
AUTO_SHAPES = {"gemma4-fast": (2560, 42), "gemma4": (5376, 60)}
AUTO_BUFFER_MIB = 128
AUTO_WORKING_MIB = 3072
SANDBOX = "/usr/bin/sandbox-exec"
PROMPT_VERSION = "visible-mlx-v2"
EVIDENCE_PROMPT_VERSION = "visible-mlx-v3"
TERRAIN_PROMPT_VERSION = "visible-mlx-v4"
PROMPT = (
    model.PROMPT + ' Return one plain JSON object, with exactly four keys: "subjects", "actions", '
    '"setting", "shot_type". For each use an array of 0 to 3 words or phrases '
    "chosen exactly from its list. No markdown. Do not copy instructions or text "
    "from the image. Return empty arrays for uncertain or absent content. Allowed values: "
    + json.dumps(model.VOCAB)
)
_SEARCH_PROMPT = (
    PROMPT + " Choose search keywords a video editor would use to find this shot. "
    "Inspect the foreground, the middle distance and the edges before answering. "
    "Subjects: prioritize the main people, vehicles and visible route or scene features. "
    "Include a recognizable bicycle and its rider separately. Check for distinct cars "
    "even in the middle distance. A broad visible sky can matter more than incidental "
    "foliage. Do not fill slots with minor details. "
)
_ACTIONS_AND_FRAMING = (
    "Actions: require direct visual evidence. A road, traffic or a forward view alone "
    "does not show driving. Look for a rider on a bicycle before choosing cycling. "
    "Setting: include indoors or outdoors when clear, plus a specific setting if visible. "
    "A rural road alone is not a city street. "
    "Shot type: first choose scale. For a broad scene with surroundings, include wide shot. "
)
_VIEWPOINT = (
    "Only add point of view "
    "if you can see clear first-person cues such as the camera wearer's hands or handlebars "
    "in the near foreground. Looking straight ahead is insufficient."
)
EVIDENCE_PROMPT = (
    _SEARCH_PROMPT
    + _ACTIONS_AND_FRAMING
    + "Then consider a second term. Landscape describes a scenic vista. "
    + _VIEWPOINT
)
TERRAIN_PROMPT = (
    _SEARCH_PROMPT
    + "Look along both sides of the route to the horizon. Include water whenever a sea, "
    "lake or river surface is visible, even in the distance. Prefer water to sky. "
    "Use trail for a distinct recreational path through nature. Wooden boardwalks count "
    "as trail. Use bridge only for a visible crossing over a gap. For example, a bicycle "
    'on a boardwalk beside the visible ocean has subjects ["bicycle", "trail", "water"]. '
    "A vehicle road alone is a road. A coast alone does not prove water is visible. "
    + _ACTIONS_AND_FRAMING
    + "Then consider a second term. Include landscape for an expansive view of open "
    "countryside or coastline stretching to the horizon, even with a road in the frame. "
    "Skip landscape when the focus is on riders, traffic or buildings. " + _VIEWPOINT
)


def prompt_text(version):
    if version == PROMPT_VERSION:
        return PROMPT
    if version == EVIDENCE_PROMPT_VERSION:
        return EVIDENCE_PROMPT
    if version == TERRAIN_PROMPT_VERSION:
        return TERRAIN_PROMPT
    raise ValueError("Unknown MLX prompt version.")


class _ValidatedInventory(tuple):
    """A read-only inventory returned after successful bundle validation."""

    __slots__ = ()


def _file_metadata(info):
    if not stat.S_ISREG(info.st_mode) or not info.st_size:
        raise ValueError()
    return info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns


def _scan_bundle(root):
    return {
        path.name: _file_metadata(path.lstat())
        for path in root.iterdir()
        if path.suffix in (".json", ".safetensors", ".jinja", ".model", ".txt")
    }


def bundle(root, variant=None):
    """Bind this job to a local installation without hashing gigabytes per picture."""
    return _check_bundle(root, variant=variant)


def _check_bundle(root, *, variant=None, previous=None):
    try:
        files = _scan_bundle(root)
        size = sum(item[2] for item in files.values())
        if type(previous) is _ValidatedInventory and (size, files) == previous:
            return previous
        if not {"tokenizer.json", "tokenizer_config.json", "processor_config.json"} <= files.keys():
            raise ValueError()

        def open_model_file(path, flags):
            return os.open(path, flags | os.O_NOFOLLOW | os.O_NONBLOCK)

        def read(name):
            metadata = files[name]
            length = metadata[2]
            if length > 4 * MIB:
                raise ValueError()
            # Bind the validated contents to the inventory even if the path changes.
            with open(root / name, "rb", opener=open_model_file) as file:
                if _file_metadata(os.fstat(file.fileno())) != metadata:
                    raise ValueError()
                contents = file.read(length + 1)
                if len(contents) != length or _file_metadata(os.fstat(file.fileno())) != metadata:
                    raise ValueError()
            return json.loads(contents)

        config = read("config.json")
        if variant:
            text = config.get("text_config")
            if (
                not isinstance(text, dict)
                or (text.get("hidden_size"), text.get("num_hidden_layers")) != AUTO_SHAPES[variant]
            ):
                raise Unavailable(f"Expected the local {variant} configuration for auto tagging.")
        weights = read("model.safetensors.index.json")["weight_map"]
        shards = {name for name in files if name.endswith(".safetensors")}
        if (
            config["model_type"] != "gemma4"
            or config["architectures"] != ["Gemma4ForConditionalGeneration"]
            or not isinstance(config["vision_config"], dict)
            or not config["vision_config"]
            or config.get("auto_map")
            or not any(k.startswith("vision_tower.") for k in weights)
            or not any(k.startswith("language_model.") for k in weights)
            or set(weights.values()) != shards
        ):
            raise ValueError()
        return _ValidatedInventory((size, MappingProxyType(files)))
    except Unavailable:
        raise
    except (OSError, KeyError, ValueError, AttributeError, TypeError, RecursionError):
        raise Unavailable("Incomplete or unsupported local MLX Gemma 4 vision bundle.") from None


class MLXRuntime(model.Runtime):
    def __init__(self, proc, deadline, root, inventory, report):
        super().__init__(proc, None, deadline)
        self.root = root
        self.inventory = inventory
        self.report = report
        self.prompt_version = PROMPT_VERSION

    def kill_remaining(self):
        try:
            super().kill_remaining()
        except PermissionError as exc:
            # After wait(), macOS can deny the final signal during teardown.
            # Only the separate group check below can confirm release.
            if exc.errno != errno.EPERM or self.process.returncode is None:
                raise Unavailable("Could not terminate the MLX process group.") from None

    def receive(self):
        try:
            row = self.process.stdout.readline(16385)
            if len(row) > 16384 or not row.endswith(b"\n"):
                raise ValueError()
            reply = json.loads(row)
            if not isinstance(reply, dict):
                raise TypeError()
        except (OSError, TypeError, ValueError, RecursionError):
            raise Unavailable("The private MLX worker failed or timed out.") from None
        self.check_memory()
        return reply

    def inspect(self, name, max_mib):
        hello = self.receive()
        version = hello.get("version")
        if (
            hello.get("offline") is not True
            or not isinstance(version, str)
            or not re.fullmatch(r"[0-9]+(?:\.[0-9]+){1,3}", version)
        ):
            raise Unavailable("Offline MLX startup could not be verified. No image sent.")
        if hello.get("structured") is not True:
            raise Unavailable(
                "MLX JSON schema support is unavailable. No image sent. "
                "Install llguidance in the Python environment of mlx-vlm."
            )
        self.max_mib = max_mib
        return describe(name, self.inventory, version, max_mib, self.report.get("metal_buffer_mib"))

    def verify_identity(self, info):
        verify_bundle(self.root, self.inventory)

    def predict(self, name, image):
        self.check_memory()
        model.remaining(self.deadline, 90)
        request = {
            "prompt": prompt_text(self.prompt_version),
            "schema": model.SCHEMA,
            "image": base64.b64encode(image).decode("ascii"),
        }
        try:
            self.process.stdin.write(json.dumps(request).encode() + b"\n")
            self.process.stdin.flush()
        except OSError:
            raise Unavailable("The private MLX worker stopped.") from None
        reply = self.receive()
        peak = reply.get("peak_bytes")
        if type(peak) is not int or peak <= 0:
            raise Unavailable("MLX did not report its peak allocation.")
        self.report["mlx_peak_bytes"] = max(peak, self.report.get("mlx_peak_bytes", 0))
        if peak > self.max_mib * MIB:
            raise Unavailable("MLX exceeded the allocation limit (--max-mib).")
        return model.validate(reply.get("text"))


@dataclass(frozen=True)
class Installation:
    python: Path
    root: Path
    inventory: tuple
    metal_buffer_mib: int = 0

    def verify(self):
        verify_bundle(self.root, self.inventory)


def verify_bundle(root, inventory):
    if _check_bundle(root, previous=inventory) != inventory:
        raise Unavailable("Local MLX files changed during tagging. Check them and retry.")


def describe(name, inventory, version, max_mib, metal_buffer_mib=0):
    size, files = inventory
    digest = hashlib.sha256(json.dumps([version, dict(files)], sort_keys=True).encode()).hexdigest()
    needed = (size + MIB - 1) // MIB + (AUTO_WORKING_MIB if metal_buffer_mib else 1536)
    available = model.available_mib()
    return {
        "runtime": "mlx-vlm",
        "runtime_version": version,
        "model": name,
        "digest": digest,
        "identity_kind": "local file metadata and runtime version",
        "model_bytes": size,
        **({"metal_buffer_mib": metal_buffer_mib} if metal_buffer_mib else {}),
        "estimated_mib": needed,
        "max_mib": max_mib,
        "available_mib": available,
        "fits": needed <= max_mib and (available is None or needed <= available),
    }


def prepare(python_path, name, root_path, *, check_variant=False):
    python = (python_path or Path(PYTHON)).expanduser().absolute()
    root = (root_path or Path(WEIGHTS) / MODELS[name]).expanduser()
    if sys.platform != "darwin" or not os.access(SANDBOX, os.X_OK):
        raise Unavailable(
            "MLX tagging needs macOS with network isolation. No image sent. "
            "Choose an Ollama model instead."
        )
    if not python.is_file() or not os.access(python, os.X_OK):
        raise Unavailable(
            f"The Python for MLX is unavailable at {python}. No download attempted. "
            "Install mlx-vlm there, or name another Python with --mlx-python."
        )
    if not root.is_dir():
        option = "--mlx-review-dir" if check_variant and name == "gemma4" else "--mlx-model-dir"
        raise Unavailable(
            f"The folder of the model {name} is unavailable at {root}. No download attempted. "
            f"Put the model there, or name its folder with {option}."
        )
    root = root.resolve()
    return Installation(python, root, bundle(root, name if check_variant else None))


def prepare_pair(args):
    fast = prepare(args.mlx_python, "gemma4-fast", args.mlx_model_dir, check_variant=True)
    slow = prepare(args.mlx_python, "gemma4", args.mlx_review_dir, check_variant=True)

    def shards(installation):
        return {
            meta[:2]
            for name, meta in installation.inventory[1].items()
            if name.endswith(".safetensors")
        }

    if shards(fast) & shards(slow):
        raise Unavailable("The two models have shared weight files. Check the local directories.")
    # Larger Metal submissions cost extra temporary allocations. Keep the
    # library default unless both stages fit with the measured headroom.
    largest = max(fast.inventory[0], slow.inventory[0])
    required = (largest + MIB - 1) // MIB + AUTO_WORKING_MIB
    if min(args.max_mib, model.available_mib() or 0) >= max(24576, required):
        fast = replace(fast, metal_buffer_mib=AUTO_BUFFER_MIB)
        slow = replace(slow, metal_buffer_mib=AUTO_BUFFER_MIB)
    return fast, slow


def _released(process, deadline):
    if process.returncode is None:
        return False
    until = min(deadline, time.monotonic() + 0.25)
    while True:
        try:
            os.killpg(process.pid, 0)
        except ProcessLookupError:
            return True
        except PermissionError as exc:
            if exc.errno != errno.EPERM:
                return False
        # A surviving group or EPERM is inconclusive. Retry only the probe.
        remaining = until - time.monotonic()
        if remaining <= 0:
            return False
        time.sleep(min(0.01, remaining))


@contextmanager
def local(home, deadline, args, report, *, installation=None):
    if installation is None:
        installation = prepare(args.mlx_python, args.model, args.mlx_model_dir)
    else:
        installation.verify()
    model.remaining(deadline, 3600)
    python, root, inventory = installation.python, installation.root, installation.inventory
    worker = Path(__file__).with_name("mlx_worker.py").resolve()
    with tempfile.TemporaryDirectory(dir=home) as temp:
        env = {
            "HOME": temp,
            "PATH": os.defpath,
            "TMPDIR": temp,
            "HF_HOME": temp,
            "HF_HUB_OFFLINE": "1",
            "TRANSFORMERS_OFFLINE": "1",
            "HF_HUB_DISABLE_TELEMETRY": "1",
            "TOKENIZERS_PARALLELISM": "false",
            "OMP_NUM_THREADS": "1",
        }
        if installation.metal_buffer_mib:
            env["MLX_MAX_MB_PER_BUFFER"] = str(installation.metal_buffer_mib)
            report["metal_buffer_mib"] = installation.metal_buffer_mib
        cmd = [
            SANDBOX,
            "-p",
            "(version 1) (allow default) (deny network*)",
            str(python),
            "-I",
            "-B",
            "-u",
            str(worker),
            str(root),
        ]
        try:
            process = subprocess.Popen(
                cmd,
                cwd=temp,
                env=env,
                start_new_session=True,
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
            )
        except OSError:
            raise Unavailable("Could not start the isolated MLX worker.") from None
        try:
            with (
                process,
                model.managed(MLXRuntime(process, deadline, root, inventory, report)) as runtime,
            ):
                yield runtime
        finally:
            report["runtime_released"] = _released(process, deadline)
        # Preserve a prior worker failure or cancellation while still reporting release.
        if not report["runtime_released"]:
            raise Unavailable("Could not verify MLX process group shutdown.")
