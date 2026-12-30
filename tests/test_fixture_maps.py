"""Exercise map handling with sparse files outside the checkout."""

import os
import struct
import tempfile
import unittest
from pathlib import Path
from uuid import UUID
from zlib import crc32

from tools.fixture_maps import partition_uuid, use_mbr


def gpt_image(path, fs, *, two_partitions=False):
    entries = bytearray(128 * 128)
    entries[:16] = UUID("EBD0A0A2-B9E5-4433-87C0-68B6B72699C7").bytes_le
    entries[16:32] = UUID("8C34669B-1BE2-48A9-98AB-0D79324FF0E3").bytes_le
    struct.pack_into("<QQ", entries, 32, 40, 524247)
    if two_partitions:
        entries[128:256] = entries[:128]
        struct.pack_into("<QQ", entries, 160, 524248, 524254)

    def header(current, alternate, table):
        data = bytearray(512)
        struct.pack_into(
            "<8sIIIIQQQQ16sQIII",
            data,
            0,
            b"EFI PART",
            0x10000,
            92,
            0,
            0,
            current,
            alternate,
            34,
            524254,
            UUID("25677CB5-62F1-4070-8CD0-D262CA5AEEFA").bytes_le,
            table,
            128,
            128,
            crc32(entries),
        )
        struct.pack_into("<I", data, 16, crc32(data[:92]))
        return data

    mbr = bytearray(512)
    mbr[450] = 0xEE
    struct.pack_into("<II", mbr, 454, 1, 524287)
    mbr[510:] = b"\x55\xaa"
    boot = bytearray(512)
    if fs == "ExFAT":
        boot[3:11] = b"EXFAT   "
    elif fs == "MS-DOS FAT32":
        boot[82:90] = b"FAT32   "
    boot[510:] = b"\x55\xaa"
    with path.open("wb") as image:
        image.truncate(268435456)
        image.write(mbr)
        image.write(header(1, 524287, 2))
        image.write(entries)
        image.seek(40 * 512)
        image.write(boot)
        image.write(b"partition contents")
        image.seek(524248 * 512 - 8)
        image.write(b"last LBA")
        image.seek(524255 * 512)
        image.write(entries)
        image.write(header(524287, 1, 524255))


class FixtureMapTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "fixture.dmg"

    def regions(self):
        with self.path.open("rb") as image:
            head = image.read(512 * 41 + len(b"partition contents"))
            image.seek(524248 * 512 - 8)
            return head, image.read()

    def test_partition_uuid_uses_gpt_byte_order(self):
        gpt_image(self.path, "ExFAT")
        self.assertEqual(partition_uuid(self.path), "8C34669B-1BE2-48A9-98AB-0D79324FF0E3")

    def test_converts_both_filesystems_and_preserves_partition_boundaries(self):
        for fs, kind in (("ExFAT", 0x07), ("MS-DOS FAT32", 0x0C)):
            with self.subTest(fs=fs):
                gpt_image(self.path, fs)
                old_head, old_tail = self.regions()
                use_mbr(self.path, fs)
                head, tail = self.regions()
                self.assertEqual(head[450], kind)
                self.assertEqual(struct.unpack_from("<II", head, 454), (40, 524208))
                self.assertEqual(head[462:510], bytes(48))
                self.assertEqual(head[510:512], b"\x55\xaa")
                self.assertEqual(head[512 : 40 * 512], bytes(39 * 512))
                self.assertEqual(head[40 * 512 :], old_head[40 * 512 :])
                self.assertEqual(tail[:8], old_tail[:8])
                self.assertEqual(tail[8:], bytes(len(tail) - 8))
                self.assertEqual(self.path.stat().st_size, 268435456)

    def test_rejects_a_second_partition(self):
        gpt_image(self.path, "ExFAT", two_partitions=True)
        before = self.regions()
        with self.assertRaises(ValueError):
            partition_uuid(self.path)
        with self.assertRaises(ValueError):
            use_mbr(self.path, "ExFAT")
        self.assertEqual(self.regions(), before)

    def test_rejects_a_corrupt_backup_table(self):
        gpt_image(self.path, "ExFAT")
        with self.path.open("r+b") as image:
            image.seek(524255 * 512)
            image.write(b"damaged")
        before = self.regions()
        with self.assertRaises(ValueError):
            use_mbr(self.path, "ExFAT")
        self.assertEqual(self.regions(), before)

    def test_rejects_an_unexpected_filesystem(self):
        gpt_image(self.path, "ExFAT")
        before = self.regions()
        with self.assertRaises(ValueError):
            use_mbr(self.path, "MS-DOS FAT32")
        self.assertEqual(self.regions(), before)

    def test_rejects_links_nonregular_files_and_unexpected_sizes(self):
        gpt_image(self.path, "ExFAT")
        before = self.regions()
        folder = self.path.parent
        symlink = folder / "symlink.dmg"
        symlink.symlink_to(self.path)
        fifo = folder / "fifo"
        os.mkfifo(fifo)
        small = folder / "small.dmg"
        small.write_bytes(b"small file")
        for path in (symlink, fifo, folder, Path("/dev/null"), small):
            with self.subTest(path=path), self.assertRaises((OSError, ValueError)):
                use_mbr(path, "ExFAT")
        hardlink = folder / "hardlink.dmg"
        os.link(self.path, hardlink)
        with self.assertRaises(ValueError):
            use_mbr(self.path, "ExFAT")
        self.assertEqual(small.read_bytes(), b"small file")
        self.assertEqual(self.regions(), before)
