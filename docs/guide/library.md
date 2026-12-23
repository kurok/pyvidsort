# Review and find reusable footage

Run a light scan with a named volume before saving time ranges. Keep
`review.sqlite` in the private work directory alongside the catalog.
Store backups of both. Marks, tags and ratings stay on this computer.

## Drive workspace

Start with one folder of disposable copies and a separate local work
directory. Replace the example paths with existing folders.

```sh
pyvidsort web --workspace --volume Travel --scan-folder "/Volumes/Travel/Clips"
```

Use the private link in the same browser tab. **Workspace** at the top
of each view takes you back to the drive summary. **Refresh** checks the
connection and current decisions. Held clips can overlap Keep and Later.
The catalog describes the last scan. Rescan after moving files.

1. **Scan drive** runs only on request, recursively, using the folder
   specified at launch. Light collects duration and track details for
   playback. Inventory only is cheaper for exact comparison. Choose Deep
   for additional media checks. A workspace rescan uses all subfolders
   and the standard exclusions. Use the original CLI scan instead if
   you need custom exclusions or a nonrecursive inventory.
2. **Open library** and sort by size, duration, date, rating, path or
   undecided first. Sorting covers all results before pagination.
   Missing dates, durations and ratings appear last. Saved searches store
   filters. Sort order belongs to the current view. **Select page** checks
   up to 100 editable recordings on the current drive. Check the selected
   size before previewing a batch edit. Selection clears on a new search.
3. **Review storage** takes a whole-number goal in MiB, GiB or TiB.
   Start with **Exact copies**. Automatic adds sampled evidence when
   exact copies fall short. Only verified copies count toward the goal.
   Other findings are for review. The queue covers this volume, independent
   of library filters. It shows up to 500 candidates and defaults to a
   120-second analysis budget. Use `--max-seconds`, `--max-bytes` and
   `--duty` at launch to adjust limits.
4. **Compare recordings** opens the reference on the left and the review
   candidate on the right. Listen to both. **Inspect recording** opens
   one clip. Keep, Later and Protect place holds. Reject requires explicit
   acknowledgment and flags a whole recording for planning. **Undo clip
   choice** reverses the last eligible choice in that inspector. Rebuild
   the storage queue after changing choices to refresh the estimates.
