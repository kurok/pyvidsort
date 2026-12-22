"""Synthetic disk identities and counters. No physical test drive required."""

import io
import json
import os
import plistlib
import subprocess
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from tools import benchmark_readonly as trial
from tools import device_reads as device
from tools import fixtures


def driver(total=500, uid=13, disk="disk8"):
    return {
        "IORegistryEntryID": uid,
        "Statistics": {"Bytes (Read)": total, "Bytes (Write)": 1234},
        "IORegistryEntryChildren": [{"Whole": True, "BSD Name": disk, "IORegistryEntryID": 17}],
    }


class CounterTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name).resolve()
        slot = patch("pyvidsort.resources.WORKER", self.root / "worker")
        slot.start()
        self.addCleanup(slot.stop)

    def test_macos_selects_the_whole_disk_by_its_immediate_media(self):
        unrelated = driver(1000, 42, "disk0")
        unrelated["IORegistryEntryChildren"][0]["IORegistryEntryChildren"] = [
            {"BSD Name": "disk8", "Whole": True}
        ]
        self.assertEqual(device.mac_sample([unrelated, driver()], "disk8"), ((13, 17), 500))
        for rows in ([], [unrelated], [driver(), driver()], [driver(True)], [driver(-1)]):
            with self.assertRaises(ValueError):
                device.mac_sample(rows, "disk8")

    def test_macos_resolves_one_apfs_store_and_a_direct_partition(self):
        partition = {"DeviceIdentifier": "disk8s1", "ParentWholeDisk": "disk8", "WholeDisk": False}
        volume = {
            "DeviceIdentifier": "disk9s5",
            "APFSPhysicalStores": [{"APFSPhysicalStore": "disk8s1"}],
            "FilesystemType": "apfs",
            "ParentWholeDisk": "disk9",
        }
        whole = {
            "DeviceIdentifier": "disk8",
            "WholeDisk": True,
            "Internal": False,
            "BusProtocol": "USB",
        }
        for name in ("disk8s1", "disk9s5", "disk8"):
            with patch.object(
                device,
                "disk_info",
                side_effect={"disk8": whole, "disk9s5": volume, "disk8s1": partition}.__getitem__,
            ):
                self.assertEqual(device.mac_disk(name), ("disk8", "usb"))
        for stores in ([], volume["APFSPhysicalStores"] * 2):
            with (
                patch.object(
                    device, "disk_info", return_value={**volume, "APFSPhysicalStores": stores}
                ),
                self.assertRaises(ValueError),
            ):
                device.mac_disk("disk9s5")
        with (
            patch.object(
                device,
                "disk_info",
                return_value={**whole, "BusProtocol": "Disk Image", "VirtualOrPhysical": "Virtual"},
            ),
            self.assertRaises(ValueError),
        ):
            device.mac_disk("disk8")

    def test_macos_uses_same_device_number_and_private_system_calls(self):
        disk = {
            "DeviceIdentifier": "disk8",
            "WholeDisk": True,
            "Internal": False,
            "BusProtocol": "USB",
        }
        replies = [
            b"Filesystem ...\n/dev/disk8  100 0 100 0% /private label\n",
            plistlib.dumps(disk),
            plistlib.dumps([driver()]),
        ]
        with (
            patch("subprocess.check_output", side_effect=replies) as command,
            patch.object(Path, "stat", return_value=SimpleNamespace(st_rdev=12)),
        ):
            method, connection, read = device.mac_reader(self.root, 12)
            self.assertEqual((method, connection, read()), ("ioreg", "usb", ((13, 17), 500)))
            for call in command.call_args_list:
                self.assertTrue(os.path.isabs(call.args[0][0]))
                self.assertEqual(call.kwargs["stderr"], subprocess.DEVNULL)
                self.assertLessEqual(call.kwargs["timeout"], 5)
        with (
            patch("subprocess.check_output", return_value=replies[0]),
            patch.object(Path, "stat", return_value=SimpleNamespace(st_rdev=15)),
            self.assertRaises(ValueError),
        ):
            device.mac_reader(self.root, 12)

    def test_linux_partition_uses_whole_device_sectors_and_checks_sequence(self):
        bus = self.root / "usb"
        bus.mkdir()
        node = self.root / "devices" / "hub" / "block" / "sdc"
        part = node / "sdc1"
        part.mkdir(parents=True)
        (self.root / "devices" / "hub" / "subsystem").symlink_to(bus)
        (node / "device").mkdir()
        (part / "partition").write_text("1")
        (part / "stat").write_text("9 0 4 0 0 0 0 0 0 0 0")
        (node / "stat").write_text("5 2 16 0 0 0 0 0 0 0 0")
        (node / "diskseq").write_text("80")
        link = self.root / "8:33"
        link.symlink_to(part)
        method, connection, read = device.linux_reader(os.makedev(8, 33), self.root)
        self.assertEqual((method, connection), ("sysfs", "usb"))
        self.assertEqual(read(), (80, 8192))
        (node / "diskseq").write_text("81")
        self.assertEqual(read(), (81, 8192))
        (node / "stat").write_text("5 2")
        with self.assertRaises(ValueError):
            read()
        link.unlink()
        with self.assertRaises(OSError):
            read()

    def test_counter_resets_replacements_and_source_changes_stop_the_trial(self):
        for final in ((11, 99), (12, 110), (11, -1)):
            with patch.object(
                device,
                "reader",
                return_value=("test", "other", unittest.mock.Mock(side_effect=[(11, 100), final])),
            ):
                counter = device.DeviceReads(self.root)
                with self.assertRaises(device.Unavailable):
                    counter.measure(dict)
        with patch.object(device, "reader", return_value=("test", "other", lambda: (8, 4))):
            counter = device.DeviceReads(self.root)
            with (
                patch.object(Path, "stat", return_value=SimpleNamespace(st_dev=999, st_ino=0)),
                self.assertRaises(device.Unavailable),
            ):
                counter.measure(dict)

    def test_counter_failure_prints_no_partial_measurement_or_private_path(self):
        buf = io.StringIO()
        with (
            patch("sys.argv", ["benchmark", str(self.root), "--device-reads"]),
            patch.object(device, "reader", side_effect=PermissionError("private serial number")),
            redirect_stdout(buf),
            self.assertRaises(SystemExit) as error,
        ):
            trial.main()
        self.assertEqual(buf.getvalue(), "")
        self.assertIn("counter", str(error.exception))
        self.assertNotIn(str(self.root), str(error.exception))
        self.assertNotIn("private serial", str(error.exception))

    def test_usb_trial_rejects_other_connections_before_enumeration(self):
        for connection in ("other", "internal"):
            out = io.StringIO()
            with (
                self.subTest(connection=connection),
                patch("sys.argv", ["benchmark", str(self.root), "--usb-trial"]),
                patch.object(device, "reader", return_value=("ioreg", connection, lambda: (1, 0))),
                patch.object(trial, "roster", side_effect=AssertionError("enumerated")),
                redirect_stdout(out),
                self.assertRaises(SystemExit) as stop,
            ):
                trial.main()
            self.assertIn("USB", str(stop.exception))
            self.assertEqual(out.getvalue(), "")
            self.assertNotIn(str(self.root), str(stop.exception))

    def test_usb_trial_requires_usable_metadata_on_the_same_sample(self):
        source = self.root / "clips"
        source.mkdir()
        (source / "one.mp4").write_bytes(b"a")
        (source / "two.mp4").write_bytes(b"b")
        real = trial.execute

        def altered(*args, **kwargs):
            data = real(*args, **kwargs)
            if "deep" in args:
                data["clips"][0]["metadata"] = None
            return data

        def trial_run(tool, runner):
            with (
                patch("sys.argv", ["benchmark", str(source), "--usb-trial"]),
                patch.object(device, "reader", return_value=("sysfs", "usb", lambda: (1, 42))),
                patch("pyvidsort.media.tool", return_value=tool),
                patch("pyvidsort.media.probe", return_value={"duration": 3, "streams": []}),
                patch.object(trial, "execute", side_effect=runner),
                patch.object(trial, "first_preview", side_effect=AssertionError("decoded")),
            ):
                trial.main()

        for tool, runner in (("", real), ("ffprobe fd", altered)):
            with redirect_stdout(io.StringIO()) as out, self.assertRaises(SystemExit) as stop:
                trial_run(tool, runner)
            self.assertEqual(out.getvalue(), "")
            self.assertIn("metadata", str(stop.exception))
        with redirect_stdout(io.StringIO()) as out:
            trial_run("ffprobe fd", real)
        result = json.loads(out.getvalue())
        self.assertEqual(result["usb_trial"]["metadata_clips"], 2)
        self.assertEqual(result["device_reads"]["connection"], "usb")
        self.assertEqual(len(result["scans"]), 6)
        self.assertNotIn("exact", result)
        self.assertNotIn("mp4", out.getvalue())
        self.assertEqual(result["scans"]["inventory_cold"]["device_read_bytes"], 0)

    def test_usb_sample_copies_pairs_and_refuses_reuse(self):
        sample = self.root / "sample"

        def encode(command, *, check):
            self.assertTrue(check)
            self.assertIn("-n", command)
            path = Path(command[-1])
            path.write_bytes(path.name.encode())

        with patch("subprocess.run", side_effect=encode) as run:
            fixtures.usb_sample(sample)
            with self.assertRaises(FileExistsError):
                fixtures.usb_sample(sample)
            self.assertEqual(run.call_count, 16)
        for suffix in ("mp4", "LRF"):
            files = list((sample / "A").glob(f"*.{suffix}"))
            self.assertEqual(len(files), 8)
            for path in files:
                self.assertEqual(path.read_bytes(), (sample / "B" / path.name).read_bytes())
        report = trial.execute(self.root / "catalog", "scan", str(sample), "-r")
        self.assertEqual((report["files"], report["lrf"]["paired"]), (16, 16))
        groups = trial.execute(self.root / "catalog", "duplicates", "--exact")["groups"]
        self.assertEqual(len(groups), 8)

    def test_inventory_and_scans_only_skip_payload_work(self):
        source = self.root / "media"
        source.mkdir()
        for filename in ("private.mp4", "copy.mp4"):
            (source / filename).write_bytes(b"duplicate")
        home = self.root / "work"
        home.mkdir()
        with (
            patch("subprocess.Popen", side_effect=AssertionError("external media tools")),
            patch("pyvidsort.media.open_checked", side_effect=AssertionError("payload")),
            patch("socket.socket", side_effect=AssertionError("network")),
            patch("pyvidsort.local_model.Runtime.call", side_effect=AssertionError("model")),
            patch("pyvidsort.cli.duplicates", side_effect=AssertionError("hash")),
        ):
            for _ in range(2):
                data = trial.execute(self.root / "catalog", "scan", str(source))
                self.assertEqual(data["files"], 2)
                self.assertTrue(data["complete"])
                for k in ("sampled_frames", "probes", "charged_bytes", "measured_read_bytes"):
                    self.assertEqual(data["metrics"][k], 0)
        numbers = iter(range(1000000, 2000000, 512))
        with (
            patch.object(
                device,
                "reader",
                return_value=("sysfs", "usb", lambda: ("secret-id", next(numbers))),
            ),
            patch("pyvidsort.media.tool", return_value="ffprobe fd"),
            patch("pyvidsort.media.probe", return_value={"duration": 2.0, "streams": []}),
            patch.object(trial, "first_preview", side_effect=AssertionError("preview")),
            patch("pyvidsort.cli.duplicates", side_effect=AssertionError("hash")),
            patch("pyvidsort.local_model.Runtime.call", side_effect=AssertionError("model")),
        ):
            out = trial.measure(source, home, 2, scans_only=True, device_reads=True)
        self.assertEqual(out["device_reads"]["samples"], 13)
        self.assertEqual(out["device_reads"]["scope"], "whole_disk")
        self.assertEqual(len(out["scans"]), 6)
        for stage in out["scans"].values():
            self.assertEqual(stage["device_read_bytes"], 512)
        for key in ("exact", "first_jpeg", "analyze_cold", "rank_cold"):
            self.assertNotIn(key, out)
        for secret in ("secret-id", "private.mp4", str(source), "1000512"):
            self.assertNotIn(secret, json.dumps(out))

    def test_reads_exclude_intervening_activity_and_preserve_zero(self):
        numbers = iter([0, 1024, 1024, 8000, 8256])
        with patch.object(
            device, "reader", return_value=("sysfs", "other", lambda: (17, next(numbers)))
        ):
            counter = device.DeviceReads(self.root)
            self.assertEqual(counter.measure(dict), {"device_read_bytes": 0})
            self.assertEqual(counter.measure(dict), {"device_read_bytes": 256})
            self.assertEqual(counter.summary()["samples"], 5)

    def test_shared_preparation_counts_each_usb_disk_once(self):
        def counters(*tokens):
            for token in tokens:
                # Advance a shared total only while the measured work is running.
                with patch.object(
                    device,
                    "reader",
                    return_value=("ioreg", "usb", lambda t=token: (t, 100000 + reads[t])),
                ):
                    yield device.DeviceReads(self.root)

        def prepare():
            reads[left] += 512
            reads[right] += 2048
            return "prepared"

        left, right = (13, 17), (25, 28)
        for tokens, disks, total in [((left, left), 1, 512), ((left, right), 2, 2560)]:
            with self.subTest(disks=disks):
                reads = {left: 0, right: 0}
                sources = list(counters(*tokens))
                result, summary = device.DeviceReads.measure_usb(sources, prepare)
                self.assertEqual(result, "prepared")
                self.assertEqual(
                    summary, {"scope": "whole_disk", "disks": disks, "usb_read_bytes": total}
                )

    def test_pass_diagnostics_exclude_initial_and_shared_disk_samples(self):
        counters = iter([0, 0, 100, 612, 2000, 2000, 3000, 4024])
        with (
            patch.object(
                device, "reader", return_value=("sysfs", "usb", lambda: (9, next(counters)))
            ),
            patch.object(device, "time") as clock,
            patch.object(device, "usage", side_effect=[(n / 32, 0) for n in range(16)]),
        ):
            clock.monotonic.side_effect = [n / 8 for n in range(16)]
            manual, assisted = [device.DeviceReads(self.root) for _ in range(2)]
            _, shared = device.DeviceReads.measure_usb([manual, assisted], dict)
            self.assertEqual(shared["usb_read_bytes"], 512)
            for source, delta in ((assisted, 0), (manual, 1024)):
                result = source.measure(dict, diagnostics=True)
                self.assertEqual(result["device_read_bytes"], delta)
                stats = result["device_reads"]
                self.assertEqual(stats["samples"], 2)
                self.assertEqual(stats["observer_elapsed_seconds"], 0.25)
                self.assertEqual(stats["observer_cpu_seconds"], 0.0625)
            self.assertEqual(manual.summary()["samples"], 5)
            self.assertEqual(assisted.summary()["samples"], 3)

    def test_preparation_preserves_zero_and_rejects_counter_replacement(self):
        for final in ((9, 64), (8, 64), (9, 32)):
            values = iter([(9, 64), (9, 64), final])
            with patch.object(device, "reader", return_value=("sysfs", "usb", values.__next__)):
                source = device.DeviceReads(self.root)
                if final == (9, 64):
                    _, result = device.DeviceReads.measure_usb([source], dict)
                    self.assertEqual(result["usb_read_bytes"], 0)
                else:
                    with self.assertRaises(device.Unavailable):
                        device.DeviceReads.measure_usb([source], dict)

    def test_counter_failure_after_operation_does_not_publish_a_result(self):
        samples = iter([50, 70, 30])
        with patch.object(
            device, "reader", return_value=("ioreg", "internal", lambda: (45, next(samples)))
        ):
            counter = device.DeviceReads(self.root)
            out = {"partial": False}
            with self.assertRaises(device.Unavailable):
                counter.measure(lambda: out)
            self.assertNotIn("device_read_bytes", out)

    def test_busy_worker_also_prevents_first_preview(self):
        from pyvidsort.resources import MediaBusy, media_job

        with media_job(), self.assertRaises(MediaBusy):
            trial.first_preview(self.root, self.root, [], {}, {})

    def test_default_never_opens_counter_and_inventory_refuses_unexpected_work(self):
        source = self.root / "media"
        source.mkdir()
        (source / "clip.mp4").write_bytes(b"unchanged")
        home = self.root / "home"
        home.mkdir()
        real = trial.execute

        def unexpected(*args, **kw):
            data = real(*args, **kw)
            if "--profile" in args:
                data["metrics"]["sampled_frames"] = 1
            return data

        with (
            patch.object(device, "reader", side_effect=AssertionError("unexpected counter")),
            patch.object(trial, "execute", side_effect=unexpected),
            self.assertRaisesRegex(ValueError, "Unexpected media work"),
        ):
            trial.measure(source, home, 1)
        with self.assertRaisesRegex(ValueError, "scans only"):
            trial.measure(source, home, 1, True, scans_only=True)
