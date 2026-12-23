# 0040 · Optional Rust acceleration for visual evidence

Status — Accepted

## Context

Similar-length recordings can fill the 64-clip comparison window in
[#10](https://github.com/kurok/pyvidsort/issues/10). Parsing the same
fingerprints, normalizing the same times and counting bits in strings
for every candidate wastes CPU. In [adaptive review](0039-adaptive-sampling.md)
each active clip can also retain 256 grids and a dictionary of unpacked
signatures. [Issue #31](https://github.com/kurok/pyvidsort/issues/31)
requires us to distinguish these costs from video decoding and storage.

## Decision

Keep Python as the reference implementation. Parse hashes and normalize
time once per clip. Use integer bit counts where available. Stop matching
a pair when the remaining positions cannot reach the required number of
hits. Keep duration selection, ordering, counters, movement evidence,
threshold policy, reporting and catalog access in Python.

Offer a separate [PyO3](https://docs.rs/pyo3/latest/pyo3/) extension
built locally from the [locked crate](../../native/Cargo.lock). The
loader accepts API version 1. Missing, incompatible or disabled builds
use Python. Set `PYVIDSORT_NATIVE=0` before process start to opt out.
Once loaded, an error in a native operation propagates to the caller.
Silently retrying part of a stateful comparison could lose its history.

- Pass the retained count, normalized times, 32-byte fingerprints and
  matching parameters to one private window per operation. Rust keeps
  up to 64 previous clips and returns ordered frame indices and Hamming
  distances. Take the first eligible match within 40 bits. Never reuse
  a reference frame within the pair. The CLI uses three to five anchors.
  Wider inputs beyond the native limit of 16 use Python.
- Pass at most 256 complete 8×8 grids at once. Produce the existing
  18-byte big-endian record per position with ties rounded to even.
  The native adaptive path keeps packed bytes and unpacks only the
  positions selected for comparison. The Python path computes and
  remembers individual signatures as needed. Both discard the slice
  after use. Fixed checks store exactly the same bytes as before.

The extension receives no paths, files or catalog access. It starts
no threads or processes. The [shared worker](0026-shared-worker.md)
and checked FFmpeg reads retain their existing budgets and cancellation
points. No schema, cache version or cleanup rules change.

## Alternatives and consequences

An external program would add process startup and serialization to
small batches. FFmpeg already resizes each image before it crosses
the pipe. Moving full frames through Python for a second image library
would expand that transfer. Native acceleration helps dense matching
and the memory held for active slices. First-pass time and peak process
memory on camera footage still depend heavily on decoding. Standard
installs and the existing Docker images require no compiler.

## Verification

Run the [Rust and Python checks](../development/testing.md#optional-rust-checks).
They cover window eviction, timing and distance limits, missing anchors,
rounding, input bounds, slice boundaries and complete report equality.
The [measurements](../results/accuracy.md#rust-comparison-costs) include real
previews, disposable copy controls and cached repeats.
