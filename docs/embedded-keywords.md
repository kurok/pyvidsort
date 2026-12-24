# Put approved clip keywords in a new video

Use a [JSON sidecar](guide/batch-and-exchange.md#tags-sidecars-and-editor-ranges)
for original camera media, range keywords, mixed formats or little free
space. Embedding is an optional, full-file operation for standalone
FFmpeg derivatives. It leaves the input untouched and does no transcoding.

Choose a new filename with the same extension in an existing directory
outside all catalog roots and the work directory. The destination needs
exclusive rename support, twice the input size plus 68 MiB free, and
space for the final copy. On the tested Mac, choose APFS. Inspect the
preview, then repeat with explicit approval.

Replace `CLIP_ID` with the ID that `pyvidsort find` shows, and create the folder
`~/Videos/tagged` first.

```sh
pyvidsort tags embed CLIP_ID --output ~/Videos/tagged/clip.mov --preview
pyvidsort tags embed CLIP_ID --output ~/Videos/tagged/clip.mov --apply
pyvidsort scan ~/Videos/tagged --volume Tagged --profile light
pyvidsort find --volume Tagged
pyvidsort tags inspect NEW_CLIP_ID --preview
```

Use the new ID from `find`. Apply inspection separately to import the
labels. Only approved whole-clip keywords are added. Other catalog fields,
including notes and ranges, stay local. Existing embedded information,
including potentially sensitive fields, stays in the copy. This command
does **not** anonymize a recording. Keep commas and semicolons out of
keywords and the joined UTF-8 list within 4096 bytes.

## Compatibility matrix

Generated H.264 8-bit 4:2:0 SDR video with AAC audio, title and BT.709
matrix coefficients. Sample keywords were `café` and `夕日`.
Docker Desktop Linux ARM64 used ffprobe 7.1.6, ExifTool 13.25 and
MKVToolNix 92.0. The writer and both readers must be installed locally.

| Container and field | Writer | ExifTool readback | ffprobe readback |
| --- | --- | --- | --- |
| MP4, ItemList Keyword | ExifTool | Both keywords | Both in keywords |
| MOV, ItemList Keyword | ExifTool | Both keywords | Both in keywords |
| MP4 and MOV, XMP dc:subject alone | ExifTool | Both as a list | Absent |
| MOV, Keys Keywords experiment | ExifTool | Both keywords | com.apple.quicktime.keywords |
| MKV, global KEYWORDS | mkvpropedit | Both as a list | Both in KEYWORDS |

MP4 and MOV outputs carry both the ItemList field and XMP. The Keys
experiment is read-only in pyvidsort. See the [ExifTool tag reference](https://exiftool.org/TagNames.pdf).
For MKV we use a single comma-separated field for reader compatibility,
a form permitted by the [Matroska tagging specification](https://www.matroska.org/technical/tagging.html).
The test also checks a single Matroska label. These results cover the
named readers. Finder, editing software and native macOS metadata tools
have not been qualified.

An MKV tag can refer to a short track ID stored with leading zero
bytes. ExifTool may display that target as blank on the source and as
hexadecimal on the tagged copy. Pyvidsort checks both displays against
the [full Matroska tag targets](decisions/0015-copy-only-keywords.md#padded-matroska-tag-targets).
A tag that changes tracks still blocks the copy.

## When the command stops

The supported input profile has an FFmpeg Lavf encoder tag, H.264 video
and at most one following AAC stream. The command refuses existing
keyword fields, protected camera layouts, recognized camera identifiers,
timecode tracks, HDR transfer markers, other streams and unsupported
formats. Any disagreement between the readers, changed metadata, changed
packet evidence or occupied destination stops publication. If a hard
crash leaves a `.pyvidsort-embed-*` directory, inspect it separately.
Do not use it as a verified archive or survivor. See [ADR 0015](decisions/0015-copy-only-keywords.md).
