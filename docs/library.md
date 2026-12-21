# Review and find reusable footage

Run a light scan with a named volume before saving time ranges. Keep
`review.sqlite` in the private work directory alongside the catalog.
Store backups of both. Marks, tags and ratings stay on this computer.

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

## Offline and browser search

```sh
pyvidsort web --volume Trial --library
```

Search, filter by rating and keywords, and save dynamic collections.
Choose **All drives** to include other cataloged volumes. Playback and
edits require a complete scan and the named online drive. Reconnect it at
the original path and start a fresh session. Stale media fail identity
checks. Select a matching recording to seek to its first matching range.
The library player uses the original browser-compatible source. Use a
local player for other codecs. Mark in and out with I and O. Add keywords,
preview the selection and save. Check multiple rows to preview a batch of
whole-clip edits. Use **Undo last edit** before leaving the session.

CLI filters include all keywords by default, `--any-tag`, `--exclude-tag`,
`--since`, `--until`, duration bounds, minimum dimensions, rating, choice,
project, client, subject, shot type, camera, location, text and offline
status. Dates use recorded creation metadata, with provenance in JSON.
Results have a volume and relative path. Search uses the saved catalog
and checks drive availability without opening videos. The library creates
no reference thumbnails. Keep JSON reports private. Use `--redact` for
aggregate counts.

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
`--limit` caps displayed rows and their totals. Use `--output` with a new
CSV or JSON path outside all scanned folders. CSV columns for both sides,
reasons and evidence contain JSON. These private reports grant no cleanup
permission. Use [a separate plan](cleanup-cli.md) after review.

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
  [the terminal comparison](../README.md#check-which-passages-two-recordings-share)
  to find multiple passages.
- Select **Play A · hold B** or the reverse for a single active player.
  Switch the sound selector to audition one recording. The frame buttons
  seek by the average frame interval. Variable rates and player rounding
  make this approximate. **Compatible** decodes the requested section
  of the original in chunks of up to 12 seconds at 24 fps and uses its
  first audio track. The format line shows what is actually playing.
- Compare the relative paths, project, tags, size, dimensions, codec,
  frame rate, duration and audio tracks. **Verify bytes** requests a full
  comparison for equal lengths, capped at 16 GiB total and 60 seconds.
  A timeout leaves equality unresolved. Verification grants no authority
  for deletion. The separate purge checks its survivor afresh.
- **Keep A** and **Keep B** are individual whole-clip holds. Either or
  both can be kept. Keeping one never rejects the other. Close the dialog
  to refresh the queue. Rejecting a clip still requires explicit review.

See [ADR 0020](decisions/0020-browser-inspection.md).
