# 0054 · Close the creator checks without verification

Status — Accepted

## Context

Five acceptance criteria on [#2](https://github.com/kurok/pyvidsort/issues/2),
[#30](https://github.com/kurok/pyvidsort/issues/30) and
[#31](https://github.com/kurok/pyvidsort/issues/31) need an organizer who
labels real footage and a different person who reviews it against the clock.
The software work in those issues is finished. The only recorded creator
attempt is an [offline lookup](../development/creator-trial.md#creator-lookup-result) that
ended with a different clip. No labeled review or tagging session was
completed, and the maintainer decided on 23 December 2026 not to run one.

The [roadmap check](../development/testing.md#verify-the-github-roadmap) accepted two
states only. An issue was open, or it was closed with every criterion checked.
Closing these issues would have failed the check or required marks for
evidence that does not exist.

## Decision

Close #2, #30 and #31 as not planned and leave their five criteria unchecked.
Close #104 and #1 the same way, because they track that work. State on each
issue that its creator test was not completed.

Accept an issue closed as not planned in the roadmap check. List it as closed
without verification, leave it out of the complete count and require its box
on #1 to stay unchecked. Report an inconsistency if every criterion on it is
checked, or if #1 itself is closed as completed while such an issue exists.
Keep all rules for completed issues.

Read `stateReason` from the issue export and refuse an export without it. A
missing reason would hide the difference between the two kinds of closure.

## Alternatives and consequences

Checking the criteria on the basis of scripted or agent runs would present
rehearsals as creator evidence, which [0049](0049-creator-rehearsals.md) rules
out. Leaving the issues open would show work that nobody plans to do.

Nobody has shown that assisted review or tagging saves a creator time, or that
the storage gained justifies the USB reads, CPU time and catalog size. Defaults
rest on automated checks and measurements. Cleanup remains experimental.
Earlier decision records may still call a creator check open. That evidence is
missing.

The trial tools and [protocols](../development/creator-trial.md) stay available. To take up
a check, reopen its issue with #1 and follow the [handover](../development/handover.md).

## Verification

Run `python -m unittest tests.test_roadmap`. The tests use synthetic exports. They
cover open and closed trackers, a wrongly checked box, a not planned issue
with every criterion checked, other closing reasons, a reopened issue and
exports with a missing or invalid reason.
