"""Optional whole-disk read deltas for the private benchmark only."""

import os
import plistlib
import re
import subprocess
import sys
import time
from pathlib import Path
from xml.parsers.expat import ExpatError

from pyvidsort.resources import usage


class Unavailable(ValueError):
    """Cannot attribute both endpoints to the same counter."""


def require(condition):
    if not condition:
        raise Unavailable()


def command(*args):
    return subprocess.check_output(args, stderr=subprocess.DEVNULL, timeout=5)


def disk_info(name):
    require(re.fullmatch(r"disk[0-9]+(?:s[0-9]+)*", name))
    info = plistlib.loads(command("/usr/sbin/diskutil", "info", "-plist", name))
    require(info["DeviceIdentifier"] == name)
    return info


def mac_disk(name):
    volume = disk_info(name)
    if volume.get("FilesystemType") == "apfs" or "APFSPhysicalStores" in volume:
        # Never attribute a multi-store container to just one of its disks.
        stores = volume["APFSPhysicalStores"]
        require(len(stores) == 1)
        volume = disk_info(stores[0]["APFSPhysicalStore"])
    disk = volume if volume["WholeDisk"] is True else disk_info(volume["ParentWholeDisk"])
    require(disk["WholeDisk"] is True and disk.get("VirtualOrPhysical") != "Virtual")
    bus = disk.get("BusProtocol")
    require(bus != "Disk Image")
    connection = "usb" if bus == "USB" else "other"
    if disk.get("Internal") is True:
        connection = "internal"
    return disk["DeviceIdentifier"], connection


def mac_sample(drivers, name):
    matches = [
        (driver, media)
        for driver in drivers
        for media in driver.get("IORegistryEntryChildren", [])
        if media.get("BSD Name") == name and media.get("Whole") is True
    ]
    require(len(matches) == 1)
    driver, media = matches[0]
    ids = driver["IORegistryEntryID"], media["IORegistryEntryID"]
    total = driver["Statistics"]["Bytes (Read)"]
    require(all(type(n) is int and n > 0 for n in ids))
    require(type(total) is int and total >= 0)
    return ids, total


def mac_reader(root, dev):
    # A subdirectory can be on the APFS Data volume under a firmlink.
    row = command("/bin/df", "-P", str(root)).splitlines()[1]
    source = Path(os.fsdecode(row.split()[0]))
    require(source.parent == Path("/dev") and source.stat().st_rdev == dev)
    name, connection = mac_disk(source.name)

    def sample():
        # Limit the query to drivers and their immediate media, excluding filesystems.
        output = command(
            "/usr/sbin/ioreg", "-r", "-a", "-l", "-d", "2", "-c", "IOBlockStorageDriver"
        )
        return mac_sample(plistlib.loads(output), name)

    return "ioreg", connection, sample


def linux_reader(dev, block=Path("/sys/dev/block")):
    link = block / f"{os.major(dev)}:{os.minor(dev)}"
    target = link.resolve(strict=True)
    disk = target.parent if (target / "partition").exists() else target
    require((disk / "device").is_dir())
    usb = any((parent / "subsystem").resolve().name == "usb" for parent in disk.parents)

    def sample():
        require(link.resolve(strict=True) == target)
        seq = disk / "diskseq"
        before = int(seq.read_text())
        fields = (disk / "stat").read_text().split()
        require(len(fields) >= 11 and fields[2].isdigit())
        require(before > 0 and int(seq.read_text()) == before)
        # Kernel block statistics use 512-byte sectors even on a 4K disk.
        return before, int(fields[2]) * 512

    return "sysfs", "usb" if usb else "other", sample


def reader(root, dev):
    if sys.platform == "darwin":
        return mac_reader(root, dev)
    if sys.platform.startswith("linux"):
        return linux_reader(dev)
    raise Unavailable()


class DeviceReads:
    """Bracket each stage separately and never emit device names or absolute counters."""

    def __init__(self, root):
        self.root = root
        self.samples = 0
        self.elapsed = self.cpu = 0.0
        self._sample()

    def _sample(self):
        start, cpu = time.monotonic(), usage()[0]
        try:
            info = self.root.stat()
            stamp = info.st_dev, info.st_ino
            if not self.samples:
                self.stamp = stamp
                self.method, self.connection, self.read = reader(self.root, info.st_dev)
            require(stamp == self.stamp)
            token, count = self.read()
            require(type(count) is int and count >= 0)
            if self.samples:
                require(self.token == token and self.last <= count)
            self.token, self.last = token, count
        except (
            OSError,
            LookupError,
            AttributeError,
            ExpatError,
            ValueError,
            TypeError,
            subprocess.SubprocessError,
            plistlib.InvalidFileException,
        ):
            # OS tools can include serial numbers, volume labels and private paths.
            raise Unavailable() from None
        self.elapsed += time.monotonic() - start
        self.cpu += usage()[0] - cpu
        self.samples += 1
        return count

    def measure(self, operation, *, diagnostics=False):
        start = self.samples, self.elapsed, self.cpu
        before = self._sample()
        result = operation()
        delta = self._sample() - before
        if result is not None:
            result["device_read_bytes"] = delta
            if diagnostics:
                result["device_reads"] = self.summary(since=start)
        return result

    @staticmethod
    def measure_usb(counters, operation):
        """Bracket shared work once per USB disk, even across partitions."""
        # The token identifies the whole disk (IORegistry driver/media IDs or
        # Linux diskseq). Never publish it, a mount path or an absolute count.
        disks = {}
        for counter in counters:
            require(counter.connection == "usb")
            disks.setdefault((counter.method, counter.token), counter)
        require(disks)
        before = [(disk, disk._sample()) for disk in disks.values()]
        result = operation()
        total = sum(disk._sample() - start for disk, start in before)
        return result, {"scope": "whole_disk", "disks": len(disks), "usb_read_bytes": total}

    def summary(self, *, since=(0, 0.0, 0.0)):
        """Report cumulative costs by default. Subtract raw amounts before rounding."""
        samples, elapsed, cpu = since
        return {
            "scope": "whole_disk",
            "method": self.method,
            "connection": self.connection,
            "samples": self.samples - samples,
            "observer_elapsed_seconds": round(self.elapsed - elapsed, 6),
            "observer_cpu_seconds": round(self.cpu - cpu, 6),
        }
