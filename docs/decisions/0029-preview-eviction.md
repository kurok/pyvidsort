# 0029 · Limit eviction to managed preview files

Status — Accepted

## Context

Issues #6 and #25 require bounded local storage without losing user
files or search metadata. The cache formerly treated a filename suffix
as sufficient evidence to delete a file. Filesystems can also defer
access-time updates after a user opens an offline frame.

## Decision

Keep the offline JPEG format and 128 MiB default from
[0023](0023-offline-reference.md). Count and prune only regular files
with one link and the exact reference or interrupted-write name produced
by the application. Use the same rule for the sampled storage report.
Enumerate through a directory descriptor opened without following links.
Before unlinking, recheck identity, size, timestamps and link count
relative to that directory. Stop on changes. Application writers use
the catalog lock.

When a reference is successfully read, request a new access time on
the open image descriptor and preserve the modification time. If the
filesystem refuses the update, still return the frame. Evict in ascending
access time and then filename order. These timestamps belong to the
local cache. No source file is opened for a cache hit.

## Alternatives and consequences

A persistent last-view table would add writes to SQLite and require
reconciliation after manual removal. Filesystem timestamps can tie or
stay stale on a read-only filesystem. The cap measures managed bytes.
Unrelated entries can still occupy disk space. The two generated naming
patterns are reserved inside the private work directory. These checks
cannot coordinate arbitrary external writers. Keep that directory
private and avoid editing it during a job.

## Amendment · Saved frames stay

[Issue #200](https://github.com/kurok/pyvidsort/issues/200) showed that a
scan or a plan deleted frames that a person had saved for the time without
the drive. Frames and samples shared one eviction order, and each media
command applied its own cap before it started.

A `reference-` file is now evicted only by an explicit `cache prune`. The
cap of a media command evicts samples and interrupted writes. Within each
group the order above still applies, and `cache prune` takes the samples
first. Reports count both kinds. If frames alone exceed the cap, the command
says so and continues. A new frame that does not fit is refused. A sample that
does not fit is skipped and counted, because samples only save work later and
must not cost the results of an analysis. It also evicts no other sample.
A job that reuses samples renews their access time, so the samples of other
jobs go first. No message suggests a prune, because a higher cap is enough.
The names already separate both kinds, so older work directories need no
migration.

The cap is therefore no longer a hard limit on disk use. Frames are saved one
at a time by a person and are at most 512 KiB each. A frame of a clip that
changed or left the catalog also stays until it is pruned. This replaces the
eviction of frames in [0023](0023-offline-reference.md) and
[0033](0033-shared-samples.md). Evicting the oldest frame for a new one was
rejected, because the lost frame can need a drive that is away.

## Amendment · Frames that no clip uses

[Issue #217](https://github.com/kurok/pyvidsort/issues/217) asked for a way to
delete only the frames whose clip changed or left the catalog.

A frame is unused if its clip ID is not the ID of any catalog entry, saved data
proves which clip it shows, and the last complete list of its folder has no such
version. This does not prove that the clip is deleted, see below.
Whether a drive is connected does not matter, because its entries stay. `catalog
stats` counts these frames, and `cache prune --unused-frames` lists and deletes
them. No other command does.

- The deletion needs the revision from a preview. It covers the names and the
  contents of the files, the warnings and `--same-recording`, so a changed frame
  or warning, one more unused frame or a clip
  that came back refuses the whole deletion. Before each unlink, the state of
  the file is compared again. Ctrl-C waits for the current file, and the report
  names each deleted one.
- The name of a frame holds only the ID, which is a digest. So a new frame also
  names its volume, path, file stamp and scanned folder in a JPEG comment. This
  needs no table, and it goes away together with the picture. For an earlier
  frame, the labels of its clip and the table `versions` can hold the same data.
- The list counts if its folder has the same device and file number as before.
  After another number, it counts only for a file with the same file number, size
  and modification time, or if a scan moved the labels to the very version that is
  in the list now. Otherwise the frame stays, also if the clip changed.
- macOS can give two cards the same numbers. If both are scanned at one path
  under one volume name, the clips of the first card look deleted or changed. A
  clip can also return after a scan at an earlier path. So the preview warns
  about each frame unless the listed file has the same file number, size and
  modification time, or got the labels as above. The content is not compared, so
  another recording with the same three values gets no warning.
  `--same-recording` leaves out all frames with a warning. The number of a
  volume that stays the same (a UUID) would tell cards apart, but clip IDs do not
  have it. That is a larger change of its own.
- The frame also stays, with the reason, if the last scan of the volume did not
  finish, if the entry of the clip is damaged or if the catalog does not know
  the volume.
- An earlier frame without labels stays and is counted on its own. After a lost
  catalog its clip can be on a drive that is away, and nothing shows this. Only
  `cache prune --max-mib 0` removes it, together with all other pictures.
- A file with a reserved name that is not a complete JPEG within the size limit
  stays. `cache prune --max-mib 0` still deletes it.

Moving a frame to the new ID of the same recording was rejected. pyvidsort can
prove that two versions are the same recording only for labeled clips, and a new
frame costs one command. An automatic deletion after a scan was rejected,
because a clip that a wrong `--exclude` left out returns with the same ID.

## Verification

See the [eviction checks](../results/test-history.md#offline-references-and-relinking)
for reuse, links, replaced files, interrupted staging, failed timestamp
updates and preservation of searchable selects.
