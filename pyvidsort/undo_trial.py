"""Try the steps of a refused undo on a copy of the labels, before a person takes the first one."""

import math
import sqlite3
import threading
import time
from contextlib import closing
from heapq import heappop, heappush

from . import catalog, label_file, library
from .commands import Lines, command, placeholder
from .mounts import Drives
from .resources import TIME_REACHED, Budget, BudgetReached
from .review import Blocked, Stale, Unreachable

# The trial of a refused undo ends after this time.
TRIAL_SECONDS = 3
# It compares no larger files.
TRIAL_BYTES = 1 << 26
UNTRACED = "Damage in the history hides what the undo of a later change took back."


# These refusals can end without another undo, so none of them proves anything.
PASSING = (library.Passing, Unreachable, OSError, BudgetReached)
# These causes of a Blocked stay until a person ends them, whatever else is undone. Any other cause
# proves nothing: the refusal then gives the reason, but does not call the undo impossible.
LASTING = {"hold"}


class Expired(Exception):
    """The time for a trial is over."""


class Comparison:
    """Compare each pair of files once. With a deadline, large files count as equal without a look.

    It also has the drives of the undo, which remember a volume that does not answer.
    """

    def __init__(self, home, drives=None):
        self.home, self.known, self.drives = home, {}, drives or Drives(home)
        self.deadline, self.assumed = None, False

    def __call__(self, a, b):
        from .duplicates import identical

        pair = frozenset((a, b))
        if pair not in self.known:
            if self.deadline is None:
                self.known[pair] = identical(a, b, Budget(self.home))
            elif a.size > TRIAL_BYTES:
                self.known[pair] = self.assumed = True
            else:
                left = max(0, self.deadline - time.monotonic())
                try:
                    self.known[pair] = identical(a, b, Budget(self.home, seconds=left))
                except BudgetReached as exc:
                    if str(exc) == TIME_REACHED:
                        raise Expired from exc
                    raise
        return self.known[pair]


class Rehearsal(sqlite3.Connection):
    """A copy of the labels in memory. It is no label file, so label_file.py has nothing to note."""

    recorded = marked = True
    deadline = math.inf

    def execute(self, *args):
        # Every step asks for each of its clips, so this also ends the trial of a large batch.
        if time.monotonic() > self.deadline:
            raise Expired
        return super().execute(*args)


def rehearsal(db, deadline=math.inf):
    """Open a copy of the saved labels in memory, to try changes that nobody must see.

    A transaction that is rolled back would lock the labels for other commands while it compares
    files, and it would leave a journal file if the command is killed.
    """
    # The trial has its own thread, and only one thread at a time uses the copy.
    copied = sqlite3.connect(":memory:", factory=Rehearsal, check_same_thread=False)
    try:
        copied.row_factory, copied.text_factory = db.row_factory, db.text_factory
        copied.deadline = deadline
        db.execute("BEGIN")
        try:
            # Without this first read, the copy would wait for a locked file without end.
            db.execute("SELECT count(*) FROM sqlite_master").fetchone()
            db.backup(copied)
        finally:
            db.rollback()
    except BaseException:
        copied.close()
        raise
    return closing(copied)


