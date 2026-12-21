# Private test workflow

Use three sibling directories outside the repository. Keep private manifests,
reports and any future thumbnails there too. Never commit customer footage.

| Location under `~/Movies/pyvidsort-test` | Purpose |
| --- | --- |
| `input/` | Copies of real footage, treated as read-only by the scanner |
| `work/` | SQLite catalog, labels and private reports |
| `scratch/` | Disposable generated clips and future write or recovery tests |

Choose 12–20 clips. Include an original, renamed identical copy, re-encode,
trim, repeated scene with different action, changed audio, night shot, static
tripod, shaky take, useful moment in a poor take, portrait phone recording and
long-GOP camera recording. Include two identical basenames on different cards.
Avoid full raw library copies. Only byte-identical copies should be classified as exact matches.

Copy [the manifest template](tools/manifest.example.json) into the local work
folder and edit it with opaque IDs, relative paths, expected relationships,
keeper, protected status, useful and bad ranges in seconds and tags. This is
test ground truth, not an input that changes protection policy. Mount the source
read-only where practical. Do any write tests on disposable scratch copies.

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

## Local baseline

On an Apple M5 Max Mac with internal storage, Python 3.14 and ffprobe 9.0.2,
a synthetic 10,000-entry inventory used about 204 database bytes per entry.
Populating every row with the same example two-stream probe payload used
about 886 bytes per entry. The initial inventory took 0.15 s and the repeat
took 0.17 s for these tiny one-byte placeholders. These timings measure
directory and catalog work only. The six-file fixture set used zero preview
bytes. A deep scan launched five probes, then zero on repeat.

To measure USB performance, use the same representative clips and a separate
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

Install the quality extra and run `python -m unittest test_segments -v`. The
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

Install the quality extra and run `python -m unittest test_redundancy -v`.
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
`python -m pip install -e '.[audio]'` and run `python -m unittest test_audio -v`.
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

Install the audio extra and run `python -m unittest test_ranking -v`.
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

Run `python -m unittest -v test_web` with permission to listen on loopback.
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
