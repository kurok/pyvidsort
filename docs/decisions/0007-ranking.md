# 0007 · Rank segments by visual evidence, original sound and size

Status — Accepted

## Context

[Issue 13](https://github.com/kurok/pyvidsort/issues/13) asks what a creator
should inspect first. A large static shot may contain a conversation. A
poorly exposed opening may carry important narration. A graded export can
repeat its source but preserve work that is difficult to recreate. The
review order and the amount potentially saved need separate rules.

## Decision

Offer a read-only `rank` command after a light scan. Use the optional audio
extra. Start from the selected volume or explicit relative paths. Collect
[quality bins](0004-segments.md) and [repetition fingerprints](0005-redundancy.md)
from the same frames. Require both versioned entries and matching source
selection for reuse. Rebuild the pair on any miss and retain the existing
independent cache formats. Failed previews still follow the original-file
fallback policy.

Reserve both intervals of every accepted match and each low-change hold.
Only the review side of a match enters the queue. A separate quality
candidate must satisfy the timeline estimate conditions, including another
good section, and intersect no reserved range. A defect overlapping a hold
can raise its priority. Omit the standalone defect in that case, including
any uncovered tail. Exclude protected targets and a version carrying the
only audio track. Keep exclusions visible in private JSON.

Use [original sound evidence](0006-audio.md) for holds and additional targets.
Keep separate interval sets in `audio:holds` and `audio:rank` in schema 2.
The same identity, detector, channel and coverage checks apply. Unknown
evidence and missing tracks remain outside the queue except for comparing
two versions that both lack audio. Do not infer equality of two soundtracks.

### Score version 1

Round each contribution to the nearest integer, ties to even, and clamp
the sum to 0–100. All fractions are in the interval from zero to one.

| Component | Points |
| --- | --- |
| Repeat | 60 × mean fingerprint agreement |
| Hold | 40 × adjacent agreement plus 20 × the fraction of the hold affected by review bins, weighted by their quality loss |
| Standalone quality issue | 60 × (1 − technical score / 100) |
| Near-silence | 30 × fraction of the interval labeled near-silent |
| Ambience | 12 × fraction labeled ambience |
| Likely speech | −25 once if any region contains likely speech |
| Other cues | −8 once for any tone, transient or possible voice |
| Size | 10 × the smaller of one and visual review bytes divided by 1 GiB |

Use exactly one visual row. For a hold, sum each review segment's overlap
duration times (1 − its score / 100) and divide by hold duration. Count
audio duration over the whole observed interval. An absent track earns
no audio points. Break equal scores by descending visual bytes, then
ascending relative path and interval. Return reasons and signed components.
The weights are initial policy choices. They are not calibrated probabilities.

### Estimated bytes

Rank priority never authorizes a cut. Show two distinct conditional totals.

- `potential_bytes` counts only near-silence on holds and standalone quality
  issues. Keep three seconds at the edges of a hold or half a second at
  the edges of a quality issue. Also keep half a second at both ends of
  each quiet run. Require at least two seconds after intersection.
- `version_bytes` uses the repeat estimate after its half-second margins
  only when both versions lack audio. Verify the grade and the edit by
  eye. A match with audio on both sides can be inspected but contributes
  zero version bytes.

Use each target's average original byte rate. The size component uses the
visual estimate before audio filtering. Never add that baseline to either
total. Exclude reference bytes, previews, exact duplicates from other
reports and filesystem allocation claims.

## Alternatives and consequences

A size-only order can favor noisy footage with valuable dialogue. A score
threshold for deletion could hide important exceptions. Deterministic
weights give reproducible reasons at low cost, with no training set or
network access. A brief false speech detection can demote a whole interval.
Sampling can miss action and quiet sounds. Conservative overlap suppression
can also omit a valid partial edit. Playback with audio remains necessary.

No schema migration is needed. Previous versions ignore the additional
audio namespace. Scores are computed on demand. Storage goals, exact-copy
accounting and user preferences remain separate roadmap work.

## Verification

[Ranking tests](../../tests/test_ranking.py) cover competing signals, matched
references, disjoint estimates, identity changes, redaction and warmed
cache reuse. Follow the [testing guide](../results/test-history.md#combined-ranking)
to compare a fresh run with one that permits no additional media reads.
