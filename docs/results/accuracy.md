# Measuring detection accuracy privately

## Summary

| Question | Answer |
| --- | --- |
| What was measured | How often the exact, visual and technical checks agree with known answers, and what they cost in time, CPU, memory and catalog size. |
| On what | Generated clips, edited copies of camera previews with known changes, and private camera recordings that were only read. Most runs used one Apple M5 Max with 128 GiB and internal storage. |
| What it does not show | Accuracy on your footage, sound differences, human judgment, time saved or USB traffic. The controlled pairs share source clips, so their counts are not independent. |

What the results mean:

- **Exact copies.** The full byte comparison found every known copy and reported
  no false match, including eight files built to look alike at both edges.
- **Default visual comparison.** It is fast and can miss re-encodes with other
  keyframe spacing. It found 8 of 20 labeled pairs on each of two camera sets
  and none of eight on a third.
- **`--aligned`.** It found all of these pairs. It also proposed all 16 pairs
  with a changed ending, so check both endings before you decide.
- **`--check-edits`.** It located the edit in all 32 changed pairs of two new
  controlled trials, inside its fixed windows.
- **`--adaptive`.** It located all 28 occurrences of an insert in pairs of long
  clips, where the fixed windows located four. It costs much more CPU time on the
  first pass.
- **These counts are comparisons, not files.** Each edited clip counts twice, once
  against its reference and once against the re-encode of that reference. The 28
  occurrences, for example, come from 14 inserts.
- **LRF previews.** They used about 96% less CPU time than originals for the
  quality check on twelve recordings.

A match is a reason to look at both recordings. It never approves a cleanup.

## On this page