class Trial:
    """Try on a copy of the labels what a person would do: undo what blocks, then the batch itself.

    This has its own thread, because nothing else can end a read of a drive that does not answer.
    """

    def __init__(self, home, db, batch, text, direct, place, compare):
        self.home, self.batch, self.text, self.place = home, batch, text, place
        self.db, self.compare, self.direct = db, compare, direct
        rows = db.execute("SELECT id FROM changes WHERE batch=?", (batch,))
        self.asked = {uid for (uid,) in rows}
        # Every way needs these batches. The direct one must go before the others that are known.
        self.needed = {direct}
        self.way, self.problems, self.error, self.expired = None, [], None, False

    def run(self):
        """Return the batches of a way that leads to the undo, or None. Refuse if none can."""
        self.compare.deadline = deadline = time.monotonic() + TRIAL_SECONDS
        # A volume that does not answer then ends the trial in time, and the refusal can name it.
        self.compare.drives = self.compare.drives.within(deadline)
        thread = threading.Thread(
            target=self.work, args=(rehearsal(self.db, deadline),), daemon=True
        )
        thread.start()
        thread.join(max(0, deadline - time.monotonic()) + 1)
        if self.error:
            raise self.error
        way = self.way
        self.expired = not way and (self.expired or thread.is_alive())
        return way

    def work(self, base):
        try:
            with base as saved, closing(catalog.connect(self.home)) as index:
                # Most ways have one order: the newest change goes first.
                self.way = self.search(index, saved) or self.search(index, saved, every=True)
        except Expired:
            self.expired = True
        except Exception as exc:  # noqa: BLE001 - run() raises it for the person.
            self.error = exc
        finally:
            self.compare.drives.end()

    def search(self, index, saved, every=False):
        """Find the way that takes the fewest holds of other clips and changes the fewest of them.

        Return None if there is none. With every, also try each order of the steps.
        """
        ways, seen, number = [((0, 0), 0, ())], {frozenset()}, 0
        while ways:
            cost, _, way = heappop(ways)
            with rehearsal(saved, saved.deadline) as copied:
                made = {self.take_back(index, copied, step, True)["batch"] for step in way}
                while True:
                    steps = self.steps(index, copied, way, made, every)
                    if steps is None:
                        return way
                    for step in reversed(steps):
                        after = frozenset((*way, step))
                        if after not in seen:
                            seen.add(after)
                            number -= 1
                            more = price(saved, step, self.asked)
                            total = tuple(map(sum, zip(cost, more)))
                            heappush(ways, (total, number, (*way, step)))
                    if not ways or ways[0][2][:-1] != way:
                        break
                    # The best way goes on from here, so it needs no new copy.
                    cost, _, way = heappop(ways)
                    made.add(self.take_back(index, copied, way[-1], True)["batch"])
        return None

    def take_back(self, index, copied, batch, apply):
        return library.take_back(
            index, self.home, copied, batch, apply, None, self.place, self.compare
        )

    def steps(self, index, copied, way, made, every):
        """List the batches that block the undo and can go now. Return None if nothing blocks it.

        Refuse at once if every way needs a batch that cannot be undone.
        """
        found, todo, known = [], [self.batch], {self.batch}
        needed = {self.batch}
        while todo:
            current = todo.pop(0)
            sure, name = current in needed, None if current == self.batch else current
            more = []
            try:
                self.take_back(index, copied, current, False)
            except library.Later as exc:
                if exc.batch in way or exc.batch in made:
                    problem = Stale(UNTRACED)
                elif exc.reason:
                    problem, name = Stale(exc.reason), exc.batch
                else:
                    problem, more = None, list(exc.others) if every else [exc.batch]
                    if sure:
                        needed.update(more)
                        self.needed.update(more)
                        self.direct = self.direct if way else exc.batch
            except library.NoSurvivor as exc:
                problem = Stale(exc.reason)
                if exc.rejected:
                    self.problems.append(problem)
                    problem, more = None, rejecting(copied, exc.rejected)
            except label_file.Lost:
                raise
            except PASSING as exc:
                if sure:
                    raise not_yet(self.text, exc) from exc
                problem = exc
            except Blocked as exc:
                if exc.details.get("cause") not in LASTING:
                    self.problems.append(exc)
                    continue
                problem = exc
            except Stale as exc:
                problem = exc
            except ValueError as exc:
                # Nobody expects this one, so it proves nothing.
                self.problems.append(Stale(str(exc) or type(exc).__name__))
                continue
            else:
                if current == self.batch:
                    return None
                found.append(current)
                continue
            if problem and sure:
                raise alike(problem, cannot(self.text, name, str(problem)))
            self.problems += [problem] if problem else []
            more = [batch for batch in more if batch not in known and batch not in way]
            known.update(more)
            todo += more
        return found

    def no_way(self, notes):
        """Say what blocks each way that the trial found. This is no proof that there is none."""
        for problem in self.problems:
            if isinstance(problem, PASSING):
                return not_yet(self.text, problem)
        reasons = [without_advice(str(problem)) for problem in self.problems]
        # The same reason can end several ways, or be the first refusal.
        reasons = [reason for reason in dict.fromkeys(reasons) if reason not in self.text][:3]
        told = " ".join(notes) + " pyvidsort found no way to undo this batch. "
        for reason in reasons:
            # Nothing may follow a command on its line.
            told = told + reason + (Lines("", "") if len(reason.lines) > 1 else " ")
        return Stale(
            told + "It did not try every order, so there can be a way. Look at the changes with "
            f"{command('history', 'CLIP_ID')} before you undo one of them. {library.BY_HAND}"
        )


