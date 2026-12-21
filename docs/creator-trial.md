# Compare two reviews privately

Use [issue #2](https://github.com/kurok/pyvidsort/issues/2) and
[issue #31](https://github.com/kurok/pyvidsort/issues/31) to record aggregate
outcomes. The [scorer](../tools/evaluate_review.py) reads four local reports.
It never opens footage or the catalog. It cannot verify identities, measure
free space or approve any file operation. This is a study of human decisions.

## Before either review

1. Prepare two separate sets, matched for clip count, duration, format,
   number of duplicate groups, available duplicate bytes and difficulty.
   Include useful sound, different takes and bad openings. Use different
   material to minimize recall. The scorer checks counts, distinct catalog
   IDs and distinct volume/path pairs. Matching content and difficulty
   requires a human.
2. Have a separate person label important clips, intervals and preferred
   originals privately. Verify exact group memberships and byte lengths
   before review. Set the same achievable byte target for both sets. Keep
   answers hidden from the reviewer. Choose the first method at random.
   Reverse the order on the next matched pair.
3. Make a private directory outside the repository and the source folders.
   Store the labels, measurements and private exports there. Here is a
   small **fictional** `labels.json`. Use exact catalog volume names and
   relative paths. IDs such as `a` belong to this worksheet only.

```json
{
  "schema": 1,
  "goal_bytes": 10000000,
  "manual": {
    "volume": "SetA",
    "clips": {
      "a": {"path": "a.mp4", "protected": true},
      "b": {"path": "b.mp4", "protected": false},
      "c": {"path": "c.mp4", "protected": true, "good_seconds": [[2, 5]]}
    },
    "expected_exact": [{"members": ["a", "b"], "preferred": "a", "bytes": 11000000}],
    "target": ["c", 0]
  },
  "assisted": {
    "volume": "SetB",
    "clips": {
      "d": {"path": "d.mp4", "protected": true},
      "e": {"path": "e.mp4", "protected": false},
      "f": {"path": "f.mp4", "protected": true, "good_seconds": [[6, 9]]}
    },
    "expected_exact": [{"members": ["d", "e"], "preferred": "d", "bytes": 11000000}],
    "target": ["f", 0]
  }
}
```

Each group gives the logical length of **one** member. Each target identifies
one clip and a zero-based index into its good ranges. Seconds use an
exclusive end. A preferred survivor and any clip with good ranges count
as protected even without an explicit hold in the catalog.

## Run the two methods

Use identical [light scans](../README.md#scan-a-usb-drive) and the same
timer boundaries. For each set start the timer before opening the player
or generating the review queue. Include time to inspect sound, compare
versions and record decisions. Use a stopwatch. Stop on the first claimed
target or at the agreed time limit. Freeze the corresponding export
immediately. If a review stops early, retain the measured time and report
the shortfall. Never clean up media during this trial.

- For the manual set, scrub the recordings in a player without queue
  suggestions. Record choices with [clip decisions](library.md#terminal-review)
  and [range marks](library.md#metadata-and-selects).
- For the assisted set, use the [storage queue](library.md#rank-a-storage-review)
  and browser or terminal comparison tools. Record the same types of
  decisions. Count inspected suggestions once. Count wrong suggestions
  against the labels, including cases where different action on the
  same background appeared to match. A rescue means the reviewer
  reconsidered a rejection and finally chose Keep or Protect.
- After each export, test retrieval separately. Give the reviewer a
  description of the desired moment. With the volume safely offline,
  measure time to a selected clip or the time limit. Record which
  aids helped. Reconnect and record the timestamp actually replayed.
  Exclude this search from the review timer.

From the private directory, export each volume at its stopping point.

```sh
pyvidsort decisions export --volume SetA --format json --output manual.json
pyvidsort decisions export --volume SetB --format json --output assisted.json
```

Use a separate `observations.json`. The values below demonstrate the fields
only. Replace all times and answers with actual observations. Record the
first method, elapsed seconds, rescued worksheet IDs and inspected and
wrong suggestion counts. Manual scrubbing must use zero suggestions.
Omit `lookup` when untested. For a failed search use `null` for both
`selected` and `replayed_at`. For a failed replay use `null` for the
timestamp. Allowed aids are `keyword`, `filter`, `thumbnail`, `notes`
and `other`.

```json
{
  "schema": 1,
  "first": "assisted",
  "manual": {
    "elapsed_seconds": 110,
    "rescued": [],
    "suggestions": 0,
    "wrong": 0,
    "lookup": {"selected": null, "replayed_at": null, "offline_seconds": 60, "helped": []}
  },
  "assisted": {
    "elapsed_seconds": 95,
    "rescued": ["f"],
    "suggestions": 3,
    "wrong": 1,
    "lookup": {"selected": "f", "replayed_at": 6.3, "offline_seconds": 12, "helped": ["keyword"]}
  }
}
```

## Interpret the comparison

From the checkout with the virtual environment active, set `trial` to the
private report directory and run the following.

```sh
python -m tools.evaluate_review "$trial/labels.json" "$trial/observations.json" \
  "$trial/manual.json" "$trial/assisted.json"
```

A rejected copy earns credit only in a labeled exact group whose preferred
survivor was marked Keep or Protect. Near matches, unlabeled files,
protected members and saved moments earn zero credit. Each copy counts
at most once. `seconds_saved` subtracts assisted time from manual time.
It is null if either set falls short or has any uncredited rejection.
Negative time indicates slower assisted review. No free space is claimed.

`moments_in_rejected_clips` is a count of risky decisions.
`moments_without_full_mark` counts labeled ranges lacking one complete
covering mark, even when the clip was kept. A successful lookup requires
the target clip and a replay time inside the requested interval. Treat
self-reported times, suggestions and rescues as observations. Cross-check
against the private exports. Withhold comparisons for mismatched sets or
inconsistent stopwatch boundaries. Report human observations separately
from [automated trials](walkthrough.md). Never publish the four inputs.
