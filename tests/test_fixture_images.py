"""Formatting a disposable fixture must never accept an arbitrary device number."""

import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from tools import benchmark_macos, check_flush, fixture_images

UID = "C30EEBDD-8AA1-4925-BDAB-DC49DDF227F0"


class FixtureTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        self.image = benchmark_macos.Image(self.base, "HFS+J")
        self.details = {
            "BusProtocol": "Disk Image",
            "DeviceNode": "/dev/disk8s1",
            "DiskUUID": UID,
            "FilesystemType": "exfat",
            "VolumeName": self.image.name,
            "MountPoint": "",
            "TotalSize": 268394496,
        }
        self.modern = self.mock(benchmark_macos, "supports_diskutil_images", return_value=True)
        self.create = self.mock(benchmark_macos.Image, "create")
        self.device = self.mock(self.image, "image_device", return_value="/dev/disk8")
        self.detach = self.mock(self.image, "detach")
        self.uuid = self.mock(fixture_images, "partition_uuid", return_value=UID)
        self.info = self.mock(fixture_images, "disk_info", return_value=self.details)
        self.command = self.mock(fixture_images, "command")
        self.convert = self.mock(fixture_images, "use_mbr")

    def mock(self, obj, name, **kwargs):
        patcher = patch.object(obj, name, **kwargs)
        self.addCleanup(patcher.stop)
        return patcher.start()

    def test_only_verified_partition_uuid_is_formatted(self):
        self.info.side_effect = [
            self.details,
            {**self.details, "FilesystemType": "hfs", "JournalSize": 8388608},
        ]
        fixture_images.create(self.image)
        self.assertEqual([call.args for call in self.info.call_args_list], [(UID,), (UID,)])
        self.assertEqual(
            self.command.call_args_list[-1].args,
            ("/usr/sbin/diskutil", "eraseVolume", "JHFS+", self.image.name, UID),
        )
        self.detach.assert_called_once_with()
        self.convert.assert_not_called()

    def test_unjournaled_result_is_never_used(self):
        self.info.side_effect = [self.details, {**self.details, "FilesystemType": "hfs"}]
        with self.assertRaisesRegex(RuntimeError, "journal"):
            fixture_images.create(self.image)
        self.detach.assert_called_once_with()

    def test_mismatched_identity_and_mount_refuse_formatting(self):
        for key, value in (
            ("BusProtocol", "USB"),
            ("DeviceNode", "/dev/disk9s1"),
            ("DiskUUID", "other"),
            ("VolumeName", "other"),
            ("MountPoint", "/Volumes/X"),
            ("FilesystemType", "apfs"),
            ("TotalSize", 1024),
        ):
            with self.subTest(key=key):
                self.command.reset_mock()
                self.info.return_value = {**self.details, key: value}
                with self.assertRaises(RuntimeError):
                    fixture_images.create(self.image)
                self.assertFalse(
                    any("eraseVolume" in call.args for call in self.command.call_args_list)
                )
        self.assertEqual(self.detach.call_count, 7)

    def test_a_changed_attachment_stops_before_formatting(self):
        self.device.side_effect = ["/dev/disk8", "/dev/disk9"]
        with self.assertRaises(RuntimeError):
            fixture_images.create(self.image)
        self.assertEqual(self.command.call_count, 1)
        self.detach.assert_called_once_with()

    def test_failed_detach_leaves_gpt_intact(self):
        self.image.fs = "MS-DOS FAT32"
        self.detach.side_effect = RuntimeError("still attached")
        with self.assertRaisesRegex(RuntimeError, "still attached"):
            fixture_images.create(self.image)
        self.convert.assert_not_called()

    def test_drive_routes_legacy_and_modern_layouts(self):
        self.modern.return_value = False
        check_flush.Drive(self.base, "HFS+J")
        self.create.assert_called_once_with("-layout", "GPTSPUD")
        self.modern.return_value = True
        self.create.reset_mock()
        with patch.object(benchmark_macos.Image, "image_device", return_value=None):
            drive = check_flush.Drive(self.base, "ExFAT")
        self.create.assert_called_once_with()
        self.convert.assert_called_once_with(drive.image.path, "ExFAT")


class CapabilityTests(unittest.TestCase):
    def test_partial_diskutil_support_never_attempts_an_unmounted_format(self):
        help_text = ["--volumeName --fs ExFAT APFS", "--nobrowse --readOnly --mountPoint --plist"]
        with patch.object(benchmark_macos.subprocess, "check_output", side_effect=help_text):
            self.assertFalse(benchmark_macos.supports_diskutil_images.__wrapped__())
