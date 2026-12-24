# 0039 · Screen long candidate videos for short edits

Status — Accepted

## Context

[ADR 0038](0038-edit-windows.md) limits additional decoding to eight
seconds per candidate. That is a useful low-cost check. On long
recordings it leaves large intervals where a short insert can pass
unexamined. [Issue #31](https://github.com/kurok/pyvidsort/issues/31)
needs accuracy measurements alongside resource costs. Keeping a
dense signature index for every recording would consume space even
when few recordings have a plausible match.

## Decision

Offer `--adaptive` for `duplicates --similar`, an independent `adaptive`
batch stage and the private accuracy evaluator. Preserve the existing
default, aligned and fixed-window modes. Apply the same duration
neighborhood, anchor and motion gates as the fixed check. Use the same
checked source for alignment and screening. Prefer the LRF, allow the
existing alignment fallback to the master and honor `--originals`.
Never switch sources during screening. Check the moving picture duration
before scanning. Incompatible durations or different numbers of 16 Hz
samples leave the pair inconclusive.

Report this case as `incompatible_timeline`. A clip that has no
compatible partner needs no slice decodes. The evaluator checks the
candidate and screened counts against the distinct participants in
the reports. Only a completed timing check can account for a skipped
pair this way. A probe or decode failure invalidates the trial.

Decode one slice of up to 16 seconds per active clip, sharing it across
pairs. Reuse the timestamp and coverage validation from 0038, one second
of seek preroll and the existing media worker. Bound each decode to
24 seconds or the remaining job time, whichever is shorter. A checked
4K original took 11.75 seconds for a single 16-second slice during
diagnosis, leaving little margin under the original 12-second ceiling.
The fixed check keeps its six-second ceiling. Charge the
selected file size for each probe and seek. Respect pause, reserve,
time, byte and duty limits. Discard the decoded grids and signatures
before advancing to the next slice.

Screen every second 16 Hz sample, taking the last picture in each
125 ms interval. When the 8×8 luminance signatures differ by the
thresholds in 0038, compare the intervening samples within two
16 Hz steps on either side. Include the opening, middle and ending
regions and the boundary samples of each slice in the finer pass.
Generate each signature at most once per clip and position. Python
computes them on demand. The [optional Rust extension](0040-native-visual.md)
encodes a whole slice at once and retains only the packed signatures.
The same screening and refinement rules select which ones to compare. Any two
consecutive differing samples on this grid include a screening point.
Join adjacent observed differences across slices. Report two or more
consecutive differences as a possible edit. Treat isolated differences
or a missing anchor without a confirmed change as inconclusive.

Keep the longest intervals and the latest one, up to eight each for
refinement windows and change ranges. Count omitted intervals.
Report the pair's screened duration separately. Across clips,
`sampled_seconds` counts the checked timelines once per recording.
`refined_seconds` counts the union of the finer checks per recording,
including the initial windows and slice boundaries. The decoder still
reads the full candidate timeline. A failed preview makes its pairs
inconclusive. Independent comparisons can finish. Recheck master and
selected preview stamps before returning or caching results.

Keep one set of completed reports per volume in the existing signatures
table, with a 1 MiB JSON payload limit plus a membership row for each
participant. No schema migration is required. Bind the ordered reports
to candidate identities, source stamps and modes, durations, matching
anchor counts, algorithm revision, FFmpeg version and the
[adaptive decoder request](0041-videotoolbox.md). Validate the
payload digest and every membership row on reuse. Replace the set
atomically. Skip caching oversized or incomplete sets. A forced run
bypasses previous results. A forced or coarse-time inventory refresh
invalidates the affected rows. The separate aligned sample cache stays
available. No dense timeline, images or audio enter the adaptive cache.
Timing mismatches can be cached alongside screened pairs. The checked
clip count includes only participants screened on a compatible timeline.

## Alternatives and consequences

Fixed windows remain faster for an initial check. Seeking again for
each suspected event adds repeated decoder starts and USB reads.
A single comparison of every pair at full frame rate costs more CPU
and memory. Screening and refining from a shared slice trades higher
initial decoding cost for coverage throughout the timeline and bounded
per-clip working memory. A different selection can require a new pass.

Very short, subtle, missing or differently timed preview content may
escape detection. A timing shift can also imitate an edit. Candidate
selection can miss a pair before screening starts. Audio remains
unverified. Compare both originals before deciding. No outcome verifies
byte equality or authorizes cleanup.

## Verification

The [generated tests](../results/test-history.md#aligned-comparison-and-private-accuracy)
cover changes across a slice boundary, a simulated hour, broken previews,
cached repeats and resource controls. The [camera trials](../results/accuracy.md#adaptive-checks-on-long-recordings)
compare known edits, clean re-encodes, original camera previews and the
cost of both modes.
