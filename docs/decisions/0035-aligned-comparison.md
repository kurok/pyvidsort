# 0035 · Offer aligned timestamps for re-encoded video

Status — Accepted

## Context

The keyframes of an export can drift from those of the camera even
when playback shows the same sequence. With three timestamps per
recording, one mismatched sample can prevent a candidate in
[#10](https://github.com/kurok/pyvidsort/issues/10). On four camera
previews converted with different keyframe spacing, corresponding
keyframes differed by about half a second. The default report missed
all twelve non-exact pairs involving those conversions.

## Decision

Keep the fast default and [coverage policy](0017-storage-review.md).
Offer `duplicates --similar --aligned` and a separate `aligned` batch
stage. Repeated `--clip` options select a smaller comparison. An aligned
seek asks the decoder for the first frame at or after the same fractional
position in each recording. Record the requested and returned timestamps.
Reject early samples beyond 1 ms rounding tolerance, frames outside the
duration, low detail, repeated times and repeated fingerprints. Use
one bounded attempt per target per source and the existing three-second
forward decode timeout. Retain checked preview preference, original
fallback, read charges, duty cycle and job limits.

Give aligned fingerprints their own signature namespace. Reuse requires
the usual clip stamp, preview, duration, FFmpeg version and sample count.
The optional JPEGs in [0033](0033-shared-samples.md) still belong to
the default analyzer. Batch checkpoints distinguish the two stages.
No database migration or new dependency is needed. Older clients should
use jobs without the new stage. Reverting leaves unused cached signatures.

Retain the same duration limit, candidate bound, ordered match threshold,
weak-pair rule and unverified audio status in both modes. Apply the
[change comparison](0017-storage-review.md) to ordered frame matches
only, using the same thresholds for originals and previews. See the
[generated trials](../results/accuracy.md#similar-backgrounds).
A visual match cannot reduce
a storage goal, choose a survivor or approve an operation. No score or
worksheet enters the cleanup workflow.

## Private trial inputs

The accuracy worksheet and the read-only benchmark share one selection
rule for nonempty paths. With a fixed folder and count, a reviewer can
label the clips that incurred the reported cost without seeing the model
or detector output. Check the source roster again before writing a new
worksheet. A change to the input between runs can alter a later sample.

[0069](0069-guided-accuracy-labels.md) adds a browser option for preparing
the same worksheet on a small sample. Both routes leave scoring separate.

Resolve the temporary parent before opening any scratch file. Python's
default temporary directory discovery can create and unlink a probe
file even when the caller then rejects the path. An end-of-run file
list misses that write. Check ancestors by directory identity, including
the shared worker location from [0026](0026-shared-worker.md), and pass
the verified directory explicitly. Stop if that directory is unavailable.

## Short changes at the end

Keep [whole-sequence precision](../results/accuracy.md#changed-endings-on-camera-previews)
separate from overlap discovery. Report partial edits in the negative
set when asking if two versions contain the same sequence. Show how
many of the proposed pairs are partial edits so a reviewer can judge
what the measurement means.

A late-frame experiment separated controlled 0.75-second replacements
on two samples but missed 0.125-second edits after the probe. A fixed
extra seek would add CPU and leave blind intervals. Keep the current
sampling budget and thresholds. Recommend replay of both endings.
Neither aligned agreement nor a matching final frame establishes that it
is safe to discard a version. Exact verification remains independent.

[ADR 0038](0038-edit-windows.md) adds an optional check of consecutive
samples near the beginning, middle and end. The default aligned pass
and the limits of a single probe described here remain unchanged.

## Alternatives and consequences

Relaxing the time or distance thresholds would accept more differences
without seeing the intended picture. Decoding every frame would consume
more resources. Forward decoding costs extra CPU up to the next sample
and can time out on long intervals between keyframes. It cannot solve
trims, changed speed, similar backgrounds or new endings. Use
[ordered overlap](0019-pair-overlap.md) for a selected partial match.

## Verification

[Inventory tests](../../tests/test_inventory.py) cover a shifted re-encode,
separate warm caches, budgets, stale inputs, unavailable frames and
restricted comparisons. [Batch tests](../../tests/test_batch.py) check profile
validation and resume. [Private accuracy checks](../results/accuracy.md) compare
the two modes on separate camera-derived sets and generated examples.
[Scorer tests](../../tests/test_accuracy.py) cover missing labels, unsupported
measurements, altered inputs, partial reports and false exact pairs.
The [full-folder check](../results/walkthrough.md#full-folder-exact-comparison)
uses unequal file lengths as an independent negative control for byte
identity. Equal lengths alone cannot establish a positive pair.
Report eligible and excluded entries separately. A negative-only set
cannot measure recall or establish any visual relationship.
The worksheet includes sidecar stamps in each affected clip's version.
Both modes reuse the [read-only benchmark](../../tools/benchmark_readonly.py)
to compare file names and stamps before and after scoring. A sidecar
edit or a new unrelated file stops the report. Since
[ADR 0051](0051-trial-coverage.md) this includes hidden folders that
the scanner enters. This check needs no
extra reads of media contents. [Scratch directory regressions](../../tests/test_benchmark_readonly.py)
check creation attempts before the initial scan. The worksheet test
compares selected path sets with all six benchmark scans.
