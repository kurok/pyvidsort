# 0077 · Compare repeat costs only for comparable stages

Status — Accepted

## Context

[Issue #31](https://github.com/kurok/pyvidsort/issues/31) asks what
changes on a second scan. A pass can run faster because it reused
the catalog, skipped a clip or lost access to a reading. The benchmark
already collects both sets of measurements.

## Decision

Include [signed differences](../results/test-history.md#compare-first-and-repeat-costs)
in the read-only report. Subtract the first pass from the repeat for
each cost. Compute these values from the two existing stages of the
same run. Preserve the original counters and completion status.

Omit stages that did not run twice. Withhold a comparison if either
pass was incomplete, raised errors or reported warnings, or if the
coverage checks disagree. For a comparable pair, leave an individual
difference unknown when either reading is missing. Retain a measured
zero. Use only [stage samples](0064-measuring-trial-passes.md) for
memory. A process lifetime peak can belong to a different stage.

Compare the paths with metadata for light and deep scans. For analysis
and ranking, check the source counts and skipped paths. For visual
analysis also check each clip's source, usable frame count and which
clips had insufficient evidence. For ranking compare the queue sizes.
The latter checks cannot establish that two ranked lists are identical.
The paths stay in memory. A change in the amount of reuse is expected
and does not disqualify a pair.

Keep direct application reads separate from device activity and budget
charges. Report catalog and cache sizes at the end of each stage.
Do not collect new identifiers or change the measured work.

## Alternatives and consequences

A percentage has no useful denominator for a zero first reading.
A single total can hide a larger catalog behind lower CPU time.
An operating system can keep files in memory across passes, so these
differences alone cannot establish a cache speedup. An old report
without the new field remains usable.

## Verification

Run the [benchmark coverage checks](../../tests/test_benchmark_coverage.py)
with synthetic reports. Check both signs, measured zero, absent
readings, unequal coverage and incomplete pairs. A local
[generated example](../results/test-history.md#compare-first-and-repeat-costs)
illustrates the units without claiming creator or USB performance.
