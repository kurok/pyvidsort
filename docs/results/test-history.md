# Test history and long protocols

To set up a checkout and choose the right checks, read [Test pyvidsort](../development/testing.md).
This page keeps the detailed procedures, what each one must show, and the
results recorded so far.

## Summary

| Question | Answer |
| --- | --- |
| What was measured | Whether each feature behaves as designed, including interrupted, refused and damaged cases, and what it costs in time, CPU, memory and disk space. |
| On what | Generated clips, simulated models and disposable disk images. Some sections add private camera copies that were only read, a physical FAT32 USB drive and two installed Gemma models. Most figures come from one Apple M5 Max or from Docker Desktop on it. |
| What it does not show | Creator accuracy, human review time or time saved. Power loss during a write is untested. A scripted rehearsal proves that the steps work, not that they help anybody. |

The sections below were the testing page until 23 December 2026. They moved here
with their text and numbers unchanged. Later checks are added to the section where
they belong. Test counts, versions and timings belong
to the time of each record. Example paths under `~/Movies/pyvidsort-test` stand
for your own private test folder.

## On this page

| Topic | Sections |
| --- | --- |
| Setup and generated clips | [Local capabilities](#check-local-capabilities), [reproducible check](#reproducible-check), [labeled examples](#labeled-review-examples) |
| Scanning and the catalog | [Inventory at scale](#inventory-and-comparison-at-scale), [holds on USB](#recording-holds-on-usb), [interrupted inventory](#interrupted-inventory), [changed volumes](#interrupted-volume-changes), [files without read access](#files-without-read-access), [changed recordings](#changed-recordings-at-a-checkpoint), [local baseline](#local-baseline) |
| Visual comparison | [Labeled pairs](#labeled-visual-and-storage-review), [aligned comparison](#aligned-comparison-and-private-accuracy), [generated signals](#independent-generated-signals), [same background](#different-takes-on-the-same-background), [ordered pairs](#ordered-pair-review), [Rust](#optional-rust-checks), [VideoToolbox](#videotoolbox-checks) |
| Quality, sound and ranking | [Segments](#segment-regression-and-performance-checks), [redundancy](#redundancy-detection), [audio](#audio-regression-and-performance-checks), [ranking](#combined-ranking), [technical evidence](#technical-evidence-review) |
| Browser | [Local review](#local-browser-review), [soundtracks and three takes](#soundtrack-and-three-take-checks), [whole clips](#whole-clip-browser-checks), [batch rehearsal](#browser-batch-rehearsal), [offline replay](#offline-replay-in-a-browser) |
| Cleanup, recovery and purge | [Reversible cleanup](#reversible-cleanup), [saved marks](#saved-marks-across-queues), [second mounts](#folders-mounted-at-a-second-place), [last live copy](#two-previews-for-the-last-live-copy), [frozen plans](#frozen-terminal-plans), [paired quarantine](#paired-quarantine-collisions-and-remounts), [scan after a trim](#scan-after-a-generated-trim), [final purge checks](#changes-during-final-purge-checks), [journal writes](#changes-during-a-journal-write), [recovery and purge costs](#measuring-recovery-and-purge) |
| Drives and containers | [macOS disk images](#native-macos-disk-images), [Docker Desktop](#docker-desktop), [whole-disk reads](#whole-disk-read-measurements), [USB workload](#repeat-the-usb-workload), [private measurements](#private-review-measurements), [concurrent workers](#concurrent-worker-checks) |
| Library, archives and exchange | [Library](#creator-library), [offline references](#offline-references-and-relinking), [batch and metadata](#batch-and-metadata-exchange), [archives](#verified-archive-copies), [keyword sources](#keyword-attribution), [embedded keywords](#embedded-keyword-compatibility) |
| Local vision model | [Overview](#optional-local-vision-model), [live MLX](#live-mlx-check), [constrained output](#constrained-mlx-output), [memory guard](#model-memory-guard), [shared samples](#shared-sample-benchmark), [inference cost](#measuring-inference-before-review), [MLX worker](#mlx-worker-regression-checks), [combined](#combined-gemma-checks), [terrain](#terrain-tag-checks), [evidence](#gemma-evidence-checks) and [selective](#selective-gemma-checks) policies, [guided tagging](#guided-tagging-checks), [private comparison](#private-tagging-comparison) |
| Creator trials | [Offline lookup](#timed-offline-lookup), [timed review](#timed-browser-review), [independent labels](#independent-review-labels), [matched review](#matched-creator-review), [matching media sets](#matching-the-two-media-sets) |

## Check local capabilities

From the environment you plan to use for scanning, run

```sh
python -m pyvidsort doctor --redact
PYVIDSORT_NATIVE=0 python -m pyvidsort doctor --redact
python -m pyvidsort doctor --json
```

With a compatible Rust extension installed, `native_visual` changes
from true to false in the second command. Otherwise both report false.
The check loads no footage. The redacted output includes the work
disk's free byte count, which may change between commands.

The [inventory tests](../../tests/test_inventory.py) check unavailable tools,
input versus output protocols and report privacy. Expect
`ffmpeg_available` and `ffprobe_available` to reflect the version
probes. If either build lists `fd` only for output, its
`ffmpeg_fd_input` or `ffprobe_fd_input` flag must remain false.
Compare `video_decoders_count` with the private list. Check that
paths, version strings and decoder names stay out of the redacted
report, including when the work directory cannot be opened. A work
path that points to a regular file or refers to an unknown user's
home must return status 2, an error count of one and empty stderr.

## Reproducible check

```sh
python3 -m unittest
base="$HOME/Movies/pyvidsort-test"
export PYVIDSORT_HOME="$base/work/fixtures"
python3 tools/fixtures.py "$base/scratch/sample"
python3 -m pyvidsort scan "$base/scratch/sample" -r --volume Sample --profile light --details
python3 -m pyvidsort duplicates --volume Sample --prefer 'a/*'
python3 -m pyvidsort scan "$base/scratch/sample" -r --volume Sample --profile light --redact
```

The generator requires a new directory. It creates three exact copies, one
same-size altered file, an empty file and a deliberately broken file. Both
light scans should return 1 for that broken clip. The second should launch
zero per-file probes on a filesystem with precise timestamps. The preferred
keeper is `a/001.mp4`. The automated integration test compares every generated
file's bytes and stat fingerprint before and after. FFmpeg tests skip when
the tools are absent. The rest run without footage or network access.

For a private report use `--json`. For sharing use `--redact` instead and
share only stdout. This allow-lists numeric totals and resource counters,
omitting filenames, drive labels, dates, tags, frames and individual errors.

### Labeled review examples

Run `python3 tools/fixtures.py "$base/scratch/labeled" --labeled` with
FFmpeg, libx264 and AAC. Use a new destination. The 18 generated files
correspond to [the example manifest](../../tools/manifest.example.json).
The original six are joined by an alternate soundtrack, a smaller
re-encode, two independent takes on the same background, a 1–4 s
excerpt, portrait long-GOP video, simulated shake, a dark silent shot
and a 2–4 s useful moment between black sections. The static black
example has sound. All patterns are synthetic. The labels describe
expected judgments for this exercise and never authorize operations.

`python3 -m unittest tests.test_inventory tests.test_batch` checks the roster against
the manifest, exact membership, valid select bounds and unchanged source
bytes. It also covers schema upgrades, interrupted forced scans, a coarse
LRF clock, failed probe protection and invalidation of prior batch reports.

## Optional Rust checks

Follow [the build instructions](../development/testing.md#optional-rust-checks)
from a checkout. With Rust, rustfmt and Clippy available, use the Python
interpreter from the same virtual environment when testing the crate.

```sh
export PYO3_PYTHON="$(python -c 'import sys; print(sys.executable)')"
cargo fmt --manifest-path native/Cargo.toml -- --check
cargo test --locked --manifest-path native/Cargo.toml
cargo clippy --locked --manifest-path native/Cargo.toml --all-targets -- -D warnings
python -c 'from pyvidsort import native; assert native.backend is not None'
python -m unittest -v tests.test_native tests.test_change_regions tests.test_visual_adaptive tests.test_visual_edits
PYVIDSORT_NATIVE=0 python -m unittest -v tests.test_native tests.test_change_regions tests.test_visual_adaptive tests.test_visual_edits
python -m tools.benchmark_native --clips 1000 --repeats 7
```

Two extension comparisons skip when Rust is absent or disabled. The
remaining tests run in either mode. The [benchmark](../../tools/benchmark_native.py)
compares complete results and measures median CPU and elapsed time
after a warmup. It uses deterministic in-memory fingerprints and
grids, with no media or catalog access. A Python-only run prints a
notice. To measure decoder cost, use the same disposable paired clips
with separate fresh light catalogs and repeat each command for a cache
hit. Compare the reports, bytes, child CPU and peak RSS as in the
[camera run](accuracy.md#rust-comparison-costs).

## VideoToolbox checks

On a Mac with FFmpeg, run the [generated edit check](../../tests/test_adaptive_generated.py)
with each decoder request. It compares a reference, a copy, a short
edit across a slice boundary and an unrelated clip. Confirm both edited
pairs are flagged, the clean pair stays together and the cached repeat
needs no new frames. Check the tests ran without a skip.

```sh
ffmpeg -hide_banner -hwaccels
PYVIDSORT_VIDEOTOOLBOX=0 python -m unittest -v tests.test_adaptive_generated
PYVIDSORT_VIDEOTOOLBOX=1 python -m unittest -v tests.test_adaptive_generated
python -m unittest -v tests.test_edit_windows tests.test_visual_adaptive tests.test_adaptive_cli tests.test_batch
```

The synthetic tests also exercise an unavailable decoder, a timeout,
missing timestamps and a change of mode between runs. A failed seek
must keep affected comparisons inconclusive. Check that the request
survives redaction and appears in the private accuracy report. On other
platforms the environment setting leaves software decoding selected.

For a [private comparison](accuracy.md#videotoolbox-on-macos),
use two new work directories outside the footage and identical light
scans of the same disposable files. Run `duplicates --similar --adaptive`
twice in each, once with a fresh catalog and once for reuse. Set
`PYVIDSORT_VIDEOTOOLBOX=1` for both commands in the second directory.
Record CPU including child processes, elapsed time, peak RSS, catalog
bytes, aligned sources, pair decisions and exact ranges. Changing the
decoder in a single catalog shares the first pass and can skew timings.

## Inventory and comparison at scale

Run `python3 -m tools.benchmark_inventory` from the checkout with FFmpeg
and ffprobe supporting the fd protocol. It accepts no source paths. Use
a temporary filesystem with sparse files and at least 8.5 GiB free in case
holes allocate real blocks. It compares four independent 2 GiB files
before building a separate 10,000-file catalog. Only the generated
directory is removed at exit.

On the M5 Max with APFS, macOS 27.2.1 and Python 3.14, the result was
one group of three, a preferred keeper and **4 GiB logical potential**.
The fourth file had the same edges and a different middle byte. The
comparison took 0.4674 s elapsed and 0.4669 CPU seconds. Its 10,739,777,536
application bytes included sparse zeros. All four files together occupied
196,608 allocated bytes. No space was reclaimed. Removing the test root
from view blocked comparison. Hiding only the keeper folder produced a
partial report for the remaining pair, 2 GiB logical. All file stamps
matched after the harness put both directories back.

The [named keeper](../guide/duplicates.md) rerun also
scans those four directories separately. With one target and three
ordered keeper roots, the preferred same-name copy won. The other
verified peer stayed under `retained`. The changed middle failed comparison.
Only **2 GiB logical** counted on the target, with zero bytes reclaimed.
The separate-root pass took 0.4080 s elapsed, 0.4076 CPU seconds and
10,739,777,536 application bytes. The single-root repeat took 0.5004 s
elapsed and 0.5000 CPU seconds for the same read count. The passes run
in sequence on local sparse files, so times include filesystem cache
effects. Hiding the preferred volume blocked the report. File stamps
matched afterward. See the [image trials](macos-validation.md#read-only-keeper-images)
for unmounts during a report and `tests/test_inventory.py` for file replacement,
aliases, holds, budget limits, redaction and a late keeper withdrawal.

The original catalog trial measured the following values.

| Stage | Result |
| --- | ---: |
| Initial inventory, wall / CPU s | 0.1551 / 0.1521 |
| Repeat inventory, wall / CPU s | 0.1721 / 0.1687 |
| Inventory database | 1,601,536 bytes |
| With probe and basic visual evidence | 17,080,320 bytes |
| Mean per clip, target ≤5 KiB | 1,708.03 bytes |
| Warm signatures reused | 10,000 |
| Warm frames decoded and preview bytes | 0 |

Inventory uses real one-byte placeholders without opening their contents.
To isolate storage costs the test reuses one generated two-stream probe
and three real visual samples across the entries. Separate paths, stamps,
SQLite inserts and cache checks use the normal scanner. This measures
catalog size. It excludes segment analysis, journals, notes, previews
and the cost of decoding 10,000 distinct videos. See the
[private walkthrough](walkthrough.md) for full analysis costs and
[native recovery trial](macos-validation.md#catalog-upgrade-and-recovery)
for measured free-space changes.

## Recording holds on USB

Run `python -m unittest tests.test_inventory tests.test_scan_disconnect tests.test_plans tests.test_purge`.
The card test builds empty Sony, Panasonic and Canon folder layouts with
placeholder clips. Every clip in them must be protected, and a clip in a
plain `CLIP` folder must not be. `tests.test_archive` checks that an archive
refuses a Sony card clip and copies nothing. No camera wrote these folders.
Other tests put `C0001M01.XML` beside `C0001.MP4` in a normal folder. The scan,
the plan, the last check before a move and purge must all protect the clip,
and an archive must copy both files. Similar names, such as `C0011M01.XML`,
and clips whose own name ends in `M01` are included.
The inventory tests cover mixed case, repeated names in different
folders, AppleDouble metadata, paired LRF locks and adding or removing
markers without editing the video. Plan and purge checks still inspect
the live folder after a scan. The tests for accented names store and type
the composed and decomposed Unicode forms in both directions, for patterns,
exact paths, exclusions, hold markers and saved decisions. For a native
check, use a disposable exFAT image and type the name. Tab completion
inserts the stored form.

On a 32 GB FAT32 USB drive we used three generated, byte-identical
MP4s of 1,555,694 bytes and one matching `.keep` file. Before the fix
the estimate included two copies (3,111,388 bytes). After a fresh
light scan one recording was protected and exact comparison credited
one copy (1,555,694 bytes). Native cleanup stopped at the exclusive
rename check. No journal operation or quarantine folder was created.
All 38 generated files across the trials matched their initial SHA-256
hashes. The only additional files were 45 macOS AppleDouble entries.

For a separate read-only test, scan two subdirectories containing
identically named MP4s and tag the second. Inject a permission error
opening the second directory, then complete a clean rescan. In the
next pass close the traversal iterator after the first directory and
normally unmount the drive before the scanner checks completeness.
Both interruptions preserved the two offline records and the tag.
Online search returned no clips and exact comparison refused the
incomplete catalog. Remounting and scanning restored the same tagged
ID and one exact group. The catalog occupied 24,576 bytes.

| Read-only pass | Wall seconds | CPU seconds |
| --- | ---: | ---: |
| First scan | 0.0047 | 0.0011 |
| Injected permission error | 0.0014 | 0.0008 |
| Interrupted pass including normal unmount | 0.3757 | 0.1021 |
| Complete rescan after remount | 0.0047 | 0.0016 |

All passes used zero probes and sampled frames. This test controlled
where enumeration ended. See the [physical disconnect trial](macos-validation.md#physical-usb-disconnect-during-inventory)
for a cable pull with directory descriptors open. The permission
error above was injected. Power loss during a write remains untested.

## Interrupted inventory

```sh
python -m unittest -v tests.test_scan_disconnect tests.test_inventory tests.test_library
python -m tools.check_web
```

Use the [browser setup](#local-browser-review) for the second command.
The [directory tests](../../tests/test_scan_disconnect.py) replace the root or a child
during traversal, end enumeration early, deny directory access, hit a time
limit and exercise intentional filters. The library tests check refusal of
a stale cleanup preview and a new terminal plan. The browser checks saved
ranges, tags, disabled editing and absence of media requests while the
scan is incomplete. A complete rescan restores playback at the saved time.
See the [macOS image procedure](macos-validation.md#interrupted-inventory)
for read-only unmount and remount tests.

For the timing comparison, create 1,000 sibling folders with ten one-byte
MP4 placeholders each. Run `pyvidsort scan ROOT -r --volume Trial --work-dir WORK --json`
twice in separate processes per version. Start each pair with a fresh
catalog. Alternate the order of versions for four rounds on the same
local tree. Medians below use scanner metrics on macOS with Python 3.14.

| Version | First wall / CPU ms | Repeat wall / CPU ms | Catalog bytes first / repeat |
| --- | ---: | ---: | ---: |
| `86be7d9` | 206.60 / 203.55 | 229.45 / 226.35 | 1,597,440 / 1,613,824 |
| With directory checks | 211.55 / 208.75 | 232.95 / 230.05 | 1,597,440 / 1,613,824 |

Median CPU time increased by 5.20 ms on the first pass and 3.70 ms on
the repeat. Each pass completed with 10,000 entries and zero measured
video bytes, probes, sampled frames or cache bytes. Filesystem caching
and scheduling affect these small differences. This exercise measures
local inventory only. USB throughput and decoding costs are outside it.

### Interrupted volume changes

Run `python -m unittest -v tests.test_scan_disconnect tests.test_plans`. An interrupted
`--confirm-root` must keep offline tags on their previous IDs, including
after a process exits at the 200-file checkpoint. A retry at the new
location still requires confirmation. Verify that a pending quarantine
remains recoverable if the original directory changes during the check.
The [macOS procedure](macos-validation.md#interrupted-root-changes)
also exercises two read-only images at new mount points.

### Files without read access

Run `python -m unittest -v tests.test_scan_disconnect`. The tests remove access to
one generated clip and scan with both probe profiles. The scan must complete,
report and protect that clip, probe the other one and try the first clip again
on the next pass. They also raise a permission error while the file
disappears or changes. That scan must stay incomplete and keep the earlier
entries. Run them as a normal user, because root can bypass file permissions.

### Changed recordings at a checkpoint

Run `python -m unittest -v tests.test_scan_disconnect`. The tests use a replacement
at a tagged path. They stop before the first probe, simulate a root change
after probing, exit a child process at the 200-file checkpoint and abort
the final database update. Check the earlier tag offline, including after
process exit. Check that the replacement inherits neither that tag nor
the previous identity after a complete rescan. The
[macOS image trial](macos-validation.md#interrupted-inventory)
also unmounts two disposable filesystems during probing.

For a cost comparison, put 10,000 one-byte placeholders named
`clip-00000.mp4` through `clip-09999.mp4` in a single disposable folder.
Use a separate work directory for each version. Run inventory in a new
process each time. Scan once, repeat unchanged, grow the first 100 files
to two bytes, scan, then grow all files to three bytes and scan again.
Both versions see the same inputs at each stage. Repeat five times with
fresh directories, alternating which version runs first.

| Stage | CPU ms at `f44ec83` | CPU ms with staging | Wall ms with staging | Catalog bytes in both |
| --- | ---: | ---: | ---: | ---: |
| First inventory | 142.1 | 142.8 | 145.7 | 1,540,096 |
| Unchanged | 160.1 | 160.6 | 164.1 | 1,556,480 |
| 100 changed | 163.8 | 163.1 | 170.0 | 1,556,480 |
| All changed | 160.5 | 148.0 | 148.7 | 1,568,768 |

These medians use Python 3.14 on internal macOS storage. With all entries
changed, median peak process RSS rose from 39,469,056 to 41,385,984 bytes.
The catalog sizes measure persistent storage only. Temporary rows can
grow with metadata on a light or deep pass. All 40 inventories recorded
zero media bytes read, probes and sampled frames. Cache and scheduling
effects limit timing comparisons.

## Local baseline

On an Apple M5 Max Mac with internal storage, Python 3.14 and ffprobe 9.0.2,
a synthetic 10,000-entry inventory used about 204 database bytes per entry.
Populating every row with the same example two-stream probe payload used
about 886 bytes per entry. The initial inventory took 0.15 s and the repeat
took 0.17 s for these tiny one-byte placeholders. These timings measure
directory and catalog work only. The six-file fixture set used zero preview
bytes. A deep scan launched five probes, then zero on repeat.

For an automated comparison see [whole-disk reads](#whole-disk-read-measurements).
To measure USB performance manually, use the same representative clips and a separate
empty work directory for each profile. Run each scan twice with `--redact`.
Record drive type, filesystem, clip counts, sizes, elapsed and CPU seconds,
peak RSS, probe counts and catalog size. Peak RSS is the larger high-water
mark of the parent or a child, not their summed concurrent memory. Compare
exact results to the private manifest. Test disconnects on disposable media.
For a visual benchmark, complete a light scan, then compare
`duplicates --similar --force` with `duplicates --similar --originals --force`
on the same volume. Add `--volume NAME --redact` to both. Run again without
`--force` to measure reuse. Compare CPU seconds including children, wall time,
peak RSS, source counts, comparable clips and candidate counts. A lower CPU
time can coexist with similar instantaneous utilization when both runs use
one worker. Review private JSON to check that the actual candidates agree.
The integration test uses a generated re-encode with different dimensions
and a paired preview, then replaces its preview to exercise fallback.

## Segment regression and performance checks

Install the quality extra and run `python -m unittest tests.test_segments -v`. The
integration test generates a 68-second recording with four seconds of black
starting at 60 seconds. It verifies the first frame after the seek, the
two-second candidate after handles and the original-byte estimate.

On a separate test volume with a completed light scan, run:

```sh
pyvidsort quality --volume Trial --segments --force --redact
pyvidsort quality --volume Trial --segments --redact
pyvidsort quality --volume Trial --segments --clip 'example.mp4' --originals --json
```

Substitute an existing relative path for the final command. Keep that result
private. Check paired sources, gaps, repeated scores, missing timestamps,
logical estimates and catalog size. Compare the original and LRF at the
reported times. Record CPU and wall time separately. An interrupted run can
reuse completed clips. Work on the interrupted clip starts over.

## Redundancy detection

Install the quality extra and run `python -m unittest tests.test_redundancy -v`.
The integration test encodes generated changing patterns at one keyframe per
second. A ten-second, brighter re-encode starts three seconds into its
sixteen-second source. Expect samples 3–12 s and 0–9 s, with each observed
end one frame interval before the exclusive cut. The test also replaces a
preview, then a master, and checks cache isolation, budgets and redaction.
Unit tests cover a loop, an insertion, flat frames, static holds, protected
targets, audio on one side, missing samples and overlapping candidates.

For a local benchmark use a completed light scan and the same two paths
with and without previews. Pick a master with an LRF and an edited excerpt.
Keep private output in your work directory.

```sh
pyvidsort catalog stats --redact
pyvidsort redundancy --volume Trial --clip 'source.MP4' --clip 'edit.mp4' --force --redact
pyvidsort redundancy --volume Trial --clip 'source.MP4' --clip 'edit.mp4' --redact
pyvidsort redundancy --volume Trial --clip 'source.MP4' --clip 'edit.mp4' --originals --force --redact
pyvidsort catalog stats --redact
```

Compare CPU and elapsed seconds, peak RSS, frames, sources, candidate counts
and database growth. The warm pass should decode zero frames when identities
are unchanged and all observations were cached. Use private `--json` runs
to compare offsets, uncovered intervals and agreement against known edits.
Check the opening and closing moments and listen for differences. Count a
static interview as a counterexample when assessing possible savings. Track
bucket evictions and dropped offsets when testing long repetitive recordings.

## Audio regression and performance checks

On standard CPython 3.10–3.14 with a supported wheel, install
`python -m pip install -e '.[audio]'` and run `python -m unittest tests.test_audio -v`.
The FFmpeg integration test generates a 27-second static recording with a
tone at 5–9 seconds. The paired LRF has silence instead. Verify that the
tone is preserved and audio time continues correctly past the 24-second
decoder boundary. A changed master should fail identity checks until a
rescan, after which the old audio result must be ignored.

Other cases exercise a faint tone on opposite stereo phases, a short click,
steady background, a partial final block, uncertain detector output, missing
tracks, timestamp discontinuities and protected intervals. Deterministic
voice scores test classification. The media fixture runs the actual detector.
Use local, consented speech to assess real detection quality.

For an incremental benchmark use the same completed light scan for each run.
Start with a fresh catalog if you want to measure the initial audio cost.
Warm the visual fingerprints first.

```sh
pyvidsort redundancy --volume Trial --redact
pyvidsort catalog stats --redact
pyvidsort redundancy --volume Trial --audio --redact
pyvidsort redundancy --volume Trial --audio --max-bytes 0 --redact
pyvidsort catalog stats --redact
```

Confirm that the last analysis reuses all complete audio holds and returns
the same category durations and estimates. Compare `audio_summary` timings
with total command CPU, wall time, peak RSS and database growth. Avoid
`--force` in this comparison because it also rebuilds visual fingerprints.
Review the original around quiet boundaries and listen for soft speech,
distant wildlife, alerts and changes in background sound. Never publish
private recordings, extracted sound, local reports or identifying paths.

## Combined ranking

Install the audio extra and run `python -m unittest tests.test_ranking -v`.
The synthetic integration test uses two 15-second static videos, one with
a tone and one silent. Both previews are silent. Expect only 30 visual
samples for both analyses together and a higher priority for the silent
clip. Its quiet range is 3–11 s. The tone must survive the review. Verify
that the standalone timeline and redundancy commands can reuse the same
cache without media reads. Unit tests check ties, overlap, missing audio,
protected targets, versions and score arithmetic.

For timing, use a completed light scan and keep the selected volume and
flags fixed. The first command refreshes visual and audio evidence. The
second permits no additional media reads.

```sh
pyvidsort rank --volume Trial --force --redact
pyvidsort rank --volume Trial --max-bytes 0 --redact
pyvidsort rank --volume Trial --limit 5
```

Compare CPU time, elapsed time, peak RSS, decoded frames and cache reuse.
A fallback from an invalid preview can require new reads. Keep a private
JSON pair for comparison of queue order, score components, regions and
byte estimates. Check that protected files, stale sources and budget stops
cannot create eligible quiet edits. Do not compare entire JSON files for
equality because timing and cache counters vary.

## Local browser review

For the [drive workspace](../guide/library.md#drive-workspace), run
`python -m unittest tests.test_workspace tests.test_web_sort tests.test_archive`.
The focused checks cover fixed folder identity, changed volume mappings,
sorting across pages, scoped limits, preview-only rejection of writes
and verified archive layouts. The optional `check_workspace` step in
[`tools.check_web`](../../tools/check_web.py) scans two generated copies, opens
a pair, records a reject and reaches a verified cleanup preview. Both
originals must remain unchanged and there must be no approval control.

Run `python -m unittest -v tests.test_web` with permission to listen on loopback.
The tests create a disposable catalog and an isolated decision store. The
FFmpeg test requires the `fd` input protocol, libx264 and AAC encoding.
The optional browser check needs the audio extra and Playwright in a test
environment. Neither Playwright nor Node is required to use the interface.

```sh
python -m pip install -e '.[audio]' playwright
python -m playwright install chromium
python -m tools.check_web
```

For an installed Chrome build with H.264/AAC support, set `CHROME_PATH`
to its executable before running the last command. The check creates a
temporary pair with a three-second offset and different tones, runs a light
scan, opens the web queue and verifies the advancing playheads, audio
selection, a 12-second chunk transition, marks, reload, Undo, export and
unchanged source bytes. A machine with no browser can still run the HTTP
and SQLite tests. Use `node --check pyvidsort/static/app.js` for a syntax
check when Node is installed.

For manual review, use a private disposable work directory and a scanned
volume. Run `pyvidsort web --volume Trial`. Open the printed link on the
same machine. Check wide and narrow layouts, search, speech and decision
filters, playhead trim boundaries, cancel, keyboard navigation and an
empty result. Rescan in a second terminal. Confirm the old session refuses
new marks. Restart and verify unchanged targets retain their decisions.
Compare source bytes or record file size, device, inode and modification
and change times before and after. Report which check you performed.

Measure startup separately from the first visible thumbnails. Use a fresh
browser profile and record the codec, dimensions and presence of audio.
Compare idle, a single LRF, two synchronized players and a compatibility
conversion. The session's authenticated `/api/metrics` returns cumulative
process CPU seconds including completed child jobs and the largest peak
RSS among parent and workers. In the local page's developer console use
the following expression at each boundary. Never share credentials.

```js
await fetch("/api/metrics", {
  headers: { "X-Review-Token": sessionStorage.getItem("token") }
}).then(response => response.json()).then(value => ({ wall: performance.now()/1000, ...value }))
```

Divide the change in CPU seconds by elapsed seconds and multiply by 100
for percentage of one core. Finish pending conversions before sampling.
Measure browser and helper processes separately. GPU load and hardware
video decoding are outside these CPU counters. Keep screenshots, exports,
catalogs and measurements outside the repository.

## Reversible cleanup

Use disposable media for every write. `python -m unittest -v tests.test_cleanup`
exercises a local server, a synthetic volume and fresh journals. The real
encoder case combines one Delete and one Trim in a seven-second recording
with audio. Verify a four-second H.264/AAC edit, then Undo and compare
the complete source bytes. A second test interrupts the operation after
a move and reopens the journal in a new service. Also run `tests.test_ranking`
to exercise `plan --json`, a cached run, CLI output and redaction.

The browser test now opens a write-enabled server **only on its generated
temporary folder**. It checks playback of the retained portion, cancellation,
keyboard-only typed approval, a page reload and Undo. Verify the original
bytes after Undo. In separate purge sessions, cancel a preview, remove
the archived edit, rescan, apply a new trim and verify that the final
confirmation requires a separate loss acknowledgment. Check the space
goal report and compare retained edit and reference bytes after purge.

For private measurements, make a consistent SQLite backup of the work
databases into a disposable work directory. Keep the same scanned root.
Use a standard preview session without write flags. Measure an empty or
existing plan first. Save hypothetical marks only into the disposable copy.
Run `pyvidsort plan --volume Trial --max-bytes 0 --json` against that copy.
Check for a complete cached analysis before interpreting the totals.
Compare the input file roster, size, inode, modification and change times
before and after. Separate process startup and ranking from in-session
preview time. Do not include playback CPU in planning measurements.

## Saved marks across queues

Run `python -m unittest -v tests.test_saved_holds tests.test_cleanup tests.test_plans tests.test_purge tests.test_web_plans`.
The regression suite uses disposable files. It marks 1–3.5 s Keep in
one queue and requests deletion of 0–7 s in another. Both an initial
conflict and a Keep added after preview must block the move. The
control allows a disjoint cut without importing another queue's Delete.
Further cases cover a saved comparison reference, a changed file at
the same path, unresolved legacy marks and ambiguous volume roots.

The purge checks reconstruct an older journal that omitted a Keep.
They test refusal before approval and immediately before unlink. Verify
zero credited bytes and byte-identical Undo, even for an interrupted
staged operation.

For the archived edit of a restored trim, each of these must block the
purge: a restored original whose content changed under the same size and
time, an overlapping volume, a Keep, a creator hold or a saved range on
the edit, a protection in the catalog and a hold file in the quarantine
folder. Each one appears at three times: before the preview, between the
preview and the purge, and after the edit has its hidden name. A hold
file must also block during the last checks of the folders. An unfinished
scan is tested before the preview and between preview and purge. A
companion and a failed scan of the clip in the catalog are tested before
the preview only. After each block ends, the same edit must be purged.
The [Docker benchmark](#measuring-recovery-and-purge)
also adds a Keep after preview on real generated H.264/AAC video. It
checks both copies and requires zero journal entries and no quarantine
folder before clearing the test mark and starting a fresh preview.
See the [native and Docker results](macos-validation.md#saved-marks-across-queues).

## Folders mounted at a second place

`tests.test_second_mount` covers a folder that is mounted at a second place. It changes the
numbers that `Path.stat` reports for the parents of the folder, so it needs no mount and no
root rights. To check a real mount on Linux, give a container the same Docker volume twice,
once with `--mount type=volume,src=NAME,dst=/media` and once with
`--mount type=volume,src=NAME,dst=/nested,volume-subpath=v`. Scan both places, protect a clip
in one and reject it in the other. `plan` must stop in both directions. Then scan the outer
folder with `--no-recursive`, so that it no longer lists the clip. `plan` must still stop, and so must
`purge` for a clip that an earlier version moved to quarantine.

This was checked on 24 December 2026 with Docker Desktop on ARM64, with a volume, for each
kind of saved protection. The first part was also checked with a host folder. For a Keep
segment, a reference segment and a Protected decision, `plan` also stopped after each of
these changes: another folder or a link at the path of the outer folder, a renamed parent
folder, and a new folder or a link with the name of the clip's folder. FAT drives were not
tested.

With 100,000 recordings in another volume, one plan of 32 clips took 0.48 s and its
quarantine 1.23 s on an Apple silicon Mac. Without the check for second mounts, it was
0.03 s and 0.19 s.

### Two paths in one volume

`tests.test_same_file` covers a folder that is mounted twice below the scan folder. A link
stands for the second mount, and the scan sees it as a folder. So the test needs no mount and
no root rights. To check a real mount on Linux, give a container one Docker volume twice,
once with `--mount type=volume,src=NAME,dst=/media` and once with
`--mount type=volume,src=NAME,dst=/media/w,volume-subpath=v`. Scan `/media` with `-r`,
protect a clip in `w` and reject it in `v`. `plan` must stop in both directions, also after a
scan with `--exclude w` and after a scan without the second mount.

This was checked on 24 December 2026 with Docker Desktop on ARM64, with a volume, for each
kind of saved protection. It was also checked with a host folder, for a Keep segment and a
Protected decision. Before the change, each of these clips was permanently removed. After it,
`plan` stopped, `purge` stopped for a clip that the earlier version had moved to quarantine,
and `restore` worked. This also holds for a catalog that the earlier version had scanned.

`tests.test_purge_other_path` covers a mount that is gone when the purge starts. On the same
day this was checked with bind mounts of one file on an ext4 volume. The clip was in quarantine,
was protected under its other path, and the mount was removed before a new scan. Before the
change, the purge removed the clip for each of five kinds of protection, with the same and with
another file name. After it, the purge stopped and `restore` worked. The same volume reused the
number of a purged file for a new clip. That clip no longer hides the advice to use
`--close-missing`, and does not stop the purge of the LRF file. On images with Mac OS Extended
and exFAT, a moved file kept its change time.

The same mounts were used for a clip that had changed after its protection, while the other path
was still mounted, and for a second plan and purge after a restore. Each purge stopped. After the
hold was taken back at the other path, the next purge removed the clip. In a container with 5,000
clips and 2,300 holds of a path that is gone, the preview of 32 purges took 0.9 seconds instead
of 0.5, and scan and plan took the same time.

A single file needs its own check, because its second mount still shows it after the move to
quarantine. Give the container `--mount type=volume,src=NAME,dst=/media/w/b.mp4,volume-subpath=v/b.mp4`.
Scan with `--exclude w`, reject `v/b.mp4`, plan and quarantine. Then scan without the option
and protect `w/b.mp4`. `purge` must stop. This was checked on 24 December 2026 without a
protection and with a Protected decision, a favorite, a saved range and a Keep segment, each
under the same and under another file name. `purge` stopped and `restore` worked.

With 5,000 small files in one volume, an inventory scan took 0.09 to 0.13 s on an Apple
silicon Mac, and a plan of 32 clips 0.10 to 0.11 s, both before and after the change.

## Two previews for the last live copy

Run `python -m unittest -v tests.test_live_survivors` on synthetic files.
The cases include a keeper selected by a frozen plan, a renamed keeper,
a pending LRF after master purge, and a third copy changed during purge
staging. Two trims of identical originals need an independent live
original. Controls check that different lengths skip payload reads,
unrelated content of the same length remains eligible and the CLI
media budget prevents an additional verification read.

Repeat the [Docker recovery benchmark](#measuring-recovery-and-purge)
and the [macOS image run](#native-macos-disk-images). Both issue two
independent single-recording tickets before moving either generated
file. Apply the first, then attempt the second. A valid refusal leaves
the keeper in place with an unchanged stamp, identical contents to the
quarantined original, no new operation directory and an unchanged
journal. A fresh preview must also refuse. The test clears its second
mark before starting a separate purge. See the [measured results](macos-validation.md#two-previews-for-the-last-live-copy).

## Batch and metadata exchange

Run `python -m unittest -v tests.test_batch tests.test_exchange` with FFmpeg and
ffprobe available. JSON jobs support Python 3.9+. TOML tests need 3.11+.
Check that an interrupted import leaves the entire batch unchanged, a
replayed revision is refused, a renamed duplicate remains ambiguous and
XMP never replaces an existing file. See the
[example job](../guide/batch-and-exchange.md).

## Verified archive copies

Use `python -m unittest -v tests.test_archive` with the generated sources and
temporary destinations. Check same-name clips, a linked parent, foreign
output, failed readback, interrupted append, modified prefix, LRF
copying, insufficient space, zero source changes and repeat
verification. Add a tag between an interrupted copy and its resume.
Change each other field of the saved transfer and check that resume is
refused. For a manual check, press Ctrl-C while a large generated file
is copied. Check that the printed manifest names the file as
`interrupted`, then resume. The browser workflow also downloads a CSV
and verifies a confirmed copy. See [the archive
guide](../guide/batch-and-exchange.md#verified-keeper-archives).

On 24 December 2026, the archive of 3,000 clips in one folder was measured
for [#194](https://github.com/kurok/pyvidsort/issues/194), before the change
(commit db8a432) and after it. Each generated file had a few bytes, so the
time is that of the checks. The clips were scanned, saved with `find --save-as`
and marked with `decide --collection NAME --keep --apply`. Then `archive
--collection NAME --dest FOLDER --preview --json` ran twice. The check before
the copy was timed inside Python, once, without the copies. The Apple M5 Max
with macOS 27.2.1 and Python 3.14 used its internal APFS drive and also ran
other jobs.

| Step | Files | Before, wall / CPU s | After, wall / CPU s |
| --- | ---: | ---: | ---: |
| Preview of 3,000 clips, first run | 3,000 | 16.16 / 15.78 | 0.72 / 0.56 |
| The same, second run | 3,000 | 15.53 / 15.27 | 0.58 / 0.57 |
| Preview, each clip with a Sony XML file, first run | 6,000 | 47.34 / 47.14 | 0.68 / 0.64 |
| The same, second run | 6,000 | 45.13 / 45.09 | 0.68 / 0.67 |
| Check directly before the copy | 3,000 | 15.25 / 15.00 | 3.92 / 3.88 |
| The same with the XML files | 6,000 | not measured | 6.59 / 6.57 |

The largest peak RSS of a command was 53,985,280 bytes before and 53,526,528
after, and 58,163,200 and 59,817,984 with the XML files. The check before the copy
still reads the folder once for each clip, so its time grows faster than the
number of clips. `tests.test_archive` counts the folder reads and the name
comparisons instead of the time.

## Creator library

Run `python -m unittest -v tests.test_library` and `python -m tools.benchmark_library`.
The latter builds a temporary synthetic 10,000-entry catalog with identical
basenames across two disconnected volumes. No recordings are opened.
On the ARM64 Mac, a text lookup returned two matching paths in 55.93 ms.
Two normalized keywords found 100 tagged entries in 1.502 ms and 1.276 ms
on repeat. The catalog held 1,724,416 bytes and the sparse review fixture
110,592 bytes. No edit history was simulated for this measurement.

The Chrome check also tests I/O marking, preview cancellation, Unicode
search, seeking to the matched range, undo, editing two checked clips and
narrow-screen overflow. See the [library guide](../guide/library.md).

`tests.test_library` includes a Chrome check when Playwright is installed and
`CHROME_PATH` is set. A clip of 6.7067 seconds must accept an out mark at
its end, and typed ranges that are too long, reversed or empty must show
the reason. For a manual check with real playback, generate a clip at
29.97 frames per second, play it to the end and press O.

## Native macOS disk images

Run `python -m tools.benchmark_macos` from the repository root on macOS.
Read the [test protocol, measurements and recovery runbook](macos-validation.md)
first. This check creates, mounts, unmounts and discards its own 256 MiB
images. The tested exFAT image allows review only. The local folder and
APFS image exercised real purge. Never supply a disk or a folder argument.

## Docker Desktop

Build from the repository root. The image build needs network access.
Runtime tests execute as an unprivileged user with no external network,
published ports, host directories or Docker socket. All test inputs are
synthetic. No personal videos or work databases are needed. The image is
a test environment only. Keep the live review server on the host.

```sh
docker build --target core -f tests/Dockerfile -t pyvidsort:review-core .
docker run --rm --network none --read-only --tmpfs /tmp:rw,nosuid,size=512m \
  --cpus=2 --memory=3g --shm-size=512m pyvidsort:review-core

docker build --platform linux/amd64 --target full -f tests/Dockerfile -t pyvidsort:review-tests .
docker run --rm --platform linux/amd64 --network none --cpus=2 --memory=3g \
  --shm-size=512m pyvidsort:review-tests
```

On Apple silicon the second command pair uses AMD64 emulation. In this
test environment the ARM64 speech package needed a source build. The
native core target omits that optional dependency. The AMD64 full target
installs the audio wheel and runs Chromium with Playwright. The read-only
root in the core test still permits disposable writes beneath `/tmp`.

| Test environment | Observed coverage |
| --- | --- |
| Docker Desktop Linux ARM64, Python 3.13 | 142 passed and 15 optional audio or metadata cases skipped |
| Docker Desktop Linux AMD64, Python 3.13 | 153 passed, four optional metadata cases skipped and Chromium workflow passed |

The native macOS ARM64 suite passed 153 of 157 tests with four optional
metadata skips after optional suggestion review. The Chrome check also
passed with a seeded proposal. The dedicated metadata image covers the four skips.
These Docker runs include the purge tests. See the native macOS section
for separate filesystem checks.

A separate 32 MiB temporary filesystem check rejected the cut before creating
quarantine. To repeat it, use the same core image with no host mounts.

```sh
docker run --rm -i --network none --read-only --tmpfs /tmp:rw,nosuid,size=32m \
  pyvidsort:review-core python - <<'PY'
from tests.test_cleanup import CleanupTests
from pyvidsort.cleanup import Cleanup
from pyvidsort.quarantine import VAULT

case = CleanupTests()
case.setUp()
try:
    case.session.mark(dict(case.body, choice="delete"))
    plan = Cleanup(case.session, True).preview()
    assert not plan["files"] and "Insufficient free space" in plan["blocked"][0]["reason"]
    assert not (case.root / VAULT).exists()
finally:
    case.doCleanups()
PY
```

The [physical USB test](macos-validation.md#recovery-across-a-physical-usb-reconnect)
combined a software interruption with recovery after a read-only cable
pull. The APFS image was detached before removal. Power loss during an
active write and non-Chromium playback remain untested. The exFAT
results above apply only to the tested macOS driver.

### Changes during final purge checks

Run `python -m unittest -v tests.test_purge tests.test_live_survivors`. The tests
use generated files and a real operation journal. They change the
mount path, archive, hold markers, live or archived LRF, master keeper
or decision after staging. Check zero removals, no credited logical
bytes, consumed confirmation and byte-identical Undo of the staged
item. For a replaced folder, return the original folder before Undo.
An already purged master stays purged when recovering its LRF.
Rejecting the master keeper during the LRF checks must block LRF removal
even when a third identical master exists.

The `close_missing` tests stop purge between the real unlink and the
last journal write. Check that new plans are blocked before the entry
is closed and accepted afterwards, that no file changes and that the
entry becomes `missing` without a space credit. The command must refuse
a file moved inside or outside the scanned folder, both names, a
replaced or absent quarantine folder, a changed manifest, a hold, an
offline or replaced drive and a changed survivor. The test for a file
outside the scanned folder uses the real file ID lookup only on macOS.

The quick browser path can reach purge without a frozen survivor. Test
the only matching peer marked Reject, another eligible live copy and
a late rejection that requires a new approval. The automated macOS
driver also adds a [late hold](macos-validation.md#late-hold-after-purge-staging)
to its disposable quarantine and verifies recovery before a new run.

### Changes during a journal write

Run `python -m unittest -v tests.test_cleanup tests.test_plans tests.test_purge` on
generated inputs. The tests save the real local intent before injecting
each change. On the previous implementation, a new hold, a moved
survivor, lost reserve, a reused root or a replaced quarantine folder
could each leave the source outside its expected live path. Each must
now stop the first move. Check that an old approval cannot be replayed.

Also check a missing LRF survivor before the first paired move, a
changed staged edit, space loss after moving the original, a changed
root during Restore and an archive swap before purge staging. In the
space-loss case, Undo must still restore the original byte for byte
without publishing an edit. See the
[native APFS test](macos-validation.md#low-space-after-the-journal-commit)
for actual space pressure after the journal write.

On ARM64 Docker Desktop the [benchmark below](#measuring-recovery-and-purge)
restored an interrupted move in 0.00649 CPU seconds. The duplicate
quarantine consumed 8,192 bytes. Its separate purge freed 9,166,848
bytes and took 0.01122 CPU seconds. The trim consumed 1.68324 CPU
seconds for rendering and quarantine. After purge the edit saved
6,373,376 bytes net. The driver decoded the final picture and sound.
The anonymous volume measures Linux filesystem changes inside Docker.

### Measuring recovery and purge

Use an anonymous Docker volume for the generated recordings and a separate
temporary filesystem for the work databases. Do not bind mount a host
folder. The container exits after checking the resulting media, and
`--rm` discards its anonymous volume.

```sh
docker build --platform linux/arm64 --target core -f tests/Dockerfile -t pyvidsort:purge-core .
docker run --rm --platform linux/arm64 --network none --cpus=2 --memory=2g \
  --read-only --tmpfs /tmp:rw,nosuid,size=512m \
  --mount type=volume,destination=/home/reviewer \
  pyvidsort:purge-core python -m tools.benchmark_purge
```

The [benchmark](../../tools/benchmark_purge.py) generates a 16-second 720p
H.264/AAC recording and a byte-identical copy with a different inode.
It interrupts the operation just after moving the original, opens a new
recovery session and verifies every restored byte. It then quarantines
and purges the duplicate. Finally it cuts 2–12 seconds from the remaining
recording, acknowledges the loss of the master, purges it and decodes
the resulting video and audio with FFmpeg. The synthetic driver can
approve only the files it generates in its temporary directory.

| Stage | Wall seconds | CPU seconds | % of one core | Available space change in bytes |
| --- | ---: | ---: | ---: | ---: |
| Interrupt after rename | 0.00973 | 0.00538 | 55.27 | −12,288 |
| Restore original | 0.00413 | 0.00375 | 90.76 | 0 |
| Quarantine duplicate | 0.00831 | 0.00454 | 54.58 | −8,192 |
| Verify duplicate and survivor | 0.00643 | 0.00643 | 100.04 | 0 |
| Recheck and purge duplicate | 0.01101 | 0.01015 | 92.21 | +9,166,848 |
| Render edit and quarantine original | 1.24608 | 1.64756 | 132.22 | −2,789,376 |
| Verify master and edit | 0.00461 | 0.00461 | 100.07 | 0 |
| Recheck and purge master | 0.00912 | 0.00843 | 92.44 | +9,166,848 |

In this Docker Desktop ARM64 run each original contained 9,164,045 logical
bytes and occupied 9,166,848 allocated bytes. The duplicate purge moved
available space from 443,880,595,456 to 443,889,762,304 bytes. Including
the earlier quarantine overhead, the duplicate workflow gained
**9,158,656 bytes**. The 2,671,230-byte retained edit and supporting files
reduced the full trim gain to **6,377,472 bytes**, measured from
443,889,762,304 before rendering to 443,896,139,776 after purge. A second
run produced the same purge deltas and net trim gain.

CPU seconds include the process and completed child processes, including
the encoder. Divide by elapsed seconds and multiply by 100 for percent of
one core. Parallel work can exceed 100%. Generation, scanning and final
decode are outside the reported stages. Millisecond timings on warm files
vary. Available bytes come from the volume's filesystem in the shared
Docker VM. Background writes, block allocation and snapshots can change
the results. These measurements cannot predict host disk image shrinkage
or performance on a physical USB drive.

Run `python -m unittest -v tests.test_purge` in the core image to check the
failure paths separately. The tests simulate a lost drive identity,
an interrupted purge before and after unlink, a changed survivor during
staging, ticket replay, missing decision history and unrelated neighbors.
See [ADR 0010](../decisions/0010-permanent-purge.md) for the recovery
boundary.

## Keyword attribution

Run `python -m unittest tests.test_exchange tests.test_suggestions` and the browser
check. The generated embedded and XMP examples verify source bytes and
origin separately. A preexisting “CAFÉ” remains manual after importing
“café”. A newly imported “夕日” receives XMP credit. JSON and CSV
imports into new review stores both record imported sources.
The range note tests cover conflicts, both merge choices, notes added
after an import without private fields and ranges that differ only in
their notes. An import without `--private` must not mention them.

A second test accepts a corrected model suggestion, clears the proposal
list, merges terms and undoes the merge. With media reads forbidden,
the terminal and library must agree on both labels and revisions while
the drive is disconnected. A stale request fails. The browser test
expands **Keyword sources** after accepting a suggestion and after a
manual bulk edit. Undo hides the panel when no clip labels remain.

## Embedded keyword compatibility

The optional metadata target includes ExifTool, MKVToolNix and MediaInfo.
It runs eight tests with no network or mounted host files.

```sh
docker build --target metadata -f tests/Dockerfile -t pyvidsort:metadata .
docker run --rm --network none --read-only --cpus=2 --memory=1g \
  --tmpfs /tmp:rw,nosuid,size=256m pyvidsort:metadata
```

All eight passed in Docker Desktop on Linux ARM64. The [matrix](../embedded-keywords.md)
records versions and fields. Check cancellation, a changed title, a simulated
packet mismatch, a publication race, space loss during staging, single and
multiple keywords, conflicting tags, timecode, HDR rejection and separate
rescan identities. Five tests skip where optional writers are absent.

The MKV test sets two fixed track IDs on a generated file before scanning.
Each ID occupies seven significant bytes in an eight-byte field. On the
original exporter the tagged copy failed verification despite matching
numeric targets. The test now checks both target IDs after export. A
second test reassigns one tag during staging and requires refusal, an
empty destination and unchanged source bytes.

## Frozen terminal plans

```sh
python -m unittest -q tests.test_plans tests.test_cleanup tests.test_purge
python -m tools.benchmark_macos
```

The second command requires macOS and generates disposable disk images.
The [CLI results](macos-validation.md#frozen-cli-workflow-on-macos)
include two complete restore and purge trials and two exFAT refusals.
The 13 plan tests cover saved segment edits, whole-clip decisions, explicit
last-copy isolation, selection, approvals, plan modification, deadlines,
no-space preflight, companion or keeper changes, interrupted moves,
conflicts and partial batch restore. No test accepts a personal media path.
See the [interactive and unattended workflows](../guide/cleanup.md).

## Labeled visual and storage review

Run `python -m tools.benchmark_similarity` on a machine with FFmpeg,
ffprobe and the quality extra. Seven six-second generated clips include
three versions of one picture sequence (a scaled re-encode and a second
soundtrack), two different subjects crossing the same backdrop, one
unrelated pattern and a black clip. Three positive pairs were labeled
before comparison. The black clip provided insufficient evidence.

The initial macOS ARM64 run found the three true pairs and incorrectly
flagged the two takes with one backdrop. Precision was 75% and recall
100% in 15 comparisons. The changing edge positions never coincided in
that false positive. The subsequent rule in [ADR 0017](../decisions/0017-storage-review.md)
moved that pair to `weak_pairs`. On the **same development set** the
repeat run had three true pairs, no false positives among the primary
candidates and no missed labeled pair. This is a regression result.
Independent footage is needed for an accuracy estimate.

| Operation | Elapsed s | CPU s including children | Decoded samples |
| --- | ---: | ---: | ---: |
| Cold visual matching | 0.4800 | 0.4708 | 21 |
| Warm coverage report | 0.0384 | 0.0373 | 0 |
| Storage review with optional technical checks | 0.3676 | 0.3691 | 80 |

The catalog occupied 40,960 bytes after all passes. Preview cache and
changed sources were both zero. The alternate soundtrack stayed
unverified. A 20 GiB goal retained its full gap because there were no
exact copies. The review pass reused the visual samples and ran separate
quality windows. `tests/test_priority.py` covers sparse keyframes, slow seek
failure, VFR, rotation, HDR markers, a short dark leader, audio conflicts,
held paths, distinct totals, report order and CSV or JSON export.

## Aligned comparison and private accuracy

Run the edit checks from a checkout with FFmpeg and ffprobe available.

```sh
python -m unittest -v tests.test_edit_windows tests.test_visual_edits tests.test_edit_cli tests.test_accuracy tests.test_batch
python -m unittest -v tests.test_visual_adaptive tests.test_adaptive_generated tests.test_adaptive_cli
```

The [generated LRF case](../../tests/test_edit_cli.py) writes three six-second
24 fps clips in a temporary folder. It replaces frames 64–66 or
141–143 with white and compares all three pairs. Check that the
ordinary aligned pass finds three candidates, the extra pass locates
the edits and a repeat with a zero-byte budget returns the same ranges.
[Decoder tests](../../tests/test_edit_windows.py) cover native timestamps, malformed
output and incomplete tails. [Pair tests](../../tests/test_visual_edits.py) cover
cache reuse, isolated differences, a missing anchor and time budgets.

The [longer generated case](../../tests/test_adaptive_generated.py) builds 35-second
24 fps recordings and LRF companions. Frames 383–385 change across
the 16-second boundary, just before the middle window. The fixed
comparison keeps the edited pairs. Adaptive screening must locate
the insert in both, keep the unchanged pair, ignore an unrelated clip
and repeat with no media budget. [Synthetic checks](../../tests/test_visual_adaptive.py)
cover many changes over a simulated hour, failed previews, incompatible
durations, cache invalidation, interrupted comparisons and source changes.

For a prepared, labeled worksheet, run the same selection twice with
`python -m tools.evaluate_accuracy "$root" "$sheet" --aligned` and
`python -m tools.evaluate_accuracy "$root" "$sheet" --check-edits`.
To measure full-timeline screening on the same worksheet, also run
`python -m tools.evaluate_accuracy "$root" "$sheet" --adaptive --max-seconds 240`.
Compare [the paired long-recording trials](accuracy.md#adaptive-checks-on-long-recordings).
Use `--limit` only when preparing the worksheet. The evaluator
keeps whole-sequence precision separate from the extra review counts.
See the [camera controls](accuracy.md#bounded-edit-checks).

```sh
python -m unittest -v tests.test_accuracy tests.test_inventory tests.test_batch
python -m tools.benchmark_signals
python -m tools.benchmark_signals --aligned
```

Use the audio environment for the complete generated signal benchmark.
It runs both automatic preview selection and original-only decoding.
Compare the visual hits, false matches, misses, CPU seconds and actual
source counts. Both methods should keep audio unverified. The
[shifted keyframe case](../../tests/test_inventory.py) transcodes a nine-second
clip with different keyframe intervals. Tests cover independent cache
reuse, selecting two paths, preview preference, an empty read budget,
a decoder timeout and [job resume](../../tests/test_batch.py).

For private footage use [the worksheet procedure and results](accuracy.md).
The [evaluator](../../tools/evaluate_accuracy.py) emits aggregate values
only. A private preparation file is required. Its [tests](../../tests/test_accuracy.py)
exercise a changed master and LRF, mismatched labels, an incomplete
stage, known exact errors, insufficient frames and missing measurements.

`test_all_evidence_after_exact_goal` in [tests/test_observe_review.py](../../tests/test_observe_review.py)
requires FFmpeg and FFprobe with the `fd` protocol, plus FFmpeg's `libx264`
and `aac` encoders.

## Independent generated signals

Use the audio extra, FFmpeg with libx264, MPEG-4, AAC and the fd protocol,
and ffprobe. Run the following from the checkout.

```sh
python -m tools.benchmark_signals
```

Alternatively, build the full test image and use only its disposable
temporary filesystem.

```sh
docker build --platform linux/amd64 -f tests/Dockerfile --target full -t pyvidsort:signals .
docker run --rm --platform linux/amd64 --network none --read-only --tmpfs /tmp:rw,nosuid,size=512m pyvidsort:signals python -m tools.benchmark_signals
```

The [script](../../tools/benchmark_signals.py) accepts no input directories.
It generates sixteen 8 s clips and four LRFs, then checks the byte hashes
and modification times again after both modes and audio ranking. It fails
on a wrong exact group, an incorrect preview source, incomplete results
or changed inputs. Visual candidates, missing evidence, per-signal errors
and conditional estimates on retained ranges remain visible in the report.
A visual false positive is a measured outcome. Keep it in the record even
when exact comparison succeeds.

The fixtures use seeded colored tiles and a moving foreground. Their
labels were set before comparing the two modes. This set is separate
from the seven examples used to develop the changing-edge rule. See the
[results and limitations](walkthrough.md#generated-signal-trial).

## Different takes on the same background

Use the same dependencies or the full test image above. The
[region benchmark](../../tools/benchmark_regions.py) needs no input folder.
The full image includes the script. Run it without mounting any host directories.

```sh
python -m unittest -q tests.test_change_regions tests.test_batch
python -m tools.benchmark_regions
python -m tools.benchmark_regions --seed 1771
```

Each seed generates four textured backgrounds, two motion paths per
background, a smaller export per take and four LRFs. The benchmark
compares every mode on the same files. It checks source selection,
unchanged inputs and identical results with zero new frames on a
zero-byte repeat. Compare `primary`, `weak_true` and `weak_other`
against the [recorded results](accuracy.md#similar-backgrounds).
The default is three samples per clip. Repeat with `--samples 4` or
`--samples 5` to measure the effect of extra observations. Accuracy
counts can vary with FFmpeg and sampling position.

## Optional local vision model

Run `python -m unittest -v tests.test_mlx_runtime tests.test_model_memory tests.test_model_runtime tests.test_suggestions tests.test_shared_samples` on
macOS or Linux. These tests use generated video and simulated model
responses. The shutdown checks start a Python server stand-in with
a child that ignores SIGTERM and holds a temporary file lock. Both
Ctrl-C and an early server exit must release the lock and remove the
temporary home. No Ollama installation or weights are needed.

Chrome checked timestamp seeks, cancellation, acceptance, dismissal and Undo.
The native Ollama preview skipped with zero frames when the executable
and store were unavailable. The MLX checks below used installed weights.

### Live MLX check

On Apple silicon with FFmpeg, the quality extra and the installations
described in [local tags](../guide/local-tags.md#gemma-4-with-mlx), run

```sh
python -m tools.benchmark_mlx --model gemma4-fast --max-mib 8192
python -m tools.benchmark_mlx --model gemma4-fast --max-mib 8192 --apply
python -m tools.benchmark_mlx --model gemma4 --max-mib 24576 --apply
```

The [benchmark](../../tools/benchmark_mlx.py) accepts no media paths. It
generates a four-second test pattern as a master and a smaller LRF,
then checks one Keep decision and model preflight. With `--apply` it
also caches a sample, runs one picture request with a zero-byte media
budget and repeats the job. It verifies source bytes, pending evidence,
unchanged approved keywords, process group exit and repeat reuse.

On an Apple M5 Max with 128 GiB, macOS 27.2.1, Python 3.14.10,
mlx-vlm 0.8.6 under Python 3.12.12 and 4-bit Gemma 4, the following
single runs with the original `visible-mlx-v1` request included worker
startup, inference and release. CPU
includes completed children. OS caches remained enabled.

| Model | Wall s | CPU s | Peak group RSS bytes | Peak MLX bytes | Repeat wall s |
| --- | ---: | ---: | ---: | ---: | ---: |
| E4B | 2.2243 | 3.2039 | 5,943,312,384 | 5,981,406,715 | 0.6425 |
| 31B | 4.5821 | 5.3325 | 19,323,191,296 | 19,609,749,776 | 0.6390 |

The two memory measures overlap. Both models reused the LRF sample
without a fresh decode. E4B proposed three words for the artificial
pattern, while 31B returned empty lists. No proposal became a keyword.
The process groups exited after preview, first use and repeat. Two
existing local services remained healthy. These runs measure runtime
behavior on one generated image. Keep manual tagging as the low-power
recommendation pending a timed, independently labeled creator trial.

A separate 1024 MiB run skipped E4B before sampling. A timed interrupt
during a live request removed the temporary worker directory and left
no proposals or completion marker. The same clip succeeded on retry.
The [automated checks](../../tests/test_mlx_runtime.py) cover model changes, missing
weights, text-only configuration, invalid output, admission, deadline,
cancellation, repeat reuse and refusal without network isolation.

### Constrained MLX output

On the same Mac, the first multi-clip check used two cached pictures
per clip on four unprotected recordings with paired LRFs. Each model
completed three clips. E4B returned a term outside the allowed list.
31B exceeded the per-category limit. The client rejected both results.

With `visible-mlx-v2` and llguidance 1.11.0, both models completed all
four clips with the same sample selection. For a comparable private
check, use a fresh work directory for each model and the same four
reviewed clips. Cache the pictures with `analyze --cache-samples
--cache-mib 2`, then follow [the MLX commands](../guide/local-tags.md#gemma-4-with-mlx)
with `--frames 2 --limit 4 --max-bytes 0`. Check for eight cache
hits, zero fresh decodes, no errors and successful worker shutdown.
Repeat the job and check for four reused clips. Keep all reports private.

The one-picture generated check above was also repeated with v2.
E4B took 3.3841 s and 4.2054 CPU seconds. 31B took 5.2295 s and
6.1083 CPU seconds. At 00:02 E4B still suggested “river”, “water”
and “wide shot” for a pattern with no river or water. 31B returned
no terms. No proposals entered the keyword index. The 1024 MiB refusal,
live interrupt and successful retry also passed on v2.

### Model memory guard

Run `python -m tools.benchmark_model_memory` on macOS or in the ARM64
Docker Desktop core target with two CPUs, 2 GiB RAM, a writable temporary
directory, no host mount and no external network. The script starts a
disposable Python HTTP server and worker in a dedicated group, verifies
startup and sets a threshold 30 MiB above their rounded-up combined RSS.
It exercises the live guard directly, after the point where a real model
would need to pass the separate size check. Each trial begins with two
idle seconds. A loopback request then makes each process allocate another
20 MiB while the HTTP client waits. The trial verifies termination of the
server, release of the worker's lock and cleanup of the temporary home.

Medians of three generated trials per environment follow. Each idle
interval included eight samples counting the first reading. CPU is
the controller process time during the idle interval, including the
sampling and log reader threads. Request time runs from sending the
test request through shutdown and excludes the later lock check.

| Environment | Idle RSS bytes | Limit MiB | Peak RSS bytes | Idle CPU seconds | CPU share of one core | Request through shutdown |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| macOS ARM64 | 45,629,440 | 74 | 87,687,168 | 0.0051 | 0.26% | 0.037 s |
| Docker Linux ARM64 | 32,956,416 | 62 | 75,300,864 | 0.0082 | 0.41% | 0.036 s |

All six trials interrupted the request. Timing depends on when pressure
begins within a sampling interval. These figures describe a small idle
controller and two synthetic processes. The test uses no images, weights
or catalog. A live model can incur very different CPU and memory costs.

### Shared sample benchmark

Run `python -m tools.benchmark_samples` from a checkout with FFmpeg
and ffprobe. The script generates four eight-second 960×540 H.264
masters with corresponding 320×180 LRFs. Each of four paired trials
uses new catalogs and alternates which path runs first. The OS file
cache stays enabled. Both paths take three visual samples per clip
and prepare two tag inputs per clip. The simulated model returns a
fixed label. No model is installed or contacted. The script checks
that timestamps, coverage, source contents and modification times match.

The table gives median CPU and elapsed seconds for analysis plus
preparing tag inputs, excluding scan, fixture creation and real inference.
The child process CPU counter includes FFmpeg and ffprobe. The macOS
trial used an Apple M5 Max, macOS 27.2.1, Python 3.14.10 and FFmpeg 9.0.2.
The Linux trial used the ARM64 Docker Desktop core target with two CPUs,
2 GiB RAM, disposable storage and no network. Run its default test
command with `python -m tools.benchmark_samples` as the override.

| Environment | Pictures retained | CPU seconds | Elapsed seconds | Catalog bytes | JPEG bytes |
| --- | --- | ---: | ---: | ---: | ---: |
| macOS | No | 0.632 | 0.642 | 24,576 | 0 |
| macOS | Yes | 0.384 | 0.392 | 32,768 | 93,960 |
| Linux ARM64 | No | 1.162 | 1.145 | 24,576 | 0 |
| Linux ARM64 | Yes | 0.708 | 0.699 | 32,768 | 93,952 |

Both paths sampled 12 frames during analysis. The cache avoided
eight further decodes and four probes. Tag input preparation read
62,446 local JPEG bytes on macOS and 62,412 on Linux. Its media budget
charge fell from 1,765,845 bytes to zero. The charge is a conservative
input-size estimate. Physical USB reads were unavailable. Process and
child peak RSS high-water marks were 94,830,592 bytes on macOS and
136,466,432 on Linux across the sequential runs. The counters include
fixture generation and cannot isolate the memory cost of a single pass.

The separate integration test launches a temporary Python loopback API
with a fake model inventory. It checks preflight, model sizing, a zero
media byte budget, one image per request and process exit. Damaged or
linked pictures, changed sources, pruning, forced refresh and batch
resume are covered. No model quality claim follows from these tests.

### Measuring inference before review

Use [the cost report](tagging.md#measure-usefulness-privately)
on one completed job before interpreting any manual or assisted timings.
`python -m unittest tests.test_tag_workflow.InferenceCostTests` checks incomplete
rosters, repeated IDs, failed shutdown, nonpositive or excessive allocation
peaks and the omission of private fields. The tests also change the
prompt on a valid zero-proposal report, swap the model between
runtimes and remove MLX fields from a report with an unknown model.
All three changes must fail without a cost summary. The original
MLX prompt and supported local Ollama reports remain valid for cost.

The following local measurement used the MLX worker in
[PR #45](https://github.com/kurok/pyvidsort/pull/45) with `visible-mlx-v2`,
mlx-vlm 0.8.6 and llguidance 1.11.0 on an Apple M5 Max with 128 GiB.
Four recordings were selected outside the independent labeling sample.
Both models used copies of the same disposable catalog, including
scripted Keep decisions confined to the trial. Each model saw the
same two cached LRF frames per clip with a zero-byte media budget.
The catalog occupied 49,152 bytes and the 12 cached JPEGs took
97,221 bytes. Preparation and human review are excluded from timing.

| Model | Clips | Proposals | Wall s | CPU s | Peak group RSS bytes | Peak MLX bytes | Repeat wall s |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| E4B | 4 | 40 | 6.5792 | 6.1430 | 6,452,363,264 | 5,981,406,715 | 0.5753 |
| 31B | 4 | 35 | 23.4752 | 10.5299 | 19,661,914,112 | 19,610,339,600 | 0.5937 |

Each review database grew by 12,288 bytes. Both jobs decoded zero
additional frames, released their workers and reused all four results
on repeat. GPU utilization was unavailable. All proposals stayed pending
and keyword searches returned none of them. The models suggested 48 distinct combinations of
clip and term, with 27 in common. Agreement cannot establish
correctness. No manual timing or human labels were collected. Source
and existing work file stamps matched after the trial. No footage,
labels or private paths were published.

On 22 December 2026 we repeated this four-clip check against the
inference-only CLI. The E4B run used 6.6416 s elapsed and 5.5303 s
CPU for 40 proposals. The 31B run used 24.5108 s elapsed and 9.8433 s
CPU for 35 proposals. Both clean cost reports matched the in-process
results. Changing the prompt or substituting an unknown model and
dropping the MLX measurements stopped scoring in all four altered
reports. The original recordings and existing work files kept their
stamps. These checks measure report validation and inference cost.
The proposals remain unverified.

### MLX worker regression checks

Run these checks with disposable bundles, model doubles and local
protocol workers. No installed model or camera footage is needed.

```sh
python -m unittest -v tests.test_mlx_inventory tests.test_mlx_worker tests.test_mlx_runtime \
  tests.test_auto_runtime tests.test_model_runtime tests.test_model_memory
```

Verify that unchanged inventories avoid repeated JSON parses after
admission and keep the existing model digest. Test a changed file
during admission, a change to just the file status time, an invalid
config, added or removed files, symlinks and empty files. Check the
rendered prompt and decoder grammar on different images with the
same instructions. Each call needs a fresh matcher, including when
the installed library lacks a clone method.

Compare auto previews just below and at 24,576 MiB. Verify that an
unknown or lower system capacity, or a bundle that cannot fit the
larger working allowance, keeps the library defaults. Otherwise
check the requested 128 MiB threshold in both worker environments
and the increased estimate. Vary the parent environment and confirm
standalone jobs are unaffected. Changing the budget alone must not
invalidate completions.

Simulate `EPERM` on a post-wait kill and on a signal-zero check. Allow
31B only after the E4B leader was reaped and the group check reported
`ESRCH`. Test a visible group and a persistent denial separately. A
failed check must keep an escalated clip pending further inference.
Check the remaining-deadline limit, cancellation and previous errors.
Do not grant extra macOS privileges to make a failing test pass.

For a [paired performance check](tagging.md#worker-cpu-and-shutdown),
follow the [private comparison](#selective-gemma-checks) below. Use
the same two cached pictures, weights and policy for each clip, with
separate copies of the initial catalog. Reverse the order for a second
pair. Compare the model, reasons, terms, categories and source times
per clip. Record total CPU seconds including children, wall time,
sampled peak group RSS, MLX peak allocation and warm reuse. List
failed jobs separately. A change in parent CPU alone cannot establish
a reduction in inference CPU.

Freeze independent reference labels before scoring. Test searches
against a disposable catalog for each version, applying predicted
keywords only to those catalogs. Take the numbered copies offline,
check each full result set against the stored tags and the reference,
then restore the copies and verify their hashes. Preserve the originals,
their existing catalog and pending proposals throughout.

### Combined Gemma checks

Run `python -m unittest tests.test_tag_routing tests.test_auto_runtime tests.test_auto_scores tests.test_mlx_worker`
and the [browser check](#local-browser-review) with synthetic data.
Verify that the final producer rechecks only eligible pictures,
restores v3 on the next recording and uses the same picture bytes
for both calls. Check empty selections, warm runs, a rejected reply,
retry, full rollback of the failing clip and all earlier policy fingerprints.
Exercise alternating prompts, schema changes and a decoder that
cannot supply an independent clone.

Test a picture with three subjects before adding water and trail.
Compare each non-target word, category, source, time and producer
with v3. Keep water and trail from either prompt. Confirm that a
landscape on different frames is insufficient. Even with agreement,
exclude a v3 bicycle, cycling and point of view combination from
landscape. Remove each cue in turn to verify the boundary. Reject
contradictory proposals in either row order. Reject reports with
inconsistent prompt evidence and impossible terrain counts, including
a required check that adds no tags. Check the library timestamp buttons
and grouped previews with and without per-moment prompt information.

For a [private comparison](tagging.md#combined-terrain-review),
use the [terrain procedure](#terrain-tag-checks) with separate fresh
catalogs for v3, v4 and v5. Keep input checksums, sample times,
weight identities, device limits and frame counts fixed. Compare
v3 and v5 routing reasons and final producers, every non-target
timestamp, and every approved offline query result. Report additional
v4 calls separately from the number of clips sent to 31B. Include
both the difficult examples and a separate sample outside prior tests.

### Terrain tag checks

Run the [policy checks](#gemma-evidence-checks) and
`python -m unittest -v tests.test_mlx_runtime`. Test switching from
`clip-evidence-v3` to `clip-terrain-v4` and back. Check the actual
request text for both workers, the standalone prompt, empty previews,
completion reuse and rejected combinations of prompt, policy and
producer. The published prompt checksums guard the cache identities.

For a private [terrain comparison](tagging.md#water-trail-and-landscape),
choose cases with visible water, a path or an open vista, plus ordinary
roads, cyclists and buildings. Keep the difficult examples used to
refine the prompt separate. Shuffle the test frames and remove filenames
before independent labeling. Freeze both prompt text and labels before
comparing them. Keep the same JPEGs, model files, frame count and
memory budget. Measure CPU seconds, elapsed time, sampled worker RSS
and peak MLX allocation separately. Check the number of 31B reviews.

Use the disposable offline replay below. Query the three focus terms
even when no clip carries one of them. Report correct, missed and extra
clips for each term. Count exact and nonempty correct results over
reference terms only. A narrower label can remove useful matches along
with mistakes. Include changes on the other terms and report any overlap
with earlier trials.

### Gemma evidence checks

Run `python -m unittest -v tests.test_tag_routing tests.test_auto_runtime tests.test_auto_scores`
on synthetic inputs. Check both private workers' request text and the
version reported on empty, preview, apply and warm runs. V1 and v2
must keep their existing fingerprints. Switching between v2 and v3
must run inference once per eligible clip even with the same weights
and JPEGs. Reject reports with an unknown policy, a missing policy
or the wrong policy and prompt combination. Include reports whose
proposal rows agree with a forged prompt. Standalone Gemma must reject
the auto-only prompt in the evaluation tools.

For a [private comparison](tagging.md#evidence-prompt-comparison),
keep previously inspected examples separate. Select new eligible
recordings before looking at predictions. Start each policy with a
copy of the same closed catalog and use the [cached picture procedure](#selective-gemma-checks)
below. Compare `--auto-policy clip-coverage-v2` with
`--auto-policy clip-evidence-v3`. Alternate which policy runs first.
Freeze the prompt before scoring the new set. Ask independent raters
to label the same pictures using the original vocabulary, without
predictions or filenames. Combine each rater's terms per recording
and require two of three votes. Compare both recovered and newly
missed terms, removed and new extras, and the number of 31B reviews.

Preview and accept all raw proposals only on **disposable copies**
of the test catalogs. Capture the resulting words, undo the batch
and verify the original pending state. Replay the words on numbered
camera preview copies. With only those copies offline, query every
reference term with `find --offline-only --tag`. Verify the full result
sets against saved words. Separately count exact matches to the
reference and queries with at least one correct clip. Restore the
copies and check hashes. Never use automatic acceptance in the
creator's real catalog.

### Selective Gemma checks

Run these tests with synthetic pictures and protocol workers. They
require no weights or camera files.

```sh
python -m unittest -v tests.test_tag_routing tests.test_auto_runtime tests.test_auto_scores \
  tests.test_mlx_runtime tests.test_suggestions tests.test_shared_samples tests.test_tag_workflow tests.test_tag_retrieval
```

Check the half-overlap boundary, disagreement between nonadjacent
frames and empty categories. Verify that a batch with no routing cues
skips the second worker. Reject swapped configurations, shared weights, changed
sources and changed replay bytes. Simulate failed 31B inference and a
successful empty answer separately. Check dismissal undo both within
one completion and after a later completion with identical inputs.
The scorer must reject mismatched producers, invalid reasons, incorrect
escalation counts, missing worker shutdown and inconsistent memory totals.

Check the [coverage rules](../decisions/0043-gemma-coverage.md) with
one to three frames. A repeated tag counts once. Test the boundary
between five and six words, active and quiet scenes, and scale alone
versus scale plus viewpoint. When an original trigger fires, neither
coverage reason should appear. Reject a coverage reason on v1 and mixed
reasons on v2. A v1 completion should stay warm with its own policy
and trigger a fresh prediction after switching policies.

For a [private comparison](tagging.md#selective-review-results)
choose a new sample before opening labels. Work outside the checkout.
Run a light scan and use disposable Keep decisions. Cache three LRF
samples per clip with `analyze --cache-samples --cache-mib 4` and copy the
closed work directory once per mode. Use the same two validated frames
in every pass. Run the [preview and apply commands](../guide/local-tags.md#e4b-first-with-selective-31b-review)
with `--max-bytes 0` to block new video seeks. Require 32 reused frames
on 16 clips, no errors and worker shutdown. Check each fresh report
with `python -m tools.evaluate_tags --inference-only REPORT.json`.
Repeat in place to check that no fresh predictions appear.

For a four-way comparison, run `gemma4-fast`, `gemma4` and two
`gemma4-auto` jobs. Use `--auto-policy clip-disagreement-v1` and
`--auto-policy clip-coverage-v2` in separate fresh auto catalogs.
Compare original and new routing by clip ID. Check that every clip sent
to 31B by v1 also goes there under v2. Count both newly recovered and
lost reference terms, and track changes in extra terms. Report
previously stable clips separately. If checking more recordings by
selecting clips whose routing changed, keep that sample separate from
the general comparison. Selection by this rule overrepresents changes.

Use separate blind votes and one fresh reviewer per condition. Preserve
the frozen reference and keep assisted reviewers blind to the model name.
Replay each decision through the normal commands. Export the resulting
keywords and verify them against the intended edits. On separately
numbered, hash-checked preview copies, put each keyword set in its own
scratch catalog. Hide only the temporary media folder. Run
`find --offline-only --tag WORD` for every reference term and check
the **complete** returned set against both the export and the reference.
Restore the folder and verify all copies come online. Never install raw
model terms in the source library.

### Guided tagging checks

On 30 December 2026, a headless Chrome rehearsal exercised the
[standalone manual pass](tagging.md#time-manual-tagging-without-a-model)
on four generated LRF previews in a temporary folder. The test supplied
a matching worksheet, drove the existing manual controls and blocked
inference. Only the manual stage ran. Both offline queries returned
the expected clip sets, with zero model calls and zero observed source
changes. No report was retained. These scripted actions provide no
measurement of human accuracy or tagging time.

Run `python -m unittest -v tests.test_observe_tags tests.test_tag_workflow tests.test_tag_retrieval`
with the browser environment. The generated Chrome test cancels an
edit, refuses empty or unchanged corrections and applies a real rename.
It interrupts the roster refresh, fails the next clip open and drops
a successful write response. Each retry must read the roster and
reopen the clip without duplicating the write. Check that
the corrected keyword is searchable offline. The scorer tests also
cover malformed reports, repeated proposals and private diagnostics.
Exercise both current model formats with an unknown prompt, an
impossible word or category, mixed LRF and original evidence, repeated
times and an overfull frame. A reviewer can still rename a term to a
word outside the suggestion vocabulary.

The [guided browser trial](tagging.md#guided-browser-trial)
uses independent reference labels and measures two fresh review
catalogs in paired mode. For a rehearsal on macOS, use the
[browser environment](#local-browser-review) and the installed MLX
models. The following commands accept generated inputs only.

```sh
python -m tools.observe_tags --check --model gemma4-fast --first manual
python -m tools.observe_tags --check --model gemma4 --first assisted
python -m tools.observe_tags --check --model gemma4-auto --first manual
python -m tools.observe_tags --check --model gemma4-auto --first manual --auto-policy clip-combined-v5
```

Each check creates four H.264 LRF test patterns, copies them to numbered
MP4 files and runs the reference, manual and assisted steps headlessly
in Chrome. Scripted actions dismiss all proposals and enter two test
keywords across different subsets of the four clips. After taking the
temporary copies offline, the tool checks the returned paths for each
term in both catalogs. The 31B run exercised an empty proposal list.
Both workers shut down and both offline checks passed. The copied files
retained their content and all source file stamps matched.

| Model | Proposals | Inference wall / CPU s | Sampled group peak bytes | MLX peak bytes | Review growth bytes |
| --- | ---: | ---: | ---: | ---: | ---: |
| E4B | 10 | 4.1986 / 4.6777 | 6,435,799,040 | 5,981,406,715 | 20,480 |
| 31B | 0 | 9.8136 / 6.6646 | 19,624,689,664 | 19,610,339,600 | 20,480 |

These are single observations on the same Apple M5 Max with one frame
per clip. Memory readings can overlap. GPU utilization was unavailable.
E4B proposed subjects on a generated pattern, including a bird at 4 s.
A zero-proposal run can still miss relevant words on real footage.
The automated report omits acceptance, accuracy and human timing fields.
It cannot establish which model is useful to a creator.

On 22 December 2026 the guided recovery recheck used the commands
above. E4B returned ten proposals in 5.382 s elapsed and 5.076 CPU s.
31B returned none in 16.762 s elapsed and 11.489 CPU s. Each review
store grew by 20 KiB. Both model workers exited and both catalogs
per model passed the offline lookup check with zero source changes.
These scripted runs measure inference and exercise the empty and
nonempty suggestion paths. The independent tagging trial was not run.

On 23 December the combined policy ran on the four generated clips
in 30.9869 s of inference with 16.1566 CPU s. Sampled group RSS
peaked at 13,668,958,208 bytes. MLX reported 20,701,699,090 bytes.
These readings overlap. Review storage grew 20,480 bytes. Both offline
searches passed, the worker exited and source stamps matched. Zero
proposals and zero terrain frames mean this run checks the guided
workflow only. See the [camera comparison](tagging.md#combined-terrain-review)
for results on real scenes.

For corrections, the test saves a wrong keyword on the first clip and a
change on the second. It returns to the first clip, cancels, refuses an
unchanged word, removes the keyword, undoes that and replaces it. The second
clip must keep its revision and keywords. In the assisted pass it removes a
word from an accepted suggestion after a later save. The export must pass the
scorer and the offline searches. `tests.test_group_suggestions` covers stale
revisions, mixed edits and Undo without a browser. The scorer refuses a
reference set with no keywords in manual and paired reports.

The [browser regression](../../tests/test_observe_tags.py) uses a test model to
dismiss a suggestion on the first clip, confirm it and undo that dismissal
from the second clip. The first clip must reopen without its Reviewed
marker, even though its tag revision is unchanged. The test also switches
back to the first clip while the final pending check is in progress, then
interrupts the check. Only the last clip loses its Reviewed marker. The
counter returns to three of four and the reviewer can retry that clip
without losing earlier decisions.

In a real comparison, each pass's `cpu_seconds` covers the Python tool
and completed children during the timed interval. The running browser
and Playwright driver are outside that CPU measurement. `work_bytes`
counts files in that pass's work directory after the browser step,
before export. It excludes footage, installed weights and the private
worksheet. `session_peak_rss_bytes` is a process high-water mark across
the two passes, taking the larger of Python and any completed child.
The top-level inference measurements use the same fields as
[`--inference-only`](#measuring-inference-before-review). Avoid summing
overlapping costs.

Run `python -m unittest -v tests.test_observe_tags tests.test_tag_workflow tests.test_suggestions tests.test_group_suggestions tests.test_lookup`.
Set `CHROME_PATH` to a Chrome or Chromium executable and install Playwright
to include the browser test. It uses a test model and generated clips.
The AMD64 full Docker target includes this test. The ARM64 core target
skips browser checks. The old export-based procedure remains available
for larger sets or other local models.

### Private tagging comparison

For a private comparison use an existing local model and the
[review commands](../guide/local-tags.md). Use two separate work directories
and the same single volume, starting with the same Keep choices and a
reference manifest like [this example](../../tools/manifest.example.json).
Fill the `tags` arrays before the trial. Use opaque filenames and one
path per labeled clip. Counterbalance the order of the two methods.
Time each from first inspection to the last confirmed label, including
inference and corrections in the assisted pass. Export whole-clip tags
as JSON from both catalogs. Record the assisted `suggest-tags --apply
--json` result and `suggestions list --state all --json` after review.
Use a fresh catalog for each pass, with the same root name, unchanged
files and exactly the same 1–100 labeled clips. Use `--clip ID` repeatedly
to limit the reports when the catalog includes other footage. Set
`--limit` to cover the full set in one assisted run. Each input must
use the same relative paths. Keep clip IDs and proposal IDs private.

The scorer checks volume, path, size and clip version in both exports.
With `tags export --portable`, check that matching SHA-256 values in
both exports and the worksheet give three match counts equal to
`clips`. Change a single hex digit in one copy of a digest and expect
the scorer to stop without printing the digest, path or scores. Omit
the worksheet digest and only the export-to-export count should remain
positive for that clip. [Regression tests](../../tests/test_tag_workflow.py) cover
manual-only and paired trials.

The scorer checks all completed clip IDs against the assisted pass, including
clips with no proposed terms. It requires one resolved review per new
proposal with matching clip, model, digest and prompt, plus valid sample
sources and timestamps.
Skipped, reused, missing, duplicate and pending rows cannot produce an
accuracy result. Earlier reports without `analyzed_clips` cannot establish
coverage. Use a fresh trial for a new measurement.

```sh
python -m tools.evaluate_tags truth.json manual.json assisted.json review.json run.json \
  --manual-seconds "$manual_seconds" --assisted-seconds "$assisted_seconds"
```

The aggregate report counts accepted, corrected, dismissed and inaccurate
proposals, wrong and missed final labels and exact keyword retrievals.
A retrieval succeeds only when the matched labeled paths equal the
expected set for that keyword. CPU includes completed helper processes.
The top-level peak RSS is the larger process high-water mark.
`runtime_memory` separately reports the server group's sampled peak
in bytes, sample count and limit in MiB. Earlier records without this
measurement yield null. Inconsistent figures or a limit stop invalidate
the trial. Review database growth excludes separately reported weights.
GPU readings are unavailable. Keep all input reports private. A simulated
test of the arithmetic supplies no evidence of actual model accuracy.
The test also checks redaction on malformed input, invalid metrics,
a missed keyword when no proposals were made, and mismatched proposal
IDs under the same model digest.

To verify review and retrieval without model weights, run the following
from the checkout with FFmpeg and ffprobe available.

```sh
python -m unittest -v tests.test_group_suggestions tests.test_suggestions tests.test_tag_workflow
```

The browser check also exercises **Pending suggestions**, selecting a
subset, cancelling, accepting, renaming, dismissing and undoing a group.
Server tests change a recording, proposal evidence and metadata between
preview and confirmation. Each case must stop the whole operation.

The two-catalog test uses generated files with the same basename, a
scripted model response and fixed sample times. After the test moves its
temporary drive directory offline, it compares `find --tag --offline-only`
results with the scorer's `exact_retrievals`. Range keywords complete
one search and add an unexpected clip to another. The test checks
`whole_clip_exact_retrievals` separately and rejects an assisted export
that contains the approved words only on ranges.

For a [manual baseline](tagging.md#measure-usefulness-privately)
use `--manual-only` with the truth, manual export and a positive manual
time. Paired comparisons require both positive wall times and a final
assisted export containing every accepted or renamed word on the right
clip. The assisted time must cover `inference_elapsed_seconds`.
A negative `seconds_saved` means the assisted pass was slower.

## Concurrent worker checks

Run `python -m unittest -v tests.test_workers tests.test_batch tests.test_inspection` on
a machine with loopback sockets. These checks run real subprocesses
and a private browser server over generated inputs. Run test suites
sharing one user and temporary filesystem sequentially. Separate Docker
containers have their own temporary filesystems and can run in parallel.
The competing scan must fail before catalog creation. Recheck after
Ctrl-C and termination of the test holder. A new browser decode must
wait briefly or stop, while an already checked cached frame and a direct
range remain readable. The session admits eight preview requests,
including the active decode. See [ADR 0026](../decisions/0026-shared-worker.md).

The follow-up ARM64 [Docker rehearsal](#measuring-recovery-and-purge)
verified restored bytes and decoded final video and audio. Duplicate
purge took 0.01111 CPU seconds and released 9,166,848 bytes. In the edit
scenario the measured gain from before rendering to after purge was
6,483,968 bytes against 5,727,528 projected. These figures describe
the disposable Docker filesystem only.

## Whole-disk read measurements

Use the [private review setup](#private-review-measurements) below.
For [#7](https://github.com/kurok/pyvidsort/issues/7), choose a folder
on the test drive and a system temporary directory on another disk.
Stop other transfers on that drive. From the checkout run

```sh
python -m tools.benchmark_readonly "$HOME/Movies/pyvidsort-test/input" --limit 16 --scans-only --device-reads
```

Replace the example path with the local test folder. This compares the
same clips on inventory, light and deep profiles. Each profile starts
with an empty catalog and repeats immediately. Filesystem caches stay
enabled. `--scans-only` stops before byte comparison, frame sampling and
the JPEG preview. For the full trial replace it with `--rank` and add
`--sample-storage` if needed.

Check the six entries under `scans`. Record the computer, drive type,
connection and filesystem separately without sharing identifying labels.
Check `complete`, errors, warnings, probes, reuse and sampled frames
before interpreting timings. Inventory must report zero probes, sampled
frames, application reads and charges. A warm scan can probe again on a
filesystem with coarse timestamps. See [read-only image results](macos-validation.md#read-only-profile-comparison).

| Value | Interpretation |
| --- | --- |
| `device_read_bytes` | Change in the whole disk's read counter during a stage, including other processes and read-ahead. Cached data can give zero. |
| `metrics.measured_read_bytes` | Bytes read directly by the application during byte comparison. Decoder activity is outside this figure. |
| `metrics.charged_bytes` | Read budget consumed. A seek can charge an entire file even when only part is read. |
| `device_reads` | Method, connection class, sample count and time spent collecting counters, outside stage timings. |

Do not sum these three byte figures. The benchmark requires one identifiable
disk with a stable counter. macOS uses `diskutil` and `ioreg`. Linux needs
a direct block device with readable sysfs statistics and `diskseq`.
A missing, ambiguous, replaced or reset counter stops the requested trial.
Omit `--device-reads` for unsupported storage, disk images and containers.
No system cache flush, administrative privileges or raw disk access are
part of the procedure.

Run `python -m unittest -q tests.test_device_reads tests.test_benchmark_readonly`
for generated tests, including changed disk identity and a busy preview
worker. The [two internal SSD trials](walkthrough.md#whole-disk-reads)
explain why even an empty catalog can produce a zero disk delta.

## Repeat the USB workload

From the checkout, choose a new local directory on a disk with about
40 MiB free. Use FFmpeg with libx264, AAC and the lavfi source filters.
The generator refuses an existing destination.

```sh
python -m tools.fixtures --usb "$HOME/Movies/pyvidsort-usb-sample"
```

Copy just the generated folder to a new location on the test drive.
Point `usb_folder` at that copy, with both A and B inside. Keep the
temporary directory on the computer. For a read-only trial mount the
test drive read-only after copying. Stop unrelated transfers. Run
the second command separately with the audio extra installed.

```sh
python -m tools.benchmark_readonly "$usb_folder" --usb-trial --sample-storage
python -m tools.benchmark_readonly "$usb_folder" --rank --device-reads --sample-storage
```

Eight H.264 shots run 6–9 seconds each at 24 fps with mono 48 kHz
AAC. Each 1280×720 master has a 320×180 LRF. Folder B duplicates A
byte for byte. Expect 16 masters, 16 paired previews, matching metadata
coverage in all four probe passes and eight exact groups in the second
command. Encoding sizes can vary with FFmpeg builds. An independent
regeneration on the same Mac matched all 32 SHA-256 hashes from the
[physical USB trial](walkthrough.md#read-only-fat32-usb-results).

Run `python -m unittest tests.test_device_reads tests.test_benchmark_readonly`
for guards against payload work on first and repeat inventory and for
fixture layout, destination reuse, probe failures and counter resets.
The automated tests use simulated disk counters.

## Private review measurements

Install the audio extra for ranking and use FFmpeg with fd support.
The generated rehearsal accepts no media paths. The optional second
command uses a private source folder and deletes its separate temporary
catalog when it exits normally.

```sh
python -m tools.benchmark_walkthrough
python -m tools.benchmark_readonly "$HOME/Movies/pyvidsort-test/input" --limit 16 --rank --sample-storage
```

Select 1–20 evenly spaced nonempty clips. A 90 second limit applies to
each stage separately. The exact comparison also stops after reading 1 GiB.
A pair of identical 512 MiB recordings already needs slightly more.
Raise the limits for that stage with `--exact-gib 1-128` and
`--exact-seconds 90-600`.

If the exact comparison stops early, `groups` and `logical_potential_bytes`
are `null`, because the number of duplicates is unknown. `stopped_by` names
the limit, `verified_before_stop` counts the groups already confirmed and
`retry` gives the next step, also printed to stderr. `estimated_read_bytes`
assumes that all `candidate_clips` of equal length are identical. Clips that
differ only near the end can need more, so a second retry is possible.
`protected_clips` counts recordings that the scanner protects, for example
in card folders or with sidecars. They are never compared, even in a
complete run.

Check the top-level `complete` flag before
comparing runs. A partial stage, an error, a warning or a missing
requested first image puts the stage in `incomplete_stages` and makes
the command exit 1 with aggregate diagnostics. Invalid invocations
exit 2. A failed source, inventory or device check can withhold the
report entirely. Each stage with a catalog reports
`catalog_bytes_per_clip` using the selected count as the denominator.
Inspect source mix, budgets and reuse. Omit `--rank` for a lighter run.
The source snapshot covers the directories that the scanner can enter on the
same device, including hidden ones such as `.takes/`. It skips the scanner's
excluded system folders. It checks catalog stamps, without hashing the media. Inspect any
report for privacy before sharing. See the [measured walkthrough](walkthrough.md).

For a [small sample from a large folder](walkthrough.md#selecting-a-small-sample),
run `python -m unittest tests.test_inventory tests.test_scan_disconnect tests.test_accuracy`.
Include names with literal `[`, `*` and `?`, mixed wildcard rules,
an excluded directory and a hold on an LRF. Compare the selected paths,
paired previews and protection reasons before comparing CPU time.

Use `--sample-storage` to observe the active profile at entry, exit and
roughly every 10 ms. Each stage reports samples, worker thread CPU time
and the highest logical byte count observed for each category. Temporary
bytes combine SQLite journals and other work files. The total is the
largest sum observed in a single pass. Avoid adding individual peaks,
which can occur at different times. The sampler contributes to CPU
figures. Omit the option for timing without this overhead. Short-lived
files can escape observation. The initial selection catalog, other
profiles, memory, filesystem overhead and files outside the current
profile are excluded.

`first_jpeg` records time to one in-memory JPEG from a checked LRF or
master, including any earlier failed attempts within a shared ten-second
budget. Only clips covered by warm visual analysis participate. A
separate ranking pass cannot reenable a rejected preview. A missing
image gives `null`. No frame is saved. Run
`python -m unittest -v tests.test_benchmark_readonly tests.test_benchmark_coverage` to check a master without
a proxy, transient journal and cache sizes, symlink exclusion and error
propagation using only generated fixtures.

### Read the benchmark summary

Use a dedicated local folder of copies. To check scan costs quickly,
run the following from the checkout with the environment active.

```sh
python -m tools.benchmark_readonly "$clips" --limit 4 --scans-only --summary --sample-storage
```

The terminal summary goes to standard error. Redirect standard output
to a new private file to keep the JSON report. Omit `--scans-only`
for exact comparison, visual analysis and time to the first JPEG.
Add `--sample-memory` with psutil installed to see sampled peak RSS.

1. Check the sample count and completion status. An incomplete run
   still exits with a failure status. Follow any exact comparison
   retry instructions before interpreting duplicate counts.
2. Read each pass separately. Time is in seconds. Direct reads
   exclude decoder activity. Device reads, when available, include
   other programs. Catalog bytes per clip divide the final catalog
   size by the number of selected clips.
3. Under **Repeat minus first**, look for a negative CPU difference
   if you want to see which stages used less CPU on repeat. Missing
   readings and incomparable pairs have no displayed difference.
   Use [the JSON fields](#compare-first-and-repeat-costs) to check
   which comparisons were possible.

The storage sampler can miss files that appear and disappear between
observations. Cache and temporary files can peak at different times.
Adding their peaks can overstate the space used at any one instant.

#### Summary check with four LRF previews

On 31 December 2026 the [four-clip fixture](#generated-four-clip-check)
ran with `--summary --sample-storage --sample-memory --system-info`
and `--limit 4` on macOS arm64 with 18 logical CPUs and 128 GiB of
RAM. Visual analysis used all four H.264 clips' LRF companions and
reused all four results on repeat.

| Visual analysis | First | Repeat | Repeat minus first |
| --- | ---: | ---: | ---: |
| Elapsed seconds | 0.4455 | 0.0447 | −0.4008 |
| CPU seconds | 0.4441 | 0.0443 | −0.3998 |
| Catalog bytes | 36,864 | 36,864 | 0 |
| Sampled peak RSS in bytes | 39,108,608 | 39,419,904 | +311,296 |
| Sampled peak temporary bytes | 8,720 | 0 | −8,720 |
| Sampled peak cache bytes | 0 | 0 | 0 |

The first JPEG took 0.0255 seconds. The source stamps were unchanged.
Device reads were unmeasured. A creator's review time and storage
target remain separate measurements.

### Compare first and repeat costs

Run the read-only benchmark on a dedicated local test folder. Use
`--scans-only` for a quick check. Add `--sample-memory` with psutil
installed to measure resident memory in each stage.

```sh
python -m tools.benchmark_readonly "$clips" --limit 4 --scans-only --sample-memory --system-info
```

Read `repeat_costs` after checking the overall `complete` flag. Each
value is **warm minus cold**. A negative time means the second pass
used fewer seconds. A positive size means the file or cache grew.
Here, cold means a first pass with this catalog. The operating system
may already have cached some files.

| Field | Difference between the two passes |
| --- | --- |
| `elapsed_seconds` | Wall time |
| `cpu_seconds` | CPU time of the process and children it waited for |
| `catalog_bytes`, `cache_bytes` | Logical size at the end of the pass |
| `measured_read_bytes` | Direct application reads, excluding decoder activity |
| `device_read_bytes` | Whole-device reads when measured, including unrelated traffic |
| `sampled_peak_rss_bytes` | Difference between [observed process-tree peaks](#sample-memory-for-each-stage) |
| `sampled_peak_cache_bytes` | Difference between sampled cache peaks with `--sample-storage` |
| `sampled_peak_temporary_bytes` | Difference between sampled peaks of journals and other temporary files |

The scan pairs are `inventory`, `light` and `deep`. A longer run adds
`analyze` and, with `--rank`, `rank`. The one-off exact comparison and
first preview have no repeat. A single `null` field means at least one
reading was unavailable. Zero means both values were equal. A whole
stage set to `null` means the pair could not be compared. Inspect the
original stages before drawing conclusions. [ADR 0077](../decisions/0077-repeat-scan-costs.md)
describes the comparison rules.

#### Generated four-clip check

On 30 December 2026 the local macOS arm64 run used 18 logical CPUs,
128 GiB of physical memory and psutil 7.2.2. To reproduce the input
from a checkout, use a fresh temporary folder with FFmpeg available.

```sh
trial=$(mktemp -d)
python -c 'from pathlib import Path; from sys import argv; from tools.benchmark_samples import generate; generate(Path(argv[1]))' "$trial/clips"
python -m tools.benchmark_readonly "$trial/clips" --limit 4 --sample-memory --system-info
```

The four eight-second H.264 masters totaled 3,437,344 bytes. Each
had a paired LRF preview. Timings below are in seconds.

| Stage | First wall | Repeat wall | First CPU | Repeat CPU | CPU difference |
| --- | ---: | ---: | ---: | ---: | ---: |
| Inventory | 0.0742 | 0.0546 | 0.0062 | 0.0042 | −0.0020 |
| Light scan | 0.3020 | 0.1427 | 0.2091 | 0.0589 | −0.1502 |
| Deep scan | 0.3379 | 0.1146 | 0.2163 | 0.0630 | −0.1533 |
| Visual analysis | 0.6091 | 0.0526 | 0.5900 | 0.0517 | −0.5383 |

The first visual pass sampled 12 frames from four LRFs. The repeat
reused all four results and sampled no frames. The catalog stayed at
36,864 bytes (9,216 per clip) with no preview cache bytes. Sampled
peak resident memory during analysis was 39,632,896 bytes on the first
pass and 39,600,128 bytes on repeat. Four samples and two samples,
respectively, can miss short-lived processes.

The first in-memory LRF image took 0.0473 seconds. All stages
completed and the source stamp checks found no changes. Device reads
were unmeasured. This single local run illustrates reuse and report
arithmetic. It provides no USB or independent creator measurements.

### Record the system used for a benchmark

Add `--system-info` to the read-only benchmark to keep the machine context
with the measurements. For a short local check, use a folder of test copies.

```sh
python -m tools.benchmark_readonly "$HOME/Movies/pyvidsort-test/input" --scans-only --limit 1 --system-info
```

The command collects `system_info` once after the measured stages. Without
the flag it skips this step and omits the field. Unknown readings are `null`.

| Field | How to read it |
| --- | --- |
| `os_family` | A recognized platform family such as `macos` or `linux` |
| `cpu_architecture` | A normalized architecture such as `arm64` or `x86_64`. Translation can affect what the process sees. |
| `logical_cpu_count` | Logical CPUs reported by Python. Runtime settings can override the count. |
| `physical_memory_bytes` | Physical page count times page size where available. Container limits can be lower. |

These values describe the test environment. Read the per-stage counters
for actual CPU time and memory use. Keep the output private. The tool
omits the hostname, hardware model, serial number and OS build.

### Sample memory for each stage

Install `psutil` in the checkout environment only if you want live memory
measurements. Use a private local folder for the scan. The review example
uses generated clips and the [browser setup](../development/testing.md#local-browser-review).

```sh
python -m pip install psutil
python -m tools.benchmark_readonly "$clips" --scans-only --sample-memory
python -m tools.observe_review --check --sample-memory
```

The option also works with the full folder benchmark and with
[manual and assisted tagging](tagging.md#time-both-methods).
[Accuracy scoring](accuracy.md#sample-memory-during-accuracy-checks)
uses the same sampler for single and paired runs. Without it,
the tools require no extra package and omit `sampled_memory`.

Read `sampled_memory.peak_rss_bytes` inside each scan, exact comparison,
analysis, ranking, successful first JPEG or timed review pass. This is the
largest observed sum of resident bytes for the Python tool and visible
descendants, including the local browser and its driver. Each stage starts
a fresh maximum. The processes themselves may retain allocations from earlier
work. Independently started services are outside this tree.

The sampler reads at entry and exit and waits 250 ms between background
readings. `samples` counts usable readings. `missed_samples` counts failed
readings, and the peak is `null` if none succeeded. A very short stage may
have only two readings. A short-lived decoder may escape observation, and
shared pages can count in more than one process. This is an estimate of
resident memory. It cannot establish physical memory pressure or GPU use.
Sampling costs some CPU time. For paired measurements use the same settings
in both passes. CPU figures still cover the Python tool and completed children.

On 30 December 2026, one generated MP4 produced two successful readings for
each of six local cold and warm scans with psutil 7.2.2. A separate scripted
Chrome review on macOS produced four readings per pass with no failed samples.

| Generated review pass | Earlier high-water mark | Sampled process tree peak |
| --- | ---: | ---: |
| Manual | 89.0 MiB | 864.5 MiB |
| Assisted | 89.0 MiB | 886.5 MiB |

The two columns cover different sets of processes. These examples verify
the reporting path only. They cannot show which method costs less for a creator.

On 30 December 2026 a separate macOS check scored four generated
clips with one LRF in automatic mode. The original pass used all four
masters. The observer took two or three readings per stage, with no
missed samples. The shared exact check ran once.

| Stage | Automatic peak | Originals peak |
| --- | ---: | ---: |
| Visual | 44,105,728 bytes | 65,568,768 bytes |
| Quality | 65,224,704 bytes | 83,623,936 bytes |

The saved report matched stdout and all generated source bytes stayed
unchanged. Under restricted process access, the same check returned
`null` peaks and differences. The small sample and fixed order preclude
a conclusion about the memory savings of previews.

## Timed offline lookup

Follow the [private lookup guide](../development/creator-trial.md#try-an-offline-lookup-by-itself).
Run `python -m unittest tests.test_lookup tests.test_observe_lookup tests.test_reconnect_selection`
for limits, source changes, cancellation,
privacy and exclusive range endpoints. The full Docker target also runs
`python -m tools.observe_lookup --check` with generated clips and Chromium.

With the [browser environment](#local-browser-review), check that an
unselected clip, a failed repeat preview and a new search all disable
confirmation on a narrow screen. Run `python -m tools.check_web` to
exercise the library reconnect button with two matching clips. The
second clip must reopen at four seconds. Check that an unavailable
drive permits retry and an interrupted scan hides the button.

The generated Chrome test passed with both a renamed disposable folder
and a temporary APFS image. A separate scripted rehearsal used six
private camera previews totaling 72,330,593 bytes on a disposable APFS
image. Search made no media requests while unmounted. A frame was
presented within the tagged interval after remount. Source stamps and
test copy contents matched. This rehearsal was scripted.

The [guided lookup](../development/creator-trial.md#creator-lookup-result) and
a separate automated sweep used six temporary LRF copies. To reproduce
the sweep in a local browser test, prepare one catalog and present
each clip as the target once, in shuffled order. For each lookup,
unmount the APFS image and use the displayed keyword to filter the list.
Open each of the three saved frames. Draw each at the reference canvas
dimensions and choose only a unique pixel match. The selection step
uses no target ID. Reconnect, check a presented frame against the tagged
range and close the trial. Mark all six results as scripted.

All six selections matched and replayed in range with zero offline
media requests. Source stamps and copy hashes matched after the run.
The catalog occupied 32,768 bytes and cached frames totaled 49,450
bytes. The full sweep took 15.052 seconds elapsed and 7.982 CPU seconds
for the driver and its exited children. These timings include preparation
and image teardown.

The built-in `--check` now follows the displayed keyword, checks the
filtered result count and compares the rendered pixels of every saved
frame. It reopens the sole match before confirming. Missing, unpainted,
ambiguous or changed results fail the rehearsal. Only the final scoring
step compares the selected clip ID to the expected one.

On 22 December 2026 the generated checks passed with a folder rename
and a disposable APFS image. A second scripted sweep used six numbered
LRF copies totaling 70,264,979 bytes and simulated absence by renaming
their folder. All six targets were found and replayed in range with
zero offline media requests. The catalog used 32,768 bytes and the
frames used 54,035 bytes. The complete sweep used 6.738 CPU seconds
and 7.616 elapsed seconds, including preparation and verification.
Source stamps and test copy contents matched. The two sweeps used
different inputs and disconnect methods. Neither measures creator speed.

## Timed browser review

The [preparation timing test](../../tests/test_observe_review.py) gives the
two scans, comparison, validation, USB counter samples and playback
different simulated wall and CPU costs. Check that `preflight_totals`
includes the first three and waited child CPU, with identical totals
when counter sampling is enabled. Test the real player separately
using the [USB camera procedure](walkthrough.md#camera-previews-on-a-physical-usb-drive).

Run `python -m unittest -v tests.test_rehearse_review` with the
[browser dependencies](#local-browser-review). Two generated sets
contain a nonadjacent exact pair and two distinct recordings each.
Check that playback advances in the displayed order and both test
intervals are marked. The tests also cover shared recordings, an
unreachable goal, incomplete playback and simulated USB counters.
The [eight-pair check](../development/creator-trial.md#compare-both-assignments-and-orders)
covers both folder assignments and orders, inconsistent credit,
changed inputs, missing counters and zero CPU. For a hardware run,
use the [prepared folder instructions](../development/creator-trial.md#rehearse-on-two-prepared-folders).

The [matched-set regressions](../../tests/test_review_sets.py) use two sets with
1,000 eligible bytes each. At a 700-byte goal both need two rejections,
but the groups offer 600 + 400 bytes on one side and 800 + 200 on the
other. Expect a keeper mismatch and null comparative results. At 600
bytes, one keeper suffices on each side. Tests also duplicate a field
in each scorer input and in a timed worksheet. Expect a private error
and no score, even for an escaped spelling of the same field name.

The [export regressions](../../tests/test_review_trial.py) give one set groups of two
and four copies and the other two groups of three, with equal totals and
goals. Expect only an `eligible_copies_per_group` mismatch, both individual
results and null comparative results. Holds that leave the same eligible
copies per group must restore the comparison.

Follow [local browser setup](#local-browser-review). From the checkout run

```sh
python -m unittest -v tests.test_observe_review tests.test_review_sets tests.test_review_trial
python -m tools.observe_review --check --first manual
python -m tools.observe_review --check --first assisted
python -m tools.observe_review --check --first assisted --evidence all
```

The [export tests](../../tests/test_review_trial.py) also cover unequal numbers of
important intervals outside exact groups, untested outcomes, early stops
and timeouts. Run `python -m unittest -v tests.test_label_player` with Chrome
to verify that an unfinished In mark survives navigation and prevents
claiming the goal until completed or undone.

The Chrome test in [tests/test_observe_review.py](../../tests/test_observe_review.py)
opens a generated visual comparison at 2.4 s in the main player and
1.3 s in the reference. Switch pairs quickly, close and pin a reference,
then deliver an old metadata callback. Neither player should jump back.
Exact copies and manual pins still open at the start.

The generated sets have three clips each with one verified duplicate
and one protected moment. Check that only the assisted player presents
a queue. Each pass must credit one eligible copy with the preferred
keeper, record one rescued clip and cover the entire labeled range.
The early stop test earns zero bytes. Expect `scripted: true` and null
time and cost differences. Browser tests skip without the dependencies.

The all-evidence unit test uses generated clips with one exact copy,
two visually similar clips with different sound, and one dark clip.
It checks the default exact-only queue at a reached goal and the
additional version and technical cues under `--evidence all`. It verifies
counts by kind, warning counts and exact-copy-only storage credit.
It then makes the proposed copy the preferred keeper. Expect one label
conflict and unchanged ratings. Another test covers protected clips,
marked moments and other kinds of suggestions.
The test needs FFmpeg with fd support, FFprobe and NumPy.

Check that each completed generated pass reports `first_preview_seconds`
within its scripted time. The browser test switches from A to B and
back to A, then delivers stale frame callbacks. Only the current frame
earns credit. A missing callback or unavailable API leaves the value
null. Without `--usb-reads`, `preflight_usb` is also null.

Run `python -m unittest -v tests.test_device_reads tests.test_observe_review` to check
shared and separate USB counters. The scripted stop case simulates two
folders on one USB disk. It reports 512 bytes during shared preparation,
zero during manual review and 1,024 during assisted review. These are
injected counter deltas. They do not establish physical USB performance.
Both passes must report two samples under `device_reads`. The observer
timings cover those two samples alone, even when assisted review runs
first and one counter also measured preparation.

For a private study use the [timed player](../development/creator-trial.md#use-the-timed-player).
Check the time limit, end reason, shortfall and uncredited rejections.
Read the [measurement scope](walkthrough.md#timed-review-rehearsal)
before comparing CPU or storage. Never publish individual clip names,
study worksheets, screenshots of private material or session URLs.

## Independent review labels

Use the [browser environment](#local-browser-review) and run
`python -m tools.label_review --check` without other arguments.
This generates two sets, exercises the organizer in headless Chromium
and validates both sets without publishing a worksheet.

Run `python -m unittest -v tests.test_label_player tests.test_label_review tests.test_observe_review`.
The [player tests](../../tests/test_label_player.py) exercise incomplete labels,
unfinished ranges, a corrected second set, the two-step cancel and timed
controls. The [organizer tests](../../tests/test_label_review.py)
cover invalid workloads, changed inputs and a redirected output folder.
An injected partial write or sync failure must leave no final worksheet.
Concurrent destination files and unrelated staging replacements survive.
The [browser rehearsal](../../tests/test_observe_review.py) uses the generated
organizer answers for the two timed passes, then checks the legacy
worksheet on an early stop. The comparison must omit clip names and
versions. Another browser test marks one moment too many in set 2 and
corrects it without losing a label. One more changes a hold and a range after
a refused save of each set and checks that the counts belong to the last save.
Another crashes the page, or closes the browser, and checks the reason. The [real study](../development/creator-trial.md#label-both-sets-in-the-browser)
requires separate people.

## Matched creator review

Follow the [private protocol](../development/creator-trial.md) for the two real
review sessions. Run `python -m unittest -v tests.test_review_trial tests.test_review_sets`
for the generated checks. They use real CLI reports and fictional timings
to test goal accounting, unconfirmed keepers, overlapping groups, held or
unmarked moments, incomplete answers, an exclusive range end and private
errors. Never treat fixture times as creator results.

One regression paired 200 eligible bytes with two billion. Another gave
both sides 200 eligible bytes, split 150 + 50 versus 100 + 100 for a
150-byte target. Both previously reported a six-second advantage. The
scorer now withholds the time difference for either mismatch. It also
rejects partial exact reports, wrong membership and same-length replacements
whose clip versions differ from the decision export. Check that neither
the aggregate comparison nor `duplicates --redact` includes member IDs.

A separate macOS rehearsal used `tools.fixtures.generate_pairs` to make
two sets of three six-second H.264 files. Each set used one of the two
moving-subject takes, its byte copy and a third recording with a saved
1–3 s range. For a 50,000-byte goal, one copy on each side qualified.
The two copies measured 69,970 and 69,408 bytes. A declared 4,096-byte
tolerance allowed the comparison. The zero default withheld it. Exact
verification read 271,012 and 269,888 bytes through the file API and
used 0.0005 CPU seconds per set. Both saved moments remained covered.
All six file contents and modification times stayed unchanged. The trial
used scripted choices and measured no physical USB reads or human time.

### Matching the two media sets

For [schema 2 worksheets](../development/creator-trial.md#check-labels-against-the-recordings),
run `python -m unittest -v tests.test_review_sets`. The replacement test
substitutes a same-size file outside the exact groups and rescans.
The old labels must fail against the fresh comparison before timing
and during scoring. Missing versions and an attempted downgrade also
fail. The CLI report must omit paths and version IDs.

Run the [media check](../development/creator-trial.md#check-the-media) before
collecting decisions. In the older export fixture the manual and assisted
folders contained the same bytes. The two separate exact reports and
different clip IDs still permitted a fictional six-second benefit.
The combined check detects the repeated recordings and withholds the
comparison. [Tests](../../tests/test_review_sets.py) cover renamed clips, a changed
middle byte, missing metadata, a changed singleton, extra audio, an
exhausted read budget and an attempted report inside the source.

Three rehearsals on the [walkthrough Mac](walkthrough.md#a-private-sample-on-macos)
used disposable MP4 copies of camera LRFs on internal storage. Each side
contained one recording, a renamed byte copy and another shot with a
scripted 1–3 s mark. Each run used fresh light scans, a target of
18,000,000 logical bytes and a 100 ms duration limit. Preparation
measured the exact checks, comparison between sets and final stamp
checks. It excluded the light scans, queue, decisions and output writes.

| Trial | Largest paired gap | Preparation wall / CPU s | File bytes read | Of which between sets | Report bytes | Outcome |
| --- | ---: | ---: | ---: | ---: | ---: | --- |
| Initial selection | 277.333 ms | 0.0048 / 0.0048 | 74,649,056 | 0 | 2,265 | Duration mismatch |
| Second selection | 85.334 ms | 0.0052 / 0.0052 | 83,022,680 | 0 | 2,275 | Matched |
| Second selection with one shot repeated | 85.334 ms | 0.0072 / 0.0072 | 121,066,328 | 38,043,648 | 2,286 | One shared recording |

The first selection passed the 4,096-byte tolerance by differing by
only 3,752 bytes. The second experiment used new duplicate groups and
a 180,000-byte tolerance, one percent of the goal. It offered 20,744,806
and 20,635,462 eligible bytes. The same limits applied to the repeated
shot control. Each catalog measured 32,768 bytes. Preparation launched
no additional probes or decoders. Reads include OS cache hits.

The real storage queue and two decision exports reproduced all three
outcomes. The scorer withheld the joint timing on both mismatches.
All copy hashes and original file stamps stayed unchanged. No media
was purged. These scripted checks establish neither creator speed nor
physical USB cost.

## Ordered pair review

Run `python -m unittest -v tests.test_overlap tests.test_redundancy`. The generated
16 s source and ten-second excerpt start three seconds apart. On macOS
the measured offset was −3 s and +3 s in reverse order. The first frame
matched the cut and the last observation was 0.1 s before the exclusive
end at 10 fps. The samples used an LRF for one side and original frames
for refinement. A 440 Hz versus 880 Hz soundtrack raised a warning.
A soundtrack that ends before the sampled two seconds must keep the
picture match, name the side without sound and leave the report incomplete.
A file that changes during the sound check must still discard the match.
The optional ffplay trial uses dummy SDL devices and does not verify the
speakers. Other tests use generated fingerprints for inserted material,
a moving repeated slate, a static shot, a shared intro and a ten-second
excerpt in a 120 s timeline. Tests also verify redaction, changed sources,
exhausted budgets and reference ordering. These cases do not establish
accuracy for arbitrary codecs or variable frame rates.

## Soundtrack and three-take checks

Run `python -m unittest tests.test_web tests.test_inspection tests.test_workers` and
`python -m tools.check_web` in the browser environment. These use
synthesized audio and generated pictures. [ADR 0027](../decisions/0027-original-soundtracks.md)
describes the playback boundary.

- A silent LRF accompanies an original with 440 Hz and 880 Hz tracks.
  The test decodes each returned MP4, then counts positive zero crossings
  in one second of PCM. The sequence 2, 1, 2 must yield 880, 440, 880 Hz
  within two cycles per second. Invalid ordinals cannot select a stream.
  A cached context chunk must be unavailable while the source is offline,
  play again after reconnect and fail after replacement.
- The browser checks both language choices in the generated master,
  selects the second track in the queue, full pair and single player,
  and confirms the whole-clip decision appears in a CLI export.
- Three related recordings include two that share an opening and end
  with different action, plus a cropped version with alternate audio.
  Checking all three disables pair actions. Comparing two at a time and
  keeping the crop must leave the protected take and undecided take
  unchanged after reload.
- An unreadable file remains visible with an explanation. A black
  recording with a spoken line shows underexposure and audible content.
  The test selects playback from a measured sound window. It uses FFmpeg
  Flite where installed or local macOS speech synthesis. Without either,
  it reports a tone-only run. Neither test establishes speech recognition
  accuracy or verifies the computer's speakers.

macOS Chrome and AMD64 Docker Chromium completed the checks with
synthesized speech. All five generated media files in the additional
library retained their original bytes.

## Whole-clip browser checks

Run `python -m unittest tests.test_inspection tests.test_web tests.test_library` and
`python -m tools.check_web` in the browser test environment above.
The latter runs only against generated recordings. Inspect the two
timelines at both desktop and phone widths. Chrome on macOS displayed
the pair at 1360 × 850 and 390 × 840 with no horizontal overflow.

The tests seek past 6 GiB in a sparse file and cancel a running child
after the peer socket closes. When libx265 is available a cropped
14-second HEVC source rotated by 90 degrees with an unusable LRF
produces 12 s and 2 s H.264/AAC context chunks. The portrait frames
must have height greater than width and no remaining rotation metadata. Changing the source invalidates cached
playback. Browser checks cover a different soundtrack, unchecked head,
a 1/12 s seek step, manual alignment, one moving side, byte comparison,
clip holds, filtering, undo, ordinary marks, recovery and separate purge.
The HEVC case exercises the server fallback explicitly. Browser codec
autodetection varies by device. A real three-take creator trial and
physical drive removal during playback were not tested.

## Browser batch rehearsal

Run `python -m unittest tests.test_web_plans tests.test_plans tests.test_cleanup tests.test_purge`
and `python -m tools.check_web`. The browser uses generated identical
recordings. First cancel a verified plan, then select and confirm two
copies by keyboard, refresh and restore each. Assert the keeper and
both restored recordings and previews match the original bytes.

A second browser pass stops the worker between the actual first master
rename and the LRF move. Reload the page while the worker is still busy.
Cleanup must offer a pause and withhold Undo. Release the worker and
wait for four individual recovery entries. In a separate purge session
the two LRF choices must be disabled. Select one master by keyboard and
verify its survivor, then temporarily move the generated keeper out of
the test root. Submit the displayed phrase. Require zero removals, zero
logical bytes removed, four unchanged quarantined files and no staged
purge name. Return the keeper and verify recovery of both pairs.
The macOS Chrome and AMD64 Docker Chromium runs exercised this sequence.

A separate HTTP test holds the first move open, refreshes progress and requests a pause.
The first move completes. The second never starts. Other cases cover
stale decisions, unknown IDs, expiry, replay, a missing survivor, offline
approval consumption, last-copy isolation and a second-item failure.
The [native recheck](macos-validation.md#shared-batch-execution-recheck)
uses the shared execution service on APFS and exFAT images.

## Technical evidence review

Run `python -m unittest tests.test_quality tests.test_evidence tests.test_priority` with
the audio extra. The generated eight-second fixture has four black
seconds followed by moving content and a continuous tone. Only the
opening window should trigger near blank. Both sound windows should be
audible. A separate silent fixture checks dismissal, restoration and
unchanged technical scores. Damaged input should receive no score. In
the storage queue one damaged clip should be named in `errors` while the
dark clips beside it keep their technical rows. A spent budget should
still stop the later checks. A generated MKV written to a pipe has no
duration. After an inventory scan the message should ask for a light
scan. After a light scan it should give the remux command, and the
remuxed copy should be sampled. Chrome checks on-demand evidence from
the library. The original media checks cover synthetic patterns, without
measuring independent creator preferences.

## Offline references and relinking

Run `python -m unittest tests.test_inventory tests.test_references tests.test_library tests.test_exchange tests.test_benchmark_readonly`,
`python -m tools.benchmark_library` and the browser rehearsal. Cache
tests generate a private frame, disconnect the fixture, forbid media
reads during lookup and evict all disposable images. The 0.5 s select
remains searchable. Moving the directory and introducing two identical
targets blocks implicit matching. Selecting one verified destination
restores the protected range without transferring a decision.

The two-entry cache test views the older JPEG, lowers the cap to one
entry and checks that the viewed JPEG survives with its original
modification time. A refused timestamp update still allows reading.
The zero-cap test removes one managed frame and an interrupted staging
file, totaling five bytes. It preserves a personal `.preview` file, a
hard link, a symlink, the source fingerprint and the catalog. Other
tests replace an entry between enumeration and deletion, or link the
whole cache directory elsewhere. Neither case removes the replacement
or a file outside the cache.

A two-select check searches for a Japanese note on the second select.
After cache eviction and disconnect the saved query still returns 1.25 s
instead of the first select at 0.50 s. Reconnecting and opening that
collection in the library returns the same position. The browser test
looks for “final line” in a separate generated recording and verifies
the video player reaches 2 s, with an earlier select at zero.

The repeat 10,000-entry local catalog trial returned two matching text
rows in 59.241 ms, and 100 tagged entries in 1.572 ms and 1.360 ms.
The catalog used 1,724,416 bytes and the review database 110,592 bytes.
No video files or preview images were read in this query benchmark.
The separate browser rehearsal saves a frame, previews a spelling merge
and reverses it.

## Offline replay in a browser

Run from the repository root with assertions enabled. Use the
[local browser setup](#local-browser-review) and a browser that decodes
H.264 and AAC. The quality extra and Playwright suffice for this check.
Set `CHROME_PATH` if the bundled Chromium lacks these codecs.

```sh
python -m tools.benchmark_reconnect
# On macOS, repeat with two disposable 256 MiB disk images as well
python -m tools.benchmark_reconnect --images
```

The tool accepts no media or volume paths. It creates a temporary exact
pair, a version with matching video and different audio, and a recording
with a dark opening. It verifies the scripted space target and counts
visual pairs separately from exact copies. It checks exposure at 4.5 and
10.5 seconds. Missing coverage fails the check.

After the directory goes offline, a new browser tab must find the later
tag without a media request. After reconnect, the same search must seek
to 10 s and present a frame within 10–14 s, despite an earlier tag at
0–1 s. On macOS the optional image pass unmounts only the generated
exFAT and APFS filesystems and remounts each at its original path.
The tool verifies media and AppleDouble bytes and modification times.
It emits one JSON object per run. Check the exit status as well as stdout.

For Docker Desktop use the folder test without mounting host storage.

```sh
docker build --platform linux/amd64 --target full -f tests/Dockerfile -t pyvidsort:reconnect .
docker run --rm --platform linux/amd64 --network none --cpus=2 --memory=3g --shm-size=512m pyvidsort:reconnect python -m tools.benchmark_reconnect
```

The generated cases passed on macOS and in the isolated AMD64 container.
See the [separate camera preview trial](walkthrough.md#offline-replay-on-disposable-camera-previews)
for timing boundaries and limitations.

## Paired quarantine, collisions and remounts

Use `python -m unittest -v tests.test_plans` to exercise interruptions while
the LRF keeper or archived preview is being read. The tests change
keeper availability, replace an archived master or reuse a source name.
Both journal entries must stay recoverable. Check the preview location,
reconcile any unexpected files and verify both restored byte strings.
No caller-supplied files or actual unplug are needed.

Run `python3 -m unittest tests.test_plans tests.test_web_plans tests.test_cleanup tests.test_purge`
on synthetic data. The CLI tests reject an unmatched or changed preview,
a late hold, missing keepers, links and ambiguous mappings. They interrupt
both moves and a restore, then verify the original bytes. A second
recording at the old filename survives `--keep-both` and its interrupted
retry. A separate retained-edit test checks that purge verifies the
restored sibling. Offline history must report failures without exposing
raw OS errors.

The [browser check](../../tools/check_web.py) first cancels a default batch with
LRFs left in place. The second pass explicitly selects two duplicates and
both LRFs. It checks keeper paths, confirms using the keyboard, reloads,
opens the UTC event history and restores four individual entries. The
master and LRF keepers must remain byte-identical throughout.

The [native rehearsal](macos-validation.md#paired-lrf-recovery)
moves a generated pair on a disposable APFS image, interrupts between
moves and remounts the same image elsewhere. It also checks that a
master purge leaves the preview recoverable until a new LRF approval.
The harness accepts no paths. Never substitute personal media.

`tests/test_plans.py` also simulates a drive that returns with a new device
number. It restores a whole recording, a trim, an interrupted LRF pair and
an interrupted purge. It checks that a changed manifest, file or folder is
refused. A separate manual trial on APFS disk images confirmed the restore,
the rescan and a new quarantine after a real change of the number. No
physical USB drive was used.

## Scan after a generated trim

Run `python -m unittest -v tests.test_cleanup tests.test_batch` on disposable fixtures.
The FFmpeg case trims a seven-second source to four seconds with audio.
Inventory then skips its recorded output with zero media bytes charged,
while retaining an unrelated file named like an edit. Repeating with
`--include-edits` lists the retained recording as protected. The original
review session is stale after a rescan. Reopening recovery restores the
original bytes. A different file placed at the old output path appears
in a fresh scan. The batch check tests the per-root boolean, unchanged
source stamps, resume and equal savings with the edit excluded or
protected. See the [macOS recheck](macos-validation.md#journal-reader-recheck).
