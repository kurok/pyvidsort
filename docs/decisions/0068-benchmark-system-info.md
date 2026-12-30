# 0068 · Include optional system details with a read-only benchmark

Status — Accepted

## Context

The [walkthrough for #31](../results/walkthrough.md#remaining-validation)
needs hardware context for timing and memory results. A full system report
can identify the machine and expose personal information.

## Decision

Only collect this context on `benchmark_readonly --system-info`. After the
measured stages, include an OS family, a CPU architecture, Python's logical
CPU count and the physical memory size reported by the OS. Map platform and
machine strings to a fixed set of labels. Use null for unknown values.
Exclude hostnames, model and serial numbers, paths and OS builds. Avoid
external commands and new dependencies.

## Alternatives and consequences

Manual transcription makes it easy to mix up machines between runs. Hardware
inventory tools collect much more than the comparison needs. Even this small
summary can narrow down the machine, so leave it off by default. A translated
process may see another architecture. CPU settings can override Python's
count, and a container may have less memory available than the OS reports.
Record any such limits privately. Keep the [memory samples](0064-measuring-trial-passes.md)
and disk counters separate from these system details.

## Verification

Run the two `test_system_info` cases in
[the benchmark checks](../../tests/test_benchmark_coverage.py). The checks
cover omission by default, recognized labels and unavailable or invalid
values. A [scan-only run](../results/test-history.md#record-the-system-used-for-a-benchmark)
on one generated clip exercises all six scans without a physical USB device.
