# Resume with PRs #359 and #360

[Issue #293](https://github.com/kurok/pyvidsort/issues/293) tracks the handover.
This is an archive. **Do not merge the handoff branch.** Use the individual PRs.

On 31 December 2026 [#357](https://github.com/kurok/pyvidsort/pull/357) merged at
[`c627505`](https://github.com/kurok/pyvidsort/commit/c627505a4dbe20c81132a25f31e204c725ec6ed5)
and [#358](https://github.com/kurok/pyvidsort/pull/358) followed at
[`9adc9c3`](https://github.com/kurok/pyvidsort/commit/9adc9c30da42aa77960511ccbd0948c0b7f89b22).
All three hosted checks passed for each PR. Both parent commits and trees
matched the expected sequence.

## Next review

Both follow-ups start from `9adc9c3`. They are separate, open PRs at this
checkpoint. Check for later activity, new reviews and the latest CI before
acting. Only #357 and #358 had merge authorization for this round.

1. [#359](https://github.com/kurok/pyvidsort/pull/359) shows the storage goal
   threshold and lets a reviewer jump to the corresponding row.
   [Checks](https://github.com/kurok/pyvidsort/actions/runs/53019594452) ·
   [Roadmap](https://github.com/kurok/pyvidsort/blob/36fccd0c6f2a65e7327309f409f1bc1884169bd7/docs/development/roadmap.md#locate-the-storage-goal-in-a-review-queue) ·
   [ADR 0017](docs/decisions/0017-storage-review.md#locate-the-first-row-that-covers-the-goal).
2. [#360](https://github.com/kurok/pyvidsort/pull/360) shows matching shots
   in playback order and lets a creator choose a start while offline.
   [Checks](https://github.com/kurok/pyvidsort/actions/runs/53019601781) ·
   [Roadmap](https://github.com/kurok/pyvidsort/blob/584718f442df1a21723e7612fe02c8b13fbb5533/docs/development/roadmap.md#show-only-matching-shots) ·
   [ADR 0065](docs/decisions/0065-offline-range-choice.md#show-only-matching-shots).

Reviewed revisions are `36fccd0c6f2a65e7327309f409f1bc1884169bd7` and
`584718f442df1a21723e7612fe02c8b13fbb5533`. Their clean combination produced
`5b4d41904d0b6976ec3f1cacc0f557859bfc071a`, differing from the saved
combined feature tree only by eight roadmap lines recording the merges.
The [earlier checkpoint](https://github.com/kurok/pyvidsort/blob/4a40c92a09c145aabff530177e4571208374bcf3/HANDOFF.md) includes individual
recovery commits in case either branch is lost.

## Verification and limits

- Four priority tests and the omitted-recordings check passed. Chrome reached a
  1 MiB target on row 13 with 68 KiB extra potential. A decision cleared
  the marker until rebuild. Only verified exact copies in displayed rows
  count. A covered goal grants no cleanup permission.
- Chrome showed the 1–2 and 4–5 second matches in playback order. Choosing
  the later one offline made no media or library requests. Reconnect opened
  paused at 4 seconds. The earlier shot paused at 2 seconds on playback.
- Docs tests, Ruff, JavaScript syntax and whitespace checks passed on the
  individual changes. Keep local checks focused and use generated fixtures.
  No full local suite, private footage or USB drive was used.
- [Roadmap](docs/development/roadmap.md) totals stay at 27/30 complete and
  114/119 verified. The [five independent creator observations](docs/development/handover.md)
  in #2, #30 and #31 remain outstanding. Leave their status unchanged until
  real observations are available. Keep private trial data out of GitHub.