- Measurements: [long recordings](#adaptive-checks-on-long-recordings),
  [Rust](#rust-comparison-costs), [VideoToolbox](#videotoolbox-on-macos),
  [short edits](#bounded-edit-checks),
  [changed endings](#changed-endings-on-camera-previews),
  [camera previews](#camera-preview-trials) and
  [similar backgrounds](#similar-backgrounds)
- For your own check, [label clips in the browser](#label-clips-in-the-browser)
  or [edit a private worksheet](#make-a-private-worksheet), then
  [run and interpret the check](#run-and-interpret-the-check) or
  [compare previews with originals](#compare-previews-with-originals)

## When to use this procedure

Use this procedure from [#31](https://github.com/kurok/pyvidsort/issues/31)
when you have recordings with independently known relationships. It
measures detection. The [creator comparison](../development/creator-trial.md) covers
review time, retrieval and rescues. Neither test authorizes cleanup.

## Adaptive checks on long recordings

Use `duplicates --similar --adaptive` for a suspected insert outside
the [fixed windows](#bounded-edit-checks). Prefer `--clip` to narrow
the search when the suspected versions are known. The adaptive mode
decodes the full timeline of compatible candidates, screening at 8 Hz
and inspecting selected intervals at 16 Hz. Both modes prefer LRFs
and leave sound unverified. [ADR 0039](../decisions/0039-adaptive-sampling.md)
explains the selection and cache limits.

### What was measured

On 22 December 2026 we took two disjoint groups of six camera previews
larger than 60 MB. We ranked these by file size and used alternating
ranks for the two groups. We checked duration and visual separation
before accepting a source. Each supplied a continuous 60- or 120-second
reference, a clean re-encode and an edited copy. Each of the 18 clips
in a group had a separately encoded 256×144 H.264 preview. We checked
all frame counts, timestamps and changed intervals independently of
the detector. No recordings were looped or padded.

We inserted three frames from a different shot at 24 fps. Four
copies each had a single interior insert, one had two, and one
replaced its last three frames. For the 60-second set the inserts
started at 5.042, 15.083, 20.083, 36.042, 45.000, 52.917 and 59.875
seconds. On the 120-second set they started at 5.042, 30.083,
40.083, 72.042, 90.000, 112.917 and 119.875 seconds.

Each set had 153 possible pairs, including six clean matches,
12 edited pairs and 135 unrelated pairs. Each insert appears in
two comparisons, against the reference and its clean re-encode.
An edit counts as located only when a change interval overlaps it
and both reported boundaries are within 62.5 ms of the known times.
One interval earns at most one hit. An omitted or inconclusive pair
earns none. Precision measures how many strong matches were clean.
Recall measures how many clean versions stayed in the strong group.

| Clip length | Mode | Precision | Recall | Edited pairs flagged | Inserts located |
| --- | --- | ---: | ---: | ---: | ---: |
| 60 s | Fixed | 6/16 (37.5%) | 6/6 | 2/12 | 2/14 |
| 60 s | Adaptive | 6/6 (100%) | 6/6 | 12/12 | 14/14 |
| 120 s | Fixed | 6/16 (37.5%) | 6/6 | 2/12 | 2/14 |
| 120 s | Adaptive | 6/6 (100%) | 6/6 | 12/12 | 14/14 |

On each set the fixed check located both comparisons involving the changed
ending and missed all 12 occurrences inside the gaps. Adaptive screening
located all 14 occurrences, with a maximum boundary error of 41.7 ms and
no unmatched change ranges. Neither method retained an unrelated pair.
These are deliberately visible replacements. Small overlays, subtle color
changes, clock shifts, edits shorter than two sample positions or
differences absent from a preview can behave differently.

### Original recordings and resource costs

We also made disposable APFS clones of four unmodified camera recordings
lasting 69.12–75.31 seconds, with their native previews, and two extra
copies. Only the two copy pairs had known labels.
Both modes found both copies. All six used their original LRFs. Only the
four participants needed the extra check. The adaptive pass screened
288.82 seconds, with 34.45 seconds of finer checks across those clips.

A separate read-only run covered the original 216-recording test
folder with 211 paired previews. Both modes skipped two problem
recordings, including an empty file. They aligned 209 recordings
from previews and five from masters. One had insufficient evidence.
The resulting 213 eligible recordings yielded 513 comparisons and
two candidate pairs. No comparison was truncated.

Neither pair remained a strong match. The fixed check flagged both.
Adaptive screening found widespread differences in one pair and
reported the other as inconclusive because the picture tracks had
different sample counts. Only the compatible pair needed full decoding,
using one LRF and one 4K master. Both pairs need playback review.
There are no independent labels for the folder, so these results
measure workload and decisions only.

The first folder run returned incomplete evidence with a 12-second
slice limit. A checked 16-second slice took 11.75 seconds on the
4K original and 1.65 seconds on a preview. With a 24-second ceiling
and a 300-second stage budget, the repeat completed without visual
errors. The table uses this completed run.

On an Apple M5 Max with 128 GiB, macOS 27.2.1, Python 3.14.10 and
FFmpeg 9.0.2, we used separate fresh light catalogs on internal APFS.
OS file caches stayed enabled. The times below cover visual comparison,
including child processes, excluding scanning and fixture preparation.
Each command ran in a fresh process. Peak RSS is the larger high-water
mark of the first comparison process and its largest child. Catalog
sizes are logical SQLite file lengths after comparison, including
the initial scan. Growth is relative to the light scan alone.

| Set | Mode | First wall / CPU s | Repeat wall / CPU s | Peak MiB | Catalog KiB | Growth KiB |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| 60 s controls | Fixed | 3.270 / 3.385 | 0.081 / 0.079 | 33.9 | 132 | 96 |
| 60 s controls | Adaptive | 5.072 / 6.079 | 0.044 / 0.043 | 35.3 | 56 | 20 |
| 120 s controls | Fixed | 3.839 / 3.952 | 0.098 / 0.094 | 35.0 | 132 | 96 |
| 120 s controls | Adaptive | 9.527 / 11.750 | 0.052 / 0.051 | 36.4 | 64 | 28 |
| Native copies | Fixed | 6.537 / 7.304 | 0.098 / 0.096 | 34.0 | 56 | 24 |
| Native copies | Adaptive | 29.306 / 34.609 | 0.049 / 0.048 | 34.9 | 40 | 8 |
| Test folder | Fixed | 93.043 / 96.039 | 0.132 / 0.129 | 137.7 | 1384 | 660 |
| Test folder | Adaptive | 194.671 / 201.337 | 0.076 / 0.074 | 136.5 | 1368 | 644 |

In the original folder, differences spanned nearly the entire compatible
timeline. This caused the adaptive pass to refine 336.73 of 338.60
seconds across the two recordings. A widespread mismatch can make the
fine pass almost as expensive as comparing every grid position. The two
light inventories took 7.39 and 6.98 seconds elapsed, or 7.13 and 6.68 CPU
seconds in fixed and adaptive order. Both started at 724 KiB.

On the two-minute controls the adaptive pass screened 2,160 seconds and
refined 165.38 seconds across 18 clips. Both modes repeated the same
decisions and ranges across all four sets without decoding more frames.
The extra CPU cost depends on the duration, resolution and frame rate of
the candidates that reach screening. Native camera copies cost about 4.7
times as much CPU on the first pass. Start with a few likely versions.

The adaptive cache holds a bounded summary for the most recent selection.
Fixed windows store per-clip signatures. Running both modes in one catalog
can keep both kinds of evidence. Switching modes does not shrink an
existing SQLite file. No preview images were saved. Disposable test
files were removed and the source and existing work file stamps were
unchanged. File-length budget charges do not measure physical USB reads.
The controlled pairs share source material and cannot predict accuracy
on arbitrary recordings or replace independent creator judgments.

## Rust comparison costs

On 22 December 2026 we ran the [synthetic benchmark](../development/testing.md#optional-rust-checks)
on the same M5 Max with CPython 3.14.10. Each row uses 1,000 clips of
equal duration, 61,920 candidate comparisons and seven timed calls
after warmup. All versions returned the same complete reports, including
50 known pairs and 935 clips limited by the 64-neighbor cap. Times are
median **CPU milliseconds** for matching existing fingerprints.

| Samples per clip | [Previous Python](https://github.com/kurok/pyvidsort/commit/4d94ae795b3189cb29f8e0dbd7f0c59c8969a584) | Optimized Python | Rust |
| --- | ---: | ---: | ---: |
| 3 | 109.208 | 16.817 | 1.263 |
| 5 | 221.105 | 35.677 | 1.835 |

### Camera preview measurements

For the first 16 seconds of six LRFs we compared all 1,536 decoded
grids. Producing identical signatures took 8.782 ms of CPU in Python
and 0.058 ms in Rust, medians of 11 calls per backend. Decoding plus
six self comparisons and five comparisons of adjacent clips took
12.794 versus 12.902 CPU seconds and 11.882 versus 12.053 seconds
elapsed, medians of three alternating runs per backend. All 11 reports
agreed. Input sizes and modification times were unchanged.

We then retained 64 independent copies of the 16-second slices,
looking up the 128 screening positions per slice. The median retained
Python allocations over three runs fell from 2,588,260 to 319,184 bytes
with packed Rust output. This `tracemalloc` measurement excludes
FFmpeg, temporary native allocations and other process memory.

### Adaptive command on disposable copies

We repeated the [six-clip camera copy test](#original-recordings-and-resource-costs)
with the optimized Python and Rust paths. Each used a separate fresh
32 KiB light catalog and fresh processes for the first and cached
commands. These single observations include child CPU and exclude
inventory and clone preparation. Peak RSS uses the larger process
high-water mark as above.

| Backend | First wall / CPU s | Repeat wall / CPU s | Peak MiB, first / repeat | Final catalog |
| --- | ---: | ---: | ---: | ---: |
| Python | 27.765 / 32.724 | 0.044 / 0.043 | 37.1 / 36.1 | 40 KiB |
| Rust | 27.050 / 31.967 | 0.044 / 0.043 | 37.1 / 36.7 | 40 KiB |

Both detected both known copy pairs, used all six previews for alignment
and screened the same 288.82 seconds across four candidates. Reports
and ranges matched on both repeats, with no additional sampled frames.
Neither run changed the sources or existing work directory. Only the
two copies had independent identities. The first-pass difference is
small and changes direction between workloads. These runs establish
faster in-memory matching and lower retained slice memory. They do
not establish a consistent speedup for video decoding.

## VideoToolbox on macOS

On the same M5 Max, we compared software decoding with an explicit
[VideoToolbox request](../guide/duplicates.md#faster-adaptive-decoding-on-macos)
for the adaptive slices. Both paths used Rust for signature processing.
FFmpeg 9.0.2 received the same checked file descriptors, seeks, filters
and limits. Reported CPU covers the command and its children. It does
not include all system services or measure energy use.

### Decoder check

We used the first 16 seconds of three LRFs, four passes per mode with
alternating order. All sampled 8×8 grids were byte-identical, and all
five reports agreed per pass. Median CPU fell from 6.721 to 1.693 s
and median elapsed time from 6.322 to 4.392 s. The [generated H.264
test](../development/testing.md#videotoolbox-checks) found the three-frame insert
across the 16-second boundary in both comparisons with the edited copy.
These checks cannot guarantee identical output across codecs or machines.

### Camera copy check

Each mode had a separate fresh light catalog for the same six APFS
clones of camera files and their LRFs. Four distinct recordings and
two extra copies supplied two known copy pairs. One adaptive command
and a cached repeat per mode ran in fresh processes. The table excludes
clone preparation and inventory. Peak RSS is the larger of the command
and largest child high-water marks. OS file caching remained enabled.

| Requested decoder | First wall / CPU s | Repeat wall / CPU s | Peak MiB, first / repeat | Catalog KiB, scan → final |
| --- | ---: | ---: | ---: | ---: |
| Software | 26.326 / 31.173 | 0.043 / 0.042 | 37.3 / 36.7 | 32 → 40 |
| VideoToolbox | 17.733 / 10.140 | 0.042 / 0.041 | 51.0 / 36.7 | 32 → 40 |

Both found both known pairs and returned the same pair evidence.
The first passes sampled 4,640 frames each. The repeats reused all
four screened clips without decoding additional frames. In this run
VideoToolbox used 67.5% less CPU time and 32.6% less elapsed time,
with 13.7 MiB higher peak RSS. Source, control and existing work
directory stamps stayed unchanged. The observations cover these
inputs and this machine. [ADR 0041](../decisions/0041-videotoolbox.md)
explains the opt-in and cache behavior.

### Switching decoders on 216 recordings

We also ran the full camera folder read-only with a new 724 KiB
light catalog. VideoToolbox ran first. We repeated it, switched to
software and repeated software. All four comparison processes found
the same 513 comparisons and identical pair evidence. The first
software request reused the 214 aligned clips and screened again.
The first requests below therefore measure different amounts of work.

| Request | Elapsed s | CPU s | Peak MiB | New samples | Catalog KiB |
| --- | ---: | ---: | ---: | ---: | ---: |
| VideoToolbox, fresh | 122.746 | 88.896 | 136.4 | 6,060 | 1,368 |
| VideoToolbox, cached | 0.063 | 0.062 | 38.1 | 0 | 1,368 |
| Software, aligned samples reused | 125.204 | 129.621 | 64.4 | 5,418 | 1,368 |
| Software, cached | 0.073 | 0.071 | 38.3 | 0 | 1,368 |

The [earlier software run](#original-recordings-and-resource-costs)
from a fresh light catalog took 194.671 seconds and 201.337 CPU
seconds for 6,060 samples. That baseline predates the Rust changes.
Use the separate camera copy test above to isolate the decoder setting.

Two recordings had probe issues. Of the 214 aligned recordings, 209
used LRFs and five used masters. One lacked sufficient evidence. Of
the two candidate pairs, one showed five change ranges and the other
had incompatible timelines. Neither was a strong match. The two
compatible clips used one LRF and one master. Source and existing
work directory stamps remained unchanged. No independent accuracy
labels were available for the folder.

## Bounded edit checks

Use `duplicates --similar --check-edits` to investigate a likely
version before deciding which recording to keep. On eight new camera
sources the check located all 32 changed pairs across two controlled
trials. Each edit lasted 0.125 seconds. This result applies to the
tested replacements. It cannot establish equivalence on other footage.

### Accuracy on new recordings

On 22 December 2026 we froze the detector settings before selecting eight
more LRFs. We excluded all 16 development sources by selection index and
file identity. We took the upper-quartile recording from each of the
eight size groups in the [earlier trial](#changed-endings-on-camera-previews).
Each recording supplied a reference, a full re-encode and an edited
version. We used the same eight references in both trials. The edited
version replaced three consecutive frames with a different recording.

Each trial compared 24 clips in 276 pairs. Eight complete re-encodes
were positives, 16 partial overlaps and 252 unrelated pairs were
negatives. A localized edit requires a reported change interval that
overlaps the known replacement. Merely omitting the pair or marking it
inconclusive earns no detection credit.

| Replaced interval | Aligned precision | With edit checks | Recall in both modes | Edits located |
| --- | ---: | ---: | ---: | ---: |
| 5.875–6.000 s, frames 141–143 | 8/24 | 8/8 | 8/8 | 16/16 |
| 4.083–4.208 s, frames 98–100 | 8/24 | 8/8 | 8/8 | 16/16 |

Neither mode proposed unrelated pairs. Each changed pair received one
range in `weak_pairs`. No pair was inconclusive. Each range intersected
the edit. The intervals are sampling estimates, with no claim of
frame-accurate cut boundaries. Strong-match precision rose from 33.3%
to 100% on each set. Each trial reuses the same source clips, so the
pair counts cannot be interpreted as independent observations.

### What the extra pass costs

We ran on an Apple M5 Max with 128 GiB, macOS 27.2.1, Python 3.14.10
and FFmpeg 9.0.2 on internal APFS. Each mode used its own fresh light
catalog. OS file caches stayed enabled. Timings cover the comparison
and its completed children, excluding setup and scanning. The table
lists wall seconds followed by CPU seconds.

| Input | Mode | First wall / CPU s | Repeat wall / CPU s | Catalog bytes |
| --- | --- | ---: | ---: | ---: |
| Ending, 24 clips | Aligned | 2.112 / 2.114 | 0.041 / 0.040 | 61,440 |
| Ending, 24 clips | Check edits | 3.374 / 3.506 | 0.080 / 0.079 | 180,224 |
| Interior, 24 clips | Aligned | 2.107 / 2.108 | 0.040 / 0.039 | 61,440 |
| Interior, 24 clips | Check edits | 3.452 / 3.591 | 0.083 / 0.082 | 180,224 |
| Native DJI, 20 clips | Aligned | 5.741 / 5.980 | 0.039 / 0.038 | 65,536 |
| Native DJI, 20 clips | Check edits | 13.434 / 14.964 | 0.077 / 0.076 | 110,592 |

The six-second controls used 24 fps H.264 references and smaller
re-encodes as in the earlier trial. Each had a separately encoded
256×144 LRF. We decoded the controls and their previews independently
to verify the frame counts, timestamps, unchanged portions and replaced
intervals. The repeated comparisons reproduced all reported decisions
and ranges with zero additional frames decoded.

For the native cost check we made APFS clones of 16 unmodified masters
and their original DJI previews plus four known copy pairs, for 20
recordings between 17.8 and 50.3 seconds. Both modes found the four
copies. All 20 used LRFs. Only the eight participating clips needed
extra checks, covering 64 seconds in total. The additional catalog
space was 45,056 bytes. The largest process or child high-water mark
was 50,954,240 bytes for the native trial. The first comparisons charged
2,757,814,988 and 3,826,530,228 bytes respectively. These are conservative
read budgets. No physical USB traffic was measured. Repeats charged zero.
No images were saved. Disposable files were removed. Source and existing
work-directory file stamps were unchanged.

On the initial native run two known copies were inconclusive. The
container extended about 6 and 37 ms past the picture track. Rechecking
the master after the LRF failed wasted CPU. [ADR 0038](../decisions/0038-edit-windows.md)
records the fix. The table uses the corrected stream timing and the
same input source throughout each comparison.

### Development controls

We also replayed the two earlier sets and introduced two interior changes.
The middle sample at 3 seconds was itself edited in the final set.
Ordinary alignment omitted those edited pairs, so it supplied no warning
about the shared sequence. Allowing one differing anchor in the extra
review pass recovered the pairs without recommending them as full matches.

| Controlled set | Aligned false positives | Remaining false positives | Changed pairs located | Aligned / checked CPU s |
| --- | ---: | ---: | ---: | ---: |
| Last 18 frames | 16 | 0 | 16/16 | 2.132 / 3.643 |
| Last 18 or 3 frames, including comparisons between edits | 40 | 0 | 40/40 | 2.785 / 4.621 |
| Interior frames 64–66 | 16 | 0 | 16/16 | 2.146 / 3.483 |
| Interior frames 71–73 | 0 | 0 | 16/16 | 2.138 / 3.487 |

The earlier prototype missed two middle edits. Counting cells where
detail appears or disappears improved detection. These four development
sets informed that change. Keep them separate from the new-source
results. Each set retained all eight re-encodes. Subtle overlays,
small motion, audio changes, cuts outside the sampled windows and
detail lost in LRFs still need original playback.

## Changed endings on camera previews

**Check both endings before deciding which version to keep.** A high
visual match can include a different final shot. The following tests
used camera frames with known changes. Their counts describe those
changes only. Independent labels on unmodified footage are missing.

On 22 December 2026 we used the [same Mac](walkthrough.md#preparing-a-second-camera-sample-for-gemma),
FFmpeg 9.0.2 and pyvidsort at `9615181`. We sorted 98 local LRFs of
18–60 MB by size and selected a middle recording in each of eight
groups of 12 or 13. Disposable files used internal storage. All original
file stamps were unchanged. Cold and repeat runs gave identical counts.

### Exact copies

Each source supplied an unmodified file, a renamed copy and two copies
with a 65,545-byte MP4 padding box. The padded files differed in one byte
outside both 32 KiB edges. A separate full byte comparison labeled all
496 pairs across 32 files. Exact mode found **8 of 8 copies** with no
misses or false positives, including zero alarms on the eight matching-edge
decoys. Each pass read 1,129,729,864 bytes directly. Exact verification
repeats its reads.

### Visual matches

For each source, convert six seconds to 144 frames at 24 fps and encode
a silent H.264 reference at 384×216, GOP 24 and CRF 16. Make a matching
320×180 transcode at GOP 37 and CRF 26. For a third version, replace
the final 18 reference frames with another recording's ending and encode
again. Check the decoded prefixes and endings independently using
96×54 grayscale grids. Count only the complete matching sequence as a
positive. The 276 pairs include 8 positives, 16 partial overlaps and 252
pairs from different sources. Each mode sampled three frames per file.

| Mode | Complete hits | Changed endings flagged | Other false positives | Precision | Recall |
| --- | ---: | ---: | ---: | ---: | ---: |
| Default keyframes | 0/8 | 8/16 | 0/252 | 0% | 0% |
| Aligned timestamps | 8/8 | 16/16 | 0/252 | 33.3% | 100% |

There were no weak pairs or insufficient samples. The changed endings
share 87.5% of the timeline. They are useful suggestions for comparison
and count as false positives under the stricter whole-sequence question.
Excluding those 16 pairs would make the aligned result look perfect.

### One late frame can still miss an edit

After seeing those errors, we tested one extra grayscale frame at 5.75 s
per proposed clip. We took the mean absolute difference of 96×54 pixels
on a 0–255 scale. We fitted no threshold. On the original 24 variants,
all 8 re-encodes scored 1.62–3.49 and the 16 changed endings scored
43.12–68.69. The extra pass cost 0.779 s wall and 0.779 s CPU.

We repeated the check on eight different recordings and added an edit
limited to the last three frames of each. Aligned mode proposed all
8 re-encodes and 40 partial overlaps, including 8 comparisons between
the two edited versions. It proposed none of the other 448 pairs.
The extra pass used 1.030 s wall and 1.033 s CPU for 32 decodes. All
56 seeks across the two trials agreed with sequential decoding.

| Second set | Pairs | Difference range | Comparisons ranked above a re-encode |
| --- | ---: | ---: | ---: |
| Re-encode | 8 | 1.04–2.77 | Reference |
| Last 18 frames changed | 16 | 34.32–55.22 | 128/128 |
| Last 3 frames changed | 16 | 0.31–2.68 | 26/128 |

Each row of 16 edited pairs is compared with each of the 8 re-encodes.
These comparisons reuse clips. They are correlated and cannot establish
population accuracy. The probe saw frame 138. The three-frame change
started at 141, so even an accurate seek missed it. The
[comparison decision](../decisions/0035-aligned-comparison.md#short-changes-at-the-end)
keeps both modes advisory.

### Technical controls and cost

Use the first eight references and five variants per reference. Compress
luma toward black or white to 8% of its original range, apply a Gaussian
blur with sigma 2.8, repeat the first frame losslessly, or replace every
picture with black. Count a signal if any measured window reports it.
Each of the five injected signals was detected **8/8** times. Among
independently measurable negative controls there were zero false alarms
for underexposure (8), overexposure (7), near blank (8) and frozen
picture (8). We checked decoded brightness, contrast and frame changes
before assigning those negatives. Unknown labels stayed outside the
denominators.

Blur also appeared on 6 of 8 unmodified references and shake on 1 of 8.
Natural focus and camera motion lacked independent labels. Those flags
cannot be scored as mistakes. The injected blur result alone says little
about how often a creator would want to discard a shot.

| Operation | First wall / CPU s | Repeat wall / CPU s |
| --- | ---: | ---: |
| Exact, 32 files | 0.0574 / 0.0576 | 0.0576 / 0.0579 |
| Keyframes, 24 files | 1.7355 / 1.7353 | 0.0390 / 0.0381 |
| Aligned, 24 files | 1.8056 / 1.8176 | 0.0386 / 0.0379 |
| Quality, 48 files | 5.0065 / 5.1867 | 0.0391 / 0.0385 |

The table excludes fixture construction, scans and the extra frame
experiment. Quality sampled 1,152 frames initially. Both visual modes
and quality decoded zero frames on repeat. No file action followed
these measurements.

## Label clips in the browser

Use this route to prepare a small worksheet without editing JSON. Set up the
[browser test environment](../development/testing.md#local-browser-review)
in a checkout. Use originals that your browser can play. H.264 video with
AAC audio in MP4 is a good starting point. The optional first command
rehearses on four generated clips and saves nothing.
Chromium is the default. To try [Playwright Firefox](../development/testing.md#try-the-two-firefox-workflows),
add `--browser firefox` to either command.

```sh
python -m tools.label_accuracy --check

root="$HOME/Videos"
sheet="$HOME/pyvidsort-private/accuracy.json"
mkdir -p "$HOME/pyvidsort-private"
python -m tools.label_accuracy "$root" --output "$sheet" --limit 16
```

Pick a new worksheet name in an existing private directory outside the
checkout and source folder. Keep the folder of clips unchanged. The tool
uses the [benchmark sample](walkthrough.md#matching-the-worksheet-to-the-benchmark)
and a temporary catalog. The limit is 2–20 clips and defaults to 16.
Use the [manual route](#make-a-private-worksheet) for a larger sample.

1. Choose a clip and watch the whole sequence, including the ending. Use
   **Pin for comparison** at a moment you want to revisit. Choose another
   clip to see the reference beside it, paused at the pinned time.
2. Enter an **Exact group** for independently verified byte copies and a
   **Picture group** for the same complete picture sequence. Use unique
   group names for single clips. The player checks for contradictory labels.
   Equal sizes or similar frames alone cannot establish byte identity.
3. For each technical condition, choose **Present** if it occurs anywhere
   in the clip or **Absent** if you checked and it never occurs. Leave
   **Unknown** for anything you could not judge. A dark shot can still be valuable.
4. Choose **Confirm clip** or **Skip clip** for each entry. You can undo a
   skip. Editing an answer requires confirmation again. Keep at least two
   clips and disclose any skips when reporting accuracy.
5. Choose **Save labels** and check the counts in the terminal. The tool
   rechecks the source before creating the private file. Canceling, closing
   the window early or exceeding the 60-minute limit discards the session.

For example, a clip and its verified byte copy can both use **A** and
**P**. A dubbed version can use **B** and **P**. A cut with a different
ending needs new names for both groups. Skip a clip if the relationship
is uncertain.

The worksheet contains local paths relative to the input folder, file
versions, sizes and answers. Keep it private. No detector results are
shown during labeling. Once the worksheet is saved, go straight to
[scoring](#run-and-interpret-the-check) with the same `root` and `sheet`.
Do not run `--prepare` on the saved file.

## Make a private worksheet

Install the [quality extra and FFmpeg](../guide/getting-started.md). Choose a
stable local input folder. Put the worksheet and temporary work space
outside that folder and the checkout. Use a private directory on the
computer. From the checkout, with the virtual environment active, run

```sh
root="$HOME/Videos"
sheet="$HOME/pyvidsort-private/accuracy.json"
mkdir -p "$HOME/pyvidsort-private"
python -m tools.evaluate_accuracy "$root" "$sheet" --prepare --limit 16
```

With `--prepare`, the optional `--limit` accepts 2–64 clips. Use the
same root and limit as the [read-only benchmark](walkthrough.md#matching-the-worksheet-to-the-benchmark)
to label its sample. Both tools sort nonempty paths and take the midpoint
of each equally sized slice. A shorter collection contributes every
nonempty recording. Use an unchanged folder between runs. A new path
can change the selection. The limit applies only to preparation. Scoring
always checks every row in the supplied worksheet.

Both tools use the first nonempty setting among `TMPDIR`, `TEMP` and
`TMP`, with `/tmp` as the default. Choose a writable local directory
outside the source. Both commands check the resolved directory and
worker lock location before creating a temporary file. A directory
inside the source, including a symlink to it, stops the run.

Preparation uses file statistics. It creates a new file with owner-only
permissions on a filesystem that supports them. It refuses to overwrite a
prior worksheet. Keep the file private. Without `--limit`, preparation
lists relative paths for up to 10,000 nonempty clips. A version token ties each row to the root, master,
paired preview and catalog protections. It also includes file stamps for
recognized sidecars such as `.xmp` in the folders checked below. The
worksheet still uses schema 1. If an older worksheet includes a selected
clip with such a sidecar, prepare a new worksheet and recheck its labels.

Have someone label the recordings before seeing the detector results.
For a larger worksheet, retain **2 to 64 clips** and remove the other rows.
Keep the original path keys, `version` and `bytes`. For every remaining row
fill in these fields.

| Field | Meaning |
| --- | --- |
| `exact` | Use the same short string for independently verified byte copies. Give every distinct file its own group, including singletons. |
| `picture` | Use the same short string for the same full picture sequence across copies, codecs and different soundtracks. Give separate takes, partial overlaps and unique endings separate groups. |
| `flags` | For each condition, set `true` if present anywhere in the clip, `false` if checked and absent, or `null` if unknown. |

For example, a master and its renamed copy could both use `"exact": "A"`
and `"picture": "P"`. A dubbed copy with unchanged pictures would have a
new exact group and the same picture group. Judge physical conditions
separately from whether the creator would keep the footage. A deliberate
night scene can be dark and valuable. If a pair relationship is uncertain,
leave one recording out of the worksheet.

## Run and interpret the check

```sh
python -m tools.evaluate_accuracy "$root" "$sheet"
python -m tools.evaluate_accuracy "$root" "$sheet" --aligned
python -m tools.evaluate_accuracy "$root" "$sheet" --originals --max-seconds 240
```

If `exact` or `picture` is still empty in a row, the run stops before it scans
the folder. The message starts with `No score` and gives the number of unfilled
labels, but not the clip names. A flag can stay `null`.

Each run uses a fresh temporary catalog, rescans the folder, compares
the selected recordings and checks source versions again at the end.
Use `--aligned` to decode to matching sample positions during visual
comparison. Use `--check-edits` for aligned sampling and the additional
fixed windows, or `--adaptive` for full-timeline candidate screening.
Both checks report aggregate change and inconclusive
counts, excluding those pairs from whole-sequence matches. The evaluator
accepts completed timing mismatches as inconclusive and withholds
scores after incomplete decoding. The quality and exact passes
are unchanged. Leave the
default preview preference enabled for low CPU use. The
originals option can cost much more on long groups of pictures. Each
stage has a 128 GiB input charge limit and a 90-second time limit by
default. `--max-seconds` accepts 1 to 600 per stage. FFmpeg still has
independent timeouts. The four stage timings exclude the initial and
final inventories and the extra file checks. The selected catalog size
excludes the temporary inventory database. File-length charges and direct
byte reads are separate. Neither measures physical USB traffic.

`source_stat_changes` is zero when the catalog versions, file names and
file stamps agree before and after the run. The extra check covers
sidecars, unpaired previews, unselected clips and unrelated files. It
covers hidden folders such as `.takes/`, as the scan does. It skips system
folders such as `.Trashes` and other mounts, and does not follow
symbolic links. A new, removed or changed entry stops the report. These
checks use metadata only. They cannot prove byte equality or detect
every change between observations.

- **Exact** compares unordered pairs from full byte verification. Excluded
  clips and expected pairs involving them are counted separately. Any
  incorrect or missed eligible exact pair prints the aggregate result
  and exits with status 1. Investigate before relying on cleanup. A false
  `exact_agreement` can also indicate that the test had exclusions.
- **Visual** excludes labeled byte copies. A gap in usable samples can
  cause a missed pair. Such misses stay in the denominator. `comparisons`
  counts candidate pairs tested after duration filtering. `weak` reports
  weak resemblances separately. Sound remains unverified.
- **Signals** counts a condition once per clip when any sampled window
  carries that penalty. Unknown labels and labels lacking an applicable
  measurement are separate. Blur needs texture, shake needs a motion
  estimate and freeze detection needs enough frames.
- **Precision** is the share of reported positives that were correct.
  **Recall** is the share of labeled positives found. The **false positive
  rate** is the share of evaluated negatives flagged. A zero denominator
  gives `null`. A set without positive examples cannot establish recall.

A missing, changed, malformed or incomplete trial stops without a score.
Check the connected volume, free space, decoder support and per-stage
limits. If a recording changed, prepare a fresh worksheet and recheck the
labels. Never edit version tokens to make a mismatch disappear.

### Account for missed visual pairs

Start with `visual.misses`. For each labeled picture match absent
from the primary results, `visual_misses` counts one of three outcomes.

| Field | What the evaluator observed |
| --- | --- |
| `weak_only` | The detector listed the pair as a weak resemblance. |
| `insufficient` | At least one clip had insufficient visual samples. |
| `unreported` | Neither list contained the pair and neither clip was marked insufficient. |

The three counts sum to `visual.misses`. Count a pair once even if
both clips lacked samples. The top-level `insufficient` in a single
pass counts **clips**, so its value can differ. An unreported pair
may have been filtered out before comparison. The report cannot tell
you the cause from the absence of a match.

To see the trade-off in checking both lists, compare `visual` with
`visual_with_weak`. Both exclude labeled byte copies and use the same
reference pairs. The second score counts the union of primary and weak
candidates. `review_pairs` gives the total number of candidates in that
union and `extra_false_positives` counts only the additional false alarms.

For example, in the [four-clip scoring test](../../tests/test_accuracy.py)
the primary list contains one correct match and one false alarm. The
weak list contributes one of each. Checking all four pairs raises
recall from 50% to 100% and leaves precision at 50%. Whether the extra
reviews are worthwhile depends on the footage and the reviewer.

With `--compare-sources` read these fields under `automatic` and
`originals` separately. The paired comparison still uses primary
matches. Older reports without the breakdown leave it unknown.
Weak candidates do not establish byte equality or authorize cleanup.

On 31 December 2026 the [five-clip generated check](../../tests/test_accuracy.py)
found the one exact pair and all five expected visual pairs. Automatic
selection used one LRF and the originals pass used none. All three
miss counts were zero in both passes and source stamps stayed unchanged.
This checks reporting on controlled inputs. It gives no estimate for
a creator’s library.

## Compare previews with originals

Choose a small labeled sample that includes recordings with LRF companions.
Use the same `root` and `sheet` as above. The second pass decodes originals
and can be slow. For a quick score, leave out `--compare-sources`.

```sh
python -m tools.evaluate_accuracy "$root" "$sheet" --compare-sources \
  --max-seconds 240 --report "$HOME/pyvidsort-private/source-comparison.json"
```

The evaluator checks exact copies once. It runs automatic selection first,
then originals only, with a fresh catalog each time. Any sampling option
such as `--adaptive` applies to both passes. The stage budget starts over
for each stage. An incomplete stage or a changed source stops the comparison
without publishing a partial score.

1. Read `exact` and `exact_agreement` first. Investigate any exact error
   even if the two visual passes agree.
2. Check `automatic.sources` and `automatic.fallbacks` for each stage.
   Automatic selection can mix LRFs with originals. If neither stage used
   an LRF, this was a repeat on originals. Timing differences alone cannot
   establish a preview benefit.
3. In `comparison.visual`, read `matches` and `false_positives` separately.
   Each counts pairs under `both`, `automatic_only`, `originals_only` and
   `neither`. For example, one true pair in each of the two “only” buckets
   means the passes found the same number of matches but disagreed on
   two pairs. A true pair in `neither` was missed twice. A negative pair
   in `neither` raised no false alarm.
4. In `comparison.signals`, look at `coverage` before comparing a condition.
   Only clips with a known label and a usable measurement in **both**
   passes contribute to the paired outcomes. Each pass also reports its
   own scores, which can cover different clips.
5. Read `comparison.automatic_minus_originals` for visual and quality CPU
   and elapsed seconds, catalog bytes and cache bytes. Negative values mean
   automatic selection used less. The exact check has its own cost in
   `exact_metrics`. OS caches can favor the second pass. These numbers
   measure the trial and say nothing about physical USB reads or space
   recovered by cleanup.
   The `peak_rss_bytes` value can include an earlier stage or pass.
   It cannot tell you which source required more memory.
   For a stage-specific reading, [enable sampling](#sample-memory-during-accuracy-checks).

Use `--report` with any scoring run, including a single pass. Choose a new
filename outside the checkout and footage. Keep the aggregate file private
and separate from your worksheet. The [private report rules](../development/creator-trial.md#save-a-private-trial-report)
also apply here. If publication fails after scoring, retain the JSON on
stdout. Worksheet preparation uses `--prepare` alone.

### Sample memory during accuracy checks

Install the optional [memory sampler](test-history.md#sample-memory-for-each-stage)
in the checkout environment. With a completed worksheet, run the following.

```sh
python -m tools.evaluate_accuracy "$root" "$sheet" --compare-sources --sample-memory
```

For a single pass, omit `--compare-sources`. Sampling also works with
`--originals` and with a private `--report`. Leave it off for worksheet
preparation. The default run has no sampler overhead or psutil dependency.

- In one pass, look under `metrics` for `scan`, `exact`, `visual` and
  `quality`. Each stage has its own `sampled_memory.peak_rss_bytes`.
- In a paired report, read `automatic.metrics` and `originals.metrics`
  for the selected scan, visual and quality stages. The shared check has
  one reading under `exact_metrics.sampled_memory`.
- In `comparison.automatic_minus_originals`, each of `visual` and
  `quality` has a signed `sampled_peak_rss_bytes` difference. A negative
  value means the observed peak was lower during automatic selection.
  If either peak is missing, the difference is `null`.

Check `samples` and `missed_samples` before interpreting a peak. Readings
include the Python process and visible descendants. A brief decoder can
finish between readings, shared pages can be counted twice and allocations
from an earlier stage can remain resident. The difference cannot isolate
the RAM used by a particular decoder. Keep the separate lifetime
`peak_rss_bytes` field out of this calculation.

### Generated comparison check

On 30 December 2026 the [five-clip fixture](../../tests/test_accuracy.py)
included a byte copy and one LRF. Automatic selection used four originals
and one preview in each stage. Originals-only used all five originals.
Both passes found all five expected picture pairs and raised no false
alarm on the other four eligible pairs. The exact check found the copy.

In one macOS run, automatic selection used 0.0506 more CPU seconds for
visual matching and 0.0646 more for quality. The two catalogs were the
same size and cache bytes were equal. This tiny mixed-source run checks
the reporting workflow. Use your own sample to judge the trade-off.

## Camera preview trials

The macOS trial used the same Apple M5 Max, local storage, Python 3.14
and FFmpeg 9.0.2 as the [private walkthrough](walkthrough.md). All
private paths, individual labels and media stayed local. Scripts checked
source file stamps before and after the trials, including the LRFs.
Only the separate, temporary control sets received new media files.
No recording was removed or approved for cleanup. Reclaimed space was
zero.

### Twelve camera recordings

From 28 unprotected, successfully probed recordings lasting 5–20 seconds
with paired LRFs, select twelve at equal intervals in size order before
scoring. The masters totaled 2,442,240,059 bytes and the previews
186,481,098 bytes. All sizes differed. To check for distinct picture
sequences independently of the matcher, FFmpeg sampled each checked
preview at four frames per second in 160 × 90 grayscale. At eight
evenly distributed positions, the smallest pairwise mean absolute
difference was 31.46 on the 0–255 scale. These were treated as distinct
sequences for a negative control. Similar subjects or partial overlaps
are possible.

The independent checks used conservative negative labels. For every
sample in each of the twelve sequences, mean brightness was between
65 and 190, brightness standard deviation was at least 15 and the mean
absolute change between successive frames was at least 1.5. This
provided 48 checks for sustained underexposure, overexposure, blank
frames and freezing. Focus, low detail and shake were left unlabeled.
These are sampled reference conditions from previews. They cannot
establish human judgments, physical camera settings or what happened
between frames.

| Pass | Visual CPU s | Quality CPU s | Catalog bytes | Preview cache bytes |
| --- | ---: | ---: | ---: | ---: |
| LRF, default | 1.8051 | 5.8577 | 155,648 | 0 |
| LRF, aligned | 3.7048 | 5.8086 | 167,936 | 0 |
| Originals, default | 3.4918 | 141.4982 | 102,400 | 0 |

Both LRF runs used all twelve previews without falling back. Each pass
sampled 36 visual frames and 288 quality frames. The duration window
admitted three of the 66 possible pairs for fingerprint comparison.
No exact or visual match was reported and none of the 48 labeled checks
triggered an alarm. With no positive labels, recall is undefined. The
original quality pass needed more than the default 90 seconds. The first
attempt stopped without a score. The table uses a completed run with
240 seconds allowed per stage. An earlier completed comparison used
5.8263 CPU seconds for LRF quality and 134.3757 for originals. Both
comparisons showed about 96% lower quality CPU time with previews.
The final originals trial overlapped container testing. These are
individual observations and scheduling can affect them.

### Re-encodes and changed sound

Two separate sets each used four different camera previews. Each preview
was copied to a temporary MP4 with an independent renamed byte copy,
a downscaled H.264 re-encode without audio and a version retaining the
compressed picture stream with a generated stereo soundtrack. Each set
also contained black, white and frozen examples. The second set used
different source previews and different encoder settings after the
comparison mode was implemented.

Each set had 19 files, 171 unordered pairs and four true byte pairs.
Excluding those four pairs left 167 pairs for visual scoring. Each of the
four families contributed five same-picture pairs. Three uninformative
controls lacked enough usable visual samples. The duration window
admitted 24 comparisons, including the four exact pairs.

| Set and re-encode | Method | Visual hits / 20 | False positives | Visual wall / CPU s |
| --- | --- | ---: | ---: | ---: |
| A, 384 × 216, 15-frame GOP | Keyframes | 8 | 0 | 2.2077 / 2.1744 |
| A | Aligned | 20 | 0 | 4.1908 / 4.5150 |
| B, 320 × 180, 37-frame GOP | Keyframes | 8 | 0 | 1.9556 / 1.9227 |
| B | Aligned | 20 | 0 | 3.2788 / 3.4982 |

On set A all twelve misses involved a re-encode. Keyframe gaps of
0.500–0.501 seconds fell to at most 0.033 seconds with forward decoding.
On both sets visual recall rose from 40% to 100%. Precision was 100%
for both methods on these specific sets. Both found all four exact
pairs without false matches. Each set had seven positive flags across
76 labeled clip and condition combinations and no measured errors.
The selected catalog occupied 77,824 bytes per run. A separate check
verified temporary file contents before and after scoring.

At [618c442](https://github.com/kurok/pyvidsort/commit/618c4421039adbe127535bc4f19969b00c48f0bb)
the [16 generated examples](walkthrough.md#generated-signal-trial)
exposed a limitation. Both seek methods found all five visual pairs
but also flagged two different takes with a common backdrop. That
gave 83.3% precision with both automatic previews and originals.

## Similar backgrounds

The two takes called `upper` and `lower` followed different paths in
front of the same scene. In the default three-sample run, 24 and 16
edge positions changed in the first interval. Only one position was
common to both. In the next interval the counts were 21 and 15, again
with one in common. In a genuine re-encode of another clip, 18 of 19
and then 15 of 15 possible changes coincided.

[Comparison version 2](../decisions/0017-storage-review.md) checks where
changes occur. On the two different takes, just 2 of 31 possible
changes coincided, and most were far apart in both clips. The pair now
appears in `weak_pairs` with `weak_reason` set to `separate_regions`.
All five expected pairs stayed in the main list with either source and
seek method. A weak pair contributes zero verified bytes.

To inspect a weak pair, use `change_evidence`. Each `from_match` is a
zero-based index into `evidence`. That row and the next give the start
and end times for each video. `changed` counts edge changes in each
clip, `shared` counts positions common to both and `nearby` counts the
changes on each side with a counterpart within one grid cell, including
the same position. Watch both intervals and listen for different sound.

### Trials on generated backgrounds

Each [trial](test-history.md#different-takes-on-the-same-background)
produced 16 clips and four previews. Each of the four backgrounds has
two takes and two smaller exports. Among 120 pairs, eight are true
re-encodes and 16 are different takes against the same backdrop.
Seed 771 informed the rule. We ran seed 1771 after choosing the rule.
It changes textures but uses the same motion paths.

| Seek and source | False recommendations, 771 before → after | False recommendations, 1771 before → after | CPU seconds, 771 cold / repeat | Catalog bytes |
| --- | ---: | ---: | ---: | ---: |
| Keyframes, auto | 10 → 0 | 8 → 0 | 1.242 / 0.043 | 45,056 |
| Keyframes, originals | 9 → 0 | 5 → 0 | 1.195 / 0.045 | 57,344 |
| Aligned, auto | 10 → 0 | 10 → 0 | 1.245 / 0.043 | 77,824 |
| Aligned, originals | 9 → 0 | 8 → 0 | 1.164 / 0.042 | 90,112 |

Both versions found all eight re-encodes in every row. The new rule
moved all 16 unrelated same-background pairs into weak resemblances.
On Docker Desktop, the Linux amd64 full test image reproduced the
three-sample counts for the new rule on both seeds. It ran with two
virtual CPUs, 2 GiB RAM and no network or host volumes.

The baseline used the matcher at 618c442 with the same generator.
CPU times are for the updated visual pass on macOS including children.
The earlier default pass on seed 771 used 1.186 CPU seconds cold and
0.043 on repeat. These single runs can vary with concurrent workloads.
Catalog sizes are cumulative in table order and agreed across versions
and seeds. Each new mode sampled 48 frames. Repeating it with a zero-byte
budget decoded none. Source hashes and modification times agreed.

For the default pass on seed 771, cold and repeat wall times were
1.204 and 0.044 seconds before, 1.259 and 0.044 after. Peak RSS was
93.5 and 93.7 MiB before, 90.6 and 90.7 MiB after. These are process
high-water marks including the fixture generator, with the larger of
the parent and child readings reported. Both runs charged 6,500,494
bytes cold and zero on repeat. Read charges are budget estimates.

**More samples can still give false matches.** With four samples on
seed 1771, all four modes retained eight true pairs and no false
recommendations. With five, both automatic preview passes also suggested
two unrelated pairs. In one interval at least half the changes on one
side were near changes on the other, so both pairs stayed visible.
The five-sample originals passes found eight true and zero false pairs.
Default keyframe CPU time on that seed rose from 1.25 seconds at three
samples to 1.64 at four and 2.04 at five. Try `--originals` on selected
clips before relying on additional preview samples.

### Recheck on camera previews

The [two camera-derived sets](#re-encodes-and-changed-sound) retained
8/20 visual pairs by default and 20/20 aligned, with no false matches
or weak pairs. Visual CPU seconds were 2.20 and 4.67 on A, 2.08 and
3.68 on B, respectively. Exact comparison still agreed with the labels.
On the twelve separate camera recordings, visual comparison used 1.93
CPU seconds by default and 3.95 aligned with all twelve LRFs. Neither
pass found a candidate. Source stamps stayed unchanged throughout.

These small controls cannot establish accuracy on unseen scenes. Cropping
or a camera move can separate corresponding changes. Different subjects
can cross the same part of the frame. Keep the fast first pass, reserve
aligned sampling for suspected re-encodes and check the original before
acting. Human review times and broader labeled accuracy were not measured.
