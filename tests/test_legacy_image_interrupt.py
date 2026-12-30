import plistlib
import signal
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from tools import benchmark_macos as macos
from tools import check_flush, check_labels


class LegacyImageInterruptTests(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.image = macos.Image(Path(folder.name), "APFS")
        probe = patch.object(macos, "supports_diskutil_images", return_value=False)
        self.modern = probe.start()
        self.addCleanup(probe.stop)
        self.mounted = False
        self.devices = []
        self.calls = []

    def attach(self, args, **options):
        signal.raise_signal(signal.SIGINT)
        self.assertTrue(options["start_new_session"])
        self.devices = ["/dev/disk9", "/dev/disk9s1"]
        self.mounted = True

    def detach(self, args, **options):
        signal.raise_signal(signal.SIGINT)
        self.assertTrue(options["start_new_session"])
        self.calls.append(args)
        self.devices = []
        self.mounted = False

    def disk_images(self, args, **options):
        self.assertEqual(list(args), ["/usr/bin/hdiutil", "info", "-plist"])
        images = [(self.image.path.with_name("other.dmg"), ["/dev/disk8"])]
        if self.devices:
            images.append((self.image.path, self.devices))
        return plistlib.dumps(
            {
                "images": [
                    {
                        "image-path": str(path),
                        "system-entities": [{"dev-entry": d} for d in devices],
                    }
                    for path, devices in images
                ]
            }
        )

    def test_diskutil_uses_private_mount_read_only_and_exact_whole_device(self):
        self.modern.return_value = True
        with (
            patch.object(macos.subprocess, "run") as run,
            patch.object(self.image, "verify", return_value={"WritableVolume": False}),
            patch.object(self.image, "image_device", side_effect=["/dev/disk9", None]),
        ):
            self.image.create()
            self.image.attach(readonly=True)
            self.image.detach()
        create, attach, eject = [call.args[0] for call in run.call_args_list]
        self.assertEqual(create[:4], ("/usr/sbin/diskutil", "image", "create", "blank"))
        self.assertEqual(create[-1], self.image.path)
        self.assertEqual(
            attach,
            (
                "/usr/sbin/diskutil",
                "image",
                "attach",
                "--nobrowse",
                "--readOnly",
                "--mountPoint",
                self.image.mount,
                self.image.path,
            ),
        )
        self.assertEqual(eject, ("/usr/sbin/diskutil", "eject", "/dev/disk9"))

    def test_legacy_explicit_layout_and_journaled_hfs_keep_their_format(self):
        self.modern.return_value = False
        for fs, layout in (("HFS+J", "GPTSPUD"), ("ExFAT", "MBRSPUD")):
            image = macos.Image(self.image.path.parent, fs)
            with patch.object(macos, "command") as run:
                image.create("-layout", layout)
            args = run.call_args.args
            self.assertEqual(args[:2], ("/usr/bin/hdiutil", "create"))
            self.assertEqual(args[args.index("-fs") + 1], fs)
            self.assertEqual(args[-3:], ("-layout", layout, image.path))

    def test_failed_creation_preserves_the_folder_if_attachment_is_uncertain(self):
        self.modern.return_value = True
        with (
            patch.object(macos, "command", side_effect=OSError("format failed")) as run,
            patch.object(self.image, "image_device", return_value=None),
            patch.object(Path, "is_mount", return_value=False),
        ):
            with self.assertRaisesRegex(OSError, "format failed"):
                self.image.create()
            self.assertTrue(self.image.attached)
            with self.assertRaisesRegex(RuntimeError, "Cannot confirm detachment"):
                self.image.detach()
            self.assertTrue(self.image.attached)
            run.assert_called_once()

    def test_attach_finishes_and_verifies_before_delivering_interrupt(self):
        with (
            patch.object(macos.subprocess, "run", self.attach),
            patch.object(self.image, "verify", return_value={"WritableVolume": True}) as verify,
            self.assertRaises(KeyboardInterrupt),
        ):
            self.image.attach()
        self.assertTrue(self.mounted)
        self.assertTrue(self.image.attached)
        verify.assert_called_once_with()

    def test_detach_interrupt_updates_state_and_targets_exact_image(self):
        self.image.attached = True
        self.mounted = True
        self.devices = ["/dev/disk9", "/dev/disk9s1"]
        with (
            patch.object(macos.subprocess, "run", self.detach),
            patch.object(macos.subprocess, "check_output", self.disk_images),
            patch.object(Path, "is_mount", side_effect=lambda: self.mounted),
            patch.object(self.image, "verify"),
            self.assertRaises(KeyboardInterrupt),
        ):
            self.image.detach()
        self.assertEqual(self.calls, [("/usr/bin/hdiutil", "detach", "/dev/disk9")])
        self.assertFalse(self.image.attached)

    def test_cleanup_when_attach_fails_before_mounting(self):
        self.image.attached = True
        self.devices = ["/dev/disk9", "/dev/disk9s1"]

        def detach(args, **options):
            self.calls.append(args)
            self.devices = []

        with (
            patch.object(macos.subprocess, "run", detach),
            patch.object(macos.subprocess, "check_output", self.disk_images),
            patch.object(Path, "is_mount", return_value=False),
            patch.object(self.image, "verify") as verify,
        ):
            self.image.detach()
        verify.assert_not_called()
        self.assertEqual(self.calls, [("/usr/bin/hdiutil", "detach", "/dev/disk9")])
        self.assertFalse(self.image.attached)

    def test_failed_attach_with_uncertain_state_preserves_image(self):
        self.image.attached = True
        with (
            patch.object(macos.subprocess, "run") as run,
            patch.object(macos.subprocess, "check_output", self.disk_images),
            patch.object(Path, "is_mount", return_value=False),
            patch.object(self.image, "verify"),
            self.assertRaisesRegex(RuntimeError, "Cannot confirm detachment"),
        ):
            self.image.detach()
        run.assert_not_called()
        self.assertTrue(self.image.attached)

    def test_unmount_interrupt_restores_the_volume(self):
        self.mounted = True

        def run(args, **options):
            self.assertTrue(options["start_new_session"])
            self.calls.append(args[1])
            if args[1] == "unmount":
                signal.raise_signal(signal.SIGINT)
                self.mounted = False
            else:
                self.mounted = True

        with (
            patch.object(macos.subprocess, "run", run),
            patch.object(Path, "is_mount", side_effect=lambda: self.mounted),
            patch.object(self.image, "verify", return_value={"DeviceNode": "/dev/disk9s1"}),
            patch.object(self.image, "check") as check,
            self.assertRaises(KeyboardInterrupt),
            self.image.offline(),
        ):
            self.fail("The interrupted rehearsal must not start.")
        self.assertEqual(self.calls, ["unmount", "mount"])
        self.assertTrue(self.mounted)
        check.assert_called_once_with("/dev/disk9s1")

    def test_successful_detach_command_with_image_still_listed_preserves_image(self):
        self.image.attached = True
        self.devices = ["/dev/disk9"]
        with (
            patch.object(macos.subprocess, "run"),
            patch.object(macos.subprocess, "check_output", self.disk_images),
            patch.object(Path, "is_mount", return_value=False),
            patch.object(self.image, "verify"),
            self.assertRaisesRegex(RuntimeError, "is still attached"),
        ):
            self.image.detach()
        self.assertTrue(self.image.attached)

    def test_flush_attempts_cleanup_for_both_drives_when_journal_attach_is_interrupted(self):
        def attach(image):
            image.attached = True
            if image.path.parent.name == "journal":
                raise KeyboardInterrupt

        removed = []
        with (
            patch.object(check_flush.sys, "platform", "darwin"),
            patch.object(check_flush.sys, "argv", ["check_flush"]),
            patch.object(check_flush.tempfile, "mkdtemp", return_value=str(self.image.path.parent)),
            patch.object(check_flush, "DRIVES", {"APFS": "apfs"}),
            patch.object(check_flush, "generate"),
            patch.object(macos.Image, "create"),
            patch.object(check_flush, "copies"),
            patch.object(macos.Image, "attach", attach),
            patch.object(macos.Image, "detach", lambda image: removed.append(image.path.parent)),
            self.assertRaises(KeyboardInterrupt),
        ):
            check_flush.main()
        self.assertEqual(set(removed), {self.image.path.parent, self.image.path.parent / "journal"})

    def test_labels_attaches_before_changes_and_detaches_on_interrupt(self):
        def interrupt_during(stop_during):
            steps = []

            def attach(image):
                steps.append("attach")
                image.attached = True
                if stop_during == "attach":
                    raise KeyboardInterrupt

            def changes(drive, clips):
                steps.append("changes")
                raise KeyboardInterrupt

            with (
                patch.object(check_labels.sys, "platform", "darwin"),
                patch.object(check_labels.sys, "argv", ["check_labels"]),
                patch.object(
                    check_labels.tempfile, "mkdtemp", return_value=str(self.image.path.parent)
                ),
                patch.object(check_labels, "generate"),
                patch.object(check_labels, "copy_pair"),
                patch.object(check_labels, "changes", changes),
                patch.object(check_labels.shutil, "rmtree") as remove,
                patch.object(macos.Image, "create"),
                patch.object(macos.Image, "attach", attach),
                patch.object(macos.Image, "detach", lambda image: steps.append("detach")),
                self.assertRaises(KeyboardInterrupt),
            ):
                check_labels.main()
            remove.assert_not_called()
            return steps

        self.assertEqual(interrupt_during("attach"), ["attach", "detach"])
        self.assertEqual(interrupt_during("changes"), ["attach", "changes", "detach"])
