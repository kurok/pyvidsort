# 0015 · Embed keywords only in verified derivative copies

Status — Accepted

## Context

[Issue #27](https://github.com/kurok/pyvidsort/issues/27) asks for portable
clip keywords. Raw camera metadata, tag reader differences and limited
scratch space make rewriting a master unsafe. A metadata-only edit changes
the whole-file hash and can invalidate a byte-identical survivor.

## Decision

Keep [sidecars](0013-batches-and-exchange.md) available for every source.
Enable an explicit copy-only operation for a narrow derivative profile
tested in [the compatibility matrix](../embedded-keywords.md). Reject
existing keyword conflicts, ancillary streams and unsupported inputs.
Use the pinned destination and exclusive publish checks from
[0014](0014-verified-archives.md) and [0011](0011-volume-capabilities.md).
Write only to a private staging copy. Read back with ffprobe and ExifTool
and, on Matroska, compare the tag tree with mkvextract.

Compare stream order, codec configuration, dispositions, timing, chapters,
color and rotation as reported by ffprobe. Hash the sequence of packet
payload digests, sizes, flags and time stamps without writing a packet
index. Compare additional ExifTool fields including repeated track fields.
Allow only the intended labels, file-system fields, changed container size,
aggregate bitrate, media byte offset, metadata handler and added XMP writer
identification. Preserve existing Matroska language fields. Ignore top-level
tag order and XML indentation.

### Padded Matroska tag targets

FFmpeg can write a short unsigned track ID in eight bytes. ExifTool
13.25 reads a tag target as a string up to the first zero byte, so it
shows an empty value when the ID starts with padding. MKVToolNix 92.0
can remove this padding and expose the same ID in hexadecimal.

Require the complete tag trees from mkvextract to match after removing
the approved keywords. If an empty ExifTool tag target became visible,
derive both expected displays from each unchanged numeric target. Compare
the complete sets of fields, including repeated values, on both sides.
Any other discrepancy, including a tag reassigned to another track,
stops publication. Packet verification still runs before publishing.

## Alternatives and consequences

An in-place metadata edit can destroy the only intact recording. A general
remux can drop unknown camera data or change timing. Both are excluded.
The extra reads, reserve and two-copy scratch allowance are deliberate
costs of this optional operation. The proof covers fields the readers
expose. Unknown vendor atoms and editor compatibility remain unverified.
A tagged output gets its own identity on rescan and cannot authorize
source cleanup. Failure or cancellation before publication leaves the
original unchanged. A hard crash can leave a private staging directory.

## Validation

See [tests/test_embed.py](../../tests/test_embed.py) and [the Docker recipe](../results/test-history.md#embedded-keyword-compatibility).
Use generated videos only. Include same-name races, insufficient space,
invalid readback, metadata changes, packet discrepancies and rescan.
The MKV fixture fixes the track IDs before scanning. A separate case
retargets one tag on the staging copy and checks that no output appears.
