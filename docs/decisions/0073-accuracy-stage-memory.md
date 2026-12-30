# 0073 · Sample memory during each accuracy stage

Status — Accepted

## Context

[Issue #31](https://github.com/kurok/pyvidsort/issues/31) includes peak
memory in the cost of checking footage. A lifetime high-water mark can
come from an earlier stage. It cannot show the highest observed resident
memory during each part of a [paired trial](0070-paired-source-accuracy.md).

## Decision

Use the [existing optional sampler](0064-measuring-trial-passes.md) with
`--sample-memory`. Check for psutil before reading the trial footage.
Open an observation window for each selected scan, exact check, visual
comparison and quality analysis. Share the exact check across paired
passes. Exclude worksheet preparation, initial and final inventories,
validation, scoring and publication.

Keep the lifetime measurement. Record the observed process-tree peak,
interval and successful and missed readings under each stage. Compare
[the two peaks](../results/accuracy.md#sample-memory-during-accuracy-checks)
for visual analysis and for quality using automatic minus originals.
If a stage has no usable readings, its peak and corresponding difference
are null. Without sampling, omit the extra fields.

## Alternatives and consequences

A separate process for every stage would alter startup costs and how
catalogs and state are shared. A new observation window in the same
process preserves the trial sequence. It includes any resident memory
retained from earlier work. Sampling can miss brief spikes and adds
some CPU overhead. No process names, paths or individual readings enter
the aggregate report. No storage or cleanup decision uses these figures.

## Verification

[Scoring tests](../../tests/test_accuracy.py) check the observation
windows, failure handling and private output. [Paired tests](../../tests/test_accuracy_comparison.py)
check signed differences and unavailable readings. The [generated trial](../results/test-history.md#sample-memory-for-each-stage)
exercised both normal and restricted process access.
