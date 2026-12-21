# How pyvidsort works

The current delivery covers local inventory and parts of M2. It supports
read-only analysis and a separate opt-in copy command. Browser review, AI
tagging, project decisions and destructive cleanup remain on the
[roadmap](https://github.com/kurok/pyvidsort/issues/1).

## Data flow

```mermaid
flowchart LR
  D[Source folder] --> S[Scan and optional metadata probe]
  S --> C[(Local SQLite catalog)]
  C --> E[Exact byte comparisons]
  C --> V[Visual matches]
  C --> Q[Quality windows or timeline]
  C --> T[Repeated sequences and holds]
  D --> E
  D --> F[Checked original or LRF descriptor]
  F --> V
  F --> Q
  F --> T
  T --> C
  T --> R
  T --> A[Optional audio review of holds]
  D --> O[Checked original soundtrack]
  O --> A
  A --> C
  A --> R
  Q --> P[Segment review ranking]
  T --> P
  A --> P
  P --> R
  V --> C
  Q --> C
  E --> R[Terminal or JSON]
  V --> R
  Q --> R
```

| Component | Responsibility |
| --- | --- |
| [cli.py](../pyvidsort/cli.py) | Parse commands, isolate the work directory, lock writers, format reports and exit status. |
| [scan.py](../pyvidsort/scan.py) and [catalog.py](../pyvidsort/catalog.py) | Walk external volumes, recognize companions, persist scan generations and maintain a versioned SQLite database. |
| [media.py](../pyvidsort/media.py) | Check file identity and open regular files without following links. Probe selected metadata through inherited descriptors. |
| [resources.py](../pyvidsort/resources.py) | Apply cooperative work limits and collect CPU and memory counters including children. |
| [duplicates.py](../pyvidsort/duplicates.py) | Narrow equal-length files by fingerprints and verify whole-file equality. |
| [visual.py](../pyvidsort/visual.py) | Select and validate previews, collect cached observations for both matchers and compare whole clips. |
| [quality.py](../pyvidsort/quality.py) | Measure luminance, edges and motion using optional NumPy. Score short windows and coordinate per-clip work. |
| [segments.py](../pyvidsort/segments.py) | Read keyframes across the timeline, merge evidence and estimate bytes for review. |
| [redundancy.py](../pyvidsort/redundancy.py) | Reuse the segment decoder, align sparse visual fingerprints by time offset and report non-overlapping evidence and separate estimates for long holds. |
| [audio.py](../pyvidsort/audio.py) | Decode bounded original audio spans, measure levels and spectral cues, run local voice detection and narrow the low-change estimate. |
| [ranking.py](../pyvidsort/ranking.py) | Select disjoint review targets, combine quality, repetition, sound and size, explain the score and separate estimates by action. |
| [organize.py](../pyvidsort/organize.py) | Preview or explicitly copy by date or format without overwriting. |

## State and failure boundaries

A root is one named folder, device and directory inode. Starting a scan marks
the root incomplete. A completed traversal can contain individual protected
probe failures. An interrupted traversal prevents comparisons until a rescan.
The CLI serializes work in each catalog with a nonblocking file lock.

Schema 2 stores roots, clips and per-mode signatures. The migration from
schema 1 clears old metadata so attached pictures can be distinguished from
playable tracks. Back up the local catalog with all jobs stopped before a
schema upgrade. To roll back, use the previous version with its saved catalog
or a fresh work directory. The scanner rejects unknown schema versions.

The `redundancy` pass stores versioned signatures in schema 2 separately from
quality and whole-clip comparisons. Its candidate buckets exist only during
a run. Matching, uncovered intervals and estimated bytes are recomputed from
the selected files. The [decision record](decisions/0005-redundancy.md)
describes limits on memory, temporal accuracy and sound evidence.

The optional [audio pass](decisions/0006-audio.md) receives the selected
holds and opens the corresponding originals again. It uses an installed
voice detector and saves per-region evidence in `audio:holds`. Raw audio,
spectra and transcripts stay out of SQLite. Protected, missing and unknown
evidence never increases the estimate. Other analyses can run without the
audio package.

The [ranking pass](decisions/0007-ranking.md) asks for the existing
`redundancy` and `segments` features together. A cache miss decodes the
selected stream once and feeds both measurements. Sound evidence reuses
`audio:holds` for the same hold set. Additional intervals use `audio:rank`
so they cannot displace that cache. The ranking and eligibility rules run
on every request. No scores or user decisions are persisted.

The media tools run locally and use the `fd` protocol. Analysis requires
no network, external service or upload. A source changing during a read
invalidates that operation. Input identity is an optimization for analysis.
Future write operations would require fresh checks and explicit authorization.

## Change history

Read the [architecture decision records](decisions/README.md) for alternatives,
consequences and the tests that validate these boundaries.
