# Architecture decision records

| Record | Status | Scope |
| --- | --- | --- |
| [0001](0001-local-catalog.md) | Accepted | Read-only inventory, portable CLI and local state |
| [0002](0002-comparison.md) | Accepted | Exact matches, preview selection and evidence |
| [0003](0003-quality.md) | Accepted | Optional analysis dependencies and scoring |
| [0004](0004-segments.md) | Accepted | Timeline boundaries and reviewed storage estimates |
| [0005](0005-redundancy.md) | Accepted | Partial visual overlap, low-change holds and conservative review estimates |
| [0006](0006-audio.md) | Accepted | Original audio checks for low-change intervals and revised space estimates |

The first three entries document the existing M1 and M2 implementation
retrospectively. Record 0004 accompanies the segment feature. Keep this index
current in each update. Use [the template](template.md) for new decisions,
or record the applicable decisions and validation impact here for changes
that leave the design intact. Link superseded records in both directions.

## Applicability log

- Initial segment release. The same source identity checks, preview validation,
  CPU accounting and optional dependency boundary apply to all segment runs.
  Segment results use their own cache entries. See `test_segments.py`.
- Redundancy detection. Records 0001–0004 still apply to input identity,
  preview validation, optional NumPy and bounded timeline decoding. Record
  0005 adds separate fingerprints and prevents double counting within a run.
  See `test_redundancy.py`.
- Audio review. Records 0001–0005 continue to govern the catalog, visual
  selection and unmodified sources. Record 0006 narrows only the optional
  audio-aware estimate for low-change holds. See `test_audio.py`.
