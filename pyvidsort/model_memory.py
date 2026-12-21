"""Read aggregate resident bytes for one private local model process group."""

import os
import sys
from pathlib import Path


def _darwin(group):
    import ctypes

    # libproc.h and sys/proc_info.h. proc_listpids returns a byte count.
    lib = ctypes.CDLL("/usr/lib/libproc.dylib")
    pids = (ctypes.c_int * 128)()
    size = ctypes.sizeof(pids)
    used = lib.proc_listpids(2, group, pids, size)  # PROC_PGRP_ONLY
    if not 0 < used < size or used % ctypes.sizeof(ctypes.c_int):
        raise OSError("Missing or incomplete process group.")
    # proc_taskinfo contains six uint64 and twelve int32 fields. The second
    # field is pti_resident_size in bytes. Require the exact record size.
    task = (ctypes.c_uint64 * 12)()
    total = 0
    for pid in pids[: used // ctypes.sizeof(ctypes.c_int)]:
        try:
            if os.getpgid(pid) != group:
                continue
            n = lib.proc_pidinfo(pid, 4, ctypes.c_uint64(0), task, ctypes.sizeof(task))
            if n != ctypes.sizeof(task):  # PROC_PIDTASKINFO
                if os.getpgid(pid) == group:
                    raise OSError("Incomplete process information.")
                continue
            total += task[1]
        except ProcessLookupError:
            continue
    return total


def _linux(group, root=Path("/proc")):
    pages = 0
    for entry in root.iterdir():
        if not entry.name.isdecimal():
            continue
        try:
            if os.getpgid(int(entry.name)) == group:
                fields = (entry / "statm").read_text().split()
                if len(fields) < 2 or not fields[1].isdecimal():
                    raise OSError("Incomplete process information.")
                pages += int(fields[1])
        except (FileNotFoundError, ProcessLookupError):
            continue  # A runner can exit between listing the group and reading its RSS.
    return pages * os.sysconf("SC_PAGE_SIZE")


def group_rss(group):
    if sys.platform == "darwin":
        total = _darwin(group)
    elif sys.platform == "linux":
        total = _linux(group)
    else:
        raise OSError("Unsupported platform.")
    if total <= 0:
        raise OSError("No live model processes measured.")
    return total
