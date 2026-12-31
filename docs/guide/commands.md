# Commands and options

This page lists every pyvidsort command with its purpose, its main options and
what it can write. Use it to look something up. To learn a task step by step,
follow the guide linked next to each command.

To see all options of a command in the terminal, each with its effect, unit and default:

```sh
pyvidsort duplicates --help
```

`pyvidsort --version` prints the version.

In the examples, `SHOOT` is a volume name that you gave in a
[scan](scanning.md). Replace words in capitals such as `CLIP_ID` with a value that
a command printed. `pyvidsort find --volume SHOOT` prints clip IDs.

## All commands

In the third column, "Catalog" is short for the files in your private
[work directory](glossary.md#files-and-drives): the catalog itself, your notes and saved
pictures. A command that writes only there changes nothing on your drive.

| Command | What it does | What it can write | Guide |
| --- | --- | --- | --- |
| [`doctor`](#doctor) | Checks FFmpeg and free space | Nothing | [Scanning](scanning.md#check-your-tools) |
| [`scan`](#scan) | Lists the recordings in a folder | Catalog | [Scanning](scanning.md) |
| [`catalog`](#catalog-and-cache) | Shows volumes and database sizes, and retires a volume | Catalog | [Scanning](scanning.md#where-your-data-lives) |
| [`cache`](#catalog-and-cache) | Deletes saved pictures | Catalog | [Scanning](scanning.md#where-your-data-lives) |
| [`duplicates`](#duplicates) | Finds exact copies or similar clips | Catalog | [Duplicates](duplicates.md) |
| [`compare`](#compare) | Finds the passages two clips share | Catalog | [Duplicates](duplicates.md#check-which-passages-two-recordings-share) |
| [`analyze`](#analyze) | Shows which pictures a visual comparison uses | Catalog | [Duplicates](duplicates.md#how-comparison-works) |
| [`quality`](#quality) | Scores picture quality | Catalog | [Finding moments](finding-moments.md#technical-quality-review) |
| [`inspect`](#inspect) | Explains the flags of one clip | Catalog | [Finding moments](finding-moments.md#inspect-and-dismiss-a-technical-flag) |
| [`redundancy`](#redundancy) | Finds repeats and long holds | Catalog | [Finding moments](finding-moments.md#find-repeated-footage-and-long-holds) |
| [`rank`](#rank) | Orders passages for review | Catalog | [Finding moments](finding-moments.md#rank-segments-for-cleanup-review) |
| [`web`](#web) | Opens a review page in the browser | Catalog. **Drive**, only with an extra option | [Browser review](browser-review.md), [library](library.md) |
| [`find`](#find-and-review) | Searches clips | Catalog, with `--save-as` | [Library](library.md) |
| [`review`](#find-and-review) | Reviews clips or lists them for a storage goal | Catalog. New report file with `--output` | [Library](library.md) |
| [`collection`](#collection) | Lists, renames or deletes saved searches | Catalog with `--apply` | [Library](library.md#change-or-delete-a-saved-search) |
| [`decide`](#decide-tag-and-history) | Saves keep, protect, later or reject | Catalog | [Library](library.md) |
| [`tag`](#decide-tag-and-history) | Saves keywords, ratings and ranges | Catalog | [Library](library.md) |
| [`history`](#decide-tag-and-history) | Shows earlier versions of the notes on a clip, or labels of clips that are not in the list | Nothing | [Library](library.md) |
| [`reference`](#reference) | Saves one small picture of a clip | Catalog | [Library](library.md) |
| [`tags`](#tags-decisions-and-export) | Exchanges keywords with files | Catalog with `--apply`. New files | [Batch and exchange](batch-and-exchange.md) |
| [`decisions`](#tags-decisions-and-export) | Exchanges decisions with a file | Catalog with `--apply`. New files | [Batch and exchange](batch-and-exchange.md) |
| [`export`](#tags-decisions-and-export) | Writes saved ranges for an editor | New file | [Batch and exchange](batch-and-exchange.md) |
| [`batch`](#batch) | Runs an analysis job for several drives | Catalog. New report file with `--report` | [Batch and exchange](batch-and-exchange.md) |
| [`archive`](#archive) | Copies kept clips to another drive | **New copies** with `--apply` | [Batch and exchange](batch-and-exchange.md) |
| [`suggest-tags`](#suggest-tags-and-suggestions) | Asks a local model for keywords | Catalog with `--apply` | [Local tags](local-tags.md) |
| [`suggestions`](#suggest-tags-and-suggestions) | Reviews suggested keywords | Catalog with `--apply` | [Local tags](local-tags.md) |
| [`plan`](#plan) | Prepares a cleanup | New plan file | [Cleanup](cleanup.md) |
| [`quarantine`](#quarantine) | Moves or cuts files in a plan | **Drive** with `--apply` | [Cleanup](cleanup.md) |
| [`restore`](#restore) | Moves files back from quarantine | **Drive** with `--apply` | [Cleanup](cleanup.md) |
| [`purge`](#purge) | Deletes quarantined files for good | **Drive** with `--apply` | [Cleanup](cleanup.md) |
| [`organize`](#organize) | Copies videos into folders | **New copies** with `--apply` | [Organize copies](organize-copies.md) |

**Only `quarantine`, `restore`, `purge` and a `web` session with an extra option can
move, cut or delete a recording.** Cleanup is experimental, and power loss during a
write is untested. Keep a separate backup before you use them.

## Options shared by many commands

These work for every command except `organize`.

| Option | Default | What it does |
| --- | --- | --- |
| `--work-dir DIR` | `PYVIDSORT_HOME`, or `~/.pyvidsort` | Chooses the private work directory. If you give it, every command that pyvidsort prints or shows on a page names this folder too, so you can copy it as it is. |
| `--json` | off | Prints a full report for scripts. It can contain private paths and names. A script always needs this option, because the text for the terminal can change. |
| `--redact` | off | Prints totals only, without paths or names. Use it for a report that you share. |

You cannot use `--json` and `--redact` together. `web` accepts neither of them.
Commands that need itemized review, such as `plan --out`, `quarantine`, `restore`,
`purge` and `suggestions`, refuse `--redact`.

These options limit the work of `scan`, `analyze`, `duplicates`, `compare`,
`reference`, `inspect`, `quality`, `redundancy`, `rank`, `plan` and `web`.
[Resource limits](scanning.md#resource-limits-and-recovery) explains them.

| Option | Default | What it does |
| --- | --- | --- |
| `--max-seconds N` | no limit, `compare` 90 | Stops after about N seconds. In `web`, a list for a storage goal stops after 120 seconds unless you set a limit. |
| `--max-bytes N` | no limit, `compare` 128 GiB | Stops when N bytes are charged. A plain number of bytes. |
| `--min-free-mib N` | `0` | Stops when the work disk has less free space. |
| `--duty 1-100` | `100` | Adds rest time below 100. |
| `--cache-mib N` | `128` | Space for saved pictures. Temporary samples above the limit are deleted. Saved reference frames are kept. |

These options appear in several analysis commands.

| Option | What it does |
| --- | --- |
| `--volume NAME` | The name you gave the drive in the scan. |
| `--clip PATH` | Limits the check to one recording. Repeat it for more. The path is relative to the scanned folder. |
| `--originals` | Reads the recording and not its LRF preview. |
| `--force` | Measures again and replaces saved results. A damaged saved result is measured again without it. |

### Options without a value

An option that selects or protects clips needs a value, and so does each folder or file. If
the value is empty or has only spaces, the command does nothing and ends with status 2. This
happens in a script if a variable is not set, for example in `--collection "$NAME"` or
`--dest "$FOLDER"`. The message names the option.

This applies to:

- `--volume`, `--clip`, `--collection`, `--saved-search`, `--keeper-volume`, and `--batch` of
  `restore`. To search or export all clips, leave the option out.
- Each filter of `find` and `review` that takes a name, a word or a date.
- `--exclude`, `--prefer`, `--backup`, `--camera-original` and `--valuable-audio`. One empty
  pattern is refused also if the others have text.
- The import file or clip ID of `tags`, `decisions` and `export`.
- Every folder and file that you name, also the folder of `scan` and both folders of
  `organize`. For the current folder, write a dot: `pyvidsort scan .`
- The variable `PYVIDSORT_HOME`, if you do not use `--work-dir`.

In `decide` and `tag`, an empty text such as `--project ""` clears that field of the clip,
and `decide --remind ""` clears the reminder. In `scan`, an empty `--volume` means the name of
the folder. The name of a new volume needs more than spaces.

### Exit status

| Status | Meaning |
| --- | --- |
| 0 | Everything succeeded. |
| 1 | Partial result, with errors or warnings. `organize` also uses it if a clip disappears, cannot be checked or is not safe to copy, or if an existing file at the destination differs, cannot be compared or is the source file itself, and `purge` if you cancel at its prompt. |
| 2 | The command could not run, or an error stopped it. The message says why. `quarantine` and `restore` also use it if you press Enter to cancel. |
| 130 | You stopped it with Ctrl-C. If you do this while `compare --audition` plays a sample, only the playback ends. The report follows, with status 0 or 1. |

If you cancel a cleanup command at its prompt, you see `Cancelled.` and nothing has
changed. If the phrase that you type does not match, the message says so, and nothing has
changed either.

`duplicates --similar`, `redundancy` and `rank` also end with status 1 if they reach a
[limit of the search](troubleshooting.md#the-search-reached-its-limit). The matches in the
report are valid, but some can be missing. A script can tell this case from a failed clip:
`errors` is empty, and `truncated` or `dropped_offsets` is more than 0. Clips with too few
usable pictures are named in the report and do not change the status.

`analyze` and `quality` end with status 1 if they skip a clip without a duration. `scan` only
names such a clip and does not change its status.

`duplicates` ends with status 1 if a file that it has to compare disappeared, changed since
the scan or cannot be read. This includes
[excluded clips](duplicates.md#copies-of-a-clip-that-you-keep), unless you add
`--skip-excluded`. With `--keeper-volume`, it also includes each video that would count as
without a copy, even with `--skip-excluded`. `errors` names the file. A video without a
copy does not change the status, so look at `without_copy` in `keeper_check`.

## Scan and look after the catalog

### doctor

```sh
pyvidsort doctor --redact
```

Checks FFmpeg, ffprobe, free space and the Rust extension. It names each missing program
and extra, and what needs it. Without `--redact` it also says how to install it. It ends
with status 1 if FFmpeg or ffprobe is missing or does not fit. It has no options of its own. See [check your tools](scanning.md#check-your-tools).

### scan

```sh
pyvidsort scan /Volumes/SHOOT -r --volume SHOOT --profile light
```

Reads a folder and replaces the list for that volume. See [scan a drive](scanning.md).

| Option | Default | What it does |
| --- | --- | --- |
| `-r`, `--recursive` | off | Includes subfolders. If you leave it out, the scan can [stop to protect your list](scanning.md#scan-again). |
| `--no-recursive` | off | Lists only the top folder. Listed clips in subfolders leave the list. |
| `--volume NAME` | folder name | Name for later commands. |
| `--profile` | `inventory` | `inventory`, `light` or `deep`. |
| `--exclude GLOB` | none | Leaves out matching files and folders. Repeatable. |
| `--include-edits` | off | Lists trims made by pyvidsort as protected recordings. |
| `--confirm-root` | off | Accepts a new place or identity for a known volume name. Listed clips that are not in the new folder leave the list. For a drive with other clips, use a new `--volume` name instead. |
| `--force` | off | Clears saved details, measurements and batch results of the volume first. |
| `--threads 1-8` | `1` | Threads requested from ffprobe. |
| `--jobs 1` | `1` | Only one worker is supported. |
| `--details` | off | Includes a record for each file. |

### catalog and cache

```sh
pyvidsort catalog stats
pyvidsort catalog retire --volume OLD
pyvidsort cache prune --max-mib 0
pyvidsort cache prune --unused-frames
```

`catalog stats` lists the volumes with their state, the size of each database, and the
number and size of saved reference frames. `cache prune` deletes saved pictures above
`--max-mib`, which is 128 by default. Temporary samples go first, then the reference
frames you viewed least recently. `0` deletes all of them. The output counts both. It
does not touch recordings, tags or decisions.

`catalog retire` takes a volume whose drive is gone out of the catalog. See
[retire a volume](cleanup.md#retire-a-volume).

| Option | What it does |
| --- | --- |
| `--volume NAME` | The volume to retire. Required. |
| `--preview` | Shows what changes and what blocks it. This is the default. With `--json`, `blocked` has each reason and its next step. The exit status is 1 if something blocks it. |
| `--apply` | Shows the same, then asks for a phrase. It needs a terminal and does not work with `--json`. |

`cache prune --unused-frames` is for saved reference frames that
[no listed clip uses](library.md#delete-frames-that-no-clip-uses). It cannot be combined
with `--max-mib`.

| Option | What it does |
| --- | --- |
| `--unused-frames` | Lists these frames and deletes nothing. |
| `--same-recording` | Shows only frames [without a warning](library.md#clips-that-can-still-exist): the listed file has the same file number, size and modification time, or a scan moved the labels to it. A scan can use a sample to check this. Pruning does not reread the video. |
| `--preview` | The same as `--unused-frames` alone. This is the default. |
| `--apply` | Deletes the frames from the preview. Needs `--approved-revision`. |
| `--approved-revision REVISION` | The value from the preview. If the frames are not the same any more, nothing is deleted. |

In `catalog stats --json`, `unused_frames` and `unused_frame_bytes` count these frames.
`unnamed_frames` and `unnamed_frame_bytes` count frames from an earlier version that do
not say which clip they show. They stay. `unclear_frames` counts the other files that stay
because pyvidsort cannot tell. If you press Ctrl-C during `--apply`, the report still
lists each deleted frame, and the exit status is 130.

## Find copies and versions

### duplicates

```sh
pyvidsort duplicates --volume SHOOT --exact
```

Compares every byte, or compares pictures with `--similar`. It never removes a file.
See [find duplicates](duplicates.md).

| Option | Default | What it does |
| --- | --- | --- |
| `--volume NAME` | required | Drive to check. |
| `--exact` | on | Full byte comparison. |
| `--similar` | off | Compares pictures. Needs a light scan. |

With `--exact`:

| Option | What it does |
| --- | --- |
| `--prefer GLOB` | Suggests keeping copies in this folder. Repeatable. |
| `--backup GLOB` | Leaves these paths out. Repeatable. |
| `--skip-excluded` | Does not read [excluded clips](duplicates.md#copies-of-a-clip-that-you-keep) to find identical copies of them. |
| `--keeper-volume NAME` | Looks for the copy to keep on another drive. For reports only. Repeatable, in order of preference. |

With `--similar`:

| Option | Default | What it does |
| --- | --- | --- |
| `--samples 3-5` | `3` | Pictures per clip. |
| `--aligned` | off | Decodes to the same positions in both clips. |
| `--check-edits` | off | Also checks the start, middle and end of matching clips. |
| `--adaptive` | off | Also checks matching clips over their full length. |
| `--clip PATH` | whole volume | Needs at least two different recordings. |
| `--originals`, `--force` | off | See [shared options](#options-shared-by-many-commands). |

### compare

```sh
pyvidsort compare 'Camera/clip.mp4' 'Exports/clip-short.mp4' --volume SHOOT --overlap
```

Lines up two recordings and lists the passages without a match. It needs a light
scan and the quality extra. `--volume` and `--overlap` are required. See
[shared passages](duplicates.md#check-which-passages-two-recordings-share).

| Option | What it does |
| --- | --- |
| `--audio` | Compares two seconds of the original sound. Needs the audio extra. |
| `--audition` | Also plays these two seconds from both clips. Needs ffplay. |
| `--originals`, `--force` | See [shared options](#options-shared-by-many-commands). |

### analyze

```sh
pyvidsort analyze --volume SHOOT --clip 'Camera/clip.mp4'
```

Shows which pictures a visual comparison uses and why a sample was not used. See
[how comparison works](duplicates.md#how-comparison-works).

| Option | Default | What it does |
| --- | --- | --- |
| `--volume NAME` | required | Drive to check. |
| `--samples 3-5` | `3` | Pictures per clip. |
| `--cache-samples` | off | Also saves small pictures for [local tags](local-tags.md#reuse-visual-samples). |
| `--profile light` | `light` | The only choice. |
| `--clip`, `--originals`, `--force` | | See [shared options](#options-shared-by-many-commands). |

## Find moments worth checking

These commands need a light scan. `quality`, `inspect` and `redundancy` need the
quality extra. `rank` and sound checks need the audio extra. See
[finding moments](finding-moments.md#before-you-start). All of them accept
`--originals`. `quality`, `redundancy` and `rank` also accept `--clip` and `--force`.

### quality

```sh
pyvidsort quality --volume SHOOT --samples 5
pyvidsort quality --volume SHOOT --segments --clip 'Camera/clip.mp4'
```

| Option | Default | What it does |
| --- | --- | --- |
| `--samples 1-5` | `3` | Short windows per clip. |
| `--segments` | off | Checks the full length in four-second parts. Not together with `--samples`. |

### inspect

```sh
pyvidsort inspect CLIP_ID --evidence
```

Shows the technical flags of one clip. It looks at two moments, so it can miss one that
`quality` flagged. `--evidence` is required.

| Option | What it does |
| --- | --- |
| `--audio` | Also checks up to half a second of original sound at each window. |
| `--dismiss FLAG_ID` | Hides a flag in the storage review while the measurement stays the same. |
| `--restore FLAG_ID` | Brings the flag back. |

### redundancy

```sh
pyvidsort redundancy --volume SHOOT --audio
```

Finds repeated passages and long holds. `--audio` checks the original sound of the
holds and counts only near-silence.

### rank

```sh
pyvidsort rank --volume SHOOT --limit 5
```

Combines quality, repeats, holds and sound in one list. `--limit` sets the rows in the
terminal. The default is 10, and `0` shows all. JSON always contains the whole list.

## Review and organize

### web

```sh
pyvidsort web --volume SHOOT
```

Prints a private link for [Chrome or Chromium](getting-started.md#which-browser-to-use).
Keep the terminal open. Press Ctrl-C to stop.
The session ends after eight hours. `--volume` is required. With `--workspace` and
`--scan-folder`, it can be a new name.

| Option | What the page can do | Guide |
| --- | --- | --- |
| none | Play and mark ranked passages | [Browser review](browser-review.md) |
| `--library` | Search, tag, rate and decide | [Library](library.md) |
| `--workspace` | Show the drive with library, storage review, passages and a cleanup preview | [Drive workspace](library.md#drive-workspace) |
| `--allow-cleanup` | **Cut and quarantine files** after you confirm. Also works with `--workspace`. | [Cleanup](cleanup.md) |
| `--restore-only` | **Move quarantined files back** | [Cleanup](cleanup.md) |
| `--allow-purge` | **Delete quarantined files for good** after you confirm | [Cleanup](cleanup.md) |

| Option | Default | What it does |
| --- | --- | --- |
| `--scan-folder DIR` | off | Lets the workspace scan this folder. Only with `--workspace`. |
| `--archive-dest DIR` | off | Lets the library or the workspace copy kept clips to this folder. |
| `--port N` | `0` | Port on this computer. `0` finds a free one. |
| `--clip`, `--originals`, `--force` | | See [shared options](#options-shared-by-many-commands). `--clip` works only for the ranked review, and not with `--allow-cleanup`. |

The page is reachable only from your own computer.

### find and review

```sh
pyvidsort find --volume SHOOT --tag sunset --rating-min 4
pyvidsort review --volume SHOOT --interactive --resume
pyvidsort review --volume SHOOT --goal 20GiB --list
```

`find` prints matching clips with their IDs. `review` accepts the shared filters below. It can
also ask you clip by clip, or list clips for a storage goal. See
[organize footage](library.md) and
[review against a storage goal](duplicates.md#review-against-a-storage-goal).

Filters for both commands:

| Option | What it selects |
| --- | --- |
| `--volume NAME`, `--path PATH` | One drive, or one exact path |
| `--include-offline`, `--offline-only` | Clips on drives that are not connected, too or only |
| `--tag WORD`, `--any-tag` | Clips with all given keywords, or with any of them |
| `--exclude-tag WORD` | Clips without this keyword |
| `--favorite`, `--rating-min 0-5` | Favorites, or a minimum rating |
| `--choice` | `undecided`, `keep`, `protected`, `later` or `reject` |
| `--due` | Clips with a reminder that is due |
| `--min-width`, `--min-height` | Minimum picture size in pixels. Leaves out clips without a known size |
| `--min-duration`, `--max-duration` | Duration in seconds. Leaves out clips without a known duration |
| `--since`, `--until` | Recording date. Leaves out clips without a known date |
| `--camera`, `--project`, `--client`, `--subject`, `--location`, `--shot-type` | Text that you saved in this field. Upper and lower case do not matter |
| `--search TEXT` | Text in paths, keywords, notes and the fields above |
| `--save-as NAME`, `--collection NAME` | Saves the filters under an unused name, or uses saved ones. With `--collection`, a filter that you also give replaces the same saved one |
| `--replace` | With `--save-as`: changes the filters that are saved under this name |
| `--limit N` | Maximum number of results. The default `0` means all. |

Only for `find`:

| Option | What it does |
| --- | --- |
| `--min-range-seconds N`, `--max-range-seconds N` | With `find --same-range`, [limit shot length](library.md#find-shots-by-duration). Bounds are inclusive. Either can be omitted. |
| `--range-keyword-status present`, `--range-keyword-status missing` | With `find --same-range`, [check each saved shot for keywords](library.md#find-shots-without-keywords). |
| `--same-range` | [Match within a saved range](library.md#choose-a-later-matching-shot). JSON lists every matching range index in playback order. Cannot be combined with `--save-as`. |
| `--saved-frame present`, `--saved-frame missing` | [Filter by the local frame cache](library.md#find-clips-with-or-without-a-saved-frame) before `--limit`. Cannot be combined with `--save-as`. |
| `--references` | Shows the paths of saved reference frames. |
| `--origins` | Shows where each keyword came from first. |
| `--keyword-counts` | [Show up to 20 common keywords](library.md#browse-keywords-in-search-results) and their clip counts across all matches, before `--limit`. |
| `--keyword-counts-containing TEXT` | [Find saved words containing a fragment](library.md#find-a-less-common-keyword) before choosing the top 20. Implies `--keyword-counts` and leaves clip selection unchanged. |
| `--keyword-status present`, `--keyword-status missing` | [Check for saved keywords](library.md#find-clips-without-keywords) on the clip or its ranges before `--limit`. Cannot be combined with `--save-as`. |

Only for `review`:

| Option | Default | What it does |
| --- | --- | --- |
| `--interactive` | off | Asks for a decision for each clip. |
| `--resume` | off | Shows only clips without a decision. |
| `--list`, `--goal SIZE` | off | Lists clips for a storage goal, such as `20GiB`, and [counts the leading copies that could cover it](library.md#how-many-copies-could-cover-the-goal). Needs `--volume`. The options below turn this list on too. |
| `--evidence` | `auto` | `auto`, `exact`, `visual` or `all`. |
| `--prefer GLOB`, `--camera-original GLOB` | none | Patterns for files to keep first. `--camera-original` counts before `--prefer`. Repeatable. |
| `--valuable-audio GLOB` | none | Never suggests removing these clips. Repeatable. |
| `--backup GLOB` | none | Leaves these paths out. Repeatable. |
| `--output FILE` | none | Writes a new `.json` or `.csv` file outside your scanned folders. |
| `--max-bytes`, `--max-seconds` | no limit | Limits for this list. |
| `--duty 1-100` | `100` | Adds rest time below 100. |

### collection

```sh
pyvidsort collection list
pyvidsort collection rename coast "west coast" --apply
pyvidsort collection delete coast --apply
```

A collection is a search that you saved with `--save-as` or in the browser. These commands
never change a clip, a tag or a choice. See
[change or delete a saved search](library.md#change-or-delete-a-saved-search).

| Action | What it does |
| --- | --- |
| `list` | Shows the name and the filters of each saved search. Ends with status 1 if one of them is damaged. |
| `rename OLD NEW` | Gives a saved search an unused name. |
| `delete NAME` | Deletes a saved search, and prints the command that saves it again. |

`rename` and `delete` show a preview unless you add `--apply`. `delete` and `--replace`
refuse `--redact`, because their report names the earlier filters.

### decide, tag and history

```sh
pyvidsort decide CLIP_ID --keep --reason "best take"
pyvidsort tag add CLIP_ID --tag sunset --rating 4
pyvidsort tag add CLIP_ID --in 12.4 --out 22.7 --name Coast
pyvidsort history CLIP_ID
```

These commands save notes in the catalog. They do not touch the video. A change to one
given clip is saved at once, unless you add `--preview`. A change to several clips,
`--collection`, `--paths-from`, `tag release` and `tag undo` need `--apply`. See the
[library guide](library.md).

`tag accept-loss` is only for a work directory whose `review.sqlite` is missing, empty or
the wrong one. It shows a preview and the command that goes on without the lost labels. See
[if your labels are missing](library.md#if-your-labels-are-missing).

`decide` needs one of `--keep`, `--protect` (or `--protected`), `--later`, `--reject` or
`--undecided`. None of them moves or deletes a file. A new choice clears the reason of
the earlier one, unless you give a new `--reason`. `history` keeps the old reason, and
`tag undo` brings it back.

| Option of `decide` | What it does |
| --- | --- |
| `--acknowledge-unique` | Lets you reject a clip that has no exact copy. Cleanup can then quarantine it, but a purge refuses to delete it. |
| `--reason TEXT` | Saves why. |
| `--remind YYYY-MM-DD` | Sets a reminder. Find it with `find --due`. `--remind ""` clears it. |
| `--only-undecided` | Leaves clips that already have a choice as they are, and counts them. |

| Action of `tag` | What it does |
| --- | --- |
| `add` | Adds keywords, a rating or a range. |
| `merge` | Changes a keyword with `--rename OLD NEW`. `NEW` cannot contain a comma. |
| `release` | Takes back the protection of saved ranges. The ranges stay. |
| `release CLIP_ID --earlier` | Ends all holds of one clip version that is not in the list any more. See [a hold of an earlier file](library.md#end-a-hold-of-an-earlier-file). |
| `release MARK_ID` | Ends one [mark on a passage](browser-review.md#end-a-mark-of-an-earlier-version), also if the review does not show it. The ID starts with `mark-`. |
| `undo BATCH_ID` | Reverses one saved change. |

| Option of `tag` | What it does |
| --- | --- |
| `--tag WORD` | Adds one keyword without a comma. Repeatable. |
| `--rating 0-5` | Sets the rating. |
| `--in`, `--out`, `--name` | Start and end of a range in seconds, and its name. |

Both commands accept these options:

| Option | What it does |
| --- | --- |
| `--paths-from FILE`, `--collection NAME` | Selects several clips: a list of paths or a saved search. |
| `--volume NAME` | Only clips of this drive. A `--collection` that is saved with another volume is refused. `--paths-from` needs it. Alone it selects no clips. |
| `--project`, `--client`, `--location`, `--camera`, `--subject`, `--shot-type`, `--notes` | Saves text in this field. |
| `--favorite`, `--no-favorite` | Sets or removes the favorite mark. |
| `--project-hold`, `--no-project-hold` | Sets or removes a hold that blocks cleanup. |
| `--revision N` | Saves only if the notes have not changed since this revision. |
| `--preview`, `--apply` | Shows the change, or saves it. |

`history CLIP_ID` lists the earlier versions of the notes on a clip. Without an ID,
`history` lists the clip versions that are no longer in the list but still have labels, a
choice or a hold. For a hold, it prints when you set it and the command that ends it. It also
lists clips with a Reject that did not move to a new clip ID, until you decide again. Add
`--volume SHOOT` for one drive. See
[when a clip gets a new ID](scanning.md#when-a-clip-gets-a-new-id).

`history --marks` lists the marks of the segment review that nobody cleared, with the clips
that each one protects and the command that ends it. In JSON, `protects` has the paths in the
volume of the mark, and `protects_elsewhere` the clips of other volumes. `null` means that a
damaged entry hides this. See [end a mark of an earlier version](browser-review.md#end-a-mark-of-an-earlier-version).

### reference

```sh
pyvidsort reference CLIP_ID --at 12.5
```

Saves one small picture for searches while the drive is away. `--at` is the time in
seconds. Without it, the start of the earliest saved range is used, or the start of the clip. See
[save a reference frame](library.md#save-a-private-reference-frame).

## Exchange, batch and archive

### tags, decisions and export

```sh
pyvidsort tags export --volume SHOOT --output tags.json
pyvidsort tags import tags.json --preview
pyvidsort decisions export --volume SHOOT --format csv --output decisions.csv
pyvidsort export selects --volume SHOOT --output selects.csv
```

An export writes a new file and never replaces one. An import or `tags inspect`
changes the catalog only with `--apply`. See
[batch jobs and exchange](batch-and-exchange.md).

| Command | What it does |
| --- | --- |
| `tags export` | Writes keywords, ratings and ranges as `json` (default), `csv` or `xmp`. |
| `tags import FILE` | Reads them back. |
| `tags inspect CLIP_ID` | Reads keywords that are already inside a video, or in the file given with `--xmp`. |
| `tags embed CLIP_ID` | With `--output` and `--apply`, writes a **new copy** of the video that contains your keywords. The original stays unchanged. See [embedded keywords](../embedded-keywords.md). |
| `decisions export`, `decisions import FILE` | The same for decisions, as `json` (default) or `csv`. |
| `export selects` | Writes saved ranges as `csv` (default) or `json`. `--handles N` adds N seconds at both ends. |

| Option | What it does |
| --- | --- |
| `--volume`, `--clip CLIP_ID`, `--collection` | Selects the clips. Here `--clip` takes an ID, not a path. A `--collection` that is saved with another volume than `--volume` is refused. |
| `--output FILE` | The new file. It must be outside your scanned folders. |
| `--format` | File format. |
| `--min-range-seconds N`, `--max-range-seconds N` | For `export selects`, [filter by saved length](batch-and-exchange.md#export-only-matching-ranges) before adding handles. |
| `--range-tag WORD` | For `export selects`, [select matching ranges](batch-and-exchange.md#export-only-matching-ranges). Repeat to require all tags in one range. |
| `--any-range-tag` | Accept any of the supplied range tags. Requires at least one `--range-tag`. |
| `--range-keyword-status present`, `--range-keyword-status missing` | For `export selects`, [keep ranges with or without their own keywords](batch-and-exchange.md#export-only-matching-ranges). |
| `--range-search TEXT` | For `export selects`, also require this text in the same range’s name, notes or keywords. |
| `--private` | For `tags`: includes notes, location and client. |
| `--portable`, `--match-by-content` | For `tags`: writes, or uses, a checksum of the whole file to find the same clip on another drive. |
| `--skip-unclear` | For `tags import` with `--match-by-content`: imports the rows that match exactly one clip, and lists the others. Without it, one such row stops the import. See [a drive with identical copies](library.md#import-labels-for-a-drive-with-identical-copies). |
| `--row ID` | For `tags import` with `--match-by-content`: uses only this row of the file, named by its clip ID in the file. Repeatable. |
| `--merge keep-local` or `prefer-incoming` | For `tags import` and `tags inspect`: decides which value wins. Without it, a conflict stops the command. |
| `--adjacent` | For `tags export`: allows one new sidecar file next to the recording. |

### batch

```sh
pyvidsort batch run ~/jobs/trip.toml
pyvidsort batch status ~/jobs/trip.toml
```

Runs the analysis steps of a job file, or shows their state. A job never removes a
recording. `--resume` continues and reuses finished steps. `--report FILE` writes a new
private report outside your scanned folders. See [batch jobs](batch-and-exchange.md).

### archive

```sh
pyvidsort archive --collection favorites --dest /Volumes/ARCHIVE/Keepers --preview
```

Copies clips you marked as Keep, with their companion files, and reads each copy back.
It never removes the originals. See
[verified keeper archives](batch-and-exchange.md#verified-keeper-archives).

| Option | What it does |
| --- | --- |
| `--clip CLIP_ID`, `--favorite`, `--collection NAME` or `--saved-search NAME` | Required. Chooses the clips: single clips, all clips that you marked as favorites, or a saved search. `--clip` is repeatable. |
| `--dest DIR` | Required. An existing folder outside your scanned folders. [Do not scan it](batch-and-exchange.md#if-you-scanned-the-archive-folder). |
| `--volume NAME` | Only clips of this drive. A saved search with another volume is refused. |
| `--preview` | Shows what would be copied. This is the default. |
| `--apply` | Makes the copies. If a selected clip does not have the choice Keep, nothing is copied. |
| `--resume` | Continues an interrupted archive, or adds clips to a finished one. Checks the copies that are already there. |

`--collection favorites` means the same as `--favorite`. If you also have a saved search with
the name `favorites`, the command does nothing and asks which one you mean. Use `--favorite`
for the clips that you marked, or `--saved-search favorites` for the saved search.

### suggest-tags and suggestions

```sh
pyvidsort suggest-tags --model gemma3:4b --volume SHOOT --preview
pyvidsort suggestions list --volume SHOOT
```

`suggest-tags` can ask a model on your own computer for keywords. It is optional. A
preview checks the model and the memory but sends no pictures. If the model cannot run, the
command says why and ends with status 1. You approve every
keyword with `suggestions`. See [local tags](local-tags.md).

| Option of `suggest-tags` | Default | What it does |
| --- | --- | --- |
| `--model NAME` | required | An installed Ollama model, or `gemma4-fast`, `gemma4` or `gemma4-auto`. |
| `--volume`, `--clip CLIP_ID` | all kept clips | Selects the clips. Only clips marked as Keep are used. |
| `--limit N` | `10` | Number of clips, up to 100. |
| `--frames 1-3` | `2` | Pictures per clip. |
| `--max-seconds N` | `120` | Time limit. |
| `--max-mib N` | `6144` | Memory limit for the model. |
| `--max-bytes N` | no limit | Limit for reading video. |
| `--auto-policy`, `--mlx-python`, `--mlx-model-dir`, `--mlx-review-dir` | | Settings for the Gemma 4 models. |

| Action of `suggestions` | What it does |
| --- | --- |
| `list` | Shows suggestions. `--state` can be `pending` (default), `accepted`, `renamed`, `dismissed` or `all`. |
| `accept ID` | Adds the keyword to the clip. |
| `rename ID --as WORD` | Adds one corrected keyword without a comma. |
| `dismiss ID` | Rejects the suggestion. |
| `undo BATCH_ID` | Reverses one change. |
| `clear` | Forgets the suggestions of the selected clips. Keywords you accepted stay. Needs `--volume` or `--clip`. |

All actions except `list` need `--apply` to save. `--volume NAME` and `--clip CLIP_ID` limit
`list`, `accept`, `rename`, `dismiss` and `clear` to one drive or to some clips. `--clip` is
repeatable.

## Clean up

Read the [cleanup guide](cleanup.md) before you use these commands. Cleanup is
experimental, and power loss during a write is untested. Keep a separate backup. A
quarantine frees no space. Only a purge does, and it cannot be undone.

### plan

```sh
pyvidsort plan --volume SHOOT --out ~/cleanup-1.json --goal 20GiB
pyvidsort plan show ~/cleanup-1.json
```

Collects your rejected clips and marked cuts and checks them. It moves nothing. Without
`--out` it only shows a preview of the marks from the browser review. `plan show FILE`
checks a saved plan again.

Status 1 means that the plan was written, but it leaves out clips with
[damaged labels](troubleshooting.md#decisions-and-tags). `warnings` names them. After the
repair, make a new plan with a new file name, because a plan file is never replaced.

A refused plan ends with status 2 and [says what blocks it](cleanup.md#why-a-plan-is-blocked).
With `--json`, the entry in `errors` can also have a `cause` (`protected`, `changed`,
`interrupted` or `retired`) and the full list in `blocked`.

| Option | Default | What it does |
| --- | --- | --- |
| `--volume NAME` | required, but refused with `show` | Drive to plan for. |
| `--out FILE` | none | Writes the plan to a new file. |
| `--goal SIZE` | `0` | Compares the plan with the space you want. Needs `--out`. |
| `--with-lrf` | off | Also includes a verified duplicate LRF of each whole recording. Needs `--out`. |
| `--clip PATH` | all | Limits the plan. Repeatable. Refused with `show`. |
| `--originals`, `--force` | off | Only for the preview without `--out`. See [shared options](#options-shared-by-many-commands). |

### quarantine

```sh
pyvidsort quarantine --plan ~/cleanup-1.json --preview
```

| Option | What it does |
| --- | --- |
| `--plan FILE` | Required. |
| `--preview` | Checks everything and changes nothing. This is the default. |
| `--apply` | **Moves rejected files into quarantine and makes the planned cuts.** Asks you to type a confirmation. |
| `--approve` | Saves your typed confirmation for one later run. That run needs `--apply` and `--approved-revision`, or it asks again. |
| `--approved-revision REVISION` | Uses this confirmation together with `--apply`. |

### restore

```sh
pyvidsort restore OPERATION_ID --volume SHOOT --preview
```

Without an ID or `--batch` it lists what is in quarantine.

| Option | What it does |
| --- | --- |
| `--volume NAME` | Required. |
| `--preview` | Checks the files and changes nothing. |
| `--apply` | **Moves the originals back** after you confirm. For a cut, the edited copy moves to quarantine. |
| `--batch REVISION` | Restores everything from one plan. |
| `--keep-both` | Restores one file under a new name if the old name is in use. |
| `--at-root DIR` | Restores when the same drive has a new path or device number. |
| `--history` | Lists past operations, also when the drive is not connected. |

### purge

```sh
pyvidsort purge OPERATION_ID --volume SHOOT --preview
```

**Deletes quarantined files for good. There is no undo.** Without an ID it lists the
quarantine history.

| Option | Default | What it does |
| --- | --- | --- |
| `--volume NAME` | required | Drive with the quarantine. |
| `--preview` | on | Checks that a verified copy or edit survives. Changes nothing. |
| `--apply` | off | Deletes the files of the given operations after you type a confirmation. Needs their IDs. Works only in a terminal, not in a script. |
| `--goal-bytes N` | `0` | The space you want. After `--apply`, the report says how much is missing. A plain number of bytes. |
| `--close-missing` | off | Closes the record of an interrupted purge whose file is already gone. Removes nothing. |
| `--retire` | off | Ends the block of [a damaged journal entry](cleanup.md#retire-the-entry) whose quarantine folder is empty. Removes nothing. |
| `--at-root DIR` | none | With `--retire`: the same drive at a new path or with a new device number. |

## Copy into folders

### organize

```sh
pyvidsort organize ~/Videos/unsorted ~/Videos/sorted
```

Shows how the videos in one folder would be copied into folders by date or format. It
does not look into subfolders and never moves or removes an original. It does not use
the catalog. See [organize copies](organize-copies.md).

| Option | Default | What it does |
| --- | --- | --- |
| `--by` | `date` | `date` uses the modification date of the file. `format` uses the file type. |
| `--apply` | off | Makes the copies. |
