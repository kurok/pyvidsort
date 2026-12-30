# What a local review costs

## Summary

| Question | Answer |
| --- | --- |
| What was measured | Time, CPU, memory, work files and disk reads for scans, analysis, ranking and scripted reviews. |
| On what | 16 and 216 private camera recordings on internal storage that were only read, generated clips, and disposable copies of camera previews on a FAT32 USB drive. All on an Apple M5 Max. |
| What it does not show | How long a person needs. Every review here was scripted or replayed. The times do not predict other computers, and cached files make some disk reads look like zero. |

What the results mean:

- **A scan is cheap.** A first inventory of 16 recordings (21.7 GB) used 0.02 CPU
  seconds and opened no video. Reading metadata used about 0.5 CPU seconds.
- **Ranking is the expensive step.** The first ranking of the same recordings used
  about 21 CPU seconds. A repeat used 0.07, because measurements are saved.
- **Work files stay small.** The largest observed total for this sample was
  442,936 bytes, and no preview pictures stayed on disk.
- **Assisted review showed no time gain in scripted passes.** The automatic mode
  took about as long as the manual route and credited the same copies. Asking for
  all evidence made each pass longer, by about 0.3 and 0.8 seconds on two small
  sets.
- **Potential space is not freed space.** These trials removed nothing.

## On this page

