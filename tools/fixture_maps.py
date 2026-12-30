"""Partition maps for the detached 256 MiB RAW fixtures created by diskutil."""

import os
import stat
import struct
from contextlib import contextmanager
from uuid import UUID
from zlib import crc32

_SECTOR = 512
_SECTORS = 524288
_FIRST = 40
_LAST = 524247
PARTITION_BYTES = (_LAST - _FIRST + 1) * _SECTOR
_ENTRIES = 128
_ENTRY_SIZE = 128
_TABLE_SIZE = _ENTRIES * _ENTRY_SIZE
_BACKUP_TABLE = _SECTORS - 1 - _TABLE_SIZE // _SECTOR
_BASIC_DATA = UUID("EBD0A0A2-B9E5-4433-87C0-68B6B72699C7").bytes_le
_GPT_HEADER = struct.Struct("<8sIIIIQQQQ16sQIII")
_MBR_TYPES = {"ExFAT": (3, b"EXFAT   ", 0x07), "MS-DOS FAT32": (82, b"FAT32   ", 0x0C)}
_BOOT_SIGNATURE = b"\x55\xaa"


def _check_regular(info):
    if not (
        stat.S_ISREG(info.st_mode) and info.st_nlink == 1 and info.st_size == _SECTORS * _SECTOR
    ):
        raise ValueError("Expected a single-link, 256 MiB regular fixture file")


@contextmanager
def _open_fixture(path, flags):
    named = os.lstat(path)
    _check_regular(named)
    fd = os.open(path, flags | os.O_NOFOLLOW | os.O_NONBLOCK)
    try:
        opened = os.fstat(fd)
        _check_regular(opened)
        if (opened.st_dev, opened.st_ino) != (named.st_dev, named.st_ino):
            raise ValueError("Fixture file changed while opening it")
        yield fd
    finally:
        os.close(fd)


def _read(fd, size, sector):
    data = os.pread(fd, size, sector * _SECTOR)
    if len(data) != size:
        raise ValueError("Incomplete fixture file")
    return data


def _gpt_table(fd, sector, alternate, table_sector):
    header = _read(fd, _GPT_HEADER.size, sector)
    (
        magic,
        revision,
        size,
        checksum,
        reserved,
        current,
        other,
        first,
        last,
        disk_id,
        table_start,
        entries,
        entry_size,
        table_checksum,
    ) = _GPT_HEADER.unpack(header)
    if (
        (magic, revision, size, reserved) != (b"EFI PART", 0x10000, _GPT_HEADER.size, 0)
        or (current, other, first, last) != (sector, alternate, 34, _BACKUP_TABLE - 1)
        or (table_start, entries, entry_size) != (table_sector, _ENTRIES, _ENTRY_SIZE)
        or crc32(header[:16] + bytes(4) + header[20:]) != checksum
        or not any(disk_id)
    ):
        raise ValueError("Unexpected fixture GPT header")
    table = _read(fd, _TABLE_SIZE, table_sector)
    if crc32(table) != table_checksum:
        raise ValueError("Invalid fixture GPT table checksum")
    return disk_id, table


def _partition(fd):
    mbr = _read(fd, _SECTOR, 0)
    if (
        mbr[446] != 0
        or mbr[450] != 0xEE
        or struct.unpack_from("<II", mbr, 454) != (1, _SECTORS - 1)
        or any(mbr[462:510])
        or mbr[510:] != _BOOT_SIGNATURE
    ):
        raise ValueError("Expected a protective MBR on the GPT fixture")

    primary = _gpt_table(fd, 1, _SECTORS - 1, 2)
    if primary != _gpt_table(fd, _SECTORS - 1, 1, _BACKUP_TABLE):
        raise ValueError("Fixture GPT copies differ")
    table = primary[1]
    start, end = struct.unpack_from("<QQ", table, 32)
    if (
        table[:16] != _BASIC_DATA
        or not any(table[16:32])
        or (start, end) != (_FIRST, _LAST)
        or any(table[_ENTRY_SIZE:])
    ):
        raise ValueError("Expected one Microsoft Basic Data partition in the fixture")
    return UUID(bytes_le=table[16:32]), start, end


def partition_uuid(path):
    """Read the GPT partition UUID from a detached fixture."""
    with _open_fixture(path, os.O_RDONLY) as fd:
        partition, _, _ = _partition(fd)
        return str(partition).upper()


def use_mbr(path, fs):
    """Replace GPT on a private, detached FAT32 or exFAT fixture with one MBR entry."""
    if fs not in _MBR_TYPES:
        raise ValueError(f"Unsupported fixture filesystem {fs!r}")
    marker_offset, marker, partition_type = _MBR_TYPES[fs]
    with _open_fixture(path, os.O_RDWR) as fd:
        _, start, end = _partition(fd)
        boot = _read(fd, _SECTOR, start)
        if boot[marker_offset : marker_offset + len(marker)] != marker or (
            boot[510:] != _BOOT_SIGNATURE
        ):
            raise ValueError(f"Fixture boot sector does not match {fs}")

        mbr = bytearray(_SECTOR)
        struct.pack_into(
            "<B3sB3sII",
            mbr,
            446,
            0,
            b"\xfe\xff\xff",
            partition_type,
            b"\xfe\xff\xff",
            start,
            end - start + 1,
        )
        mbr[510:] = _BOOT_SIGNATURE
        _check_regular(os.fstat(fd))
        # Both GPT copies lie outside the validated partition, as does sector zero.
        for sector, data in (
            (_BACKUP_TABLE, bytes(_TABLE_SIZE + _SECTOR)),
            (0, mbr + bytes(_TABLE_SIZE + _SECTOR)),
        ):
            if os.pwrite(fd, data, sector * _SECTOR) != len(data):
                raise OSError("Incomplete fixture map write")
