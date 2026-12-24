# pyvidsort

[![CI](https://github.com/kurok/pyvidsort/actions/workflows/ci.yml/badge.svg)](https://github.com/kurok/pyvidsort/actions/workflows/ci.yml)

**Find duplicates and review raw footage before you free up space.**
Scan local or USB drives with Python, compare clips in your browser
and search approved keywords even when the drive is disconnected.
The catalog stays on your computer.

[![Nine slides: scan a drive, find exact copies, compare similar takes, mark what to keep, search with the drive unplugged, undo a cleanup, delete in a separate step, install.](docs/assets/tour.gif)](docs/tour.md)

The same slides as [still pictures with commands](docs/tour.md).

[Quick start](#quick-start) · [Try it on copies](#try-your-own-footage) ·
[Walkthrough](docs/results/walkthrough.md) · [Roadmap](docs/development/roadmap.md) ·
[Get help](.github/SUPPORT.md) · [Contribute](CONTRIBUTING.md) · [Security](.github/SECURITY.md) ·
[Apache-2.0 license](LICENSE)

| What you want to do | Start here |
| --- | --- |
| Scan, sort and preview cleanup in one browser tab | [Drive workspace](#open-the-drive-workspace) |
| Find exact copies without decoding video | [Scan a USB drive](#scan-a-usb-drive) |
| Compare short edits and check for unique endings | [Visual comparison with DJI previews](#dji-previews-and-visual-comparison) |
| Decide which segments are worth keeping | [Review the ranked queue](#review-the-ranked-queue-in-a-browser) |
| Find a shot while the drive is away | [Local library](docs/guide/library.md) and [optional Gemma tagging](docs/guide/local-tags.md) |

**Development status** · Python 3.9+ on macOS and Linux. Scanning is
read-only. Applying cleanup is experimental and requires explicit permission
at launch. Start with disposable copies and keep a backup.

## Quick start

Clone the repository and install the CLI in a virtual environment.
You can also run `python3 -m pyvidsort` from the checkout.

```sh
git clone https://github.com/kurok/pyvidsort.git
cd pyvidsort
python3 -m venv .venv
source .venv/bin/activate
python -m pip install .
pyvidsort doctor --redact
```

For a first scan, [point pyvidsort at a few copies](#try-your-own-footage).
Inventory and exact comparisons work without FFmpeg or an AI model.

## Open the drive workspace

```sh
pyvidsort web --workspace --volume Trial --scan-folder "/path/to/video-copies"
```

Open the private link printed in the terminal and click **Scan drive**.
Use **Light** for durations and playback. Choose **Open library** to
sort and tag clips or **Review storage** to find verified copies for a
space goal. Use **Analyze segments** when you want to review individual
passages. That step requires FFmpeg and the audio extra.

**Preview cleanup** shows the plan without moving anything. Follow the
[workspace guide](docs/guide/library.md#drive-workspace) for verified keeper
copies, recovery and the permissions required to apply a plan. If you
already have a catalog, omit `--scan-folder` to keep scanning disabled.

## Review and organize your library

[Review ranked segments in your browser](#review-the-ranked-queue-in-a-browser),
compare recordings and mark what to keep, trim or delete.
[Tag clips and save reusable ranges](docs/guide/library.md) with `pyvidsort web
--volume Trial --library`. Use `pyvidsort review --interactive --resume`
to record whole-clip decisions or `pyvidsort find --include-offline` to
search disconnected drives. Add `--origins` to see
[where each clip keyword came from](docs/guide/library.md#keyword-sources).
In the library, filter by **Pending suggestions** to
[review a keyword across checked clips](docs/guide/local-tags.md#review-before-adding-keywords).
[Save an optional offline frame](docs/guide/library.md#save-a-private-reference-frame)
with `pyvidsort reference CLIP --at 12 --cache-mib 32`. The frame stays
in the private work cache and can be evicted.
After reconnecting the same drive, choose
[Reconnect selected clip](docs/guide/library.md#reconnect-a-selected-clip)
to open the matching range without repeating the search.
[Optional local Gemma suggestions](docs/guide/local-tags.md) require an existing
model and human review. On Apple silicon, [try an installed MLX model](docs/guide/local-tags.md#gemma-4-with-mlx)
in a short-lived offline worker. With both models installed,
[`gemma4-auto`](docs/guide/local-tags.md#e4b-first-with-selective-31b-review)
starts with E4B and asks 31B to recheck conflicting or sparse descriptions.
For routes and coasts, add
[`--auto-policy clip-combined-v5`](docs/guide/local-tags.md#combined-terrain-review)
to preview and apply. It keeps v3's general suggestions and rechecks
selected pictures for water, trails and landscapes with v4. Allow
extra time for those pictures. Check proposed tags before
accepting them into offline search. Budget for
31B peak memory even if only one clip needs review.
[Set a memory budget](docs/guide/local-tags.md#control-the-cost)
before running either backend. Manual tagging works independently.
[Compare manual and assisted tagging](docs/guide/local-tags.md#guided-browser-trial)
on numbered copies, with separate reference labels and real offline searches.
[Run resumable jobs or exchange decisions, tags and editor ranges](docs/guide/batch-and-exchange.md).
[Archive reviewed keepers](docs/guide/batch-and-exchange.md#verified-keeper-archives)
to a separate location with resume and readback verification.
[Write keywords to verified derivative copies](docs/embedded-keywords.md)
or use sidecars for camera originals.
Scanning, reports and ordinary review leave originals in place.
[Reversible cleanup](#preview-cleanup-and-undo-an-edit) requires a separate
write-enabled session and confirmation for one recording or a
[reviewed batch](docs/guide/cleanup.md#review-a-batch-in-the-browser).
[Paired LRF quarantine](docs/guide/cleanup.md#quarantine-a-duplicate-and-its-lrf)
is optional and requires two verified survivors.
[Permanent purge](#permanently-remove-selected-quarantine-files) requires
a separate review of the files that will survive. Visual matching,
redundancy detection and quality scoring are experimental.
See the [roadmap](https://github.com/kurok/pyvidsort/issues/1) and
[implementation and test coverage by issue](docs/development/roadmap.md).

**macOS drive compatibility.** The tested FAT32 USB drive and exFAT
image support scanning, comparison and review. Their macOS drivers
could not guarantee the exclusive moves needed for
quarantine, restore moves and purge. The app checks this before staging.
APFS passed the disposable image checks. See the
[macOS measurements and recovery runbook](docs/results/macos-validation.md).
The [physical USB disconnect test](docs/results/macos-validation.md#physical-usb-disconnect-during-inventory)
preserved earlier records during a read-only scan. Power loss during a
write remains untested.
See [scan, ranking and offline search results](docs/results/walkthrough.md).
Use the [private creator trial](docs/development/creator-trial.md) to compare manual
and assisted review against the same logical byte goal. Before timing,
[check both sets](docs/development/creator-trial.md#check-the-media) for repeated
recordings, format differences and unequal playback durations.
The [timed local player](docs/development/creator-trial.md#use-the-timed-player)
can run both passes with temporary catalogs. It records the time to a
verified review goal and leaves your library and media unchanged.

[Contribute](CONTRIBUTING.md) · [Working with coding agents](CONTRIBUTING.md#working-with-coding-agents) ·
[Architecture](docs/development/architecture.md) ·
[Decision records](docs/decisions/README.md) · [Testing](docs/development/testing.md)

**Upgrading an existing catalog.** Stop jobs and back up the private work
directory first. Opening the catalog upgrades it to schema 3. Keep any
quarantine and its recovery journal together. See
[upgrade and recovery checks](docs/results/macos-validation.md#catalog-upgrade-and-recovery)
and [rollback precautions](docs/decisions/0024-catalog-refresh.md).

## Setup and examples

The scanner uses POSIX file descriptors and locks. Native Windows
is not supported yet.

The optional quality and redundancy commands need NumPy. Inventory and exact matching work without
FFmpeg. Metadata profiles need an ffprobe build with the `fd` input protocol.
The fixture generator also needs ffmpeg. On macOS these tools are available
through `brew install ffmpeg`.

Run `pyvidsort doctor --redact` for a shareable capability report.
It includes free bytes on the work disk, the decoder count and a
`native_visual` flag. When that flag is true, the optional Rust
extension is active in this Python process. The private report from
`doctor --json` also includes local paths, versions and decoder names.

Check `ffprobe_fd_input` before scanning for metadata and
`ffmpeg_fd_input` before decoding frames. These flags describe the
tools' advertised support for reading an already-open file. If the
tools are missing, inventory and exact comparisons still work.
See [diagnostic checks](docs/development/testing.md#check-local-capabilities).

### Try your own footage

Put a few copies in `~/Movies/pyvidsort-test/input`. Keep the work directory
separate. These commands work from the repository without installing anything.

```sh
export PYVIDSORT_HOME="$HOME/Movies/pyvidsort-test/work"
python3 -m pyvidsort scan "$HOME/Movies/pyvidsort-test/input" -r --volume Trial
python3 -m pyvidsort duplicates --volume Trial --exact
python3 -m pyvidsort catalog stats
```

Add `--profile light --details` to scan for codec, dimensions, rotation, frame
rate, duration, creation time and audio streams. Missing fields are unknown.
Use `--json` for a private report or `--redact` for counts and metrics only.
See [the local test guide](docs/development/testing.md) for known examples and measurements.

### Scan a USB drive

```sh
pyvidsort scan /Volumes/Travel -r --volume Travel --exclude 'Exports' --profile light
pyvidsort duplicates --volume Travel --prefer 'Originals/*' --backup 'Backup/*'
```

- A volume name identifies **one scan root**. It defaults to the folder name.
  Each successful traversal replaces that root's view, including exclusions.
  Repeat the same root and flags when refreshing. By default comparisons stay inside it.
- Relative globs are case-sensitive and `*` can span directories. The
  scan skips symbolic links, nested mount points, common trash folders,
  quarantine and [known pyvidsort edits](#scan-after-a-trim). Exclude
  other output folders explicitly with `--exclude`.
- Structured camera folders such as DCIM, AVCHD and the Sony `M4ROOT`
  folder, raw formats such as BRAW and R3D, possible spans, matching
  sidecars, recording lock files, empty clips, hard links and failed
  probes are conservatively excluded from savings. These are heuristics.
  Finish recording or transferring clips before scanning.
- A sidecar has the same name as its clip. The Sony metadata file
  `C0001M01.XML` also belongs to `C0001.MP4` in the same folder. If you
  scanned such clips with an earlier version, scan them again.
- To hold a recording, place an empty `take.keep` or `take.mp4.protect`
  beside `take.mp4` and rescan. Either suffix also works on a paired
  preview such as `take.LRF.keep`. The scanner only reads the names.
  Run another scan to refresh estimates after removing a marker.
- The catalog checks root path, device number and directory inode. If a drive
  moves or an identity changes, check the device before passing
  `--confirm-root` or use a new name. Filesystem IDs can be recycled.
  Resolve pending quarantines before changing a volume's mapping. If only
  the device number changed,
  [restore them with `--at-root`](docs/guide/cleanup.md#restore-after-the-device-number-changed).
  If the confirmed scan stops early, `find --offline-only` still shows
  the previous inventory and its tags. Check the drive again and retry
  with `--confirm-root`, or reconnect the original and scan it normally.
  A completed remap assigns new clip IDs without transferring tags.
- If a directory changes, a selected folder is missed or a media file
  disappears during a metadata probe, the scan stays incomplete. A device
  I/O error also stops the pass. An unsupported recording, a decoder timeout
  or a file without read access protects only that clip, as long as the file
  is unchanged. Search retained clips with
  `find --offline-only`. If a recording changed at the same path, an
  interrupted rescan keeps the previous version's tags searchable offline.
  A complete rescan identifies the replacement separately.
  Reconnect the expected volume and repeat the scan with the same root
  and options before playback or comparison. See [interrupted scans](docs/guide/library.md#interrupted-scans).
- Duplicate checks narrow by length and edge fingerprints, then perform full
  byte comparisons. Files are checked for changes before and after reading.
  Exact matches say nothing about whether a video is playable. Select a
  preferred keeper with `--prefer` and exclude backup paths with `--backup`.
  Both accept repeatable globs. Otherwise the first path alphabetically wins.
  Accented names match in either Unicode form. macOS returns a different
  form from exFAT, FAT32 and HFS+ drives than the keyboard produces.
  Logical potential excludes the keeper. Clones and compression may yield
  less physical space. No space is freed by running these commands.
- Single-volume `duplicates --exact --json` includes a private `member_ids`
  map for each group. The [creator study](docs/development/creator-trial.md#check-both-sets-before-timing)
  uses those IDs to check the reviewed versions. Use `--redact` for totals
  without paths or clip IDs.

### Scan after a trim

When you rescan with the same work directory and volume, pyvidsort skips
its own recorded trim outputs by default. It checks the local journal,
relative path, file identity, size and modification time. An unrelated
file with a similar name still appears. This check requires no video
reads. Reports include `excluded_edits` and `excluded_edit_bytes`.
Those files still occupy space.

To find retained edits, repeat your scan with the same options and add
`--include-edits`. For example, run

```sh
pyvidsort scan /Volumes/Travel -r --volume Travel --exclude 'Exports' --profile light --include-edits
```

The edits appear as protected recordings. A fresh work directory, a
renamed or changed output or a changed volume mapping may lack a matching
record. Check unfamiliar files manually. After a rescan, reopen review
or recovery before trying to restore. Purge still verifies the actual
surviving file, including a retained edit excluded from inventory.

### Prefer a keeper on another volume

Scan the second folder in the same work directory. To estimate how much
of Travel you already have in Vault, run

```sh
pyvidsort scan /Volumes/Vault -r --volume Vault --profile light
pyvidsort duplicates --exact --volume Travel --keeper-volume Vault --json
```

Repeat `--keeper-volume` in preference order. Each root must be online,
fully scanned and separate from the others. A volume name identifies a
folder. Two folders might share the same physical drive. Confirm you
have an independent backup before making decisions.

- Only verified copies on Travel count toward `logical_potential_bytes`.
  When a group has no eligible match on another root, one Travel copy stays.
  The first matching keeper volume wins. Within it, `--prefer` wins over
  alphabetical order. Backup globs and protections apply on every root.
- In each group, read `keeper` relative to `keeper_volume` and `copies`
  relative to Travel. Other verified copies outside Travel appear under
  `retained`. The report lists exclusions separately in `excluded` and
  `keeper_excluded`. Use `--redact` for totals without names.
- A disconnected root invalidates the comparison. Reconnect, verify drive
  identity and rescan before relying on a new report. A changed file or
  exhausted budget can leave partial results. Check `status` and `errors`.
- This option is for read-only reports. Storage review, batch jobs and
  cleanup still check survivors inside the selected root. An external
  keeper gives no permission to remove the last local copy.

### Review against a storage goal

Use `pyvidsort review --volume Trial --goal 20GiB --list` to see
verified duplicates first, then possible versions and technical concerns.
Only verified logical copy bytes reduce the requested gap. Use
`--evidence exact` to avoid visual sampling. See the
[storage queue and export guide](docs/guide/library.md#rank-a-storage-review).

### DJI previews and visual comparison

Run a metadata scan, then request a separate visual report. Both tools need
the FFmpeg `fd` protocol. The commands below use the same private catalog.

```sh
pyvidsort scan /Volumes/Travel -r --volume Travel --profile light
pyvidsort analyze --volume Travel --profile light --samples 3
pyvidsort duplicates --volume Travel --similar
pyvidsort duplicates --volume Travel --similar --originals --json
```

If you suspect a missed re-encode, compare the two recordings at matching
positions. Pass each catalog path relative to the scanned folder.

```sh
pyvidsort duplicates --volume Travel --similar --aligned \
  --clip "Camera/scene.mp4" --clip "Exports/scene-small.mp4"
```

`--aligned` decodes forward from each seek. It can recover matches when
an export uses different keyframe spacing. It still prefers checked LRF
previews. It costs more CPU, so start with the normal comparison. Both
modes accept repeated `--clip` options for two or more recordings. Omit
them to compare the entire volume. Each mode reuses its own measurements.
See [accuracy and costs](docs/results/accuracy.md#camera-preview-trials) and the
[aligned batch stage](docs/guide/batch-and-exchange.md).

To look for a different ending or a brief insert, check the suspected
versions together. This includes aligned sampling.

```sh
pyvidsort duplicates --volume Travel --similar --check-edits \
  --clip "Camera/scene.mp4" --clip "Exports/scene-small.mp4"
```

Look for **Possible visual edit** and play both originals at the listed
times. The intervals are approximate. **Edit check inconclusive** can
mean that a single sample differed or that a window could not be checked.
In JSON both outcomes appear under `weak_pairs`. Each checked pair's
`edit_check` object includes `status`, `windows` and `ranges`.
Review the full clip even when no change was detected.

The extra pass checks candidates only. It prefers the same LRF used for
alignment and samples at 16 Hz. It covers clips up to eight seconds,
then checks only the first two seconds, two near the middle and the last
four. A change outside those windows or absent from the preview can be
missed. Repeat with `--originals` to check the masters directly. Audio
needs separate review. See the [measured costs and limits](docs/results/accuracy.md#bounded-edit-checks).

For a short insert anywhere in a longer take, use `--adaptive` on the
suspected versions. It includes alignment and edit checks.

```sh
pyvidsort duplicates --volume Travel --similar --adaptive \
  --clip "Camera/scene.mp4" --clip "Exports/scene-small.mp4"
```

This reads the full timeline of compatible candidates, preferably from
their LRF files. It compares eight samples per second, then checks the
neighborhood of each difference at 16 Hz. It also checks the opening,
middle, ending and slice boundaries more closely. Start with a small
selection. Decoding long recordings or falling back to masters can be
expensive. Use `--duty 50` to add idle time or `--max-seconds 120` to
limit the job. A stopped comparison is incomplete.

Look for **Possible visual edit** and compare the originals around
each reported time. In JSON, `screened_seconds` describes a pair's
timeline, `windows` shows the finer checks and `ranges` lists suspected
edits. Both lists show at most eight intervals and count omissions.
The catalog can reuse the last completed selection without keeping a
frame index. Edits too brief or subtle to sample, changes missing from
an LRF, and audio-only changes may escape detection. See
[the long-video comparison](docs/results/accuracy.md#adaptive-checks-on-long-recordings).

#### Optional Rust acceleration

For large groups of similar-length clips, a local Rust extension can speed
up fingerprint comparisons. It also packs frame signatures in memory for
edit checks. FFmpeg still decodes the video, which dominates the first
run on long recordings. See the [measured costs](docs/results/accuracy.md#rust-comparison-costs).

With a current stable Rust toolchain, run these commands from the checkout
in the activated Python environment used for pyvidsort.

```sh
python -m pip install ./native
python -m pyvidsort doctor --redact
python -m tools.benchmark_native
```

The standard installation works without Rust. An installed compatible
extension loads automatically. Set `PYVIDSORT_NATIVE=0` before starting
a command to use Python, or uninstall with `python -m pip uninstall pyvidsort-native`.
Both versions use the same catalogs, review rules and resource controls.

#### Faster adaptive decoding on macOS

To reduce CPU use during a long edit check, request Apple VideoToolbox
for one command. Use an existing light or deep scan and substitute its
volume name for `Trial`. This works with or without Rust.

```sh
PYVIDSORT_VIDEOTOOLBOX=1 python -m pyvidsort duplicates --volume Trial --similar --adaptive
```

In the [six-clip camera test](docs/results/accuracy.md#videotoolbox-on-macos),
elapsed time fell from 26.33 to 17.73 seconds. Peak RSS rose from
37.3 to 51.0 MiB. The option applies only to the adaptive second pass
on macOS. It uses the same selected LRF or original. FFmpeg support
varies by build and format. Check `edit_checks.decoder_request` in
JSON and review any errors. A failed decode leaves affected pairs
inconclusive. Omit the setting to use software decoding again.
Switching modes can require screening again. Compare originals before
making a decision.

#### How comparison works

* A scan counts paired LRF bytes separately from master videos. Pairing needs
  one MP4 or MOV and one LRF with the same case-insensitive stem in the same
  folder. Ambiguous matches and symlinks are never used as proxies.
* Empty files, attached pictures without a video track, and probe failures
  appear in `recording_issues`. A thumbnail-only clip makes a light scan
  partial (exit 1). The completed inventory remains usable. This is a stream
  check, not a full recording integrity test.
* Visual matching checks the LRF duration against its original (1% tolerance
  clamped to 0.15–1 second). Missing or unusable previews fall back to the
  original. `--originals` bypasses LRF. The preview storage figure covers
  sampled single-link previews only. Removing these could disrupt camera or
  editor playback. No cleanup action is provided.
* One worker requests three spread-out keyframes per clip by default
  (`--samples 3`, `4` or `5`). Actual timestamps and 256-bit difference hashes
  go into SQLite. Raw frames remain in memory. Repeat runs reuse matching
  signatures. `--force` rebuilds them. Rescan after changing source files.
  The optional `analyze` command reports actual timestamps and coverage
  using the same signatures. For a repeated seek or flat frame the sampler
  may retry up to twice per recording, within four seconds of a keyframe.
  JSON distinguishes repeated timestamps, repeated fingerprints, low
  detail and decoder errors. By default the sampler saves no pictures.
* To prepare [optional local tags](docs/guide/local-tags.md#reuse-visual-samples),
  add `--cache-samples --cache-mib 32` to the first `analyze` command.
  It also captures a small JPEG for each usable time in the same decode.
  This step never starts inference. The pictures share the private cache
  with offline reference frames and may evict older entries.
* The matcher compares up to 64 preceding neighbors in duration order within
  3% or 0.35 seconds, whichever is larger. Flat and repeated samples are
  discarded. By default a candidate needs at least three distinct ordered matches and
  at least 80% of requested samples, each within 40 differing bits out of 256.
  The JSON evidence is a list of [first seconds, second seconds, bit agreement].
  Check `media` and `differences` for codec, timing, rotation, color and
  audio layout or language changes. If most movement appears in different
  places, two takes can still match on the background. Look for these in
  `weak_pairs`, outside version recommendations and the storage queue.
  The terminal shows each informative interval on both clips. In JSON,
  `change_evidence` links counts of shared and nearby edge changes to
  [the matched times](docs/results/accuracy.md#similar-backgrounds).
  Agreement measures sampled frames only. Sound is unverified. Similarity
  cannot establish byte equality, project usage or safe deletion.
  With `--check-edits` or `--adaptive`, one missing or differing sample can still lead to
  a review suggestion. Only matches with every requested anchor present
  and no detected change in the extra windows stay in `pairs`.
* Short clips, sparse keyframes, static scenes and low-contrast shots can yield
  insufficient evidence. Inspect `insufficient`, `skipped`, `fallbacks` and
  `errors` separately. Trims, changes of speed or framing, and different
  keyframe spacing can cause missed matches. Shared scenes can cause false hits.
* A streamed or unfinished recording, such as an MKV written to a pipe, may
  record no duration. Visual and quality checks skip it, and another scan
  cannot help unless the file has changed since. Keep the original, write a
  remuxed copy to a new file and scan the folder that holds the copy.

  ```sh
  ffmpeg -n -i streamed.mkv -map 0 -c copy remuxed.mkv
  ```

  The new file needs a format that stores a duration. Use `.mp4` for a raw
  `.m2v` stream. Still images, such as DNG, have no duration and stay skipped.
  A clip that was only inventoried needs `scan --profile light` instead.

### Technical quality review

Install the optional dependency in the project environment. Use a completed
light scan of the same volume. Review the lowest scores first.

```sh
python -m pip install '.[quality]'
pyvidsort quality --volume Trial
pyvidsort quality --volume Trial --clip 'day1/shot.MP4' --originals --json
pyvidsort quality --volume Trial --samples 5 --duty 50 --redact
```

Each clip gets up to three short windows by default (`--samples 1` through
`5`). Each window contains up to eight 320×180 luminance frames at least
70 ms apart. The timestamps are decoded presentation times in seconds.
The scanner uses a matched LRF if available and checks duration first.
Use repeated `--clip` options for exact catalog paths. Use `--originals` to
check suspected problems on camera files. Preview compression, HDR, color
grading and scaling affect the measurements. The scanner saves measurements
separately from visual matching data, and recomputes scores on every run.
Use `--force` to also decode again.

**Version 1 scoring.** Each window starts at 100. Penalties add up with a
floor of zero. The clip rating combines 65% of the average window score and
35% of the worst. These are heuristic review priorities, not probabilities.

| Signal | Evidence and maximum penalty |
| --- | --- |
| Exposure | Median fraction of pixels at or below 16 or at or above 244 on an 8-bit scale, plus mean luminance below 60 or above 202. Up to 65 points. |
| Possible blur | Ratio of Laplacian to gradient RMS below 0.95 in textured scenes. Up to 43 points. |
| Low contrast or detail | Luminance standard deviation below 16 or gradient RMS below 4. Up to 25 points. |
| Possible shake | Phase correlation estimates shifts. Median velocity changes over 0.09 frame widths per second cost up to 40 points. At least three reliable changes are required. |
| Static or frozen | Median frame change below 0.15 gray levels over at least five frames costs 15 points. A still composition can trigger this. |
| Near blank | Over 95% of pixels near black or white with standard deviation below 4 costs 100 points for that window. |

A score of 100 means no sampled penalty. Missing motion evidence is marked
unknown. Empty, thumbnail-only or unsupported recordings get a separate issue.
Decode errors are reported without inventing a score. Always check the original,
including audio. A few sampled windows can miss a defect or a useful moment.
No rating authorizes a file operation.

### Inspect and dismiss a technical flag

Use the clip ID from `pyvidsort find --volume Trial`. Inspect the two
sample windows used for whole-clip prioritization. With the audio extra
add `--audio` to check up to half a second of the first original track
at each sampled start. This can reveal near silence or possible clipping.
A signal at full scale is a reason to listen. It does not prove distortion.

```sh
pyvidsort inspect "$clip" --evidence
pyvidsort inspect "$clip" --evidence --audio --json
pyvidsort inspect "$clip" --evidence --dismiss "$flag"
pyvidsort inspect "$clip" --evidence --restore "$flag"
```

In the library, open **Technical evidence** and request the picture
or original sound check. Select a timestamp to start playback. Review
the number of affected windows and reasons the moment may still matter.
Use the displayed flag ID in the terminal. For `--originals` checks,
use that switch when dismissing or restoring the corresponding flag.

Dismissals apply only to matching measurements in the technical part
of `review --list`. They do not change raw `quality` results, segment
ranking, creator ratings, reviewed choices or protection. See
[ADR 0022](docs/decisions/0022-technical-flags.md).

### Find usable sections inside a recording

After a light scan, run the optional timeline pass using the quality extra.
Start with one clip or omit `--clip` for the entire named root.

```sh
pyvidsort quality --volume Trial --segments --clip 'day1/shot.MP4'
pyvidsort quality --volume Trial --segments --json
pyvidsort quality --volume Trial --segments --originals --clip 'day1/shot.MP4'
```

The timeline pass reads spaced keyframes across the recording, using a
validated LRF when possible. It processes four-second bins in bounded
chunks. This costs more than the default three short windows. The two modes
have separate caches. `--samples` applies only to the short-window mode.

| State | Interpretation |
| --- | --- |
| good | 96–100 in a bin with at least two observations |
| mixed | 86–95, inspect in context |
| review | 0–85, an interval worth checking |
| unknown | Only one observation, no score |

Times are seconds from the start of the recording. The output merges nearby
bins of the same state. Unobserved gaps over 1.25 seconds remain outside the
ranges. `sampled_seconds` is the sum of spans between first and last observations
in each run. It does not indicate continuous viewing. `motion_bins` counts
bins with enough reliable shifts. Fast shake may be missed at low sample rates.
Use regular quality mode and original playback to check questionable motion.

**Space estimates.** Only review spans with at least three frames over two
seconds and a separate good stretch of two seconds count. The tool leaves
0.5 seconds on each side. For example, a six-second review span in a 100 MB,
50-second file yields five seconds × 2 MB/s, or 10 MB of estimated
`potential_bytes`. JSON includes the proposed `trim_range`, estimated bytes,
flags and worst sample time. The estimate uses the original file's average
bitrate. Actual savings depend on the edit, codec and allocation. The
tool leaves media untouched. Keeping both master and export requires more
storage. See [ADR 0004](docs/decisions/0004-segments.md).

### Check which passages two recordings share

After a light scan, give the exact relative catalog paths in A/B order.

```sh
pyvidsort compare source.mp4 edit.mp4 --volume Trial --overlap
pyvidsort compare source.mp4 edit.mp4 --volume Trial --overlap --audio --json
pyvidsort compare source.mp4 edit.mp4 --volume Trial --overlap --audition
```

Use the quality extra for pictures and the audio extra for sound.
`--audition` also requires ffplay. It plays two seconds from A and then B
at the strongest match. Only the first mono or stereo track is sampled.
A soundtrack warning calls for listening to the complete originals.
If a soundtrack ends early or cannot be decoded there, the picture match
stays. The sound result names the side and the time that could not be
compared, `--audition` plays nothing and the command exits with status 1.

An offset of −3 s means 3 s in A aligns with 0 s in B. Review unchecked
heads, gaps and tails on both sides. Matched intervals span observed
frames and can still contain unique moments. Shared openings, competing
offsets and brief common passages can be inconclusive. There is no trim
recommendation or equality claim. By default the pair pass allows 90 s
and charges up to 128 GiB, counting each external read at file length.
Adjust `--max-seconds` or `--max-bytes` for the selected pair.
See [ADR 0019](docs/decisions/0019-pair-overlap.md).

### Find repeated footage and long holds

Use `redundancy` after a light scan. This opt-in pass looks for repeated
moving sequences within a recording or across recordings of different lengths.
It can find a shorter edit inside its source. To check a specific pair, include
both relative paths. A single `--clip` checks only that recording.

```sh
python -m pip install '.[quality]'
pyvidsort redundancy --volume Trial
pyvidsort redundancy --volume Trial --clip 'source.MP4' --clip 'edit.mp4' --originals --json
pyvidsort redundancy --volume Trial --duty 50 --redact
```

One worker samples spaced keyframes from a validated LRF where available.
The scanner falls back to the original when needed. A repeat run checks file
identity and reuses compact visual fingerprints. Use `--force` to refresh
them or `--originals` to check a finding against the camera files. Inspect
the originals with sound before deciding what to keep.

| Report | How to read it |
| --- | --- |
| `matches` | Two aligned intervals in seconds, each with its source, audio presence and protection. At least seven ordered observations must span six seconds. Agreement measures visual fingerprint similarity. |
| `unmatched` | Heads, gaps and tails outside the reported matches on each matched timeline. These may contain unique footage or missed matches. |
| `holds` | At least ten seconds with little visual change. An interview or a distant subject can still be important. |
| `insufficient`, `skipped`, `fallbacks` | Fewer than seven textured samples, unavailable clips and explanations for using an original after a preview failed. |

For example, if 2–29 s in a master aligns with 0–27 s in an export,
the first two seconds of the master remain outside the match. The estimate
covers only 0.5–26.5 s of the export if eligible. A protected file takes
priority as the reference, followed by audio presence and longer
duration. The reference is a comparison aid. It cannot establish creative value.

**Potential space** uses average bytes per second of the reviewed file.
`matches_bytes` leaves half a second at each end. `holds_bytes` leaves
three seconds at each end. Protected targets and matches with audio only
on the review side contribute zero. The visual matcher does not compare soundtracks.
The report avoids overlapping intervals, including references. Keep the
two estimates separate from each other and from quality and exact-copy
reports. Actual savings require a successful replacement edit and depend
on encoding, cut points and filesystem allocation. No source is edited.

Shared intros and similar backgrounds can look alike. Fast edits, sparse
keyframes, crops, speed changes, low texture and the bounded search can
hide repeats. Recheck a pair on its own when the candidate cap is reached.
For thresholds, cache costs and failure modes see
[ADR 0005](docs/decisions/0005-redundancy.md).

### Listen for speech and sounds in low-change shots

Use `redundancy --audio` to check a visually quiet shot before estimating
how much of it you could shorten. For example, a stationary camera can
record a conversation, a distant bird or a warning tone. Install the
optional audio extra on supported CPython 3.10–3.14 systems. It includes
NumPy and [Silero VAD Lite](https://pypi.org/project/silero-vad-lite/).
The detector works locally after installation. It produces no transcript.

```sh
python -m pip install '.[audio]'
pyvidsort redundancy --volume Trial --audio
pyvidsort redundancy --volume Trial --audio --clip 'day1/shot.MP4' --json
pyvidsort redundancy --volume Trial --audio --redact
```

Start with a completed light scan. Visual selection still prefers a
validated LRF. The audio pass decodes **only the original soundtrack**
at the selected holds, even when the LRF contains sound. `--originals`
changes visual selection. The optional pass leaves repeated-sequence
estimates unchanged and does not establish that two soundtracks match.

| Audio region | What to check |
| --- | --- |
| `speech` | Likely voice activity. Listen for dialogue or narration. |
| `sound` | A tone, short transient, prominent level or possible voice. Listen to decide whether it matters. |
| `ambience` | Background sound. A quiet scene can still contain important detail. |
| `silence` | Near-silence by level and detector thresholds. Very faint sounds may remain. |

Times in `audio_regions` are seconds from the start of the original.
`voice_score` is the highest detector output in the region. `peak_dbfs`
and `max_rms_dbfs` report the peak sample and loudest block level in
decibels relative to full scale. A higher value is louder. A missing track
is `no_track`. Multiple tracks, unsupported channels, incomplete coverage
and interruptions leave affected holds `unknown` and return partial results.

**Estimated space with audio enabled.** Compare the earlier
`visual_holds_bytes` with the revised `holds_bytes`. Only sustained
near-silence in unprotected holds counts. Keep three seconds at each end
of the visual hold and half a second at each end of the quiet region.
At least two seconds must remain. The resulting `quiet_ranges` replace
the visual trim proposal. A five-second quiet interval well inside the
hold would contribute four seconds at the original average byte rate.
Missing or unchecked sound contributes zero. The two estimates overlap.
Never add them or assume a flagged sound has no value.

`audio_summary` includes timings, reuse, durations by class and counts.
Repeat runs reuse local summaries. `--force` refreshes both visual and
audio features. For cache keys, thresholds and trade-offs see
[ADR 0006](docs/decisions/0006-audio.md).

### Rank segments for cleanup review

Use the audio extra and a completed light scan. A single command combines
visual repeats, long holds and technically poor sections with the original
soundtrack. The default terminal view shows the first ten candidates.

```sh
python -m pip install '.[audio]'
pyvidsort rank --volume Trial --limit 5
pyvidsort rank --volume Trial --clip 'day1/shot.MP4' --limit 0
pyvidsort rank --volume Trial --json
pyvidsort rank --volume Trial --duty 50 --redact
```

Higher scores mean **inspect sooner**. A score of 80 is a review priority,
not an 80% chance that a cut is safe. Each row gives the original time range,
reasons, signed points and an action. A comparison also names its reference.
Repeated `--clip` options restrict the comparison set. Include both sides
of a suspected match. `--limit 0` shows all rows. JSON always includes the
entire ordered `queue`, audio regions, exclusions and totals.

| Action | Interpretation |
| --- | --- |
| `compare` | Compare two versions. Only pairs with no track on either side contribute to `version_bytes`. An export can contain a unique grade or edit. |
| `quiet` | Listen around each `quiet_ranges` boundary. Only these intervals count toward `potential_bytes`. |
| `listen` | Review the original sound and picture. The interval contributes zero estimated quiet bytes. |

The default score weighs visual evidence up to 60 points, quiet or ambient
sound up to 30 and size up to 10. Likely speech subtracts 25. Tones,
transients or uncertain voice activity subtract another 8 once. For example,
a dark shot may have a high visual priority and still rank below a quiet
hold because someone is speaking. The [scoring decision](docs/decisions/0007-ranking.md)
gives the complete formula and tie-breakers.

Protected targets and incomplete audio checks are excluded. Missing tracks
do not establish silence. Both sides of a repeat and every accepted hold
are reserved before considering standalone visual defects. Overlapping
technical problems can raise a hold's score without adding a second estimate.
`visual_bytes` measures the size under review after visual margins, before
audio checks. Do not add it to the two conditional estimates. Neither an
estimated edit nor an alternate version is verified free space.

A fresh rank run shares one sparse frame pass between the quality and
repetition detectors. Existing compatible results are reused. `--force`
refreshes both visual measurements and candidate audio. The command only
reports evidence. It cannot edit, quarantine or delete media.

### Review the ranked queue in a browser

Use the same work directory and volume as your completed light scan.
Install the audio extra and FFmpeg with the `fd` protocol. If you have
already run `rank`, the browser command reuses the cached evidence.

```sh
python -m pip install '.[audio]'
pyvidsort web --volume Trial
# To focus on a pair, include both paths relative to the scanned root.
pyvidsort web --volume Trial --clip 'camera/shot.MP4' --clip 'edit/grade.mp4'
```

Open the full private link printed in the terminal on the same computer.
Keep that terminal open. Ctrl-C stops the server. Each session lasts up to
eight hours. Rerun the command to reconnect after a rescan or expiry.
The server listens only on `127.0.0.1` and chooses a free port unless you
set `--port`. Keep the link and any exported decisions private. The link
grants access to the recordings in the queue, including full source files.

1. Search filenames or filter by matches, low change, quality issues,
   likely speech or mark. Check the score, reasons and conditional estimate.
   Expand **Project, evidence and size** for a project, tag, minimum size,
   reason, visual agreement or whole-clip status. The queue covers the
   named drive. Its free space is a snapshot. Use the library to search
   across drives.
2. Press **Space** to play. Seek five seconds with ← or → and move between
   segments with ↑ or ↓. Click a colored sound region to seek there.
   Amber indicates likely speech, purple other sound, blue-gray ambience
   and green near-silence. Use **L** to loop and **?** for shortcuts.
3. Matches open side by side. A is the reference. B is the review target.
   Playback follows the detected offset. **C** toggles the reference.
   Switch **Audio source** to listen to either recording. For multiple
   soundtracks use the numbered selector below the corresponding player.
   This pauses playback and prepares a short preview with that original
   track. The visual match percentage says nothing about audio.
4. **Auto** prefers the selected LRF preview. Its sound and picture can
   differ from the original. Choose **Original files** to check the camera
   tracks. **Compatible preview** uses FFmpeg to create short H.264/AAC
   chunks with original audio when present. The picture can come from the
   LRF. Use `--originals` at startup to bypass LRF throughout. Unsupported
   native playback may fall back to this preview. Expect a pause during
   conversion, especially without an LRF. Check the source label below
   each player.
5. Mark the **review** segment with **K** to keep, **T** to trim or **D**
   to flag the full segment for deletion. Trim records the part to remove
   in absolute seconds from the review file's start. Use the playhead or
   type the boundaries. Confirm the range before saving. A mark never
   changes the reference or any media file.

[Track selection](docs/decisions/0027-original-soundtracks.md) affects listening only.
It never changes the score, identifies a keeper or selects an edit soundtrack.
The audio detector requires a single supported track. Use **Inspect recording**
in the library to audition other tracks even when a clip is absent from the queue.

Press **I** on a match to [inspect the full pair](docs/guide/library.md#inspect-two-recordings).
**P** protects the entire review clip, **H** sets Later, and **R** opens a
separate whole-clip rejection warning. Confirm each whole-clip choice or
cancel it. Whole-clip Keep, Protect and Later hold the recording against
cleanup. Reject only makes it eligible for planning. Use **Undo clip choice**
before leaving the page to revert the last whole-clip choice. The CLI
and library read these same revisions. Whole-clip choices are separate
from the exported segment marks.

**Saving a mark leaves your footage untouched.** The local
`review.sqlite` file in the work directory keeps revisions separately from
the analysis cache. **Clear** removes the current mark and **Undo** restores
the previous mark from this tab's history. **Export marks** saves a private
JSON file with the current marked ranges across the session, including rows
hidden by filters. It contains relative filenames. Old marks stay in the
database if the source identity, paired recording or detected interval
changes. They do not silently transfer to the new target.

The analysis budget options apply when building the queue. Watching a
recording and generating thumbnails or compatibility chunks require
additional reads. The browser may buffer beyond the visible interval.
See [local review design](docs/decisions/0008-web-review.md) and the
[synthetic browser check](docs/development/testing.md#local-browser-review).

### Preview cleanup and undo an edit

For a [terminal walkthrough](docs/guide/cleanup.md), use `plan --volume Trial
--out cleanup.json` to freeze reviewed whole-clip rejects and segment cuts.
`plan show cleanup.json` rechecks the exact selection. `quarantine` and
`restore` require independent approval. `purge` is always separate.

**Start in preview mode.** Use the same volume and work directory as the
light scan. The audio extra is required to rebuild the queue. The server
and CLI plan from the latest saved marks, including marks hidden by browser
filters. An empty plan means there are no eligible marked cuts in that queue.

```sh
pyvidsort web --volume Trial
pyvidsort plan --volume Trial
pyvidsort plan --volume Trial --json
pyvidsort plan --volume Trial --redact --max-bytes 0
```

Open **Cleanup** to see one row per recording. To include whole-clip
rejects or pause between recordings, choose **Review batch and whole-clip
rejects** in a write-enabled session. Start with nothing selected. See the
[batch safeguards](docs/guide/cleanup.md#review-a-batch-in-the-browser).
For individual segment decisions, inspect the timeline. Green ranges survive. Pink
ranges would be removed. **Review** returns to a marked segment. **Play
retained ranges** skips cuts in the browser without rendering an edit.
Playback boundaries are approximate and require a browser-compatible
source. This preview prefers the original for sound. Check the original
for important audio, color or timing before approving.

| Saved choice | Proposed operation |
| --- | --- |
| Keep | Block any intersecting cut. Reference intervals get the same protection. |
| Trim | Remove only the chosen subrange, measured in seconds from the original start. |
| Delete | Remove the marked interval. A whole recording is quarantined without a replacement only when cuts cover its entire duration. |

A saved **Keep** or comparison reference can block an overlapping cut
even when that range is missing from the current queue. For example, a
Keep at 1–3.5 s blocks a later request to remove 0–7 s. Check the earlier
review before changing a mark. If the original is already in quarantine,
[restore it](docs/guide/cleanup.md#quarantine-and-restore) before reviewing
a conflict. A Keep anywhere on an original blocks its permanent purge.
Use one volume name for each recording tree. Cleanup stops if the same
target falls under multiple registered roots on the device.

If a previous quarantine still depends on this recording, the next
preview can show **survivor** as the reason for a block. Open Recovery
history and restore the earlier original if you need to change keepers.
Two open tabs can each show a valid preview. Applying the first can
invalidate the second. [How survivor checks work](docs/guide/cleanup.md#keep-a-live-original).

Overlapping cuts are counted once. For example, removing 10–30 s and
25–40 s from a 100 MB, 100 s clip gives 30 MB potential savings and
roughly 70 MB for the new edit. **Quarantine frees 0 bytes.** While the
original is retained, the edit takes additional space. These figures use
the original average byte rate. The new file may be larger. Applying a cut
or choosing Delete never authorizes permanent removal.

**Apply on disposable copies first.** Keep a separate backup. Quarantine
lives on the same drive and cannot protect against drive failure. The
write-enabled mode is experimental. It requires a full-volume session,
a complete ranking, a supported exclusive rename and a writable source
drive. Keep the work directory private and use only one catalog per drive.

```sh
pyvidsort web --volume Trial --allow-cleanup
```

1. Open the newly printed private link. Check the volume, paths, retained
   ranges and available space. The review queue still starts without any
   automatic approvals. Refresh a plan older than ten minutes.
2. Choose **Apply cuts** or **Quarantine recording** for one recording.
   Type `APPLY` to confirm. Wait for completion before disconnecting the
   drive. Closing the tab does not cancel an ongoing job.
3. For a partial cut, FFmpeg writes and checks a new
   `<stem>.review-<id>.mp4` from the original's first video and optional
   first audio track. It uses 8-bit H.264 and AAC. Additional streams,
   camera metadata, subtitles, HDR and exact color can be lost in this
   derivative. Allow time for a full decode, re-encode and content checks.
   LRF files stay in place. Only the original recording moves to
   `.pyvidsort-quarantine/<operation>/original.<extension>`.
4. Under **Recovery history** choose **Undo cleanup** and type `RESTORE`
   to return the original to its prior path. Undo moves the generated edit
   into the operation folder where it still uses disk space. The ordinary
   segment **Undo** button only changes marks.
5. Rescan the same source with the original scan settings after applying
   or restoring, then restart review. File timestamps and identities can
   change during a move. Old marks can therefore become inactive.

If the plan says **Review only**, leave the original and quarantine in
place. Do not substitute an ordinary rename or reformat the drive.
See [filesystem troubleshooting](docs/results/macos-validation.md#recovery-runbook).

**Recovery after interruption.** Use `pyvidsort restore --volume Trial --history`
to inspect recorded events offline. Reconnect the same volume in the same
location for browser recovery. If it mounted elsewhere or a filename is
occupied, see [alternate recovery options](docs/guide/cleanup.md#resolve-a-mount-change-or-name-conflict).
Use the same work directory and volume name. This command opens
the recovery history without ranking, encoding or enabling new edits.

```sh
pyvidsort web --volume Trial --restore-only
```

Inspect `prepared`, `applied` or `restoring` entries and use Undo.
If a hold appears, free space drops or a folder changes while the
journal is being saved, the original may still be at its live path.
Check [recovery after a late stop](docs/guide/cleanup.md#when-a-move-stops-after-confirmation)
before attempting another cleanup. A
collision, missing file or identity mismatch stops recovery. Preserve
both locations and resolve conflicts separately. Never overwrite an
unfamiliar file. Keep `catalog.sqlite`, `review.sqlite`, `cleanup.sqlite`
and the quarantine tree together when backing up. If the journal is
lost, the private `recovery.json` beside each quarantined original records
the prior path and checksums for manual verification. The application
does not import that file. An interrupted encode may leave staging files
before a journal entry is written. At that stage the source is still in
place. See [ADR 0009](docs/decisions/0009-reversible-cleanup.md) and
[Docker Desktop tests](docs/development/testing.md#docker-desktop).

### Permanently remove selected quarantine files

**Experimental and irreversible.** Test on disposable copies first. Keep
a separate backup and check the retained video and sound yourself. A
verified edit can omit footage, audio tracks, metadata and original quality.
A second copy on the same drive can be lost with that drive.

Use the same full-volume catalog, work directory and drive location.
Stop ordinary review and other writers. Open a separate local session.

```sh
pyvidsort web --volume Trial --allow-purge
```

1. Select 1–32 operations. Nothing starts selected. An optional space
   goal in MiB only affects reporting. Choose **Verify survivors**.
2. Check each removal path, its surviving file and the cut times. The
   service reads full file contents. Large files and many same-size
   candidates can take time. A blocked entry stops the entire preview.
3. For every trimmed master, type the displayed `LOSE …` acknowledgment
   separately. Type the fresh `PURGE …` phrase for the selected batch and
   confirm, or choose **Cancel**. The approval expires after five minutes.
   New previews, cancellation and submission invalidate the old approval.
4. Keep the drive connected until the result appears. Verification runs
   again before each removal. Processing stops at the first failure.
   **Earlier successful removals cannot be undone.** Check history and
   review the remaining entries afresh. Closing the tab cannot stop a job.

| File in quarantine | Required live survivor on the same volume |
| --- | --- |
| Whole recording | Another cataloged file with independent identity, equal length and matching SHA-256. A rejected clip cannot be the survivor. There is no override for a missing exact copy. |
| Original after a partial cut | The specific edit made during cleanup, verified against its recorded identity and hash. Each master requires the extra loss acknowledgment. |
| Archived edit after Undo | The restored original, verified against its recorded identity and hash. Only the archived edit is removed. |
| Explicitly quarantined duplicate LRF | Its own verified LRF copy beside the verified master keeper. Only eligible for separate review after a successful master purge. |

An LRF, a visual match or a score cannot establish survival of a master. A
reused path, changed review decision, Keep mark on the original, new
companion lock, linked file or failed identity check can block removal.
Older quarantined originals without a saved decision snapshot must be
restored, rescanned, reviewed and quarantined again before purge.
If the survivor, paired preview, hold or folder changes during the
[last checks](docs/guide/cleanup.md#separate-permanent-removal), stop
and inspect recovery. The original may already have a staging name.

The CLI lists history with no IDs. Replace `RUN_ID` with a listed operation
ID and repeat IDs as separate arguments for a batch of distinct entries.

```sh
pyvidsort purge --volume Trial
pyvidsort purge RUN_ID --volume Trial --preview --json
pyvidsort purge RUN_ID --volume Trial --goal-bytes 104857600 --apply
```

Only `--apply` in an interactive terminal can request confirmation. It
rebuilds the preview. JSON previews contain private paths and cannot
authorize removal. There is no unattended approval. Normal review,
`--allow-cleanup` and `--restore-only` sessions cannot purge.

The report separates logical file size from the measured change in
available filesystem bytes. Blocks, filesystem snapshots and other writes
can affect that change. To measure the net saving of a trim, compare
available space **before rendering** with space after purge. Journal
entries, recovery manifests, unrelated files and unselected LRFs stay in place.

**After interruption**, reconnect the same drive and inspect history.
For a `purging` entry with the verified file still present, preview again
or use `--restore-only` to recover a staged original. If both names exist,
preserve the journal and directory for manual inspection. A crash after
removal can leave a `purging` entry whose file is missing. It blocks new
plans on the volume until you
[close it as missing](docs/guide/cleanup.md#close-a-purge-whose-file-is-missing).
A `purged` or `missing` entry has no Undo. See [ADR 0010](docs/decisions/0010-permanent-purge.md)
and the [Docker measurements](docs/development/testing.md#measuring-recovery-and-purge).

### Resource limits and recovery

| Profile | Work per clip |
| --- | --- |
| `inventory` (default) | File statistics only, no probes or video reads |
| `light` | ffprobe with a 512 KiB probe size, 0.5 s analysis window and 5 s timeout |
| `deep` | Explicitly request 8 MiB probe size, 5 s analysis window and 20 s timeout |

Probe sizes and analysis windows guide ffprobe. They do not cap physical
disk I/O. Only explicit reference saves and `--cache-samples` retain
pictures for later reuse. Browser review also uses temporary previews.
[One media worker](docs/decisions/0026-shared-worker.md) runs across
catalogs for the same OS user sharing `/tmp`. It requests one decoder
thread by default. `--threads` adjusts that request. Child tools may use
helper threads. Keep the empty worker file in place. Its lock releases
automatically on exit.

If another media job is running, wait for it to finish and retry.
A competing terminal exits with code 2. For a partially completed
batch, use `--resume`. A busy browser preview can be retried. Direct
byte-range playback and cached frames remain available subject to
source checks. Each browser session limits pending and active preview
requests to eight and runs one decoder at a time.

To measure a drive from a checkout, run the
[private scan comparison](docs/development/testing.md#whole-disk-read-measurements).
It checks inventory, light and deep scans twice on the same clips.
The optional whole-disk counter includes other activity on that disk.
On a [read-only FAT32 USB sample](docs/results/walkthrough.md#read-only-fat32-usb-results),
16 originals and their LRFs took 24 KiB of catalog space in inventory.
Both metadata profiles repeated all 16 probes. Use inventory for a
quick listing and add metadata when you need it.

- `--max-bytes` charges the entire input length per probe, visual seek or
  audio chunk, plus each requested read for byte comparisons. File statistics
  are free. Measured read bytes include direct comparison reads only. `--max-seconds` and
  `--min-free-mib` check elapsed time and work disk space at checkpoints.
  `--duty 50` adds rest time between probes or reads. These are best-effort
  controls on work, not OS-level quotas.
- Press Ctrl-C or create a file named `pause` in the work directory. Remove the
  pause marker and rerun the same command. Scans enumerate again and reuse
  saved results when file identity, timestamps, profile and tool match.
  Coarse timestamps can trigger new probes and sampling on every rescan.
  Use `scan ROOT --volume NAME --profile light --force` for suspected
  changes. This clears that volume's saved probes and measurements before
  traversal and prevents reuse of old batch reports. An inventory-only scan
  cannot clear a known failed probe's protection. A direct exact comparison
  always reads the candidates again.
- SQLite lives in `~/.pyvidsort` unless overridden by `PYVIDSORT_HOME` or
  `--work-dir`. Keep this private directory outside the media tree.
  `catalog stats` reports database and cache sizes. `cache prune --max-mib 0`
  clears [managed offline frames](docs/guide/library.md#save-a-private-reference-frame)
  and optional sample pictures, including interrupted writes.
  The default preview budget is
  128 MiB, configurable with `--cache-mib`. The least recently accessed
  frames go first. Inventory creates none.
- JSON schema 1 includes `command` and `status`. Progress goes to stderr.
  Exit codes are 0 for success, 1 for partial results (including an unsupported
  clip), 2 for configuration or runtime failure, and 130 for cancellation.
  A complete folder traversal can still have individual probe failures.

## Existing copy workflow

```sh
pyvidsort organize ~/Downloads ~/Movies/Sorted
pyvidsort organize ~/Downloads ~/Movies/ByFormat --by format --apply
python3 pyvidsort.py ~/Downloads ~/Movies/Sorted --by date --apply
```

The original two-path script remains available. It previews one folder,
skips symlinks and existing targets, and copies only with `--apply`. A copy
gets its final name when it is complete. After an interruption, run the same
command again. A killed process can leave a hidden `.pyvidsort-*.part` file,
which you can delete. An existing target with a different size or type is
reported in the preview and the copy, and the command exits with 1. It can be an incomplete copy from an earlier
version. A target of the same size is skipped without comparing its content.
Date sorting uses the local filesystem modification time. This command is separate
from the read-only catalog and duplicate checks.

Run `python3 -m unittest` from the repository root.
