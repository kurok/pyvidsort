# 0048 · Separate community reports from milestone work

Status — Accepted

## Context

The [roadmap checker](../development/testing.md#verify-the-github-roadmap)
assumed every GitHub issue belonged to a milestone. A first-time
contributor could break the audit by filing a valid bug report.
Community members also need a safe way to describe a problem without
sharing a personal recording, log or catalog.

## Decision

Use issue forms for reproducible bugs and feature requests. Keep
security reports on a [private channel](../../.github/SECURITY.md). Count
open and closed issues outside the tracker with no milestone separately.
The checker still requires a matching milestone, tracker entry and
acceptance checklist for every issue referenced by either system.
Assigning a milestone without adding the tracker entry fails the audit.
The checker continues to read the entire export and emits no issue text.

Verify changes with synthetic fixtures on GitHub Actions. The workflow
has read-only repository access, uses pinned actions and runs with no
personal footage, model installation or publication credentials.
Check the installed Python wheel outside the checkout, including the
browser files and the [Apache-2.0 license](../../LICENSE).
Keep optional hardware and real-media checks local.

## Consequences

People can raise a concern before a maintainer decides to schedule it.
Unscheduled reports still need triage. A report omitted from both the
tracker and milestones cannot be distinguished from a task that was
never scheduled. The [contributor guide](../../CONTRIBUTING.md)
explains how to move it into scope. Hosted tests alone cannot verify
macOS drive behavior, creator judgments or MLX performance.

## Verification

Run `python -m unittest -v tests.test_roadmap` and the full issue audit.
Include open and closed community reports, a missing tracker reference
and a tracked issue with no milestone. Verify that only the first two
reports are excluded from milestone totals and that no body text leaks.
