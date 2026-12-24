# Analysis jobs and portable metadata

## Resumable analysis

Save this UTF-8 job outside the footage as `trip.toml`. The root is
relative to the job file. TOML needs Python 3.11+. Python 3.9 and later
also accept JSON with the same field names and value types.

```toml
schema = 1
stages = ["scan", "exact", "tags"]
retries = 1

[budget]
max_bytes = 2147483648
max_seconds = 900
min_free_mib = 512
cache_mib = 128
duty = 50

[[roots]]
name = "Trip"
path = "footage"
recursive = true
include_edits = false
profile = "light"
exclude = ["scratch/*"]
```

```sh
pyvidsort batch run trip.toml --report trip.json
pyvidsort batch status trip.toml --json
pyvidsort batch run trip.toml --resume --redact
```

Provide 1–100 distinct real roots. Use inventory, light or deep as the
profile. Defaults are recursive inventory and the scan and exact stages.
Each root can set `include_edits = true` to inventory known trim outputs
as protected recordings. The default skips [recorded edits](../../README.md#scan-after-a-trim).
Keep explicit exclusions for other generated output folders.

Choose each stage once. Start with scan. Additional choices are exact,
similar, aligned, check-edits, adaptive, quality, segments, redundancy, audio, rank, cache-samples and
tags. The optional `cache-samples` stage saves [private color frames](local-tags.md#reuse-visual-samples)
for later tagging. Use `stages = ["scan", "cache-samples", "similar"]`
with a light or deep scan on every root and a positive `cache_mib` limit.
The default cap is 128 MiB. Put the cache stage before similar to share
the same seeks. Resume checks picture availability again and resamples
clips missing cached pictures. No batch stage invokes a model. The tags
stage reads current local labels. It never applies new labels. Optional
analysis requires the same extras as its individual command. Jobs cannot
contain arbitrary commands, approvals, imports or destructive actions.

Choose `aligned` with a light or deep scan for a more CPU-intensive
comparison when exports may use different keyframe intervals. It runs
`duplicates --similar --aligned` on each named volume and records its own
checkpoint. For two selected paths, use the [terminal comparison](../../README.md#dji-previews-and-visual-comparison).
You can run both `similar` and `aligned` to study the differences. Their
results can overlap. Neither stage verifies savings or permits file changes.

Use `"stages": ["scan", "check-edits"]` with `"profile": "light"` or
`"deep"` for the [bounded edit check](../../README.md#dji-previews-and-visual-comparison).
It includes aligned comparison and checks candidate clips at 16 Hz.
The Check Edits stage has its own checkpoint and shares aligned anchor
signatures. Inspect `weak_pairs` for possible edits and incomplete
comparisons. Check `errors` before resuming a partial report.

For long clips, use `"stages": ["scan", "adaptive"]` with a light or
deep scan. This stage includes alignment and screens compatible
candidate pairs over the full timeline. It prefers the same LRF as
alignment. Each probe and each seek charges the entire selected file
against the byte budget. The stage keeps its own checkpoint. A retry
of interrupted screening starts at the beginning and can reuse
aligned samples. Compare [timing and catalog size](../results/accuracy.md#adaptive-checks-on-long-recordings)
before applying this to a large volume.

On macOS, set `PYVIDSORT_VIDEOTOOLBOX=1` for the process to request
[VideoToolbox](../../README.md#faster-adaptive-decoding-on-macos) for
adaptive slices. Use the same setting for `batch run`, `batch status`
and `batch run --resume`. A different decoder request makes the saved
adaptive report ineligible for reuse. Older reports used software.
Aligned samples and other stages keep their usual reuse rules.

The job shares byte and elapsed budgets across stages. Limits are
best-effort checkpoints. Use 0–3 retries for transient I/O exceptions.
An unavailable drive produces a partial job while independent drives
continue. A pause file in the work directory stops new work. Remove it
and resume. Interrupted jobs exit 130. Partial jobs return 1 and invalid
configurations return 2. A complete job returns 0.

Status shows the last compatible checkpoint of each stage. Older
`similar`, `aligned`, `check-edits` and `adaptive` reports without the current `comparison_version`
appear as pending. Use `--resume` to apply the current matching rules
to valid cached samples. Exact checkpoints are independent.

Resume rescans the roots
and reads current tags. Successful analysis can reuse a previous report
if the job, roster, identity, metadata, protections, holds and catalog refresh
counter still match. A forced rescan, a confirmed change of root or coarse
timestamps on a master or paired LRF prevent reuse of an old report.
See [ADR 0024](../decisions/0024-catalog-refresh.md).
Coarse time stamps force fresh checks. A resumed report is historical
evidence only. Run without resume to refresh results. Private checkpoints
and per-item errors stay in `batches.sqlite` in the work directory.
`catalog stats` reports storage separately. The optional report must be a
new file outside the media roots. Use `--redact` or top-level
`redact = true` to omit names and details from both outputs.

## Review decisions

```sh
pyvidsort decisions export --format csv --volume Trip --output choices.csv
pyvidsort decisions import reviewed.csv --preview
pyvidsort decisions import reviewed.csv --apply
```

Use a UTF-8 CSV editor that preserves text identifiers. Decision exports
include private notes and reasons. Retain the version, type, opaque clip
ID, volume, relative path, revision and evidence ranges. Change only
choice, reason, notes and reminder date. Use direct review for new rejects
or changing a Keep, Protected or Later decision. Imports cannot approve
file operations. One stale row, changed range, unknown ID, duplicate or
unsafe spreadsheet cell invalidates the whole import. Undo a saved batch
with `pyvidsort tag undo BATCH --apply`.

For JSON decision and tag imports, use each field name once within
each object, including nested objects. A repeated name stops the
import even when both values agree.

## Tags, sidecars and editor ranges

```sh
pyvidsort tags export --clip CLIP --portable --output labels.json
pyvidsort tags import labels.json --preview
pyvidsort tags import labels.json --merge keep-local --apply
pyvidsort tags inspect CLIP
pyvidsort tags inspect CLIP --xmp existing.xmp
pyvidsort tags export --clip CLIP --format xmp --output share.xmp
pyvidsort export selects --volume Trip --handles 1.5 --output ranges.csv
```

Replace CLIP with an ID from `find`. Export to a separate new file.
Adjacent tag export requires both `--adjacent` and one `--clip`. The
output must use the original filename plus `.pyvidsort.json`, `.pyvidsort.csv`
or `.pyvidsort.xmp`. Existing files are never replaced. Sharing presets
omit location, client, notes, technical metadata and review authority.
Labels and relative paths can still contain private details. Pass
`--private` explicitly for private fields on both export and import.
Redacted output is an aggregate JSON summary unsuitable for import.

Tag JSON uses schema 1, kind `tags` and a rows array. Each row contains
the ID, volume, path, revision, byte length, optional SHA-256, keywords,
rating, project, camera, subject, shot type and ranges. Each range carries
start and end in seconds, name, keywords, notes and origin. CSV mirrors
these fields and stores lists as JSON. Exported text that could be
interpreted as a formula has an apostrophe prefix. Import accepts regular
UTF-8 JSON and CSV files up to 16 MiB with at most 10,000 rows.

To transfer labels between catalogs, scan the destination first. Use
`--portable` on export and `--match-by-content` on import for moved or
renamed recordings. These options read complete media files and require
a single byte-identical destination. Narrow ambiguous results with
`--volume` or `--clip`. Use `--merge keep-local` to retain existing
scalar values or `--merge prefer-incoming` to accept nonempty incoming
values. Both preserve existing keywords and ranges. Imported selects
activate a protection hold. The revision history records the origin.
Use [Keyword sources](library.md#keyword-sources) or `find --origins`
to distinguish an existing manual term from an approved embedded,
XMP, model or imported label. These local attributions stay in the
receiving catalog. The exchange schema is unchanged.

A range matches a saved one when its times, name and keywords are equal.
With `--private`, a note on a matching range follows the same rules as
other values. An empty local note is filled in, so notes can be added
after an import without `--private`. A different local note stops the
import until you choose a merge policy. Ranges that differ only in their
notes stay separate. If an incoming note could replace the note of more
than one saved range, `prefer-incoming` adds another range and replaces
none. Without `--private`, notes in the file are ignored and a difference
is not reported. A range with a changed note keeps its recorded origin,
and a released range hold stays released.

Inspection reads container or stream keywords with ffprobe, or a supplied
XMP file. Preview suggestions before adding `--apply`. XMP handles only
a Dublin Core subject bag of keywords and the XMP rating from 0–5.
Export omits range labels and all other fields. No editor sidecar is
modified. Selects export uses source-relative seconds with exclusive end
times, optional handles clamped to duration, frame rate, rating and keywords.
This interchange list requires mapping in the receiving editor. It does
not provide frame-accurate EDL or timecode conversion.

## Verified keeper archives

Choose a separate existing destination with support for exclusive rename.
Keep the work directory and all source roots outside it. An archive includes
whole clips explicitly marked Keep, even if you also marked ranges. Mark
a clip Keep in the library or use the CLI.

```sh
pyvidsort decide CLIP --keep --favorite
pyvidsort archive --collection favorites --dest "$archive" --preview
pyvidsort archive --collection favorites --dest "$archive" --apply
pyvidsort archive --collection favorites --dest "$archive" --resume --apply
```

Use the last command only to resume or reverify. For a smaller selection
use repeated `--clip CLIP` instead of `--collection`. The built-in favorites
collection still requires a Keep decision on every selected file. Any
ineligible member blocks the initial batch. Names are relative to
`DEST/VOLUME`. Known LRF, XMP, XML, SRT, JSON, WAV, AAC and THM companions
are included. Check those companions for private data. New locks,
unsupported companions, structured cards, conflicting names and linked
files require separate investigation. A structured card such as `DCIM` or
Sony `M4ROOT` keeps metadata outside the clip, so copy the whole card. The
destination needs room for pending bytes plus a 64 MiB reserve.

In a normal folder, the Sony metadata file `C0001M01.XML` is a companion of
`C0001.MP4` and is copied with it. If the folder also has a clip named
`C0001M01.MP4`, the file could belong to either clip. The archive then refuses
both clips and names the file. Copy these files yourself.

Earlier versions did not recognize this name and copied only the clip. Scan
the source again before you archive or clean up such clips. To add the missing
file to an existing archive, scan again and repeat the same archive command
with `--resume`.

For browser handoff, open a new session with a fixed destination.

```sh
pyvidsort web --volume Trial --library --archive-dest "$archive"
```

The [drive workspace](library.md#drive-workspace) also accepts `--archive-dest`.
Check the desired rows or use the active recording. Export selects as CSV,
or choose **Group keeper copies by** and select a layout.

| Layout | Example output under the archive destination |
| --- | --- |
| Source folders (default) | `Travel/DCIM/shot.MP4` |
| Recording date | `Travel/2026/08/09/DCIM/shot.MP4` |
| Video format | `Travel/mp4/DCIM/shot.MP4` |

The date is the calendar day in the recording metadata. Missing or invalid
dates go under `Undated`. Format uses the video extension. Previews and
supported companions follow the master into the same folder. Original
relative paths stay intact. Reuse the same layout when resuming a copy.

Choose **Preview archive**, inspect the file list and destination and
type `COPY`. The web flow recognizes previously tracked transfers.
The browser cannot select a different output folder. Closing the tab
does not cancel an active copy.

Keep `archive.sqlite` and the private `archive-*.jsonl` manifests in the
work directory. Ctrl-C prints the path of the manifest. Its last line
usually names the unfinished file with the status `interrupted`. That
line can be missing if the process was killed or the disk is full.
`archive.sqlite` still tracks the file, so `--resume` works in each
case. An interrupted run may leave a hidden part file on the
destination. Reconnect both drives and preview with `--resume`. You can
edit tags, ratings or notes before you resume, as long as the clip is
still marked Keep and the clip and its companions are unchanged. With
`--collection`, check that the edit does not remove the clip from the
collection, or resume with `--clip`. A clip outside the selection is not
resumed or reported. A missing, changed or untracked destination must be
inspected manually. Rechecking the prefix and completed copies requires
source reads. Each published file has passed a SHA-256 readback. The
archive never moves or deletes the sources. The tested macOS exFAT
driver is unsuitable as an archive destination because it cannot publish
files with exclusive rename.