def rejecting(db, ids):
    """List the batches whose undo can end the Reject of one of these clips, the newest first."""
    from .versions import both, follow

    found = {}
    for uid in ids:
        rows = db.execute(
            "SELECT rowid AS time, * FROM changes WHERE id=? ORDER BY revision", (uid,)
        ).fetchall()
        steps = [step["row"] for step in follow(rows)[0] if step["counts"]]
        for row in reversed(steps):
            before, after = both(row)
            if before and after and before["choice"] != "reject" == after["choice"]:
                found[row["batch"]] = row["time"]
                break
    return sorted(found, key=found.get, reverse=True)


# What a person reads for each label. The holds come first.
HOLDS = ("choice", "favorite", "project_hold", "range_hold")


def taken(db, batch, asked):
    """Yield each other clip that the undo of a batch changes, with the labels it loses and gets."""
    from .versions import both

    for row in db.execute("SELECT * FROM changes WHERE batch=?", (batch,)).fetchall():
        if row["id"] in asked:
            continue
        before, after = both(row)
        if after is None:
            # The labels are still right, or nothing could undo this batch.
            sql = "SELECT data FROM library WHERE id=?"
            after = library.saved_labels(db.execute(sql, (row["id"],)).fetchone()[0])
            after = after or library.EMPTY
        lost, again, hold = [], [], False
        for name in sorted(library.EMPTY, key=lambda name: name not in HOLDS):
            old, new = before[name], after[name]
            if old == new:
                continue
            gone = (
                [x for x in new if x not in old]
                if isinstance(new, list)
                else new != library.EMPTY[name]
            )
            if gone:
                lost.append(word(name, new))
                hold = hold or name in HOLDS and new != "reject"
            if old != library.EMPTY[name] and not (gone and name not in HOLDS):
                again.append(word(name, old))
        if lost or again:
            yield row["id"], lost, again, hold


def word(name, value):
    if name == "choice":
        return value.capitalize()
    return {"keywords": "tags", "ranges": "passages"}.get(name, name.replace("_", " "))


def price(db, batch, asked):
    """Count the other clips that lose a hold with the undo of a batch, and all that it changes."""
    holds = [hold for *_, hold in taken(db, batch, asked)]
    return sum(holds), len(holds)


def effects(db, way, asked):
    """Say what the undo of these batches changes on other clips, and whether one loses a hold."""
    from .holds import brief

    clips = {}
    for number, batch in enumerate(way):
        for uid, lost, again, hold in taken(db, batch, asked):
            clip = clips.setdefault(uid, {"lost": {}, "again": {}, "hold": False})
            clip["hold"] = clip["hold"] or hold
            for name in lost:
                # A step in between can set it again. Only the next step must name this.
                if name not in clip["again"]:
                    clip["lost"][name] = number
                elif clip["again"][name]:
                    del clip["again"][name]
            for name in again:
                clip["again"].setdefault(name, number)
    clips = {uid: clip for uid, clip in clips.items() if clip["lost"] or clip["again"]}
    if not clips:
        return "", False
    sql = "SELECT path FROM library WHERE id=?"
    named = [
        (not clip["hold"], library.saved_path(db.execute(sql, (uid,)).fetchone()[0]), clip)
        for uid, clip in clips.items()
    ]
    parts = []
    for _, path, clip in sorted(named, key=lambda item: item[:2])[:3]:
        parts += [
            f"{brief(path)} {verb} {', '.join(clip[key])}{end}"
            for key, verb, end in (("lost", "loses", ""), ("again", "gets", " again"))
            if clip[key]
        ]
    more = f"; and {len(clips) - 3} more" if len(clips) > 3 else ""
    count = "1 other clip changes" if len(clips) == 1 else f"{len(clips)} other clips change"
    return f"{count}: {'; '.join(parts)}{more}.", any(clip["hold"] for clip in clips.values())


