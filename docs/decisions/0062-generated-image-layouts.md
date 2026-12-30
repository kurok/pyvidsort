# 0062 · Generated macOS image layouts

Status — Accepted

## Context

The flush and label rehearsals clone a writable disk image during a test.
macOS 27.2 deprecated the old image creation command. At 256 MiB the new
`diskutil image create blank` command produces FAT16 for MS-DOS, uses GPT
and has no option for journaled HFS+. Switching commands without checking
the layout would change which filesystems the tests exercise.

## Decision

On a Mac with the required options, create a 256 MiB raw APFS image directly.
For the other filesystems, start with a new exFAT image with a single GPT
partition. For journaled HFS+ and FAT32, read the partition UUID from the
file, attach the image without mounting and check the UUID, device, size,
volume name, filesystem and mount state against the generated image.
Check the backing device again before formatting by partition UUID. macOS
may briefly mount the new empty volume. Eject the image before continuing.

Keep GPT for APFS and journaled HFS+. For exFAT and FAT32, verify that the
image is detached and replace only its partition maps. Require a regular
single-link file, the expected size and geometry, matching GPT copies with
valid checksums and the expected filesystem signature. The MBR entry points
to the same sectors. Reject unfamiliar layouts and keep the folder if
cleanup cannot confirm detachment.

## Alternatives and consequences

A device number can be reused. Formatting by the verified partition UUID
avoids relying on that number as the target. The map conversion is specific
to these generated images. Neither rehearsal accepts an existing image or
drive. Older systems select the legacy commands before creating a fixture.
An operation that fails never causes a retry with a different utility.
The application and catalog format are unchanged.

## Verification

Run the [fixture tests and macOS rehearsals](../development/testing.md#use-disposable-disk-images)
with generated inputs. On macOS 27.2.1 an immediate clone of an unflushed
APFS sample lacked the new file. After syncing the file and storing the
folder with pyvidsort, a one-file clone on each of the four layouts remounted
with matching bytes. This focused check does not establish physical power-loss
behavior. [Issue #162](https://github.com/kurok/pyvidsort/issues/162) tracks
the separate USB trials.
