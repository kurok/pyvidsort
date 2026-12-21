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
