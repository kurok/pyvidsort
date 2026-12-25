"""Screen aligned candidates across their timelines with bounded working memory."""

import math
from collections import Counter
from contextlib import contextmanager
from pathlib import Path

from . import adaptive_cache, catalog, edit_windows, edits, media, native, wording
from .edit_windows import FRAME_BYTES, RATE, SLICE_SECONDS
from .resources import BudgetReached

SCREEN_HZ = RATE // 2


class Runs:
    """Keep the longest runs and the most recent one, including across slices."""

    def __init__(self):
        self.visible = []
        self.count = 0

    def add(self, index):
        if self.visible and self.visible[-1][1] == index:
            self.visible[-1][1] += 1
            return
        self.count += 1
        if len(self.visible) == edits.MAX_RANGES:
            shortest = min(self.visible, key=lambda r: r[1] - r[0])
            self.visible.remove(shortest)
        self.visible.append([index, index + 1])

    def spans(self, duration):
        for a, b in self.visible:
            yield a / RATE, min(b / RATE, duration), b - a


class Slice:
    """Share one decode across pairs, retaining packed signatures or lazy Python grids."""

    def __init__(self, data, seconds):
        self.size = count(seconds)
        if self.size < 1 or len(data) != self.size * FRAME_BYTES:
            raise OSError("Incomplete adaptive slice")
        self.packed = edits.signatures(data) if native.backend is not None else None
        if self.packed is None:
            self.data = data
            self.codes = {}
        self.refined = set()

    def code(self, index):
        if self.packed is not None:
            return edits.FRAME.unpack_from(self.packed, index * edits.FRAME.size)
        if index not in self.codes:
            start = index * FRAME_BYTES
            raw = self.data[start : start + FRAME_BYTES]
            self.codes[index] = edits.FRAME.unpack(edits.signature(raw))
        return self.codes[index]


def count(seconds):
    return math.ceil(seconds * RATE - 1e-8)


class Comparison:
    def __init__(self, left, right):
        self.length = min(left, right)
        self.compatible = abs(left - right) <= 1 / RATE and count(left) == count(right)
        self.windows = Runs()
        self.changes = Runs()

    def compare(self, start, left, right):
        offset = start * RATE
        size = left.size
        # The first and last buckets of each slice are always inspected so
        # an edit across a seek boundary can join into a single run.
        fine = {0, size - 1}
        for a, b in edit_windows.windows(self.length):
            fine.update(range(max(0, int(a * RATE) - offset), min(size, count(b) - offset)))
        different = set()
        for i in range(1, size, 2):
            if edits.different(left.code(i), right.code(i)):
                different.add(i)
                fine.update(range(max(0, i - 2), min(size, i + 3)))
        for i in sorted(fine):
            self.windows.add(offset + i)
            if i % 2 == 0 and edits.different(left.code(i), right.code(i)):
                different.add(i)
        for i in sorted(different):
            self.changes.add(offset + i)
        left.refined.update(fine)
        right.refined.update(fine)

    def report(self, pair):
        if not self.compatible:
            return {
                **missing("Durations or sample counts differ"),
                "reason_code": "incompatible_timeline",
            }
        windows = [[a, b] for a, b, _ in self.windows.spans(self.length)]
        ranges = [
            {"start": a, "end": b, "samples": n} for a, b, n in self.changes.spans(self.length)
        ]
        return edits.classify(
            pair,
            {
                "screened_seconds": self.length,
                "windows": windows,
                "omitted_windows": self.windows.count - len(windows),
                "ranges": ranges,
                "omitted_ranges": self.changes.count - len(ranges),
            },
        )


def missing(reason):
    return {"status": "inconclusive", "reason": reason, "windows": [], "ranges": []}


@contextmanager
def source(directory, row):
    with media.open_checked(directory, row["path"], row["stamp"]) as original:
        preview = row["lrf"]
        if preview:
            with media.open_checked(directory, preview["path"], preview["stamp"]) as f:
                yield f
        else:
            yield original


