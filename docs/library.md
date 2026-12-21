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
