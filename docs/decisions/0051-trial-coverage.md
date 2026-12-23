# 0051 · Show what a private trial did not compare

Status — Accepted

## Context

The [read-only benchmark](../../tools/benchmark_readonly.py) for
[#31](https://github.com/kurok/pyvidsort/issues/31) gave the exact
comparison a fixed 1 GiB of reads. Two identical 512 MiB recordings need
that amount plus 128 KiB for the first and last blocks. The run stopped with
no option to continue, and its report showed zero groups.

The benchmark and the [accuracy worksheet](0035-aligned-comparison.md) took
their file snapshot without hidden folders. The scanner enters hidden
folders such as `.takes/` and skips only a list of system folders. A scanned
clip could be missing from the snapshot, so an edit to its sidecar went
unnoticed and the first preview could stop with an error.

## Decision

Keep 1 GiB and 90 seconds as the defaults. Accept `--exact-gib 1-128` and
`--exact-seconds 90-600` for the exact comparison only. Report the limits,
the clips of equal length and an estimate of the reads for them.

When the comparison stops early, report `null` for the group count and the
storage estimate. Put confirmed groups under `verified_before_stop`. Name
the limit and give one retry step without private names. The step repeats a
limit that was already raised. Exit 1 as before. Always report how many
protected clips were left out of the comparison.

Use the scanner's own list of excluded folders for the snapshot. Refuse a
worksheet if a scanned clip has no snapshot entry.

## Alternatives and consequences

A higher default would make each trial on a slow USB drive more expensive.
Sizing the limit automatically would hide that cost. The estimate assumes
identical clips. Clips that differ only near the end can need more reads, so
each read retry at least doubles the limit up to 128 GiB. After that, the
advice is a smaller sample, which can drop a pair from the trial.

Reports from earlier versions show zero groups for a stopped comparison. Use
their `complete` flag. Worksheets with sidecars in hidden folders need to be
prepared again. The catalog format is unchanged. Reverting the change
restores the earlier behavior.

## Verification

Run `python -m unittest tests.test_benchmark_coverage tests.test_benchmark_readonly tests.test_accuracy`.
The boundary test runs the real comparison and its budget on two sparse
512 MiB files with simulated reads. Other tests cover each stop reason, a
hidden take, an edited hidden sidecar and excluded system folders. All
inputs are generated. The creator observations in #31 remain open.
