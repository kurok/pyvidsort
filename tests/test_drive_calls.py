"""Each direct look at the folder of a volume is listed here with the reason why it cannot hang.

A call on a network share that does not answer waits without end. So new code should use mounts.py,
or need() of review.py before the first look. If this test fails, do that, or add the function here
with the reason that fits.
"""

import ast
import unittest
from collections import Counter
from pathlib import Path

import pyvidsort

PACKAGE = Path(pyvidsort.__file__).parent
MODULES = {path.stem for path in PACKAGE.glob("*.py")}
# These functions of catalog.py look at a folder, and one of exchange.py.
LOOKS = {"online", "renumbered", "identity", "numbers", "folder_chain", "inside", "same_folder"}
LOOKS |= {"same_name", "same_place", "ignores_case", "away", "on_disk"}
CALLS = {"stat", "lstat", "exists", "is_dir", "is_file", "is_symlink", "is_mount", "resolve"}
CALLS |= {"samefile", "realpath", "readlink", "scandir", "listdir", "iterdir", "glob", "rglob"}
CALLS |= {"walk", "access", "disk_usage", "statvfs", "pathconf", "open_checked"}
# In these modules, a command can meet a volume that its user did not name. The others work on the
# files of the volume in --volume, which is a limit that the guide names. So only LOOKS count there.
SHARED = {
    "catalog",
    "label_file",
    "exchange",
    "holds",
    "library",
    "library_cli",
    "library_web",
    "marks",
}
SHARED |= {"mounts", "priority", "references", "retire_volume", "review", "suggestions"}
SHARED |= {"versions", "wording"}

CHECKED = "mounts.py found the folder near, or it answered just before"
OWN = "a volume that the command itself names, a limit that the guide names"
PRIVATE = "a file of the work folder, a given file or the program, not a volume"
TOOL = "its callers are listed"

KNOWN = {
    CHECKED: """
        exchange.away exchange.digest exchange.embedded exchange.execute exchange.stop_if_away
        holds.on_disk holds.quarantined holds.range_quarantine holds.release
        library.held_paths library.missing_clip
        library.reachable library.records mounts.Drives.connected mounts.Drives.follow
        mounts.Drives.known mounts.Drives.numbers mounts.Drives.state priority.run
        references.save retire_volume.Kept.by_place retire_volume.held_there review.CleanupGuards.chain review.CleanupGuards.leads_to
        review.CleanupGuards.numbers review.overlapping suggestions.check_sources
        suggestions.images versions.sample
    """,
    OWN: """
        adaptive.check archive.transfer audio.review batch.execute batch.load batch.stamp
        catalog.begin cleanup.reservation cli.run duplicates.check_copies duplicates.checked_roots
        duplicates.finish
        duplicates.hold_check incomplete.usable overlap.compare plans.RemountedRecovery.attach
        plans.RemountedRecovery.check_volume retire.terminal quality.quality
        review.CleanupGuards.find review.Session.check_volume review.Session.opened
        review.is_unchanged scan.scan visual.collect_features web_plans.reviewed
        workspace.Workspace.__init__ workspace.Workspace.counts workspace.Workspace.request
    """,
    PRIVATE: """
        archive.destination catalog.PreviewIndex.__init__ catalog.PreviewIndex.evict
        catalog.cache catalog.stats exchange.read_file
        label_file.digest label_file.look library.damaged_paths library.labeled
        library_cli.by_paths marks.standing
        references.saved retire_volume.check_databases retire_volume.journal_keys
        retire_volume.open_archives retire_volume.save retire_volume.terminal
        review.Database.refresh suggestions.execute suggestions.infer versions.used
        wording.input_file wording.real_folder
    """,
    TOOL: """
        catalog.identity catalog.numbers catalog.ignores_case catalog.same_name catalog.same_place
        catalog.folder_chain catalog.inside catalog.same_folder catalog.online catalog.renumbered
    """,
}


def looks(path):
    """Yield the function around each call that can look at a folder, and the name of the call."""
    tree = ast.parse(path.read_text(encoding="utf-8"))
    # A name counts only if this module defines or imports the function. Variables use them too.
    own = {node.name for node in tree.body if isinstance(node, ast.FunctionDef)}
    own |= {
        name.asname or name.name
        for node in ast.walk(tree)
        if isinstance(node, ast.ImportFrom)
        for name in node.names
    }

    def walk(node, place):
        for child in ast.iter_child_nodes(node):
            inner = place
            if isinstance(child, (ast.FunctionDef, ast.ClassDef)):
                # A function inside another one belongs to it.
                inner = place if len(place) > 1 and place[-1].islower() else (*place, child.name)
            # A function can also be passed on, as in map(catalog.online, roots).
            if isinstance(child, ast.Attribute):
                module = isinstance(child.value, ast.Name) and child.value.id in MODULES
                if child.attr in LOOKS and module or child.attr in CALLS and path.stem in SHARED:
                    yield ".".join(place), child.attr
            elif isinstance(child, ast.Name) and child.id in LOOKS & own:
                yield ".".join(place), child.id
            yield from walk(child, inner)

    return walk(tree, (path.stem,))


class DriveCallTests(unittest.TestCase):
    maxDiff = None

    def test_every_direct_look_at_a_volume_is_known(self):
        found = {place for path in PACKAGE.glob("*.py") for place, _ in looks(path)}
        listed = Counter(place for places in KNOWN.values() for place in places.split())
        self.assertEqual([place for place, count in listed.items() if count > 1], [])
        self.assertEqual(sorted(found - listed.keys()), [], __doc__)
        self.assertEqual(sorted(listed.keys() - found), [], "These look at nothing now.")


if __name__ == "__main__":
    unittest.main()
