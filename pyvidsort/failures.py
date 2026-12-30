"""Remember which clips a scan could not read, until a light or deep scan reads them.

The list of clips shows only the last scan. A clip can leave it and come back, and an interrupted
scan does not replace it. So each failure is also in a table of its own, under the path and under
the file. Decision record 0060 has the reasons.
"""

import json
from collections import defaultdict

from . import catalog

REASON = "probe failed or changed"
# A scan never opens a clip with this reason.
ACTIVE = "possible active recording"
# Shown for a clip that has changed since a scan could not read it.
NOT_CHECKED = "Not checked since a scan could not read it. Scan with --profile light"
NO_TOOL = "Not checked since a scan could not read it. A light or deep scan needs ffprobe"
IN_USE = (
    "Not checked since a scan could not read it. No scan reads it while a .lock, .tmp or .part "
    "file is beside it"
)
ISSUES = (NOT_CHECKED, NO_TOOL, IN_USE)
# An earlier pyvidsort ignores this table, so the version of the catalog stays the same. A failure
# has two rows, because the file can move and another one can take its path:
# - path: the path, whatever file is there now
# - file: the file at any path
# A file that changed while a scan read it has one row of the third kind, replaced.
TABLE = """CREATE TABLE IF NOT EXISTS failures (
    root TEXT NOT NULL, kind TEXT NOT NULL, path TEXT NOT NULL, state TEXT NOT NULL,
    PRIMARY KEY(root, kind, path, state)
) WITHOUT ROWID"""


def advice(reasons):
    """Say what ends the protection of a clip that no scan could read. Empty for other clips."""
    if REASON not in reasons:
        return ""
    if ACTIVE in reasons:
        return (
            "A scan could not read the clip, and no scan reads it while a .lock, .tmp or .part "
            "file is beside it. When the recording is finished and this file is gone, scan the "
            "volume with --profile light."
        )
    return (
        "A scan could not read the clip. Only a scan with --profile light or deep that can read "
        "it ends this protection. This needs ffprobe."
    )


def issue(reasons, probing, wanted):
    """Say why nobody has checked a clip that changed after the failure."""
    if ACTIVE in reasons:
        return IN_USE
    return NO_TOOL if wanted and not probing else NOT_CHECKED


def failed_before(clip):
    """Tell if the last probe of a listed clip failed.

    The reason alone is not enough. An earlier pyvidsort could drop it, and it can be damaged.
    """
    if REASON in (catalog.saved_names(clip["protections"]) or ()):
        return True
    finished = clip["probe_key"] and clip["metadata"] is None
    if not (clip["failure"] or finished):
        return False
    if clip["size"]:
        return True
    # A damaged size can say the file was empty even when the saved stamp has its size.
    stamp = catalog.saved_stamp(clip["stamp"])
    return bool(stamp and stamp[2])


class Failures:
    """The clips of one volume that no scan could read since the last failure."""

    def __init__(self, db, name):
        self.db, self.name = db, name
        # The files in "replaced" gave way to another one during a scan, by path.
        self.paths, self.files, self.replaced = set(), set(), defaultdict(set)
        db.execute(TABLE)
        listed = db.execute("SELECT * FROM clips WHERE root=?", (name,))
        failed = [(row["path"], row["stamp"]) for row in listed if failed_before(row)]
        with db:
            for path, stamp in failed:
                self.add(path, stamp)
        sql = "SELECT kind,path,state FROM failures WHERE root=?"
        for row in db.execute(sql, (name,)).fetchall():
            self.note(*row)

    @staticmethod
    def state(stamp):
        """Return the file number, size and time. A new mount, name or access right keeps them."""
        state = catalog.saved_stamp(stamp)
        # Some drives give every empty file the same number.
        return json.dumps(state[1:4]) if state and state[2] else ""

    def note(self, kind, path, state):
        if kind == "path":
            self.paths.add(path)
        elif kind == "file":
            self.files.add(state)
        else:
            self.replaced[path].add(state)

    def add(self, path, stamp, replaced=False):
        """Save a failure. A replaced file was not read to its end, and another one is there now."""
        path, state = catalog.name_key(path), self.state(stamp)
        rows = [("replaced", path, state)] if replaced else [("path", path, "")]
        if state and not replaced:
            rows.append(("file", "", state))
        for row in rows:
            self.db.execute("INSERT OR IGNORE INTO failures VALUES(?,?,?,?)", (self.name, *row))
            self.note(*row)

    def clear(self, path, stamp):
        """Forget only what the read of this file proves wrong.

        The path has a readable file now. Another file that failed there can be at a new path, so
        its own row stays. A path that was not read stays too: a drive can give the number, size
        and time of the failed file to this one.
        """
        path, state = catalog.name_key(path), self.state(stamp)
        if path in self.paths or path in self.replaced or state in self.files:
            self.db.execute(
                """DELETE FROM failures WHERE root=?1 AND (
                   kind<>'file' AND path=?2 OR kind='file' AND state=?3)""",
                (self.name, path, state),
            )

    def holds(self, path, stamp):
        """Tell if the clip must stay protected. In doubt, another file at the path counts too."""
        path, state = catalog.name_key(path), self.state(stamp)
        return (
            path in self.paths
            or state in self.files
            # The drive can have shown another folder for a moment. Then the same file is back.
            or bool(self.replaced.get(path, {state}) - {state})
        )
