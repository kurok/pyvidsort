# Resume after PRs #357 and #358

Checkpoint on 31 December 2026, 18:28 UTC. For later updates start with
[handover #293](https://github.com/kurok/pyvidsort/issues/293) and the
[open pull requests](https://github.com/kurok/pyvidsort/pulls).
This branch saves work in progress. **Do not merge this branch into main.**

## Before continuing

At capture, main was [248f220](https://github.com/kurok/pyvidsort/commit/248f220b4982d8296f1cddf0be52265b35d27150).
Both packaging checks passed. Python 3.14 and browser/audio jobs were running.
Read the live reviews and checks again before each merge. Stop on a changed
head, an unresolved concern or a failed check. Do not bypass protections.

1. [#357](https://github.com/kurok/pyvidsort/pull/357) filters and exports
   individual shots by keyword status. Reviewed head `b57c4e39965aecb29691e8fa9848c116c14a7fb0`.
   [Hosted checks](https://github.com/kurok/pyvidsort/actions/runs/53015426559).
   Expected tree on the above base is `dd41cc5273fedd28035b3e35637900a081d46177`.
2. [#358](https://github.com/kurok/pyvidsort/pull/358) reports missed visual pairs
   and weak-candidate false alarms. Reviewed head `fc7e27897de5be9ed2af9017373f43e6be85f495`.
   [Hosted checks](https://github.com/kurok/pyvidsort/actions/runs/53015432624).
   After both merges the expected tree is `61ca403bbf4029ca6584f4cf5eb8658dfc177e42`.

## Recover the two follow-ups

First check for existing PRs and branches. Reuse them if published.
If missing, fetch this branch and start each change separately from the
verified combined main. Cherry-pick **only** its individual commit.
Review any base change before resolving conflicts. Open a separate PR for
each feature. Add the real merge links to the roadmap and #293.
Leave the follow-up PRs for review.

| Branch | Saved change | Reference |
| --- | --- | --- |
| `feat/storage-goal-coverage` | [681e8e0](https://github.com/kurok/pyvidsort/commit/681e8e01dea72ce7eb816b02b45306d9945a6b2c) | [Storage goal](docs/guide/library.md#how-many-copies-could-cover-the-goal) · [ADR 0017](docs/decisions/0017-storage-review.md#locate-the-first-row-that-covers-the-goal) |
| `feat/matching-shot-view` | [0447bd0](https://github.com/kurok/pyvidsort/commit/0447bd09418a51d15d2d7a8430f89b3da5fef784) | [Matching shots](docs/guide/library.md#show-only-matching-shots) · [ADR 0065](docs/decisions/0065-offline-range-choice.md#show-only-matching-shots) |

The combined follow-up tree before this note is
`eaed47a14a225f8d22c247e316a115d69ba1c2ce`. Both patches and their combination
passed independent review. Each includes its guide, roadmap, handover,
testing notes, architecture, decision record and changelog changes.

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