5. **Analyze segments** starts the [ranked review](../../README.md#review-the-ranked-queue-in-a-browser)
   on demand. The dashboard reports partial results and lets you retry.
   For a recording with multiple soundtracks, audition the tracks manually.
   Browse and compare remain available without the audio extra.
6. **Preview cleanup** shows cuts and recovery history. Choose **Review
   batch and whole-clip rejects**, check up to 32 recordings and select
   **Verify selected** for the survivor and space checks. A preview cannot
   move files. Conflicting marks, holds and changed sources can block a plan.

### Enable only the operations you need

For an existing catalog, launch with either or both optional flags.

```sh
pyvidsort web --workspace --volume Travel --archive-dest "/Volumes/Vault/Keepers"
pyvidsort web --workspace --volume Travel --allow-cleanup
```

The first enables [verified keeper copies](batch-and-exchange.md#verified-keeper-archives).
The second enables [confirmed cleanup and recovery](cleanup.md#review-a-batch-in-the-browser).
Use **Open cleanup** and review the new plan. Quarantine retains originals
on the drive for Undo. Leave room for edited copies. Actual space recovery
requires a [separate purge session](../../README.md#permanently-remove-selected-quarantine-files).
Run `pyvidsort web --volume Travel --restore-only` for recovery alone.

## Terminal review

```sh
pyvidsort find --volume Trial --json
pyvidsort review --volume Trial --interactive --resume
pyvidsort decide CLIP --keep --favorite --reason "cleanest sound"
pyvidsort decide CLIP --later --remind 2027-01-20
pyvidsort review --due
pyvidsort history CLIP
```

Replace CLIP with an opaque ID printed by Find. The terminal shows
relative paths and seek times. Quit with Q and resume undecided clips
later. Whole-clip decisions support `--keep`, `--protect`, `--later`,
`--undecided` and `--reject`. Reject records a classification only.
Unique clips require `--acknowledge-unique`. A fresh full comparison
prevents rejecting the last member of a known exact group. Rejection
can read every same-size candidate. Skip a clip if this cost is unsuitable.

Protect files referenced by an editor using UTF-8 paths, one per line.
Use absolute paths under the named root or exact relative paths. A bare
filename must be unique. Unmatched or ambiguous lines block the entire
batch. Missing references give no evidence about whether a clip is in use.

```sh
pyvidsort decide --volume Trial --paths-from project.txt --protect --preview
pyvidsort decide --volume Trial --paths-from project.txt --protect --apply
```

## Metadata and selects

```sh
pyvidsort tag add CLIP --project Travel --camera Osmo --rating 5 --tag wide
pyvidsort tag add CLIP --in 12.4 --out 22.7 --name Coast --tag sunset --notes "clean horizon"
pyvidsort find --tag sunset --tag wide --rating-min 4 --include-offline --save-as coast
pyvidsort find --collection coast
pyvidsort tag add --collection coast --tag reel --preview
pyvidsort tag add --collection coast --tag reel --apply
pyvidsort tag merge CLIP --rename sunsets sunset
pyvidsort tag undo BATCH --apply
```

A single clip edit saves immediately unless you pass `--preview`.
Bulk edits, range release and undo require `--apply`. Collections are
dynamic. Recheck matched IDs before applying. Undo uses the batch ID from
a saved change and refuses if any selected revision has since changed.
Use `--revision N` on a single clip to detect a stale terminal view.
Labels normalize Unicode and case for matching and preserve the first
spelling. Stars are independent of technical scores. Selects can overlap.

Keep, Protected, Later, favorites, project holds and active selects block
cleanup and purge. Use `tag release CLIP --apply` to release the range hold
while keeping the timestamps. `--no-favorite` and `--no-project-hold`
clear those individual holds. Other choices and segment marks remain
independent. A rescan after replacement creates a new identity. Old tags
stay in history. A hold at that path still blocks cleanup. Inspect the
earlier version separately before considering further operations.

## Keyword sources

In the browser library, choose **Keyword sources** below a recording's
whole-clip labels. In a terminal, add `--origins` to Find.

```sh
pyvidsort find --volume Trial --tag boat --include-offline --origins
pyvidsort find --tag café --include-offline --origins --json
```

Each entry in `keyword_origins` shows the keyword, its source and the
local revision that introduced it. Use `pyvidsort history CLIP` to
inspect the corresponding edit. The lookup works with the drive offline.

| JSON source | How the keyword entered this catalog |
| --- | --- |
| `manual` | Typed in the terminal or browser |
| `embedded` | Accepted from container or stream metadata |
| `xmp` | Accepted from a supplied XMP sidecar |
| `imported` | Imported from a JSON or CSV tag file |
| `confirmed suggestion` | A person accepted or edited a model suggestion |
| `unknown` | The local history cannot establish the source |

The lookup follows each normalized keyword through later edits. If you
type “CAFÉ” and later import “café”, the first spelling and its manual
credit remain. A rename to a new term is a manual edit. Merging into an
existing term keeps that term's source. Undo restores the earlier
attribution. Clearing pending and resolved proposals leaves approved
keywords and their local edit history intact.

This view tracks whole-clip keywords. Each saved range has its own
`origin` in the range data. Portable tags imported into a new catalog
start there as imported, regardless of how they were originally created.
The lookup reads local revision history only when requested.

## Offline and browser search

```sh
pyvidsort web --volume Trial --library
```

Search, filter by rating and keywords, and save dynamic collections.
Choose **All drives** to include other cataloged volumes. Playback and
edits require a complete scan and the named online drive. Reconnect it at
the original path. Stale media fail identity
checks. Select a matching recording to jump to the relevant range.

When [local proposals](local-tags.md#review-before-adding-keywords) are
available, **Pending suggestions** narrows the current results to clips
awaiting review. Check clips on this page and choose a suggested word.
The count shows how many checked clips share it. Inspect the proposed
changes before saving. Clear the filter to save an ordinary search.
Only approved words appear in keyword searches.

When your search matches a saved range, the result shows its start and
end, name and keywords before you open the clip. For example, **Match ·
4–6 s · sea** points to the two seconds you can revisit after reconnect.
This works offline using only your catalog.

A match in a range name, note or keyword takes priority over a match
only on the recording. Among the matching ranges, the one with the most
requested tags wins. With `--any-tag`, one match is enough. Ties go to
the earliest start. For example, if two ranges have the same tag but only
the second contains “final line” in its notes, searching for that phrase
starts playback at the second range. Without a matching range tag or
text hit, a tag-only result opens at zero. Unfiltered recordings open at
the first select or zero when there are no selects.

The main library player opens the original. For other codecs, open
**Inspect recording** and use **Compatible**. When several tracks exist,
select a numbered soundtrack to hear it in a short preview. The chooser
shows language, codec and channel information when available. The
inspector starts at the library player's position. Return to the main
player to mark in and out with I and O. A mark set when playback reaches
the end uses the exact end of the clip. If the player runs longer than
the catalog records, the mark moves back to the recorded end and the
page says so. The page explains a range that is empty, reversed or
longer than the clip. Add keywords, preview the selection and save.
Check multiple rows to preview a batch of whole-clip edits. Use **Undo
last edit** before leaving the session.

CLI filters include all keywords by default, `--any-tag`, `--exclude-tag`,
`--since`, `--until`, duration bounds, minimum dimensions, rating, choice,
project, client, subject, shot type, camera, location, text and offline
status. Dates use recorded creation metadata, with provenance in JSON.
Results have a volume and relative path. Search uses the saved catalog
and checks drive availability without opening videos. The library creates
no reference thumbnails during a search. Keep JSON reports private. Use `--redact` for
aggregate counts.

## Reconnect a selected clip

1. While the drive is away, choose a clip name in the library for that
   drive. Use **View saved frame** if you saved a picture earlier.
2. Reconnect the drive at its original path. Clear any batch checkboxes
   and click **Reconnect selected clip**. The library repeats the last
   submitted search, turns off **Offline only** and locates the selected
   clip even if it moved to another page. Unsubmitted filter edits wait
   until you click **Find**.
3. Check the paused picture at the matching range start before playing.
   If the drive, scan, file, metadata or range changed, the library stops.
   Run a fresh search or restart the session after a new scan.

The button applies to complete scans on the session's drive. Open a
separate library for another drive. If a saved collection itself requires
offline clips, clear the collection and search again. Reconnecting never
changes a saved collection. See [changed mount points](#reconnect-at-a-changed-mount-point)
if the path changed.

## Interrupted scans

After an interrupted inventory, the mount can be present while some
recordings still have old catalog entries. The library labels these
results **Scan incomplete**. Use the offline filter to see them. The
terminal's default search omits them until the scan completes.

Suppose you tagged `take.mp4` and a different recording then appeared at
that path. On the same named root, an interrupted rescan keeps the earlier
clip ID, tags and ranges available offline. The partial `scan --details`
report describes the file the scanner just observed, so its byte count can
differ from the offline entry. After a full rescan, the replacement gets
its own ID and does not inherit the earlier tags. If the original returns
with its previous file identity, its tags are available again.

```sh
pyvidsort catalog stats
pyvidsort find --volume Travel --offline-only --tag coast
pyvidsort find --volume Travel --include-offline --json
```

For an incomplete scan, both `online` and `complete` are false in search
results. A disconnected drive with a completed inventory can still have
`complete` set to true. You can read saved tags and ranges in either case.
Playback and metadata changes require the expected drive and a completed
scan. Reconnect it, repeat your original scan with the same volume name,
folder and filters, and restart any open library or cleanup session.
Review a new cleanup preview before confirming an action. If you try to
apply an earlier browser preview while the scan is incomplete, the browser
discards that approval and leaves the files in place.

If the drive looks different, check its identity before changing the
mapping. See [recovery](../results/macos-validation.md) for a pending quarantine.
Never use a partial list to decide which recordings are missing.

## Rank a storage review

```sh
pyvidsort review --volume Trial --goal 20GiB --list
pyvidsort review --volume Trial --goal 20GiB --interactive --resume
pyvidsort review --volume Trial --goal 20GiB --evidence all \
  --camera-original 'Camera/*' --prefer 'Master/*' --valuable-audio 'Sound/*' \
  --backup 'Safety/*' --output queue.csv
```

`--goal` is the additional space you want to reclaim. Use a byte count
or an integer with KiB, MiB, GiB or TiB. The report also shows current
free space. Only fully compared duplicate bytes reduce the gap. The
review column is the size of uncertain footage to examine. It cannot
predict actual savings. A shortfall is normal if a drive contains mostly
unique media. Compression, shared storage and quarantine can also reduce
immediate gains.

1. Inspect byte-identical groups first. Exclude locks, retained backups,
   failures and existing creator holds. Keep a reference in each group.
2. Compare probable versions using the aligned timestamps. Conflicting
   resolution, duration, frame rate, language, channels or soundtracks
   require listening and viewing. A selected reference may be lower
   resolution. Its sound may matter more to the project.
3. Review other large recordings with sampled technical concerns at the
   indicated time. A dark or soft sample can be intentional.

The queue reserves both sides of a comparison. A recording can appear
as the common keeper of several identical copies. Each candidate counts
once. A whole-file rejection cannot become a keeper. Preference order
then favors marked audio, camera originals you identify with globs,
preferred paths, ratings and finally path order. Size orders candidates
within a category and never establishes provenance. Patterns are repeatable,
case-sensitive and relative to the selected root. `--valuable-audio`
excludes a path as a target of this report. Use a saved Keep or Protect
decision for a lasting hold.

The default stops after exact checks if those bytes meet a positive goal.
`--evidence exact` always stops there. `visual` adds version comparisons
and `all` also samples technical quality on the remaining candidates.
These use the light scan and optional quality dependency. Set
`--max-bytes`, `--max-seconds` or `--duty` to bound media work.
A clip that cannot be read or decoded is named in `errors` and left out
of the later checks. The other clips still get version and technical
rows, and the command exits with status 1. With `--interactive` the
failed clips are listed before the first question. A reached budget, a
pause or a drive that stays disconnected ends the later checks for every
clip.
`--limit` caps displayed rows and their totals. Use `--output` with a new
CSV or JSON path outside all scanned folders. CSV columns for both sides,
reasons and evidence contain JSON. These private reports grant no cleanup
permission. Use [a separate plan](cleanup.md) after review.

## Inspect two recordings

Check two online clips from the session drive and choose **Compare two**.
For a ranked match press **I** or select **Inspect pair**. The ranked
view starts linked at the detected visual offset. The library starts
independent because the two clips may be unrelated.

- Select **Independent** and seek on each timeline. **Align here** sets
  the difference in seconds between B and A. Edit the offset directly
  or reset it. A seek outside the common timeline releases the link.
- Select an unchecked head or tail to see what lies outside this match.
  Inspect the other version before deciding. Other parts of a long
  recording may match at different offsets. Use
  [the terminal comparison](../../README.md#check-which-passages-two-recordings-share)
  to find multiple passages.
- Select **Play A · hold B** or the reverse for a single active player.
  Switch the sound selector to audition one recording. The frame buttons
  seek by the average frame interval. Variable rates and player rounding
  make this approximate. **Compatible** decodes the requested section
  of the original in chunks of up to 12 seconds at 24 fps and uses its
  first audio track by default. Select a numbered soundtrack to hear
  another track from the master. This pauses the players, selects the
  corresponding side for listening and retains the playhead position.
  The format line shows what is actually playing. **Use original**
  returns to native playback and the browser's default track.
- Compare the relative paths, project, location, tags, size, dimensions, codec,
  frame rate, duration and audio tracks. **Verify bytes** requests a full
  comparison for equal lengths, capped at 16 GiB total and 60 seconds.
  A timeout leaves equality unresolved. Verification grants no authority
  for deletion. The separate purge checks its survivor afresh.
- **Keep A** and **Keep B** are individual whole-clip holds. Either or
  both can be kept. Keeping one never rejects the other. Close the dialog
  to refresh the queue. Rejecting a clip still requires explicit review.

See [ADR 0020](../decisions/0020-browser-inspection.md) and
[ADR 0027](../decisions/0027-original-soundtracks.md).

## Save a private reference frame

```sh
pyvidsort find --volume Trial --tag sunset
pyvidsort reference "$clip" --at 12.5 --cache-mib 32
pyvidsort find --include-offline --tag sunset --references
pyvidsort web --volume Trial --library --cache-mib 32
```

Use an online clip ID from Find. Omit `--at` to use the first saved range
or zero. A checked original supplies one small JPEG per clip version.
In the library, pause and choose **Save offline frame**. **View saved
frame** works with the drive unplugged. Cached frames are sensitive.
They stay in the local work directory until evicted, replaced or pruned.
They cannot verify a source or authorize an edit.

`--references` includes available private JPEG paths in a local Find
report. The files have a `.preview` extension. The cap applies to the
shared disposable cache at the time of the write. Its default is 128 MiB.
Set `--cache-mib 0` to disable saving frames in a library session. Use
`pyvidsort cache prune --max-mib 0` to clear all disposable previews.
Searchable text, selects and their timestamps remain in the database.

The cap and prune command cover only regular, single-link files in the
private `previews` directory with names reserved by pyvidsort. Saved
offline frames use `reference-<clip-id>.preview`. Interrupted reference
writes use `<token>.partial.preview`. IDs and tokens contain 32 lowercase
hex digits. [Optional visual samples](local-tags.md#reuse-visual-samples)
share this cap and use `sample-<checksum>.preview` with 64 lowercase
hex digits. These files include interrupted sample writes.
Keep personal files outside this directory. Other names and links are
ignored, even when they end in `.preview`.

Views and `find --references` refresh the access time of the local image
without opening the source video. The least recently accessed entries
are evicted first. Ties use filename order. If the filesystem refuses
timestamp updates, the image is still readable and ordering relies on the
filesystem's recorded times. If a preview changes during a prune check,
the command stops. Inspect the work directory before retrying.

Choose **More filters** to combine keyword exclusions, camera, project,
dates, dimensions, duration, offline status and decisions. Save the
result as a collection. Use **Merge keyword spellings** on a checked
selection or the current clip. Review the affected paths and save or
cancel. A merge updates matching clip and range keywords. **Undo last
edit** restores the previous revision if no later changes intervene.

## Reconnect at a changed mount point

If the volume returns at the original path with the same identity, repeat
the search and open the match. For a move, prepare a portable metadata
file **before disconnecting**. Full-content verification reads the whole
recording. Keep this file private. Use `--private` on export and import
if client, location and notes are required.

```sh
pyvidsort tags export --clip "$old" --portable --output labels.json
pyvidsort scan "$new_mount" --volume Remounted -r --profile light
pyvidsort find --volume Remounted
pyvidsort tags import labels.json --volume Remounted --clip "$new" --match-by-content --preview
pyvidsort tags import labels.json --volume Remounted --clip "$new" --match-by-content --apply
```

Use a new volume name and choose the actual destination ID. Check the
paths and select boundaries before applying. An unrestricted import
with two exact candidates fails. Narrow the selection to one checked ID.
Matching names and cached frames do not establish identity. A portable
import copies metadata only. It does not transfer rejections, approvals,
quarantine history or pending actions. Keep the old catalog available.
If there is an outstanding recovery operation, follow the
[recovery runbook](../results/macos-validation.md#recovery-runbook) first.
