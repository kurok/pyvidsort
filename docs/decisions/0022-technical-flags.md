# 0022 · Scope a dismissed flag to the measured evidence

Status — Accepted

## Context

In [#12](https://github.com/kurok/pyvidsort/issues/12), a dark scene
or a fixed tripod can be deliberate. A creator should be able to stop
seeing a recurring concern without marking the entire clip Keep or
changing the measurements.

## Decision

Use the two-window technical pass from [0017](0017-storage-review.md)
and the versioned score from [0003](0003-quality.md). Group penalties
by signal and preserve actual window boundaries and points. Missing
measurements stay unscored. In the library, play the original from the
selected timestamp. Optional audio checks read at most 0.5 s of the
first original mono or stereo track per window. Report near silence
for a peak below 0.001 and possible clipping for three or more samples
at either 16-bit limit. Count channels individually. Report gaps as
incomplete. These heuristics add no score penalty.

Store only dismissed IDs in the local review database. Each ID binds
the clip identity, score version, picture source, measured windows and
signal. Recompute that binding for each action. A changed clip or
measurement does not inherit a dismissal. Keep the original score in
the report. Hide dismissed concerns in the technical review list and
allow restoring them. Never feed this state to approval or purge.

## Alternatives and consequences

A global threshold change could suppress useful evidence elsewhere.
A clip-wide exemption could hide new measurements after a rescan. The
narrower identity can cause a concern to reappear after decoder changes.
Two sampled windows can miss short events. Audio playback and creative
ratings remain independent of signal measurements.

## Verification

See [evidence tests](../../tests/test_evidence.py) for a black opening with
sound, a moving ending, near silence, damaged input, unchanged scores,
changed identity, undo and redaction. The browser check uses generated
media only.