- Camera recordings: [selecting a sample](#selecting-a-small-sample),
  [private sample](#a-private-sample-on-macos),
  [working space](#sampled-working-space),
  [second sample](#preparing-a-second-camera-sample-for-gemma),
  [worksheet match](#matching-the-worksheet-to-the-benchmark) and
  [full folder](#full-folder-exact-comparison)
- Drives: [USB scan comparison](#usb-scan-comparison),
  [FAT32 results](#read-only-fat32-usb-results) and
  [whole-disk reads](#whole-disk-reads)
- Generated clips: [known answers](#known-answers-on-generated-clips) and
  [technical signals](#generated-signal-trial)
- Scripted reviews: [timed review](#timed-review-rehearsal),
  [previews on USB](#camera-previews-on-a-physical-usb-drive),
  [agent decisions](#browser-replay-of-agent-decisions),
  [offline replay](#offline-replay-on-disposable-camera-previews) and
  [eight pairs](#eight-pairs-on-usb)
- Later checks: [shared worker](#shared-worker-recheck)
- [What is still missing](#remaining-validation)

## Before you compare costs

For a new [private measurement](test-history.md#private-review-measurements),
check `complete` before comparing costs. If `incomplete_stages` lists
an interrupted comparison or a metadata downgrade, resolve it and repeat
the measurement. The benchmark reports catalog bytes per selected clip
and restricts the first picture to sources covered by visual analysis.
Scan-only measurements finish without requesting a picture.

## Selecting a small sample

The [private benchmark](test-history.md#private-review-measurements) and
accuracy evaluator exclude unselected paths from their temporary scans.
Matching every path against every literal exclusion made the setup cost
grow rapidly with the size of the source folder. [ADR 0001](../decisions/0001-local-catalog.md#sample-selection-in-large-folders)
describes the change.

On 22 December 2026 we compared the old and new inventory using fresh
catalogs on internal APFS, Apple M5 Max and Python 3.14.10. Each run
selected the same 16 nonempty masters by sorted midpoint and paired 16
LRFs. The figures are median process CPU seconds including argument
parsing and the inventory, excluding the initial selection scan and
fixture creation. No decoder or media reads were requested.

| Source | Runs per version | Before | After | Catalog for either version |
| --- | ---: | ---: | ---: | ---: |
| 216 camera recordings | 5 | 0.01738 s | 0.00694 s | 32 KiB |
| 5,000 generated entries with 5,000 LRFs | 3 | 5.53275 s | 0.09066 s | 24 KiB |

The generated entries were one-byte files in ten folders. Every third
master name contained literal brackets and a question mark. The test
measures path matching and file statistics only. The camera folder
and existing work files kept their original stamps. These figures
exclude decoding, physical USB traffic and creator review.

## A private sample on macOS

Two runs used the same 16 evenly spaced nonempty recordings in path order
on internal storage. Together they occupied 21,657,029,482 logical bytes.
The set included 15 HEVC and one H.264 master, all with paired LRFs.
The host was an Apple M5 Max running macOS 27.2.1, Python 3.14 and
FFmpeg 9.0.2. Each profile began with an empty catalog. Filesystem caches
remained enabled. Timings exclude the initial inventory for sample selection,
argument parsing, directory setup and before/after checks.

| Operation | First pass, wall / CPU seconds | Repeat, wall / CPU seconds | Catalog bytes per clip |
| --- | ---: | ---: | ---: |
| Inventory | 0.0202 / 0.0200 | 0.0146 / 0.0144 | 2,048 |
| Light, 16 probes | 0.4741 / 0.4576 | 0.0541 / 0.0526 | 4,608 |
| Deep, 16 probes | 0.4647 / 0.4492 | 0.0639 / 0.0611 | 4,608 |
| Three visual samples per LRF | 2.7812 / 2.7372 | 0.0395 / 0.0386 | 6,656 |
| Rank, 1,716 sampled frames | 19.7619 / 20.9547 | 0.0689 / 0.0680 | 26,624 |

These figures come from run two. Run one took 19.5808 wall and 20.7008 CPU
seconds for ranking. Both repeats decoded zero new frames. CPU includes
children. The second initial rank averaged 106% of one core and the single
largest process high-water mark across the trial was 151,781,376 bytes.
SQLite allocated 425,984 bytes for the final light catalog, including page
overhead. Each pass reported zero cached preview bytes. The first in-memory
JPEG from a checked LRF took 42.4 ms after analysis. Browser startup and
player buffering are separate costs.

All 16 sizes differed. Exact checks skipped payload reads and found zero
groups. No space was claimed or freed. Both runs produced two ranked items.
Neither run found a changed source stamp, an analysis error or an incomplete
pass. The controls charge complete file lengths per external pass. The
57,068,948,740 bytes charged to ranking include repeated charges. Physical
drive traffic was unavailable. The private set lacks independent labels.
Its results measure cost only.

For a separate 12-recording sample with checked LRFs, see
[the camera preview trials](accuracy.md#camera-preview-trials). They
include comparisons against originals and two disposable sets of
re-encodes with deliberately changed soundtracks.

## Sampled working space

Two further runs on the same Mac and 16 clips enabled
[`--sample-storage`](test-history.md#private-review-measurements). The largest
observed work footprint was **442,936 bytes**. SQLite journals accounted
for all observed temporary space. The largest journal was 62,072 bytes
on a warm light or deep scan. No pass retained preview data on disk.
The figures below are from the second instrumented run.

| Stage | Final catalog B | Peak journal B | Peak total B | Wall / CPU s |
| --- | ---: | ---: | ---: | ---: |
| First inventory | 32,768 | 8,720 | 33,296 | 0.0201 / 0.0200 |
| Repeat inventory | 32,768 | 16,928 | 49,696 | 0.0146 / 0.0145 |
| First light | 73,728 | 16,928 | 73,728 | 0.4611 / 0.4511 |
| Repeat light | 73,728 | 62,072 | 135,800 | 0.0513 / 0.0506 |
| First deep | 73,728 | 16,928 | 73,728 | 0.4579 / 0.4471 |
| Repeat deep | 73,728 | 62,072 | 135,800 | 0.0523 / 0.0513 |
| First visual | 106,496 | 16,928 | 115,232 | 2.8489 / 2.8280 |
| First ranking | 425,984 | 29,240 | 442,936 | 19.5339 / 20.8353 |
| Repeat ranking | 425,984 | 0 | 425,984 | 0.0737 / 0.0729 |

The first ranking stage sampled 1,716 frames and averaged 106.7% of
one core. Its monitoring thread used 0.1361 CPU seconds over 1,567
observations. The earlier instrumented run took 20.8676 CPU seconds
including 0.1373 for monitoring and peaked at 425,984 work bytes. SQLite
can grow the database and remove a journal between observations.
Each sum covers one directory pass, excluding the other profiles and
the initial selection catalog. Use the figures as observations of
logical lengths only. Short spikes, allocation overhead and physical
drive traffic require separate headroom.

Both runs decoded zero new frames on repeat ranking. The first checked
LRF JPEG took 42.7 and 43.8 ms. There were zero changed source stamps,
errors, incomplete stages or exact groups. No cleanup was requested.

## Preparing a second camera sample for Gemma

On 22 December 2026 we used a new local work directory on the same
Mac with 128 GiB and Python 3.14.10. The 16 paired HEVC MP4 recordings
were 3840×2160, totaled 22,575,430,719 bytes and ran for 1,614.8 seconds.
The [selection and model comparison](tagging.md#can-tags-find-the-source-clip)
used three JPEGs per LRF. This table covers preparation before inference.
The first inventory began with an empty catalog. The light scan extended
it. We repeated each stage immediately and left the OS cache enabled.

| Stage | First wall / CPU s | Repeat wall / CPU s | Catalog bytes per clip |
| --- | ---: | ---: | ---: |
| Inventory | 0.0226 / 0.0223 | 0.0165 / 0.0164 | 2,048 |
| Light scan | 0.4930 / 0.4792 | 0.0605 / 0.0598 | 6,144 |
| Analyze with sample caching | 3.3439 / 3.3281 | 0.0455 / 0.0458 | 7,936 |

The first decoded LRF preview took 51.9 ms. Analysis decoded 48 frames
on the first pass and zero on repeat. CPU includes completed children.
The larger of the process and child high-water marks was 43,122,688
bytes. A 10 ms monitor saw up to 598,150 bytes of work files, including
405,638 bytes of images. Temporary files peaked at 66,176 bytes during
the repeat light scan. Peaks from separate stages cannot be summed.
The 126,976-byte final catalog excludes the review database and images.

The first light scan charged 22,575,430,719 bytes and analysis charged
6,760,995,900. These are conservative budget charges. The direct byte
counter excludes FFmpeg reads. Physical device traffic was unavailable
on this internal-storage run. Input and existing work-directory file
stamps were unchanged. See the [controlled detection trial](accuracy.md#changed-endings-on-camera-previews)
for accuracy on disposable variants.

## Matching the worksheet to the benchmark

For [#31](https://github.com/kurok/pyvidsort/issues/31), prepare a
[private worksheet](accuracy.md#make-a-private-worksheet) with
`--prepare --limit 16` and use the same folder for
`python -m tools.benchmark_readonly "$root" --limit 16 --rank --sample-storage --device-reads`.
Keep the worksheet outside the source and check the sample before
labeling. If the report names a limit for the exact comparison, follow
its `retry` step before you use any duplicate count. A later addition or removal can shift the selected paths.

On the Mac described above, all six scans matched the worksheet's 16
paths and lengths, selected from 215 nonempty recordings. One empty
file was excluded. Only aggregate measurements are published.

| Stage | First wall / CPU seconds | Repeat wall / CPU seconds | First whole-disk read delta in bytes |
| --- | ---: | ---: | ---: |
| Inventory | 0.0363 / 0.0306 | 0.0189 / 0.0181 | 0 |
| Light | 0.5384 / 0.5055 | 0.0657 / 0.0631 | 171,331,584 |
| Deep | 0.5312 / 0.5117 | 0.0606 / 0.0598 | 0 |
| Visual analysis | 3.1868 / 3.1110 | 0.0433 / 0.0424 | 250,720,256 |
| Ranking | 20.8164 / 22.0745 | 0.0731 / 0.0729 | 2,569,195,520 |

All repeat disk deltas were zero. These counters cover the **internal**
disk, including other processes, and can reflect filesystem caching.
All 16 LRFs were used. Ranking sampled 1,716 frames on the first pass
and zero on repeat. The catalog reached 425,984 bytes (26,624 per clip).
Peak observed journal space was 62,072 bytes, preview cache size was
zero and peak process RSS reached 155,648,000 bytes. The first LRF JPEG
took 53.9 ms after ranking. All measured stages completed without errors.
Source names and file stamps matched. Two items were ranked and zero
exact groups were found. No deletion or space recovery was attempted.
The blank worksheet supplies no independent accuracy or human timing
evidence.

## Full-folder exact comparison

The same Mac also ran three fresh catalogs over all 216 MP4 entries
on internal storage. Each profile ran twice with the filesystem cache
enabled. An independent directory walk compared every relative path and
length against each inventory. The 215 nonempty files totaled
250,318,684,861 bytes. All 215 lengths were different. This rules out
identical bytes across all 23,005 nonempty pairs without opening the
recordings for comparison. Similar pictures are still possible.

| Profile | First wall / CPU s | Repeat wall / CPU s | Catalog bytes first / repeat | First whole-disk read delta |
| --- | ---: | ---: | ---: | ---: |
| Inventory | 0.0079 / 0.0077 | 0.0091 / 0.0086 | 143,360 / 155,648 | 0 B |
| Light | 7.0343 / 6.6158 | 0.0497 / 0.0485 | 741,376 / 753,664 | 2,446,942,208 B |
| Deep | 6.7980 / 6.6256 | 0.0546 / 0.0533 | 741,376 / 753,664 | 33,726,464 B |

All scans found 211 LRF companions. Inventory protected 83 entries
with companions and one empty file. Light and deep each attempted
215 probes, collected metadata for 214 and protected one additional
failed recording. Both repeat passes reused all 215 results, including
that failure. The first light pass ran before deep. Cached pages and
other processes affect the device counter, so these numbers cannot
rank the profiles by physical reads. Repeat inventory recorded 4,096
disk bytes. Both other repeats recorded zero.

For a reproduction, use an empty work directory per profile. Run
`scan` recursively with `--details --profile inventory`, then
`duplicates --exact --max-bytes 0` on the same named volume. Repeat both
commands and do the same with the light and deep profiles. Check the
complete roster independently before interpreting a no-read result.
If two eligible files share a length the zero-byte budget can stop
verification. An incomplete job is inconclusive.

The six exact checks completed. The scanner considered 132 eligible
entries (8,646 pairs) after inventory and 131 (8,515 pairs) after
probing. The other entries remained excluded. Each exact pass used
0.0005–0.0008 CPU seconds and zero media bytes. There were zero groups,
false matches, missed pairs or savings. With no true pairs, recall is
undefined. The [positive controls](accuracy.md#re-encodes-and-changed-sound)
exercise byte verification separately.

Across the six scans and six exact passes, peak process RSS was
57,573,376 bytes. Peak temporary space observed at 10 ms intervals
was 698,192 bytes. No frames were decoded or previews cached.
The final light catalog used about 3,489 bytes per entry. All source
and original working-directory file stamps matched after each stage.
The test created separate disposable catalogs. No human decisions,
USB results or cleanup operations are implied.

## Shared worker recheck

After [ADR 0026](../decisions/0026-shared-worker.md), the same monitored
16-clip sample used all 16 LRFs. Compare with the second instrumented
run above. Inventory took 0.0205 wall and 0.0204 CPU seconds on the
first pass, then 0.0143 seconds each on repeat. First light and deep
scans used 0.4687 and 0.4613 CPU seconds. Inventory decoded no frames.

| Ranking | Wall s | CPU s | Frames | Final catalog B |
| --- | ---: | ---: | ---: | ---: |
| First | 19.5503 | 20.8792 | 1,716 | 425,984 |
| Repeat | 0.0695 | 0.0691 | 0 | 425,984 |

The largest process peak was 152,666,112 bytes. Work files peaked at
425,984 observed bytes, SQLite journals at 62,072 bytes and cached
previews at zero. The first LRF JPEG took 43.4 ms. No source stamps
changed and there were no errors. Command metrics begin after admission.
The small differences in CPU between trials are within ordinary run
variation. This trial measures an uncontended job. Separate
[process tests](../../tests/test_workers.py) verify exclusion under load.

## USB scan comparison

For [#7](https://github.com/kurok/pyvidsort/issues/7), choose a dedicated
folder on a physical USB device. Keep the local temporary directory on
another disk and stop unrelated transfers. From the checkout run

```sh
python -m tools.benchmark_readonly "$usb_folder" --usb-trial --sample-storage
```

This mode requires whole-disk counters and stops before enumeration
unless the source is identified as USB. It runs inventory, light and
deep scans on the same sample, each with a fresh catalog and a repeat.
It stops before duplicate checks, analysis or playback. The first scan
uses a fresh catalog but the OS may already have cached data.

Check `usb_trial.metadata_clips` and `without_metadata` against the
selected count. The four metadata passes must cover the same nonempty
set without errors or warnings. A missing tool, failed counter or change
in coverage stops the trial without printing partial results. See the
[measurement limits](#whole-disk-reads) before interpreting reads.

The development Mac's internal disk was refused before inventory.
With a synthetic USB counter and a generated MP4, both inventory passes
used zero probes. Light and deep each probed once and reused the result
on repeat. The physical trial below had different timestamp behavior.

## Read-only FAT32 USB results

We ran the six scan stages on a MacBook Pro (Mac17,6, Apple M5 Max)
with macOS 27.2.1, Python 3.14.10 and FFmpeg 9.0.2. The Silicon Power
32 GB flash drive was mounted read-only over USB. The source held
[16 generated originals and 16 paired LRFs](test-history.md#repeat-the-usb-workload)
in two subfolders. Originals totaled 30,534,362 bytes.

| Profile | Pass | Wall seconds | CPU seconds | Probes | USB bytes read | Catalog bytes |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| Inventory | First | 0.0026 | 0.0017 | 0 | 0 | 24,576 |
| Inventory | Repeat | 0.0023 | 0.0016 | 0 | 0 | 24,576 |
| Light | First | 0.4880 | 0.4109 | 16 | 9,764,864 | 36,864 |
| Light | Repeat | 0.3885 | 0.3799 | 16 | 0 | 36,864 |
| Deep | First | 0.3706 | 0.3625 | 16 | 0 | 36,864 |
| Deep | Repeat | 0.3724 | 0.3644 | 16 | 0 | 36,864 |

Every scan completed without errors, warnings, frame samples or cached
previews. Both inventory passes charged and read zero media bytes. Two
additional inventory passes completed with checked payload opens, tool
lookup, subprocesses and sockets blocked. The inventory path did no
full-file hashing, frame extraction or model work. Independent checksum
verification ran separately.

All four probing passes returned metadata for the same 16 files.
Pyvidsort rechecks coarse timestamps, so the repeat passes reused zero
probes. Each metadata pass charged the full original sizes to its budget.
First means a fresh catalog. The initial directory listing and scout scan
had already run and the filesystem cache stayed enabled. Light ran before
deep. The zero deltas and elapsed times cannot establish a sustained
transfer rate or a general speed advantage for deep. Collecting 13
whole-disk samples took another 0.359569 seconds elapsed and 0.281038
CPU seconds outside the measured stages.

### Separate LRF and duplicate check

The same read-only folder was also measured with `--rank`. Exact
comparison read 31,582,938 bytes directly in 0.1158 seconds elapsed
and 0.0072 CPU seconds. The disk counter advanced 20,774,912 bytes.
Eight exact pairs represented **15,267,181 bytes of logical potential**.
The trial removed no media and reclaimed zero bytes.

| Stage | Wall seconds | CPU seconds | New frames | Reused clips | Catalog bytes |
| --- | ---: | ---: | ---: | ---: | ---: |
| Analysis | 1.5022 | 1.4433 | 48 | 0 | 49,152 |
| Repeat analysis | 0.0403 | 0.0399 | 0 | 16 | 49,152 |
| Ranking | 1.2511 | 1.3067 | 120 | 0 | 126,976 |
| Repeat ranking | 0.0693 | 0.0690 | 0 | 16 | 126,976 |

All 16 picture sources were LRFs. The first JPEG took 23.4 ms. No
preview cache remained, and both runs reported zero source stamp
changes. The generated pairs exercise resource use and exact matching.
They provide no independent evidence of creative value.

## Whole-disk reads

Two [instrumented trials](test-history.md#whole-disk-read-measurements)
used the same 16 recordings and the internal SSD of the Mac above. Both
used fresh catalogs, `--rank --sample-storage --device-reads` and all
16 LRFs. The OS cache remained enabled. These figures describe activity
on the entire backing disk during each stage. Other processes, filesystem
metadata, the local work directory and read-ahead can contribute.

| Stage | First trial wall / CPU s | First trial disk bytes | Second trial disk bytes | First trial catalog bytes |
| --- | ---: | ---: | ---: | ---: |
| Inventory | 0.0201 / 0.0200 | 0 | 0 | 32,768 |
| Light | 0.4913 / 0.4590 | 171,151,360 | 0 | 73,728 |
| Deep | 0.4640 / 0.4484 | 0 | 0 | 73,728 |
| Exact | 0.0002 / 0.0002 | 0 | 0 | 73,728 |
| Visual | 2.8759 / 2.8100 | 256,929,792 | 0 | 106,496 |
| Ranking | 19.6446 / 20.8958 | 2,547,056,640 | 0 | 425,984 |
| First JPEG from LRF | 0.0435 / 0.0438 | 0 | 0 | 425,984 |

Ranking used 20.8961 CPU seconds in the second trial and sampled 1,716
frames again. The zero disk delta is compatible with cached reads.
Both trials charged 57,068,948,740 bytes for ranking. This figure counts
repeated passes over the same files at full length. Repeating ranking
with the catalog populated needed 0.0677 and 0.0693 CPU seconds and
decoded zero frames. All same-catalog repeats recorded zero disk bytes.
Run order matters. The deep scan followed both light scans, so the first
table gives no basis to claim that deep scans require fewer reads.

The first trial used a maximum observed 425,984 bytes of work files
and a largest process high-water mark of 153,223,168 bytes. Cached
preview storage was zero. Collecting 25 disk readings took an additional
0.6678 wall and 0.4816 CPU seconds in trial one, then 0.6657 and 0.4784
in trial two. One intervening attempt stopped on a busy media slot and
produced no report. Both completed runs returned two ranked items,
zero exact groups, zero changed source stamps and zero reclaimed bytes.

A separate `--scans-only` run with the same files used 0.0197 / 0.0147
CPU seconds for first / repeat inventory. Light used 0.4541 / 0.0517
and deep used 0.4587 / 0.0516. Each probing profile reused all 16 results.
Inventory required zero probes, frames and charged bytes. This shorter
trial stopped after six scans. See the [physical USB run](#read-only-fat32-usb-results)
for a separate generated workload and the
[physical disconnect test](macos-validation.md#physical-usb-disconnect-during-inventory)
for offline retention after a cable pull.

## Known answers on generated clips

Run `python -m tools.benchmark_walkthrough` with the quality extra and
FFmpeg. This builds eight short videos and two disposable LRFs. It checks
the privacy of the aggregate output, then starts a fresh catalog and
exercises a complete review without file operations.

1. The exact group contained only the original and its renamed copy.
   Scan through scripted rejection and Keep took 0.2224 s for the 195,710
   byte logical goal. Free space claimed was zero.
2. A version with an alternate audio track was protected. Six test patterns
   drew technical flags. The intentionally black clip with a tone was
   correctly flagged for exposure and had a valuable two-second range.
   Treating that flag as a deletion decision would lose the sound.
3. The generated folder was renamed offline. A keyword query returned the
   range at 2 s. Reconnecting, checking identity and decoding at that
   timestamp took 24.2 ms. No protected file was lost, no false exact
   match occurred and all eight masters and both LRFs retained their bytes
   and modification times.

The [labeled visual trial](test-history.md#labeled-visual-and-storage-review)
measures near matches separately. The [native recovery trials](macos-validation.md)
measure actual free space after restore and purge. Use only disposable copies
for that workflow.

## Generated signal trial

This [second test set](test-history.md#independent-generated-signals)
checks 16 generated clips with known transformations. Four have silent
192 × 108 LRFs. The first pass used these and 12 masters. The second
read all 16 masters. The clip names below are generated labels. Thresholds
were unchanged throughout the comparison.

**Exact copies.** One copied file matched its master. There were zero
incorrect or missed exact pairs. Comparing all four versions yields
six pairs. Removing the exact pair leaves five expected visual pairs
among the original, its copy, a re-encode and a stereo dub.

**Original visual matches.** Both modes made 55 comparisons across 11 eligible
clips. Both recovered all five expected visual pairs and added one
false positive, for 83.3% precision and 100% recall. The two takes
called `upper` and `lower` move the subject through different parts
of the same background. Both still reached the main list. Five clips
were inconclusive because of flat or repeated frames. These were
`covered`, `white`, `freeze`, `tripod` and `late`. All soundtracks
remained unverified by visual matching.

**Follow-up.** [Comparing where edges change](accuracy.md#similar-backgrounds)
moved `upper` and `lower` to weak resemblances. All five expected pairs
stayed in the main list with both sources and both seek methods.

**Technical signals.** A clip contributes at most once per signal across
its three sampled windows. A label records an intended physical condition,
including intentional darkness and tripod stillness. Other detections
count as extra flags against the generator recipe. Check optics and
creative intent on the original before deciding.

| Signal | Labeled clips | Missed in either mode | Extra with LRFs enabled | Extra on masters |
| --- | ---: | ---: | ---: | ---: |
| Underexposure | 3 | 0 | 0 | 0 |
| Overexposure | 1 | 0 | 0 | 0 |
| Near blank | 3 | 0 | 0 | 0 |
| Low contrast or detail | 3 | 0 | 1 | 1 |
| Possible blur | 1 | 0 | 5 | 3 |
| Possible shake | 1 | 0 | 0 | 0 |
| Static or frozen | 5 | 0 | 0 | 0 |

The night shot drew the extra contrast flag. Both modes flagged blur
on the moving camera, smooth pan and lower-resolution re-encode. LRF
analysis added blur on `upper` and `late`. Only `smear` had intentionally
blurred pixels. For the separate editorial question, six clips had a
deliberate fault. Treating any warning as a call for intervention found
all six but would also flag five other clips in automatic mode and four
with masters. That includes the desired night and tripod shots.

**Timestamps and sound.** The late-start clip's worst window began at
1.083 s. Its subject appears at 3 s and remains until 8 s. The covered
lens example has useful sound throughout. The only ranked interval was
4.0–7.5 s on `freeze`. It had 3.5 s of sound and was marked for listening.
Quiet-range and version estimates were both zero. All 20 generated files
retained their bytes and modification times.

| macOS pass | Wall s | CPU s | Decoded frames |
| --- | ---: | ---: | ---: |
| Visual with LRFs enabled | 1.3077 | 1.2895 | 53 |
| Visual on masters | 1.2402 | 1.2241 | 53 |
| Quality with LRFs enabled | 1.4483 | 1.4725 | 384 |
| Quality on masters | 1.3752 | 1.4037 | 384 |
| Combined ranking | 0.8045 | 0.8283 | 256 |

These are the second macOS run's stage measurements, excluding generation.
The catalog ended at 172,032 bytes. The previews added probe overhead
on these small 384 × 216 or smaller masters. The results provide no
speed estimate for 4K camera footage. Conditions are artificial and
sample sizes are small. The AMD64 Docker trial reproduced the match counts,
per-signal errors, listening interval and unchanged source checks. The
worst jitter window shifted from 1.083 s to 6.417 s in automatic mode.
Keep the original for inspection and treat
visual matches and blur warnings as review prompts only.

## Timed review rehearsal

Two scripted passes through the [timed player](../development/creator-trial.md#use-the-timed-player)
used six disposable MP4 copies of four distinct DJI camera previews on
a MacBook Pro with M5 Max, macOS 27.2.1, Python 3.14.10 and Chrome.
The two three-clip sets totaled 120,503,115 bytes. Each had one exact
pair and a separate protected interval at 1–3 seconds. The 18,000,000-byte
goal allowed a 180,000-byte difference between eligible workloads
and a 100 ms duration difference between corresponding durations.

| Scripted pass | Elapsed seconds | CPU seconds | Process high-water bytes | Credited logical bytes |
| --- | ---: | ---: | ---: | ---: |
| Manual controls | 0.7944 | 0.0610 | 56,377,344 | 20,744,806 |
| Assisted controls | 0.7287 | 0.0921 | 56,983,552 | 20,635,462 |

The preflight comparisons read 83,022,680 bytes directly and used
0.0067 CPU seconds outside the review timers. Both passes retained
the preferred original and rescued the initially rejected unique clip
by protecting it and marking 0.5–3.5 seconds. Neither missed a labeled
range. The second rehearsal reproduced the byte totals. All six copy
hashes and the original folder's file stamps stayed unchanged. There
was no USB measurement or actual cleanup in this rehearsal.

Each temporary catalog contained both light scans and occupied 32,768
bytes. The largest observed total for the active work folder was 86,016
bytes including other databases. The 10 ms monitor observed no cached
frames or temporary files. Short peaks can fall between samples.
CPU includes Python, storage sampling and completed child processes.
Memory is the higher of the process and completed-child high-water
marks so far. These figures exclude the running browser and its driver.
Elapsed time includes queue generation, media requests, interaction
and observer latency. USB counter samples, setup and final scoring
are outside that timer. The report withholds human time savings and
cost differences for scripted passes.

### Independent labeling rehearsal

On the same Mac, we used eight read-only APFS clones of six DJI
previews on internal storage. Each set had one exact pair and two
other recordings. The largest matched duration difference was 85.334 ms.
The 18,000,000-byte goal allowed a 180,000-byte difference in eligible
copies and 100 ms per paired duration.

The [organizer](../development/creator-trial.md#label-both-sets-in-the-browser) ran
in a scripted browser session. It took 3.2942 seconds wall time and
0.5640 observer CPU seconds including preparation. The worksheet stayed
in memory. Both timed passes checked the recorded clip versions.

| Scripted pass in execution order | First frame seconds | Observer CPU seconds | Catalog bytes | Logical bytes credited |
| --- | ---: | ---: | ---: | ---: |
| Assisted with all evidence | 1.1324 | 1.2409 | 32,768 | 20,635,462 |
| Manual | 0.0519 | 0.0694 | 32,768 | 20,744,806 |

The assisted queue offered one exact copy and no additional visual or
technical cues. Both passes loaded all four clips. All eight hashes
matched afterward. Browser costs are excluded. No storage was reclaimed
and no human judgments or timing differences were recorded.

### First frame and USB reads

With [first-frame timing](../development/creator-trial.md#use-the-timed-player) enabled,
the same six local camera copies reached the main player's first frame in
0.2124 seconds for the manual controls and 0.0548 seconds for the assisted
controls. The observer used 0.0426 and 0.0884 CPU seconds respectively.
Both runs credited the same logical bytes as above. All six hashes and
the original folder's file stamps stayed unchanged.

For the USB run we used the same Mac and the [FAT32 drive](#read-only-fat32-usb-results).
The read-only drive held six generated H.264/AAC clips totaling
9,726,940 bytes. From the [repeatable sample](test-history.md#repeat-the-usb-workload),
copy masters 00, 00, 01 into the manual folder and 04, 04, 05 into
the assisted folder as `a.mp4`, `b.mp4` and `c.mp4`. Each set has a
six-second exact pair and a separate seven-second clip. Protect the
first copy and seconds 1–3 of the third clip. Use a 1,500,000-byte
target and a 4,096-byte tolerance for differences in eligible bytes.

| Scripted pass in execution order | First frame seconds | Observer CPU seconds | Whole-disk bytes read | Logical bytes credited |
| --- | ---: | ---: | ---: | ---: |
| First run, manual | 0.1767 | 0.0398 | 1,130,496 | 1,555,694 |
| First run, assisted | 0.0244 | 0.0485 | 1,179,648 | 1,555,106 |
| Repeat, assisted | 0.0231 | 0.0543 | 0 | 1,555,106 |
| Repeat, manual | 0.0186 | 0.0398 | 0 | 1,555,694 |

Before the first two passes, light scans and comparison read another
7,418,880 bytes. Both folders shared one device, counted once.
Including preparation brings the total to 9,729,024 bytes. The repeat
used fresh catalogs and recorded zero additional disk reads, consistent
with caching. Zero reads at the device can coexist with video playback.
Each catalog occupied 24,576 bytes. The largest observed work folder
was 77,824 bytes. The observer high-water mark reached 56,492,032 bytes,
excluding the browser and its driver.

Each pass retained the labeled interval and verified the target.
All test files matched their hashes. No footage was deleted and no
human speed or accuracy comparison is implied. Playback order, cache
state and unrelated activity on the device can affect these results.

### Matched playback in both orders

On 22 December 2026 we replayed the [matched review](../development/creator-trial.md#check-both-sets-before-timing)
on the M5 Max with Chrome and internal storage. Eight disposable preview
copies represented six camera recordings. Each set had four clips, one
exact pair and two scripted moments. Both sets passed the existing
180,000-byte and 100 ms tolerances. The largest duration difference was
85.334 ms. The two sets shared no exact group.

We started the four pairs with manual, assisted, assisted and manual
controls respectively. The manual arm used sets A, B, A and B in that
order. Start a new trial directory for each pair.
Use all queue evidence, play each clip until the picture advances, mark
the scripted intervals and reject only the redundant exact copy. Finish
at the 18,000,000-byte goal. The table reports medians across four runs
per mode, including the assisted queue preparation in its timer.

| Controls | First frame, s | Script to verified goal, s | Observer CPU, s | Peak work files, bytes |
| --- | ---: | ---: | ---: | ---: |
| Manual | 0.053 | 0.904 | 0.074 | 86,016 |
| Assisted | 0.920 | 1.813 | 1.059 | 90,632 |

Every pass credited one exact copy, either 20,635,462 or 20,744,806
logical bytes depending on the set. The same copies recur across runs.
All four displayed exact suggestions matched the scripted keeper. No
version or technical suggestions appeared. Both scripted moments were
fully marked on every pass. No protected rejection received credit.
There was no cleanup. All eight copy hashes and file stamps were stable.

The shared exact check directly read 83,022,680 bytes per comparison
outside both timers. The catalog occupied 32,768 bytes. The 10 ms
monitor saw no preview cache. Observer CPU excludes Chrome. Physical USB
traffic and reclaimed space were unmeasured here. See the separate
[generated USB run](#first-frame-and-usb-reads) for device counters.

Preparing the queue cost about a second on these small sets and earned
the same logical credit as the scripted manual route. Keep deeper analysis
optional. A script already knows which copy to reject. A creator still
needs to judge the footage, identify unique moments and report rescues.
These timings cannot establish a time saving for that person.

## Camera previews on a physical USB drive

On 22 December 2026 we repeated the [prepared folder rehearsal](../development/creator-trial.md#rehearse-on-two-prepared-folders)
on a 32 GB FAT32 flash drive. We used an Apple M5 Max, macOS 27.2.1,
Python 3.14.10, FFmpeg 9.0.2 and headless Chrome. The eight files were
disposable MP4 copies of six distinct DJI previews with 1280 × 720
H.264 video and AAC audio, totaling 172,894,536 bytes. Each set held
one exact pair and two distinct recordings. These were preview-sized
files served directly to the player. The trial did not stream 4K masters.

### Reproduce the comparison

Prepare two folders on USB and keep work files on internal storage.
Use the following command from a checkout with the [browser dependencies](../development/testing.md#local-browser-review).
Set the goal and tolerances for your sample before comparing results.

```sh
python -m tools.rehearse_review "$set_a" "$set_b" \
  --goal-bytes 18000000 --max-byte-difference 180000 \
  --max-duration-difference-ms 100 --first manual --evidence auto --usb-reads \
  --seconds 90
```

Cross the two folder assignments with both starting orders and evidence
settings. Each invocation opens fresh catalogs. In the table, A means
the first folder supplied to the command is set A. Swap the arguments
for B. The second folder always takes the assisted role.

| Run | Manual set | First pass | Evidence | Whole-disk bytes read during preparation and playback |
| ---: | --- | --- | --- | ---: |
| 1 | A | Manual | Auto | 169,822,720 |
| 2 | B | Assisted | All | 6,488,064 |
| 3 | A | Manual | All | 0 |
| 4 | B | Assisted | Auto | 0 |
| 5 | A | Assisted | All | 65,536 |
| 6 | B | Manual | Auto | 20,480 |
| 7 | A | Assisted | Auto | 32,768 |
| 8 | B | Manual | All | 16,384 |

### Preparation and playback costs

Median shared preparation took 0.335 s elapsed and 0.321 CPU seconds.
The comparison alone used a median 0.0059 CPU seconds and directly
read 83,022,680 file bytes each time. Use `preflight_totals` to include
both light scans and validation. The comparison is already included.
The first run recorded 97,968,640 USB bytes during preparation,
30,752,768 during manual playback and 41,101,312 during assisted playback.

The table reports medians per pass. The assisted timer includes building
the queue. CPU covers the observer and completed child processes.
Chrome and its driver run separately. The first frame measures submission
to the browser compositor.

| Scripted controls | Passes | First frame s | Elapsed s | CPU s | Largest observed work folder, bytes |
| --- | ---: | ---: | ---: | ---: | ---: |
| Manual | 8 | 0.104 | 0.925 | 0.068 | 86,016 |
| Assisted, auto | 4 | 0.120 | 0.979 | 0.100 | 86,016 |
| Assisted, all | 4 | 1.019 | 1.795 | 1.042 | 94,736 |

Each copied catalog held all eight entries in 32,768 bytes, or 4,096
bytes per clip including SQLite overhead. The 10 ms sampler observed
up to 8,720 temporary journal bytes and zero preview cache bytes. Short
peaks can be missed. The largest process high-water mark reported
during the passes was 92,979,200 bytes. It excludes the browser and
does not sum concurrent processes.

The eight pairs recorded **176,445,952 whole-disk bytes read** in
the measured intervals. File preparation, checksum verification and
removal of the test copies are outside those intervals. The OS cache
stayed enabled across runs. Background reads can contribute. The
first run bore most of the physical reads, so these counters cannot
rank the two modes by USB traffic.

### What the duplicate credit means

All 16 passes played every clip and covered both control intervals.
Each set contributed one eligible copy, 20,744,806 or 20,635,462
bytes. Counting each once gives **41,380,268 logical bytes** across
the two sets. Each assisted pass presented one exact suggestion and
no additional version or technical suggestions. Keep `auto` as the
default. On these sets the broader check used about ten times the
observer CPU for the same exact-copy credit. Request `all` to inspect
other warnings or versions.

No source was trimmed or deleted. All eight USB copies matched the
expected hashes before removal of the disposable test folder, including
its macOS AppleDouble metadata. The local copies retained their original
hashes and stamps. The script left suggestions unrated. Only a creator
can assess the value of the retained moments and the time spent reviewing
them. Repeated runs grant no extra storage credit or cleanup permission.

## Browser replay of agent decisions

On 22 December 2026, Chrome on the same M5 Max replayed decisions on
internal storage using the eight staged preview copies from the USB
trial. Four independent agent reviewers made [editorial choices](../development/creator-trial.md#simulated-editorial-choices)
from still contact sheets, one per set and mode. Four paired runs crossed both assignments
of sets to modes with both starting orders. Each set ran twice in each
mode, reusing the fixed choices and starting each pair with fresh light
scans. Those eight browser passes measured playback and controls.

The study used the scripted mode of `tools.observe_review.trial` with a
private Playwright callback and the equivalent of `--evidence all`.
Chrome played the reviewer-selected four-second interval on each
distinct unpaired clip and at least 0.4 seconds on each exact-group member. The assisted
passes rated suggestions using the agent choices. Full analysis found
the same exact groups as the USB trial and offered no other suggestions.

| Mode | Passes | Median replay wall s | Median CPU s | Median first frame s | Largest process high-water mark, bytes | Largest sampled work folder, bytes |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Manual | 4 | 9.8284 | 0.22535 | 0.0595 | 94,486,528 | 86,016 |
| Assisted, all | 4 | 10.8441 | 1.29365 | 1.0334 | 94,453,760 | 94,736 |

Replay wall time includes playback, submitted decisions and assisted
queue construction. CPU covers the observer and completed child
processes and excludes Chrome and its driver. The storage sampler alone
used a median of 0.143 CPU seconds in manual passes and 0.153 in
assisted passes, included in the totals above. First frame measures
submission to the compositor. The high-water mark is the largest
reported for a single measured process. It excludes Chrome and the
driver, and concurrent process memory was outside the measurement.

Across the four pairs, shared preparation had median wall time of
0.4090 s and median CPU time of 0.39395 s, including both light scans
and matched-set validation. Each copied catalog held eight entries in
32,768 bytes. The 10 ms storage sampler saw up to 8,720 temporary
journal bytes in the assisted pass and zero preview cache bytes in
either mode. Short storage peaks may have escaped sampling. The
workload ran on internal storage, so the report has no USB counters.

Each mode had the same **41,380,268 logical bytes** of duplicate credit
across the two sets, counting each eligible copy once. Physical
reclamation was zero. The contact-sheet choices took 8.24–9.37 s in the
manual mode and 9.56–10.64 s in the assisted mode across the two sets.
The browser timings began after those decisions were already fixed.
Human `seconds_to_goal` and time savings remain unset.

This small simulation measured playback under prescribed intervals
with two exact pairs and no non-exact suggestions. Creator timing,
creator judgment of retained moments and USB reads during creator
review were not measured. The default stays automatic based on the
[physical USB comparison](#preparation-and-playback-costs) of the
two analysis settings.

## Offline replay on disposable camera previews

A separate trial used two private 1280 × 720 H.264/AAC camera previews.
One supplied the base recording, a renamed exact copy and a version with
replacement audio. A short excerpt from the second contained a dark
opening followed by a brighter scene. These four disposable files totaled
41,483,044 bytes. Each run used an empty catalog and scripted decisions.
The original catalog and the camera files received no marks or edits.

| Check | Result in each run |
| --- | --- |
| Exact copies | The renamed copy was the only match. Zero misses and zero false exact matches. |
| Visual versions | Both expected pairs with the alternate soundtrack were found. Excluding the exact pair, precision and recall were both 2/2. No weak or unexpected pairs. |
| Audio | The comparison flagged a possible soundtrack conflict. Independent packet hashes confirmed identical video and different audio. The script protected this version. |
| Exposure | Two spot checks agreed with brightness measurements. One dark sample triggered an underexposure warning and one bright sample did not. Blur and detail warnings remain unjudged. |
| Saved range | The script kept the recording with a dark opening and tagged a later four-second range. A fresh Chrome tab found the tag offline with zero media requests. After reconnect, Chrome sought to the later range and presented a frame inside it. |

The script kept the base and rejected the renamed copy in a disposable
review database. That met an 8,829,519-byte logical target. **Zero bytes
were reclaimed.** The table repeats the same four examples on the Mac
described above. The folder test temporarily renamed the directory.
The disk image tests unmounted and remounted the same virtual filesystem.

| Storage | Through scripted target, wall / CPU s | Full review, wall / CPU s | Offline search ms | Seek ready ms |
| --- | ---: | ---: | ---: | ---: |
| Local folder | 0.154 / 0.149 | 1.326 / 1.354 | 60.4 | 238.3 |
| exFAT image | 0.154 / 0.148 | 1.314 / 1.341 | 60.2 | 82.9 |
| APFS image | 0.154 / 0.149 | 1.338 / 1.368 | 53.3 | 84.0 |

Target timing starts at the light scan and includes verification, queue
creation, both marks and readback. Full review includes that work, visual
matching, overlap and audio checks, segment scoring, holds and tagging.
CPU includes completed child processes. Preparation, integrity checks and
browser work are separate. Browser timings start at search submission and
exclude startup and mounting. Seek readiness requires the player to finish
seeking with a frame available. A subsequent video frame callback verified
playback inside the range.

The catalog and review database were 40,960 and 53,248 bytes respectively.
Hashes and modification times stayed unchanged for the four files and
all four AppleDouble companions on exFAT. Original file identities, sizes
and modification times also stayed unchanged. These controlled examples
cannot establish accuracy across a library, human review speed or behavior
after physical device loss. The tested exFAT driver remains
[review only](macos-validation.md). No camera media is needed for the
[generated reproduction](test-history.md#offline-replay-in-a-browser).

## Eight pairs on USB

On 23 December 2026 we ran the [eight-pair command](../development/creator-trial.md#compare-both-assignments-and-orders)
with `--seconds 90 --usb-reads` on the M5 Max in Chrome using the
[six generated H.264/AAC clips](#first-frame-and-usb-reads) on FAT32.
Each pass reached the 1,500,000-byte goal. Values below are medians
per scripted pass. The observer includes waited child CPU and excludes
the separately launched browser.

| Playback | Passes | First frame, s | Scripted pass, s | CPU, s |
| --- | ---: | ---: | ---: | ---: |
| Manual controls | 8 | 0.01260 | 0.57845 | 0.0327 |
| Assisted, auto | 4 | 0.01985 | 0.55845 | 0.0502 |
| Assisted, all evidence | 4 | 0.35885 | 0.89330 | 0.3884 |

Preparation across the eight pairs took 2.0973 s and 1.9773 CPU s.
It accounted for 7,418,880 of 9,729,024 whole-device read bytes.
Cache reuse and unrelated traffic limit comparisons between passes.
The catalog used 4,096 bytes per clip across six clips. Sampled work
files peaked at 77,824 bytes with no cache or temporary bytes observed.
The series process high-water mark was 96,468,992 bytes. It carries
over between passes.

Sets A and B credited 1,555,694 and 1,555,106 logical bytes respectively.
That gives 3,110,800 bytes of potential exact-copy savings across the
two sets. Replaying the same clips adds no extra space. No files were
deleted. Source stamps matched and the script did not rate suggestions.

Separately, we used six disposable camera LRF copies totaling 95,182,014
bytes. We rotated the target through all six in the [guided lookup](../development/creator-trial.md#try-an-offline-lookup-by-itself)
and simulated disconnection by renaming the temporary folder. All six
scripted selections replayed inside the intended ranges through the
[library reconnect action](../guide/library.md#reconnect-a-selected-clip). There
were zero offline media requests and the original file stamps matched.

## Remaining validation

The scripted decision time excludes human review. Use the
[private creator protocol](../development/creator-trial.md) for an independent trial. First,
label equal-sized sets for manual scrubbing and assisted review before the
first scan. Counterbalance the order. Record time to the same reviewed byte
goal, rescued ranges, missed unique moments and technical false alarms
per labeled flag. For a local sample, use the
[accuracy worksheet editor](accuracy.md#label-clips-in-the-browser) before
running the detectors. Repeat offline search and seek without revealing the
answer in the query. Keep the answers private. USB traffic during a
creator review, power loss, a human comparison and model accuracy
still need direct measurements.
