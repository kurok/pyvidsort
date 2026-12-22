"""Bundle admission and repeat verification with synthetic model files."""

import hashlib
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from pyvidsort import mlx_runtime
from pyvidsort.local_model import Unavailable


class MLXInventoryTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.config = self.root / "config.json"
        self.index = self.root / "model.safetensors.index.json"
        self.shard = self.root / "model.safetensors"
        self.config.write_text(
            json.dumps(
                {
                    "model_type": "gemma4",
                    "architectures": ["Gemma4ForConditionalGeneration"],
                    "vision_config": {"example": True},
                    "text_config": {"hidden_size": 2560, "num_hidden_layers": 42},
                }
            )
        )
        self.index.write_text(
            json.dumps(
                {
                    "weight_map": {
                        "vision_tower.layer": self.shard.name,
                        "language_model.layer": self.shard.name,
                    }
                }
            )
        )
        self.shard.write_text("weights")
        for name in ("processor_config.json", "tokenizer_config.json", "tokenizer.json"):
            (self.root / name).write_text("{}")

    def metadata(self):
        files = {}
        for path in self.root.iterdir():
            info = path.lstat()
            files[path.name] = (
                info.st_dev,
                info.st_ino,
                info.st_size,
                info.st_mtime_ns,
                info.st_ctime_ns,
            )
        return sum(info[2] for info in files.values()), files

    def test_unchanged_bundle_verifies_without_reparsing_json(self):
        inventory = mlx_runtime.bundle(self.root, "gemma4-fast")
        with patch.object(json, "loads", wraps=json.loads) as loads:
            for _ in range(2):
                mlx_runtime.verify_bundle(self.root, inventory)
            loads.assert_not_called()

    def test_admission_checks_variant_and_preserves_digest_recipe(self):
        with self.assertRaises(Unavailable):
            mlx_runtime.bundle(self.root, "gemma4")
        inventory = mlx_runtime.bundle(self.root, "gemma4-fast")
        size, files = self.metadata()
        encoded = json.dumps(["0.8.6", files], sort_keys=True).encode()
        report = mlx_runtime.describe("gemma4-fast", inventory, "0.8.6", 8192)
        self.assertEqual(report["digest"], hashlib.sha256(encoded).hexdigest())
        self.assertEqual(report["model_bytes"], size)

    def test_legacy_inventory_must_pass_full_validation(self):
        mlx_runtime.verify_bundle(self.root, self.metadata())
        self.index.write_text('{"weight_map":{}}')
        with self.assertRaises(Unavailable):
            mlx_runtime.verify_bundle(self.root, self.metadata())

    def test_admission_requires_json_from_the_scanned_files(self):
        original_iterdir = Path.iterdir

        def replace_after_scan(root):
            yield from original_iterdir(root)
            self.config.write_text(self.config.read_text() + " ")

        with patch.object(Path, "iterdir", replace_after_scan), self.assertRaises(Unavailable):
            mlx_runtime.bundle(self.root)

    def test_added_and_removed_model_files_trigger_recheck(self):
        inventory = mlx_runtime.bundle(self.root)
        added = self.root / "README.txt"
        added.write_text("model documentation")
        with self.assertRaises(Unavailable):
            mlx_runtime.verify_bundle(self.root, inventory)
        inventory = mlx_runtime.bundle(self.root)
        added.unlink()
        with self.assertRaises(Unavailable):
            mlx_runtime.verify_bundle(self.root, inventory)

    def test_ctime_alone_invalidates_admitted_inventory(self):
        inventory = mlx_runtime.bundle(self.root)
        original_lstat = Path.lstat

        def changed_ctime(path):
            info = original_lstat(path)
            if path == self.shard:
                return Mock(
                    st_mode=info.st_mode,
                    st_dev=info.st_dev,
                    st_ino=info.st_ino,
                    st_size=info.st_size,
                    st_mtime_ns=info.st_mtime_ns,
                    st_ctime_ns=info.st_ctime_ns + 1,
                )
            return info

        with (
            patch.object(Path, "lstat", changed_ctime),
            self.assertRaisesRegex(Unavailable, "files changed"),
        ):
            mlx_runtime.verify_bundle(self.root, inventory)

    def test_invalid_config_is_rejected_after_admission(self):
        inventory = mlx_runtime.bundle(self.root)
        self.config.write_text("{}")
        with self.assertRaises(Unavailable):
            mlx_runtime.verify_bundle(self.root, inventory)

    def test_empty_and_symlink_model_files_are_rejected_after_admission(self):
        inventory = mlx_runtime.bundle(self.root)
        self.shard.write_bytes(b"")
        with self.assertRaises(Unavailable):
            mlx_runtime.verify_bundle(self.root, inventory)
        self.shard.unlink()
        self.shard.symlink_to(self.config)
        with self.assertRaises(Unavailable):
            mlx_runtime.verify_bundle(self.root, inventory)
