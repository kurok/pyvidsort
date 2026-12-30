"""Build only the private layouts needed by the macOS flush and label rehearsals."""

from .benchmark_macos import command, disk_info, finish_image_command
from .fixture_maps import PARTITION_BYTES, partition_uuid, use_mbr

FORMATS = {"HFS+J": "JHFS+", "MS-DOS FAT32": "MS-DOS FAT32"}


def format_partition(image, fs):
    """Target the UUID from the newly created GPT, never a reusable disk number."""
    uid = partition_uuid(image.path)
    with finish_image_command():
        image.attached = True
        image.attach_completed = False
        try:
            command("/usr/sbin/diskutil", "image", "attach", "--noMount", image.path)
            image.attach_completed = True
            disk = image.image_device()
            volume = disk_info(uid)
            if not (
                disk
                and volume.get("BusProtocol") == "Disk Image"
                and volume.get("DeviceNode") == disk + "s1"
                and volume.get("DiskUUID") == uid
                and volume.get("VolumeName") == image.name
                and volume.get("MountPoint") == ""
                and volume.get("FilesystemType") == "exfat"
                and volume.get("TotalSize") == PARTITION_BYTES
                and image.image_device() == disk
            ):
                raise RuntimeError("Cannot verify the generated partition. Leaving it unchanged.")
            command("/usr/sbin/diskutil", "eraseVolume", FORMATS[fs], image.name, uid)
            # FAT32 is checked against its boot sector during MBR conversion.
            if fs == "HFS+J":
                result = disk_info(uid)
                if not (
                    result.get("DiskUUID") == uid
                    and result.get("DeviceNode") == disk + "s1"
                    and result.get("FilesystemType") == "hfs"
                    and result.get("JournalSize", 0) > 0
                ):
                    raise RuntimeError("Cannot confirm journaled HFS+ on the generated image.")
        finally:
            image.detach()


def create(image):
    """Create a GPT image for cleanup, or an MBR image for the two FAT formats."""
    fs = image.fs
    if fs not in ("APFS", "HFS+J", "ExFAT", "MS-DOS FAT32"):
        raise ValueError("Unknown fixture filesystem.")
    fat = fs in ("ExFAT", "MS-DOS FAT32")
    if not image.modern:
        image.create("-layout", "MBRSPUD" if fat else "GPTSPUD")
        return
    # diskutil creates a raw GPT image for a .dmg path. Its MS-DOS default
    # is FAT16 at this size. Use an ExFAT seed for both custom formats.
    if fs == "APFS":
        image.create()
        return
    image.fs = "ExFAT"
    try:
        image.create()
        if fs in FORMATS:
            format_partition(image, fs)
        if fat:
            if image.image_device() is not None:
                raise RuntimeError("The fixture is still attached. Keeping its partition map.")
            use_mbr(image.path, fs)
    finally:
        image.fs = fs
