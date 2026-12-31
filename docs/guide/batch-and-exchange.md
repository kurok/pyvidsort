# Run long jobs, exchange data and copy keepers

This page is for work that goes beyond one drive or one program: long analysis jobs
that you can stop and continue, moving decisions and tags in and out, handing ranges
to an editor, and copying your keepers to another drive.

| What you want to do | Section |
| --- | --- |
| Analyze several drives in one run | [Run an analysis job](#run-an-analysis-job) |
| Edit decisions in a spreadsheet | [Review decisions](#review-decisions) |
| Move keywords, ratings and ranges | [Tags, sidecars and editor ranges](#tags-sidecars-and-editor-ranges) |
| Copy finished keepers and verify them | [Verified keeper archives](#verified-keeper-archives) |

Do not use these tools in these cases:

- You want to look at one folder once. The [scan](scanning.md) and
  [duplicates](duplicates.md) commands are simpler.
- You want to delete or move files. No job and no import can do that. Follow the
  [cleanup steps](cleanup.md).
- You need a full backup. An archive holds only the clips you marked Keep.
- You need a frame-accurate EDL or timecode. Ranges are exported in seconds.

In the examples, replace words in capitals, such as `CLIP_ID`, with a value that a
command printed. `pyvidsort find --volume SHOOT` prints clip IDs.

## Run an analysis job

A job file lists folders and the checks to run on them. If a run stops, you can
continue it later. A job never changes your footage, your tags or your decisions.

### Write the job file

Save this as `trip.toml` in a folder outside the footage, for example in `~/jobs`:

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
name = "SHOOT"
path = "/Volumes/SHOOT"
recursive = true
include_edits = false
profile = "light"
exclude = ["scratch/*"]
```

TOML needs Python 3.11 or later. With an older Python, write JSON with the same names
and types.

- `path` can be a full path, or a path relative to the job file. `~` does not work
  here.
- Add one `[[roots]]` block per folder, from 1 to 100. Each needs its own name and its own
  real folder. If two blocks name the same folder, also in another spelling, the job stops
  with `Use distinct real roots.`
- `path` and each pattern in `exclude` need a text. If one is empty, the job does nothing. A
  path that is a dot is the folder of the job file.
- `profile` is `inventory`, `light` or `deep`. If you leave it out, the job uses
  `inventory`. If you leave out `stages`, it runs `scan` and `exact`.
- With `recursive = false`, clips in subfolders leave the list. The job does not stop for
  this. The report says [how many clips left and why](scanning.md#scan-again), but not
  with `--redact`.
- `include_edits = true` also lists the edits that pyvidsort made itself, as protected
  clips. The default [skips them](scanning.md#scan-after-a-trim). Exclude other folders
  with generated files yourself.
- All stages share one budget. The limits are checked between steps, so a run can go a
  little over them.
- `retries` is 0 to 3 and applies to read errors that may go away.

### Run it, look at it, continue it

```sh
pyvidsort batch run ~/jobs/trip.toml --report ~/jobs/trip-report.json
pyvidsort batch status ~/jobs/trip.toml
pyvidsort batch run ~/jobs/trip.toml --resume
```

You see one line per folder and stage:

```text
'SHOOT' scan ok  ''
'SHOOT' exact ok  ''
'SHOOT' tags ok  ''
```

The word after the stage is its state:

| State | Meaning |
| --- | --- |
| `ok` | The stage finished without problems. |
| `partial` | The stage finished with errors or warnings, for example one clip that could not be read. The other results are usable. |
| `error` | The stage could not run, for example because the drive is offline or a limit was reached. The message is at the end of the line. |
| `skipped` | An earlier stage of this folder ended with `error`, or its scan is incomplete. |
| `pending` | The stage has no valid result yet. Only `batch status` shows this. |
| `interrupted` | You stopped the job, for example with Ctrl-C. Only `batch status` shows this. |
| `running` | The stage is running now, or the job ended abruptly, for example after a power loss. Only `batch status` shows this. |

**The line of a `partial` stage does not say why.** Look at `errors` and `warnings` of that
stage in the report, or add `--json` to `batch status`:

```sh
pyvidsort batch status ~/jobs/trip.toml --json
```

| Exit status | Meaning |
| --- | --- |
| 0 | Every stage is `ok` |
| 1 | At least one stage is not `ok`. The other folders still ran. |
| 2 | The job could not start, for example because the job file is not valid |
| 130 | You stopped it |

One damaged clip makes its scan `partial` each time, so `run`, `status` and `--resume` end
with status 1 until you repair, move or [exclude](#write-the-job-file) that clip. The same
happens with a clip that has [damaged labels](troubleshooting.md#decisions-and-tags).

If pyvidsort cannot read the saved result of a stage, `status` shows the stage as `pending`,
and `--resume` runs it again.

The report must be a new file outside the scanned folders. `--redact`, or
`redact = true` at the top of the job file, removes names and details from the output
and the report. To pause new work, use a
[pause file](scanning.md#resource-limits-and-recovery) in the work directory. Remove it and resume.

### Choose the stages

Use each stage once and start with `scan`. Each stage needs the same extras as its own
command.

| Stage | What it does | Needs a light or deep scan |
| --- | --- | --- |
| `scan` | Updates the list of clips | |
| `exact` | Finds identical files. Does not compare [excluded clips](duplicates.md#copies-of-a-clip-that-you-keep). | |
| `similar` | Finds similar takes | Yes |
| `aligned` | The same, with aligned pictures. Uses more CPU. Useful when exports have different keyframe intervals. | Yes |
| `check-edits` | Includes `aligned` and checks candidates 16 times per second. Look at `weak_pairs` for possible edits, and at `errors` before you resume. | Yes |
| `adaptive` | Includes `aligned` and checks possible pairs over their full length. Meant for long clips. | Yes |
| `quality`, `segments`, `redundancy`, `audio`, `rank` | The checks behind the [ranked review](finding-moments.md#rank-segments-for-cleanup-review) | Yes |
| `cache-samples` | Saves [private pictures for later tagging](local-tags.md#reuse-visual-samples) | Yes |
| `tags` | Reads your current tags. It never adds any. | |

- With an `inventory` scan, a job with `aligned`, `check-edits`, `adaptive` or
  `cache-samples` is refused. The other picture and sound stages end as `partial`, unless
  an earlier light or deep scan already stored the details of these clips.
- `similar` and `aligned` can both run, and their results can overlap. No comparison of
  pictures proves that a file is safe to remove. See
  [how to choose a comparison](duplicates.md#choose-a-comparison).
- `adaptive` counts the complete file against the byte budget for each probe and each
  jump. If you interrupt it, the check starts again from the beginning but can reuse
  aligned samples. Look at [time and catalog
  size](../results/accuracy.md#adaptive-checks-on-long-recordings) before you use it on
  a large drive.
- `cache-samples` needs a positive `cache_mib` limit. Put it before `similar` so that
  both read the video only once, for example
  `stages = ["scan", "cache-samples", "similar"]`. A resume checks the pictures and
  makes the missing ones again. Pictures that find no room are counted and do not stop
  the job. The count and the suggested limit cover one volume, at the end of its stage.
  The next volume can push these pictures out. For several volumes, set a `cache_mib`
  that is enough for all of them together.
- No stage runs a tagging model. A job cannot contain other commands, approvals or
  imports.

On macOS you can set `PYVIDSORT_VIDEOTOOLBOX=1` to use
[hardware decoding](duplicates.md#faster-adaptive-decoding-on-macos) for `adaptive`.
Use the same setting for `run`, `status` and `--resume`. With a different setting, a
saved adaptive result does not count.

### What a resume reuses

A resume scans the folders again and reads your current tags. It reuses an earlier
result only if the job, folders, file identities, metadata, protections and holds are
the same. These things force a new check:

- a scan with `--force`, or a confirmed change of the drive
- files or LRF previews whose time stamps are too coarse to trust
- results of `exact`, `similar`, `aligned`, `check-edits` or `adaptive` from an older
  version of the comparison. `batch status` shows them as pending.

A resumed result describes an earlier state. Run without `--resume` for fresh results.
Progress and errors stay in `batches.sqlite` in the work directory, and
`pyvidsort catalog stats` shows its size. See
[decision record 0024](../decisions/0024-catalog-refresh.md).

## Review decisions

Review your decisions in a spreadsheet, then import the file. You can set Keep, Protected
or Later on clips that are undecided or rejected. For every clip, you can edit the reason,
the notes and the reminder.

```sh
pyvidsort decisions export --format csv --volume SHOOT --output choices.csv
pyvidsort decisions import choices.csv --preview
pyvidsort decisions import choices.csv --apply
```

1. Export to a new file. It contains your private notes and reasons.
2. Change only the columns `choice`, `reason`, `notes` and `remind`. Use an editor that
   keeps IDs as text and saves UTF-8.
   If you change `choice`, write a new `reason` too. An unchanged reason belongs to the
   earlier choice, so the import clears it and says so.
3. Preview the changes. A different reason can replace one you wrote locally,
   even when the choice stays the same. The preview names the old reason.
   JSON lists it under `replaced_reasons` or `cleared_reasons`. Redacted reports
   give counts only.
4. Apply the changes. To take an import back, use
   `pyvidsort tag undo BATCH_ID --apply` with the batch ID that the import printed.

**An import cannot take back a Keep, Protected or Later decision, and it cannot create a
reject.** One such row stops the whole import. Make these changes
[in the terminal](library.md#what-blocks-cleanup) first, then export again. One old row,
changed range, unknown ID, repeated row or unsafe cell also stops the whole import. An
import never approves a file operation.

In a JSON file for decisions or tags, use each name once in each object. A repeated name
stops the import, even if both values are the same.

## Tags, sidecars and editor ranges

### Export

```sh
pyvidsort tags export --clip CLIP_ID --portable --output labels.json
pyvidsort tags export --clip CLIP_ID --format xmp --output share.xmp
pyvidsort export selects --volume SHOOT --handles 1.5 --output ranges.csv
```

| Format | What it holds |
| --- | --- |
| Tags as JSON or CSV | Keywords, rating, project, camera, subject, shot type and ranges |
| Tags as XMP | Keywords of the whole clip and the rating from 0 to 5, for one clip. No ranges. |
| Selects as CSV or JSON | Start and end of each range in seconds, frame rate, rating and keywords |

- An export always makes a new file. It never replaces one, and it never changes an
  editor's own sidecar file.
- Location, client, notes and technical metadata are left out. Add `--private` to
  include private fields. The export and the import say how many private fields they left
  out. Keywords and paths can still show private details.
- To write the file next to the clip, use `--adjacent` with one `--clip`. The name must
  be the original file name plus `.pyvidsort.json`, `.pyvidsort.csv` or
  `.pyvidsort.xmp`. An [archive](#verified-keeper-archives) does not copy or report this
  file, so write the labels there with
  `pyvidsort tags export --clip CLIP_ID --portable --output /Volumes/ARCHIVE/Keepers/labels.json`.
  If another computer wrote the file, [import](#import) it first.
- `--handles 1.5` adds 1.5 seconds before and after each range, within the clip. The end
  of a range is not included in it. You must assign the columns in your editor yourself.
  This list is not an EDL and does not convert timecode.
- `--redact` prints totals only. You cannot import that output.

### Export only matching ranges

Use `--range-tag` to send an editor the water shots from a longer
recording. Add a second tag to require both on the same saved range.
The following command also includes a second of handle time on
each side, within the clip.

```sh
pyvidsort export selects --volume SHOOT --range-tag water --range-tag wide --handles 1 --output water-wide.csv
pyvidsort export selects --volume SHOOT --range-tag water --range-tag coast --any-range-tag --range-search dawn --format json --output dawn.json
```

Omit a filter you do not need. A blank `--range-search` or
`--range-tag` stops the command before it opens the catalog, even
when another tag has a value.

The second command accepts either tag. Each exported range must
also contain `dawn` in its name, notes or keywords. A keyword saved
only on the whole clip cannot qualify a range. A collection can
narrow the clips before these filters run.

To make a private list of [shots that still need keywords](library.md#find-shots-without-keywords),
filter on each saved range. Use `present` instead of `missing` for
shots that already have keywords.

```sh
pyvidsort export selects --volume SHOOT --range-keyword-status missing --output needs-tags.csv
```

The exported rows can still contain whole-clip keywords. A range
without keywords cannot satisfy a positive `--range-tag` filter.

To [filter by shot length](library.md#find-shots-by-duration), use
either or both limits. For example, the following command keeps shots
at least three seconds long and adds up to a second at each end.

```sh
pyvidsort export selects --volume SHOOT --min-range-seconds 3 --handles 1 --output long-shots.csv
```

A two-second shot stays out even if its handles would bring it to
four seconds. Limits apply to the saved shot before handles.

Rows stay in saved order. The output includes clip and range keywords
but omits private notes, even when they matched the search. Review
paths and labels before sharing. With no matching ranges, the command
leaves the output path unused. Without range filters it exports every
saved range on the selected clips.

Use `--redact` for a summary that counts the clips with matching
ranges. A clip with three matching shots counts once.

The [browser option](library.md#export-just-the-matching-shots) uses
the last submitted same-range search and downloads CSV without handles.

### Import

```sh
pyvidsort tags import labels.json --preview
pyvidsort tags import labels.json --merge keep-local --apply
```

The file can be UTF-8 JSON or CSV, up to 16 MiB and 10,000 rows. Imported ranges hold
the clip against cleanup, like your own.

To move tags to another catalog, scan the destination first. If files have moved or have
new names, use `--portable` for the export and `--match-by-content` for the import. Both
read the complete files. Each clip needs exactly one identical file at the destination.
Use `--volume` or `--clip` if there are several. The preview names the others, and
[a drive with identical copies](library.md#import-labels-for-a-drive-with-identical-copies)
shows how to go on.

If both sides have a value, choose who wins:

| Option | Rating, project and similar values | Keywords and ranges |
| --- | --- | --- |
| `--merge keep-local` | Your value stays | Both are kept |
| `--merge prefer-incoming` | The value from the file wins, unless it is empty | Both are kept |

The report names the clip and both values for each value that `--merge` does not take. In
JSON the list is called `not_taken`. `--redact` shows only their number. If a row is refused,
the message names its clip and nothing is imported.

Notes on ranges are compared only with `--private`:

- Two ranges are the same if their times, name and keywords are equal.
- An empty note of yours is filled in. You can therefore add notes later by importing
  again with `--private`.
- A different note stops the import until you choose a merge option.
- Ranges that differ only in their notes stay separate. If an incoming note could fit
  several of your ranges, `prefer-incoming` adds a new range and replaces none.
- A range with a changed note keeps its recorded origin. A released hold stays
  released.

[Keyword sources](library.md#keyword-sources) shows later which keywords you typed and
which came from a file.

### Read keywords that are already in a file

```sh
pyvidsort tags inspect CLIP_ID
pyvidsort tags inspect CLIP_ID --xmp existing.xmp
```

This suggests keywords from the video file or from an XMP sidecar. Look at them, then
add `--apply`. From XMP it reads only Dublin Core keywords and the rating. To write
keywords into copies of your files, see
[embedded keywords](../embedded-keywords.md).

### File layout for scripts

Tag JSON has schema 1, kind `tags` and a list of rows. Each row has the ID, volume, path,
revision, byte length, an optional SHA-256, keywords, rating, project, camera, subject,
shot type and ranges. Each range has start and end in seconds, name, keywords, notes and
origin. CSV has the same fields and stores lists as JSON. Text that a spreadsheet could
read as a formula gets an apostrophe in front.

With `--match-by-content --json`, an import also reports these fields. If `--apply` is
refused, they are in the entry under `errors`:

| Field | What it holds |
| --- | --- |
| `file_rows` | Counts. `total` is the whole file and `selected` the rows that you chose with `--row`, or all. Each selected row counts once in `matched`, `unchanged`, `unclear` or `without_labels`. `unclear_with_ranges` counts the unclear rows with saved ranges. `hold_released` counts the imported or unchanged clips whose ranges no longer hold them; a refused import does not have it. `--redact` shows these counts too, also if `--apply` is refused. |
| `unchanged` | Each row that needs no import: its ID, volume, path and labels, and its `clips`. `other_copies` has the clips with the same content that have the labels of no row. If the import uses every row, these clips are in `items` too, with `changed` set to `false`. |
| `unclear` | Each row with labels that needs a decision: its ID, volume and path in the file, its labels, the `reason` and the `candidates` |
| `unclear_without_labels` | The same for rows without labels. They never stop an import. |
| `source` in each of the `items` | The row that the labels come from, if the clip has another ID |
| `not_compared` | The clips of the same size that could not be read, each with its path and the `error`. It is in a row with this reason, or in the entry under `errors`. |
| `not_connected` | The volumes that are not connected, or whose scan did not finish, and that have a clip of this size |

Each clip in `clips`, `other_copies` and `candidates` has its ID, volume, path, revision and
`choice`. `has_labels` says whether it has all labels of the row, and `hold_released` whether
the hold of its saved ranges was released. The `items` have `hold_released` too, also without
`--match-by-content`.

The reasons are `several matches`, `shared match`, `rejected`, `damaged labels`,
`not compared`, `not connected`, `no match` and `no checksum`. The `choice` of a clip with
damaged labels is `unknown`, and its `has_labels` is always false.

## Verified keeper archives

An archive copies the clips you marked Keep to another drive and reads each copy back to
compare its SHA-256. It never moves or deletes the source.

Choose an existing folder on another drive. It must be outside your scanned folders and
your work directory. The drive must support a move that never replaces a file. On macOS,
the tested exFAT driver does not. APFS does.

**Do not scan the archive folder with your usual work directory.** The archive then stops,
see [if you scanned the archive folder](#if-you-scanned-the-archive-folder).

```sh
pyvidsort decide CLIP_ID --keep --favorite
pyvidsort archive --collection favorites --dest /Volumes/ARCHIVE/Keepers --preview
pyvidsort archive --collection favorites --dest /Volumes/ARCHIVE/Keepers --apply
```

You see each file with its state:

```text
verified 'SHOOT/Camera/clip.mp4'
```

A preview prints `new`, `resume` or `verify` and has not checked any copy. Only `verified` or
`reverified` after `--apply` means that pyvidsort read the copy back and compared it.

Before copying, pyvidsort checks for new [hold markers](scanning.md#hold-a-recording).
On macOS it asks the destination drive to store the verified contents before giving the
copy its final name. A write error at this step leaves a hidden part file for `--resume`.
After the rename, pyvidsort asks the drive to store the name. On Linux, the system waits
for the drive to store each file and its folder. Some drives ignore such a request, on macOS
and on Linux. If the drive or your system refuses it, the message is `pyvidsort could not
confirm that the destination drive has stored every file.` The status does not change.
**Eject the drive normally before you unplug it, also without this message.**

- `favorites` stands for all clips that you marked as favorite. Only `archive` knows this
  name. In a search, use `--favorite`. If you have a saved search with the name `favorites`,
  the archive stops and copies nothing. Then use `--favorite` for the clips that you marked,
  or `--saved-search favorites` for the saved search. To copy single clips, use
  `--clip CLIP_ID` and repeat it.
- Every selected clip needs a Keep decision, also if you saved ranges in it. One clip
  that does not qualify stops the whole first run.
- The whole clip is copied, with its LRF, XMP, XML, BIM, PPN, KLV, SRT, JSON, WAV, AAC and
  THM files. Check these files for private data.
- Lock files, unknown sidecar files, linked files, name conflicts and camera card folders
  stop the copy. A card such as `DCIM` or Sony `M4ROOT` can keep data outside the clip, so
  copy the whole card yourself. The same is true for an
  [exported Blu-ray folder](scanning.md#exported-blu-ray-folders).
- `Companion set changed or unsupported` names the sidecar file. If you added or removed it
  after the last scan, scan the source again and repeat the archive command.
- The destination needs room for the new files plus 64 MiB.

### Which sidecar files are copied

| Clip | Copied with it, if the file is in the same folder |
| --- | --- |
| `clip.mp4` | `clip.xmp`, `clip.mp4.xmp`, and the other types above with the same name |
| `C0001.MP4` | Also the [Sony metadata files](scanning.md#sony-metadata-files) `C0001M01.XML`, `C0001R01.BIM`, `C0001I01.PPN` and `C0001M02.KLV` |
| `C0001 2.MP4` or `C0001 copy.MP4` | Also `C0001M01 2.XML` or `C0001M01 copy.XML`, and a BIM, PPN or KLV file with the same ending as the clip |

**A file with a name that is only close to the clip is not copied.** The archive copies the
clip, names the file and ends with status 1, because you may need it:

```text
verified 'SHOOT/Camera/C0001.MP4'
1 file looks like part of a clip, but its name does not match any clip. Only reported, not moved or copied: 'SHOOT/Camera/C0001M01 2.XML'. To copy such a file with its clip, give it the matching name, scan again and repeat the archive, in the terminal with --resume. A file that you copy by hand is reported again.
```

Such a file can also be a subtitle such as `clip.en.srt`. Not every file is found. See
[files that look like part of a clip](scanning.md#files-that-look-like-part-of-a-clip).

**In a script, read `errors` in the `--json` output, because status 1 alone does not mean
that a copy failed.** After `--apply`, all files were copied and checked if `errors` is empty
and `verified` equals `files`. `unmatched` lists the named files. A clip with a
[damaged catalog entry](troubleshooting.md#scanning) or
[damaged labels](troubleshooting.md#decisions-and-tags) is not in `files`. Only `warnings`
names it. It does not name a damaged catalog entry on a volume that has nothing for your
selection. In `members`, `drive_confirmed` is `true` for a file that the drive has stored, as
far as it says so. If it is `false` for one file or more, `unconfirmed` has the message about it.
Without such a file, `unconfirmed` is missing.

To get status 0, do one of these for each named file. Then repeat the command with
`--resume`:

- **Archive it with the clip:** give it the matching name, for example `clip.srt`, and scan
  again.
- **Leave it out, or copy it by hand:** move it out of the folder of the clip, for example to
  `Camera/Subtitles`. While it is next to the clip under the old name, every archive reports
  it and ends with status 1, also if you already copied it by hand. No option turns this off.

An editing project can lose a file that you rename or move. Check your projects first.

If the folder also has a clip named `C0001M01.MP4`, the file `C0001M01.XML` could belong to
either clip. The archive then refuses both clips and names the file. The same is true for
`C0001I01.MP4` and `C0001I01.PPN`. Copy these files yourself.

**Earlier versions did not know the Sony names and copied only the clip, without a message.**
Scan the source again before you archive such clips. To add the missing files to an archive
that you already made, scan the source again and repeat the same archive command with
`--resume`.

### Copy from the browser

```sh
pyvidsort web --volume SHOOT --library --archive-dest /Volumes/ARCHIVE/Keepers
```

The [drive workspace](library.md#drive-workspace) accepts `--archive-dest` too. Check the
clips, or open one. Choose a layout under **Group keeper copies by**, then **Preview
archive**. Look at the list and the destination, and type `COPY`.

| Layout | Example below the destination |
| --- | --- |
| Source folders (default) | `SHOOT/Camera/clip.mp4` |
| Recording date | `SHOOT/2026/08/09/Camera/clip.mp4` |
| Video format | `SHOOT/mp4/Camera/clip.mp4` |

The terminal command always uses the source folders. The date comes from the recording
metadata. Clips without a valid date go under `Undated`. Sidecar files stay next to their
clip. Use the same layout when you continue a copy.

The browser cannot change the destination. It recognizes files that it copied before.
Closing the tab does not stop a copy.

### Continue an interrupted copy

```sh
pyvidsort archive --collection favorites --dest /Volumes/ARCHIVE/Keepers --resume --preview
pyvidsort archive --collection favorites --dest /Volumes/ARCHIVE/Keepers --resume --apply
```

Use `--resume` also to add clips to a finished archive. Repeat the command with the old and the
new clips. pyvidsort checks the copies that are already there and copies the new clips.
Without `--resume`, you get `Tracked destination 'SHOOT/Camera/clip.mp4'. Repeat the command
with --resume to check or complete this copy and to add new clips.`

- `An untracked archive destination exists` also appears if you copied a sidecar file into
  the archive yourself. Compare it with the file next to the source clip. If both are the
  same, delete the copy in the archive and repeat the command with `--resume`. pyvidsort
  then copies the file and verifies it.
- `Overlapping archive names` appears if two clips share a sidecar file, such as `C0001.MP4`
  and `C0001.MOV` with one `C0001M01.XML`. Archive each of these clips to its own folder.

Connect both drives first. If the destination was lost during the copy, the message names it.
If the source was lost, the message can also be `The system reported a problem … (Input/output error)`. A resume works
in both cases. It checks the finished copies again and completes the rest.

You can change tags, ratings and notes before you resume. The clip must still be marked Keep,
and the clip and its sidecar files must be unchanged. If your edit removes a clip from the
collection, or if you replaced or deleted the collection, resume with `--clip`. A clip
outside the selection is not resumed and not reported.

An interrupted copy can leave a hidden part file at the destination. Look yourself at any
copy that is missing, changed or unknown. pyvidsort does not replace it. If a previous
power loss left an empty or truncated file under its final name, keep the original and
use a new empty archive destination. Verify the new copy before deciding what to do
with the damaged one. After a power loss,
a part file can stay without a message. Its name starts with `.pyvidsort-` and ends with
`.part`. You can delete it when every archive to this destination is complete.

Keep `archive.sqlite` and the private `archive-*.jsonl` files in the work directory. After
Ctrl-C, the path of the `.jsonl` file is printed. Its last line usually names the
unfinished file with the status `interrupted`. The line can be missing if the process was
killed or the disk was full. A resume works in each case, because `archive.sqlite` tracks
the file. See [decision record 0014](../decisions/0014-verified-archives.md).

### If you scanned the archive folder

pyvidsort never archives into a folder that you scanned, so that a copy cannot land among
your sources. This also counts for a folder inside a scanned folder, and for a folder that
contains one. If you scan the archive folder with the same work directory, every later
`archive` to it stops, also with `--resume`. `web --archive-dest` does not start:

```text
Error: The destination overlaps a scanned folder: volume 'ARCHIVE' at '/Volumes/ARCHIVE/Keepers'. Choose a new folder outside every scanned folder. Files that are already in the destination stay as they are.
```

Your finished copies are not affected, but as long as the folder is in the catalog, `--resume`
cannot check or complete them. You cannot [retire a volume](cleanup.md#retire-a-volume) while
its folder is connected. Use a new folder for all later copies:

```sh
mkdir /Volumes/ARCHIVE/Keepers-2
pyvidsort archive --collection favorites --dest /Volumes/ARCHIVE/Keepers-2 --apply
```

This copies every selected clip again. To copy only the new clips, name them with `--clip`. If
you scanned the whole drive ARCHIVE, each folder on it is inside a scanned folder. Then use
another drive.

**To compare an archive with its source, scan both with a separate work directory.** Your usual
catalog then does not know the archive folder, and you can continue the archive:

```sh
pyvidsort scan /Volumes/SHOOT -r --volume SHOOT --work-dir ~/archive-check
pyvidsort scan /Volumes/ARCHIVE/Keepers -r --volume ARCHIVE --work-dir ~/archive-check
pyvidsort duplicates --exact --volume SHOOT --keeper-volume ARCHIVE --work-dir ~/archive-check
```

A clip has an identical copy only if it has its own line `Identical: [SHOOT] ...` below a line
that starts with `Keep [ARCHIVE]`. Clips with sidecar files and other
[protected clips](scanning.md#why-a-recording-is-protected) are left out. With your usual work
directory, the comparison would also leave out each clip that you marked Keep.