def without_advice(text):
    """Leave out the advice that the refusal gives once at its end. Real lines stay lines."""
    lines = getattr(text, "lines", [text])
    return Lines(*(line.replace(library.BY_HAND, "").rstrip() for line in lines))


def not_yet(text, exc):
    text = f"{text} pyvidsort cannot tell yet whether this undo can work. " + cause(exc)
    return alike(exc, Stale(text))


def alike(exc, refusal):
    """Give a refusal the details of its cause, so JSON names the volume or the clip."""
    return Blocked(str(refusal), **exc.details) if isinstance(exc, Blocked) else refusal


def cannot(text, batch, reason):
    """Refuse an undo because of a later batch, or because of the batch itself without one.

    Every way must need this batch, and no other undo can change the reason.
    """
    what = (
        f"The later batch {batch} cannot be undone."
        if batch
        else "Do not undo later changes for this: this batch cannot be undone after that either."
    )
    # Nobody can change damaged labels by hand. Their text names the backup.
    advice = "" if library.BY_HAND in reason or library.RESTORE in reason else " " + library.BY_HAND
    return Stale(f"{text}{advice} {what} " + reason)


def cause(exc):
    """Say what stops an undo only for now, and what a person can do."""
    from .holds import brief

    if not isinstance(exc, OSError):
        # A text with lines can end with a command.
        return str(exc) + ("" if isinstance(str(exc), Lines) or str(exc).endswith(".") else ".")
    clip = getattr(exc, "clip", None)
    return (
        f"Could not read {brief(clip.path) if clip else 'a file'}: {exc.strerror or exc}. Check the "
        "drive and the file. If the file changed, scan the volume again. Then repeat the undo."
    )


def refusal_of(home, db, batch, error, place, compare):
    """Return the refusal of an undo, with the first step of a way that leads to it."""
    text, direct = str(error), None
    if isinstance(error, library.Later):
        direct = error.batch
        if error.reason:
            return cannot(text, direct, error.reason)
    else:
        text = error.reason
    trial = Trial(home, db, batch, text, direct, place, compare)
    way = trial.run()
    # The trial can take long, and without the labels no command works.
    label_file.check(home)
    notes = [text]
    if way and compare.known:
        notes.append(
            "At least one of these undos rejects a clip again. It then compares the whole file "
            "with a copy, which can take long."
        )
    if trial.expired or compare.assumed:
        why = (
            f"the check ends after {TRIAL_SECONDS} seconds"
            if trial.expired
            else "the check does not compare large files"
        )
        notes.append(f"pyvidsort has not tested whether all steps up to your undo work: {why}.")
    if not way:
        if not (direct and (trial.expired or compare.assumed)):
            return trial.no_way(notes)
        way = [trial.direct]
    needed = way[0] in trial.needed
    if not needed:
        notes.append("The undo needs another copy that is not rejected.")
    changed, holds = effects(db, way, trial.asked)
    if changed:
        notes.append(f"On the way, {changed}")
    if holds:
        notes.append("Decide first whether you want that. Only then undo this change:")
    else:
        notes.append(f"First undo this {'later ' if needed else ''}change:")
    line = command("tag", "undo", way[0], *place, "--apply")
    return Stale(" ".join(notes) + Lines("", f"  {line}") + placeholder(place))