def screen(directory, records, pairs, budget, progress, errors, *, decoder_request):
    lengths = {}
    for path, row in records.items():
        budget.check()
        try:
            with source(directory, row) as f:
                duration = edits.picture_duration(f, row["duration"], budget)
            lengths[path] = duration
        except (OSError, ValueError) as exc:
            errors.append({"path": path, "error": wording.clip(exc)})
    comparisons = {}
    for pair in pairs:
        a, b = pair["paths"]
        if a in lengths and b in lengths:
            comparisons[a, b] = Comparison(lengths[a], lengths[b])
    refined = Counter()
    start = 0
    pending = {paths: c for paths, c in comparisons.items() if c.compatible}
    while pending:
        budget.check()
        # Once a clip fails, finish independent comparisons without reading
        # any more slices of a partner that has no remaining comparisons.
        active = {p for paths in pending for p in paths}
        slices = {}
        for path in sorted(active):
            end = min(start + SLICE_SECONDS, lengths[path])
            if end > start:
                try:
                    with source(directory, records[path]) as f:
                        data = edit_windows.decode(
                            f, start, end, budget, adaptive=True, decoder_request=decoder_request
                        )
                    slices[path] = Slice(data, end - start)
                except (OSError, ValueError) as exc:
                    errors.append({"path": path, "error": wording.clip(exc)})
        for (a, b), comparison in list(pending.items()):
            budget.check()
            if a not in slices or b not in slices:
                del comparisons[a, b]
                del pending[a, b]
                continue
            comparison.compare(start, slices[a], slices[b])
            if comparison.length <= start + SLICE_SECONDS:
                del pending[a, b]
        for path, block in slices.items():
            refined[path] += sum(
                min(1 / RATE, lengths[path] - start - i / RATE) for i in block.refined
            )
        start += SLICE_SECONDS
        progress(f"Screened through {min(start, max(lengths[p] for p in active)):.2f}s")
    reports = []
    for pair in pairs:
        comparison = comparisons.get(tuple(pair["paths"]))
        reports.append(
            comparison.report(pair) if comparison else missing("Incomplete adaptive evidence")
        )
    checked = sorted({p for paths, c in comparisons.items() if c.compatible for p in paths})
    return {
        "sampled_seconds": round(sum(lengths[p] for p in checked), 6),
        "refined_seconds": round(sum(refined[p] for p in checked), 6),
        "reports": reports,
    }


def check(db, name, budget, result, observations, *, force, progress):
    decoder_request = edit_windows.adaptive_decoder_request()
    pairs = result["pairs"]
    wanted = {p for pair in pairs for p in pair["paths"]}
    records = {r["path"]: r for r in observations if r["path"] in wanted}
    summary = result["edit_checks"] = {
        "adaptive": True,
        "decoder_request": decoder_request,
        "screen_hz": SCREEN_HZ,
        "rate_hz": RATE,
        "candidate_clips": len(records),
        "checked_clips": 0,
        "reused_clips": 0,
        "sampled_seconds": 0,
        "refined_seconds": 0,
        "sources": {},
        "fallbacks": {},
        "changed_pairs": 0,
        "inconclusive_pairs": 0,
    }
    if not pairs:
        return
    root = db.execute("SELECT * FROM roots WHERE name=?", (name,)).fetchone()
    directory = Path(root["path"])
    try:
        budget.check()
        fingerprint = adaptive_cache.key(records, pairs, decoder_request=decoder_request)
        evidence = None if force else adaptive_cache.read(db, name, records, fingerprint)
        reused = evidence is not None
        if not reused:
            if force:
                with db:
                    adaptive_cache.clear(db, name)
            evidence = screen(
                directory,
                records,
                pairs,
                budget,
                progress,
                result["errors"],
                decoder_request=decoder_request,
            )
            result["complete"] &= not result["errors"]
        checked = {
            p
            for pair, report in zip(pairs, evidence["reports"])
            if "screened_seconds" in report
            for p in pair["paths"]
        }
        # Later slices may have taken minutes. Recheck even the shortest
        # participant and its selected preview before publishing the set.
        for path in sorted(wanted if result["complete"] else checked):
            budget.check()
            with source(directory, records[path]):
                pass
        if not catalog.online(root):
            raise OSError("Drive disconnected. Reconnect and rescan.")
        budget.check()
        if not reused and result["complete"]:
            adaptive_cache.write(db, name, records, fingerprint, evidence)
    except (OSError, ValueError, BudgetReached) as exc:
        result["complete"] = False
        result["errors"].append({"error": wording.plain(exc)})
        edits.publish(result, budget, lambda _: missing("Incomplete adaptive evidence"))
        return
    summary.update(
        checked_clips=len(checked),
        reused_clips=len(checked) if reused else 0,
        sampled_seconds=evidence["sampled_seconds"],
        refined_seconds=evidence["refined_seconds"],
        sources=Counter(records[p]["source"] for p in sorted(checked)),
    )
    reports = iter(evidence["reports"])
    edits.publish(result, budget, lambda _: next(reports))
