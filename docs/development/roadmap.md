# Roadmap and current status

[Tracker #1](https://github.com/kurok/pyvidsort/issues/1) ·
[Milestones](https://github.com/kurok/pyvidsort/milestones) · [Open
issues](https://github.com/kurok/pyvidsort/issues) · [Decision
records](../decisions/README.md)

This page shows what is finished, what nobody has verified, and where the tool
stops. The evidence for each issue, with test runs and measurements, is in the
[release checks](../results/release-checks.md).

| Measure | GitHub audit on 31 December 2026 |
| --- | --- |
| Implementation issues | 27 of 30 complete |
| Acceptance items | 114 of 119 verified |
| Unverified items | Five, all of them need a creator who reviews or tags real footage |
| Cleanup | Experimental. Keep a separate backup. |

An estimate, tag, score or rejection alone never permits a move or a permanent
removal. For tests that write, use generated copies.

## Milestones

All six milestones are built. Issues #2, #30 and #31 are closed as not planned,
because their creator checks were not done.

| Milestone | What works now | Issues | Status |
| --- | --- | --- | --- |
| M1 · Inventory and exact duplicates | [Scan a drive](../guide/scanning.md), keep an offline catalog and [find exact copies](../guide/duplicates.md#find-exact-copies) with a full byte comparison | #2 to #8 | #3 to #8 complete. #2 has two unverified items. |
| M2 · Similarity and quality | [Find similar takes](../guide/duplicates.md#choose-a-comparison), [spot technical problems](../guide/finding-moments.md#technical-quality-review) and [rank clips against a storage goal](../guide/library.md#rank-a-storage-review) | #9 to #13 | Complete |
| M3 · Terminal review and recovery | [Decide in the terminal](../guide/library.md#terminal-review), [quarantine, restore and purge](../guide/cleanup.md) with a recovery journal | #14 to #19 | Complete |
| M4 · Local browser | [Play, compare and mark ranges](../guide/browser-review.md) in a private browser session, also for batches | #20 to #23 | Complete |
| M5 · Search and export | [Label and search clips offline](../guide/library.md), [export metadata and copy keepers](../guide/batch-and-exchange.md) | #24 to #28 | Complete |
| M6 · Optional model and field trials | [Tag suggestions from a local model](../guide/local-tags.md), private measurements and trial tools | #29 to #31 | #29 complete. #30 has one unverified item and #31 has two. |

Work after the milestones includes the [drive
workspace](../guide/library.md#drive-workspace) and fixes for scans, archives,
recovery and the trial tools. The [applicability
log](../decisions/applicability-log.md) lists each change with the decisions it
follows.

### File protection follow-up

The [safety work in #293](https://github.com/kurok/pyvidsort/issues/293) covers
[late markers](../guide/scanning.md#hold-a-recording), Keep ranges under another
path, conflicts between damaged journal entries, recovery without overwriting
and [archive copies](../guide/batch-and-exchange.md#verified-keeper-archives)
interrupted before their final rename. These changes landed in [#300](https://github.com/kurok/pyvidsort/pull/300).

### Review and reliability follow-up

[PR #302](https://github.com/kurok/pyvidsort/pull/302) delivered
[batch readiness](../guide/cleanup.md#review-a-batch-in-the-browser), Keep decisions in
[space estimates](../guide/finding-moments.md#find-repeated-footage-and-long-holds),
[decision import previews](../guide/batch-and-exchange.md#review-decisions) and
clearer refusals for damaged data, unavailable volumes and a busy catalog.

The device-number rehearsal now has a timeout and validates responses
([#301](https://github.com/kurok/pyvidsort/pull/301)). The tag argument order check
passed on Python 3.9.6.

After [PR #304](https://github.com/kurok/pyvidsort/pull/304), a
[light scan](../guide/scanning.md#a-clip-that-could-not-be-read) retries a
failed recording when stale video metadata conflicts with the error and the
catalog size is incorrectly zero. Reject stays blocked if that retry fails.
The regression uses a damaged catalog and a simulated probe.

## Remaining release checks

No creator has completed the timed review or the tagging trial. Nobody has shown
that assisted review or tagging saves time, or that the storage gained is worth
the USB reads, CPU time and catalog size.

On 23 December 2026 the maintainer decided to close these checks without that
evidence. The five items stay unchecked. The reasons are in [ADR
0054](../decisions/0054-unverified-closure.md).

| Missing evidence | Issues | How to obtain it |
| --- | --- | --- |
| Independent creator observations | [#2](https://github.com/kurok/pyvidsort/issues/2), [#31](https://github.com/kurok/pyvidsort/issues/31) | Compare manual and assisted review on matched sets. Record missed moments, USB cost and time to the storage goal. Repeat the [offline lookup](creator-trial.md#creator-lookup-result) that ended with the wrong clip. |
| Independently labeled clips | [#30](https://github.com/kurok/pyvidsort/issues/30) | Measure manual and assisted tagging on the same labeled set. Include corrections, missed terms, retrieval and resource costs. |

To take up a check, follow the [handover](handover.md) and the [creator
trial](creator-trial.md). Scripted runs and agent labels are rehearsals. They do
not count as creator evidence, see [ADR
0049](../decisions/0049-creator-rehearsals.md).

### Creator trials without USB

The [31 December roadmap audit](testing.md#verify-the-github-roadmap) found five
unchecked criteria in the three closed issues above. These steps work on local
copies and leave those criteria open for independent observations.

| Issue | What you can do locally | What remains unknown |
| --- | --- | --- |
| [#2](https://github.com/kurok/pyvidsort/issues/2) | [Ask the reviewer about cost](creator-trial.md#ask-the-reviewer-about-cost) after both timers stop with `--debrief`. | Whether assistance is worthwhile for a creator. Local runs leave USB reads unmeasured. |
| [#30](https://github.com/kurok/pyvidsort/issues/30) | [Check the label file](../results/tagging.md#verify-the-labels-before-review) against the ordered clips with `--verify-labels` before opening a model. | Whether an independent review improves tagging accuracy, retrieval or time. |
| [#31](https://github.com/kurok/pyvidsort/issues/31) | [Keep an offline lookup result](creator-trial.md#try-an-offline-lookup-by-itself) with `--report`, including a missed shot. | How often a creator finds and replays the right range, and the full cost of the reviewed workflow. |

[ADR 0063](../decisions/0063-creator-trial-evidence.md) describes which results
can be saved and when. No trial can approve cleanup or change a default.

### Time manual tagging without a model

For [#30](https://github.com/kurok/pyvidsort/issues/30), a reviewer can
[time a manual pass](../results/tagging.md#time-manual-tagging-without-a-model)
on numbered copies and check offline search against independent labels.
[ADR 0076](../decisions/0076-guided-manual-tagging.md) keeps the result
separate from a paired comparison. No model or USB drive is needed.
The creator comparison still requires both methods.
A [generated browser check](../results/test-history.md#guided-tagging-checks)
verified two offline searches on four clips with inference blocked.

### Compare the clips missed by each tagging method

For [#30](https://github.com/kurok/pyvidsort/issues/30), a paired report
now [counts search errors shared by both methods](../results/tagging.md#compare-search-errors-across-passes)
and those unique to each. This shows when assistance recovers one shot
but loses another, even with identical totals. [ADR 0075](../decisions/0075-offline-search-errors.md#compare-errors-across-passes)
keeps the keywords and clip identities private. The independent
comparison remains outstanding.

### Measure what range keywords add to offline search

For [#30](https://github.com/kurok/pyvidsort/issues/30), each tagging
pass can [separate matches supplied by saved ranges](../results/tagging.md#how-range-keywords-change-search-results)
from those already found by whole-clip labels. [ADR 0075](../decisions/0075-offline-search-errors.md#measure-the-effect-of-range-keywords)
tracks exact searches gained and lost even when the total is unchanged.
The [generated test](../results/tagging.md#generated-offline-check)
verified both outcomes against disconnected catalogs. Independent
labels and timed manual and assisted passes are still needed.

### Read benchmark results in the terminal

For [#31](https://github.com/kurok/pyvidsort/issues/31),
[`--summary`](../results/test-history.md#read-the-benchmark-summary)
shows the measured stages and the changes on repeat. With storage
sampling enabled, [ADR 0077](../decisions/0077-repeat-scan-costs.md#display-stage-costs)
also covers peak cache and temporary file comparisons. The creator
walkthrough still needs a timed review and offline replay.

### Compare repeat costs on local copies

For [#31](https://github.com/kurok/pyvidsort/issues/31), the
[read-only benchmark](../results/test-history.md#compare-first-and-repeat-costs)
reports how CPU time, elapsed time, reads, storage and sampled memory
changed on a second pass. [ADR 0077](../decisions/0077-repeat-scan-costs.md)
separates missing readings from measured zeros and excludes incomparable
pairs. The creator walkthrough remains unverified.
A [four-clip check](../results/test-history.md#generated-four-clip-check)
used 0.5900 CPU seconds for visual analysis and 0.0517 on repeat
with all four results reused. The catalog stayed at 36 KiB.

### Read the results of a tagging trial

For [#30](https://github.com/kurok/pyvidsort/issues/30), an organizer
can [read a terminal summary](../results/tagging.md#read-the-tagging-summary)
after manual tagging or a paired trial. It separates tag errors from
missed clips and shows when an exact search improved or regressed.
[ADR 0030](../decisions/0030-tag-trials.md#summarize-completed-trials)
keeps the full report available. Independent labels and a timed
comparison are still needed.

### Compare tag accuracy before and after review

For [#30](https://github.com/kurok/pyvidsort/issues/30), [compare precision,
recall and F1](../results/tagging.md#compare-tagging-accuracy) for manual
tags, original proposals and the reviewed tags on the same clips.
[ADR 0030](../decisions/0030-tag-trials.md#measure-whole-clip-accuracy)
keeps these scores separate from offline retrieval. The comparison
still needs independent labels and a timed reviewer.

### Check what a tagging trial can distinguish

For [#30](https://github.com/kurok/pyvidsort/issues/30), the organizer
can [inspect reference keyword coverage](../results/tagging.md#check-which-keywords-can-narrow-a-search)
before starting a timed session. The counts show whether a word
identifies one clip, a group or the entire set. [ADR 0063](../decisions/0063-creator-trial-evidence.md#check-keyword-coverage)
keeps the answers private. The trial still needs independent labels
and a reviewer.

### Find gaps in offline tagging

For [#30](https://github.com/kurok/pyvidsort/issues/30) and
[#31](https://github.com/kurok/pyvidsort/issues/31), the library
and `find` can [locate clips without saved keywords](../guide/library.md#find-clips-without-keywords).
A range keyword makes the clip searchable. Pending suggestions do
not count. [ADR 0012](../decisions/0012-creator-library.md#saved-keyword-availability)
keeps unknown labels out of the totals. The filter shows where to
continue tagging. Accuracy still requires independent labels.

### Browse the words used in the library

For [#30](https://github.com/kurok/pyvidsort/issues/30) and
[#31](https://github.com/kurok/pyvidsort/issues/31), creators can
[browse the most common saved keywords](../guide/library.md#browse-keywords-in-search-results)
across all results and choose a word for the next search, even offline.
[ADR 0012](../decisions/0012-creator-library.md#keyword-counts-in-search-results)
counts a word once per clip. The independent tagging and retrieval
checks remain outstanding.

### Fix a keyword after review

For [#30](https://github.com/kurok/pyvidsort/issues/30), a creator can
[replace or remove a saved keyword](../guide/library.md#correct-a-saved-keyword)
in the library even after editing other clips. [ADR 0081](../decisions/0081-library-keyword-correction.md)
keeps the correction and the reviewed suggestion together through
preview, save and browser undo. A timed comparison against independent
labels is still needed.

### Correct one shot without retagging the clip

For [#30](https://github.com/kurok/pyvidsort/issues/30) and
[#31](https://github.com/kurok/pyvidsort/issues/31), creators can
[edit one range’s labels](../guide/library.md#edit-the-labels-on-one-shot)
in the library. [ADR 0082](../decisions/0082-range-label-edits.md)
keeps the original times, protection and other shots intact.
A corrected search result alone cannot establish tagging accuracy.

### Local measurements for the remaining criteria

[PR #315](https://github.com/kurok/pyvidsort/pull/315) merged at
[`ed3b9c2`](https://github.com/kurok/pyvidsort/commit/ed3b9c2d562631cb7292f4b44c44eb02f606f86b)
after [all three checks passed](https://github.com/kurok/pyvidsort/actions/runs/52749186319).
[PR #316](https://github.com/kurok/pyvidsort/pull/316) added the measurements
below and merged at
[`ff9e230`](https://github.com/kurok/pyvidsort/commit/ff9e23000cd7c2c20924ded63c07710d5f2f9496)
after [all three checks passed](https://github.com/kurok/pyvidsort/actions/runs/52759278202).
Both merged trees match their tested revisions.

- **#2 and #31** — [Sample memory separately for each stage](../results/test-history.md#sample-memory-for-each-stage)
  of a local benchmark or timed comparison. A generated browser rehearsal
  recorded different peaks for the two passes even though the earlier
  high-water mark stayed the same.
- **#30** — [Compare the same searches](../results/tagging.md#compare-the-same-searches)
  across manual and assisted tagging. Count queries that work in only one
  pass even when both have the same total. Optional memory sampling includes
  live descendants during local inference.

[ADR 0064](../decisions/0064-measuring-trial-passes.md) defines the scope.
These checks add no independent creator observations. The milestone counts
are unchanged.

### Show only matching shots

For [#31](https://github.com/kurok/pyvidsort/issues/31), a creator
can [isolate matching shots in playback order](../guide/library.md#show-only-matching-shots)
and choose a start directly from the offline list. [ADR 0065](../decisions/0065-offline-range-choice.md#show-only-matching-shots)
keeps reconnect and playback separate. A creator still needs to
find the intended shot and verify it after reconnecting.

### Offline range selection

For [#31](https://github.com/kurok/pyvidsort/issues/31), the
[Library](../guide/library.md#reconnect-a-selected-clip) can reopen a
different saved moment in the selected clip. A generated Chrome check
replayed the 4-second search match and a 1-second alternative with zero
offline video requests. [ADR 0065](../decisions/0065-offline-range-choice.md)
keeps the search result and the temporary playback choice separate.
The guided lookup now [times replay separately](creator-trial.md#read-the-lookup-timings)
from the offline search. A first frame can be timed even if it comes from
the wrong clip. Only a frame in the requested range on the right clip
verifies replay.
The guided creator lookup still needs an independent observation.
A [generated Chrome check](testing.md#local-browser-review) observed
0.124 seconds to the first observed replay frame and zero offline media requests.
The measurement excludes drive mounting and human search time.

### Matching the storage goal

For [#2](https://github.com/kurok/pyvidsort/issues/2), the
[trial organizer and scorer](creator-trial.md#use-existing-exact-reports)
compare how many eligible copies and groups can each reach the goal.
Two generated sets offered the same total and needed only one rejection,
yet one set had twice as many ways to finish with that rejection. The
comparison now stops before timing. [ADR 0066](../decisions/0066-review-goal-counts.md)
explains which results remain available for earlier reviews. No real
review time or savings can be inferred from these fixtures.

[PR #317](https://github.com/kurok/pyvidsort/pull/317) merged at
[`e1d2d26`](https://github.com/kurok/pyvidsort/commit/e1d2d26c61116994c57f13f715f62af2b31afb10)
after [three successful checks](https://github.com/kurok/pyvidsort/actions/runs/52762979699).
[PR #318](https://github.com/kurok/pyvidsort/pull/318) followed at
[`2759b52`](https://github.com/kurok/pyvidsort/commit/2759b52538bd6b5ee105079b32f1c371d12449ba)
after [fresh checks on the new base](https://github.com/kurok/pyvidsort/actions/runs/52766989496).
Both merged trees matched their reviewed revisions. The follow-up audit
still found 114 of 119 criteria verified.

### Keep results from local trials

For #2, #30 and #31, [save a private report](creator-trial.md#save-a-private-trial-report)
from a timed review, a tagging comparison or an offline lookup. A generated
Chrome review produced an owner-only file identical to stdout. The report
retained the scripted marker and withheld comparative savings.
[ADR 0067](../decisions/0067-private-trial-reports.md) describes how to
preserve a completed result if another file takes the name. The five
creator observations remain outstanding.

### Record the test environment

For #31, add [`--system-info`](../results/test-history.md#record-the-system-used-for-a-benchmark)
to the read-only benchmark to keep the reported OS family, architecture,
logical CPU count and physical memory with the format and sample counts.
The local smoke check used one generated clip and all six scan passes.
[ADR 0068](../decisions/0068-benchmark-system-info.md) limits what the
tool records. Creator timings and physical disk reads remain separate.

[PR #319](https://github.com/kurok/pyvidsort/pull/319) merged at
[`0ffab8c`](https://github.com/kurok/pyvidsort/commit/0ffab8c4b03e07d20be656e43fa300e8ca696c7d)
after [all three checks passed](https://github.com/kurok/pyvidsort/actions/runs/52775186525).
Interrupted browser requests now send their diagnostic to stderr so a
command's JSON output stays readable. [PR #320](https://github.com/kurok/pyvidsort/pull/320)
followed at [`6d45111`](https://github.com/kurok/pyvidsort/commit/6d4511137360c943e51e4e9cb419fac49260f9df)
after [fresh checks on the new base](https://github.com/kurok/pyvidsort/actions/runs/52778868772).
Both merged trees matched the reviewed revisions.

### Label detection accuracy locally

For [#31](https://github.com/kurok/pyvidsort/issues/31), an independent
reviewer can [label a benchmark sample in the browser](../results/accuracy.md#label-clips-in-the-browser).
The player keeps a pinned reference at the chosen time. It records exact
and picture groups, seven technical conditions and explicit skips. The
scorer uses the resulting private worksheet. [ADR 0069](../decisions/0069-guided-accuracy-labels.md)
keeps detector output out of the labeling session.

The generated rehearsal confirmed three clips and skipped one. That
checks the workflow only. The five independent observations remain
outstanding.

[PR #321](https://github.com/kurok/pyvidsort/pull/321) merged at
[`c45bff2`](https://github.com/kurok/pyvidsort/commit/c45bff23262ce71261910751651dd56d3ed87766)
after [all three checks passed](https://github.com/kurok/pyvidsort/actions/runs/52782613047).
The merged tree matched the reviewed revision.

### Account for missed visual pairs

For [#31](https://github.com/kurok/pyvidsort/issues/31), the accuracy
report [separates weak matches, insufficient samples and other misses](../results/accuracy.md#account-for-missed-visual-pairs).
It also shows how many pairs and false alarms a reviewer would see
with both lists. [ADR 0070](../decisions/0070-paired-source-accuracy.md#account-for-missed-visual-pairs)
preserves primary scores for comparisons. Measuring detection quality
on real footage still requires an independent worksheet.

### Compare preview and original detection

For [#31](https://github.com/kurok/pyvidsort/issues/31), [compare both
sources](../results/accuracy.md#compare-previews-with-originals) on one
worksheet. The report separates full byte verification from picture
matches and technical false alarms. It shows which detections changed
and compares CPU time, elapsed time and storage costs.
[ADR 0070](../decisions/0070-paired-source-accuracy.md) explains how the
two passes handle unequal coverage. The comparison is opt-in.

### Check which tag errors survived review

For [#30](https://github.com/kurok/pyvidsort/issues/30), [compare initial
suggestions with final tags](../results/tagging.md#check-which-tag-errors-remain)
using the same reference. The scorer counts recovered misses, lost correct
tags and wrong tags that remain or appear during review. [ADR 0071](../decisions/0071-tag-review-outcomes.md)
keeps whole-clip accuracy separate from offline search. No timed creator
comparison has been completed.

[PR #322](https://github.com/kurok/pyvidsort/pull/322) merged at
[`7fbe66d`](https://github.com/kurok/pyvidsort/commit/7fbe66dee7e0fab357c2479070e6dbb5b54e84fe)
after [all three checks passed](https://github.com/kurok/pyvidsort/actions/runs/52787738129).
[PR #323](https://github.com/kurok/pyvidsort/pull/323) followed at
[`dfa13d0`](https://github.com/kurok/pyvidsort/commit/dfa13d0249b45e3095427e6e9551fc33494fa420)
with the same tag changes reviewed on top of #322. The [PR run](https://github.com/kurok/pyvidsort/actions/runs/52792321456)
reached its 35-minute limit in the Python job. The browser and wheel
jobs passed. See the [run on the merged revision](https://github.com/kurok/pyvidsort/actions/runs/52798792270).
The five creator criteria remain unverified.

### Check what the reviewer marked

For [#2](https://github.com/kurok/pyvidsort/issues/2), [inspect the coverage
of important moments](creator-trial.md#check-coverage-of-important-moments)
in each review. The scorer distinguishes marks that cover a moment
together from partial or absent marks. It also reports the subset outside
exact groups. [ADR 0072](../decisions/0072-review-moment-coverage.md)
preserves the earlier requirement for a single covering mark. Independent
review times and outcomes are still missing.

### Check the moments in rescued clips

For [#2](https://github.com/kurok/pyvidsort/issues/2), the timed review
[shows labeled moments on rescued clips](creator-trial.md#check-what-a-rescued-clip-contains)
and how the reviewer marked them. [ADR 0072](../decisions/0072-review-moment-coverage.md#moments-in-rescued-clips)
keeps clip decisions separate from coverage of each moment.
Independent reviews and judgments about storage costs are still needed.

### Measure memory during accuracy scoring

For [#31](https://github.com/kurok/pyvidsort/issues/31), [sample resident
memory by stage](../results/accuracy.md#sample-memory-during-accuracy-checks)
in either a single accuracy run or a preview comparison. The paired
report shows signed differences for visual and quality analysis.
[ADR 0073](../decisions/0073-accuracy-stage-memory.md) explains what the
readings include. The four-clip generated check verifies the measurement
path only.

[PR #325](https://github.com/kurok/pyvidsort/pull/325) merged at
[`c1c8339`](https://github.com/kurok/pyvidsort/commit/c1c8339eefd2f4979d853f19dcefc37544f8d2c8)
after [all three checks passed](https://github.com/kurok/pyvidsort/actions/runs/52799212576).
[PR #326](https://github.com/kurok/pyvidsort/pull/326) followed at
[`ce339fb`](https://github.com/kurok/pyvidsort/commit/ce339fb10018c97dc6a8bf115dc18f8c7cb4e81c)
after [all three checks passed on the updated base](https://github.com/kurok/pyvidsort/actions/runs/52808960019).
The [initial browser job](https://github.com/kurok/pyvidsort/actions/runs/52808960019/job/163465449397)
failed during temporary catalog removal. It [passed on retry](https://github.com/kurok/pyvidsort/actions/runs/52808960019/job/163476740098)
with the same files. [PR #327](https://github.com/kurok/pyvidsort/pull/327) addresses the test server shutdown race.
Both merged trees matched the reviewed files.

### Rehearse offline lookup and labeling in Firefox

For [#2](https://github.com/kurok/pyvidsort/issues/2) and
[#31](https://github.com/kurok/pyvidsort/issues/31), an organizer can
[try Firefox](testing.md#try-the-two-firefox-workflows) before a session.
Both generated checks passed in Linux on Docker Desktop. Lookup found
the right clip, made zero offline media requests and replayed it in range
after reconnect. Labeling confirmed three clips and skipped one. Firefox
could not open its temporary profile in the local macOS run.
[ADR 0074](../decisions/0074-firefox-creator-trials.md) keeps Chromium
as the default. All five creator criteria remain unverified.

[PR #327](https://github.com/kurok/pyvidsort/pull/327) merged at
[`d895d88`](https://github.com/kurok/pyvidsort/commit/d895d884ca0e3ebe78c1aa5a3d3fc6ff4fb12050)
after [all three checks passed](https://github.com/kurok/pyvidsort/actions/runs/52811780077).
[PR #328](https://github.com/kurok/pyvidsort/pull/328) followed at
[`944b057`](https://github.com/kurok/pyvidsort/commit/944b0575c3c135d2170471fbcd843ccf298a1482)
after [all three checks passed](https://github.com/kurok/pyvidsort/actions/runs/52819398057).
The [first #328 run](https://github.com/kurok/pyvidsort/actions/runs/52814670843) flagged a missing
test module in the browser job. The updated workflow now includes
`tests.test_lookup` in the required list. Both merged trees matched
the reviewed changes on their respective bases.

### Explain failed offline searches

For [#30](https://github.com/kurok/pyvidsort/issues/30), the manual
baseline and paired tagging reports now [distinguish missing clips from
extra results](../results/tagging.md#why-an-offline-search-failed).
In the two-clip fixture, a saved range added one unwanted match to an
otherwise exact search. Whole-clip tags were unchanged. [ADR 0075](../decisions/0075-offline-search-errors.md)
explains the counts. Independent tagging and timing remain unverified.

[PR #329](https://github.com/kurok/pyvidsort/pull/329) merged at
[`b1ff2df`](https://github.com/kurok/pyvidsort/commit/b1ff2df4a8f166ffa3bb910f9e6d785b3fc46d01)
after [all three checks passed](https://github.com/kurok/pyvidsort/actions/runs/52822809963).
[PR #330](https://github.com/kurok/pyvidsort/pull/330) followed at
[`88f5a70`](https://github.com/kurok/pyvidsort/commit/88f5a708a0dd152524f910746c86edd0ac8773c2)
after [all three checks passed](https://github.com/kurok/pyvidsort/actions/runs/52822832170).
Both merged trees matched the reviewed changes on their respective bases.

### Review the trade-off before giving feedback

For [#2](https://github.com/kurok/pyvidsort/issues/2), the
[optional debrief](creator-trial.md#ask-the-reviewer-about-cost)
shows why a pass fell short, how the reviewer rated suggestions and
how their marks covered moments outside exact groups. It displays
valid time and resource differences after both timers stop.
[ADR 0063](../decisions/0063-creator-trial-evidence.md#review-outcomes-before-feedback)
keeps these results separate from the reviewer's judgment. No change
to the default follows from a rehearsal.

[PR #331](https://github.com/kurok/pyvidsort/pull/331) merged at
[`80ddb95`](https://github.com/kurok/pyvidsort/commit/80ddb95835e00f045c553287cd120bdd98814c47)
after [all three checks passed](https://github.com/kurok/pyvidsort/actions/runs/52826273186).
[PR #332](https://github.com/kurok/pyvidsort/pull/332) followed at
[`3c8eb6c`](https://github.com/kurok/pyvidsort/commit/3c8eb6ca905da5b1ab08d27507b9c27b020a7428)
after [all three checks passed](https://github.com/kurok/pyvidsort/actions/runs/52826287928).
Both merged trees matched the reviewed changes on their respective bases.

### Compare saved frames while the drive is away

For [#2](https://github.com/kurok/pyvidsort/issues/2) and
[#31](https://github.com/kurok/pyvidsort/issues/31), reviewers can
[pin a frame](../guide/library.md#compare-two-saved-frames-offline)
and compare similar takes across searches in the library.
[ADR 0023](../decisions/0023-offline-reference.md#compare-two-saved-frames-in-the-library)
limits the pin to one browser snapshot. The guided lookup retains
its own reference. The previous creator result remains unchanged.

[PR #333](https://github.com/kurok/pyvidsort/pull/333) merged at
[`4e2c2c6`](https://github.com/kurok/pyvidsort/commit/4e2c2c6a4799251b93818d934c3e95c591ad14fc)
after [all three checks passed](https://github.com/kurok/pyvidsort/actions/runs/52842122799).
[PR #334](https://github.com/kurok/pyvidsort/pull/334) followed at
[`424f945`](https://github.com/kurok/pyvidsort/commit/424f94505c172502710c27813a132b8291df503a)
after [all three checks passed](https://github.com/kurok/pyvidsort/actions/runs/52842584598).
Both merged trees matched the reviewed changes on their respective bases.

### Find clips ready for offline comparison

For [#2](https://github.com/kurok/pyvidsort/issues/2) and
[#31](https://github.com/kurok/pyvidsort/issues/31), [filter by saved frame](../guide/library.md#find-clips-with-or-without-a-saved-frame)
in the library or with `find`. Check for missing pictures before
disconnecting and narrow an offline search to clips with a picture.
[ADR 0023](../decisions/0023-offline-reference.md#filter-on-local-frame-availability)
keeps the check local and separate from reconnect verification.
A creator still needs to find and replay the intended shot.

[PR #335](https://github.com/kurok/pyvidsort/pull/335) merged at
[`38a9d88`](https://github.com/kurok/pyvidsort/commit/38a9d882af06f9545c743d41ba32bce432dfd1c8)
after [all three checks passed](https://github.com/kurok/pyvidsort/actions/runs/52846876132).
[PR #336](https://github.com/kurok/pyvidsort/pull/336) followed at
[`0ccc9b4`](https://github.com/kurok/pyvidsort/commit/0ccc9b4585dcc5bb36dab0568cd4a6ee5f5b4bb5)
after [all three checks passed](https://github.com/kurok/pyvidsort/actions/runs/52846892324).
Both merged trees matched the reviewed changes on their respective bases.

### Browse a page of saved frames

For [#2](https://github.com/kurok/pyvidsort/issues/2) and
[#31](https://github.com/kurok/pyvidsort/issues/31), the library can
[show saved pictures together](../guide/library.md#browse-saved-frames-together)
so a creator can find a take by sight. [ADR 0078](../decisions/0078-saved-frame-grid.md)
limits each group to nine local pictures. The guided lookup still
needs a creator to find and replay the intended shot independently.

[PR #337](https://github.com/kurok/pyvidsort/pull/337) merged at
[`6f2d36a`](https://github.com/kurok/pyvidsort/commit/6f2d36a1f2690209e0db9e3e0bc09adf6db94827)
after [all three checks passed](https://github.com/kurok/pyvidsort/actions/runs/52850046008).
[PR #338](https://github.com/kurok/pyvidsort/pull/338) followed at
[`1b3176a`](https://github.com/kurok/pyvidsort/commit/1b3176a587f0a3a25fc20be74f78384bf6ec31ab)
after [all three checks passed](https://github.com/kurok/pyvidsort/actions/runs/52850058659).
Both merged trees matched the reviewed changes on their respective bases.

### Find a shot by matching one saved range

For [#31](https://github.com/kurok/pyvidsort/issues/31) and
[#2](https://github.com/kurok/pyvidsort/issues/2), the library and
`find` can [require one range to match](../guide/library.md#find-a-shot-within-one-saved-range).
This avoids combining words from different shots in a long clip.
[ADR 0079](../decisions/0079-same-range-search.md) preserves clip-wide
exclusions and the existing reconnect checks. A creator still needs
to identify and replay the intended shot independently.

[PR #339](https://github.com/kurok/pyvidsort/pull/339) merged at
[`9feb326`](https://github.com/kurok/pyvidsort/commit/9feb3260c3574a506a696f577e81656cd441c67f)
after [all three checks passed](https://github.com/kurok/pyvidsort/actions/runs/52857547293).
[PR #340](https://github.com/kurok/pyvidsort/pull/340) followed at
[`23e0c3e`](https://github.com/kurok/pyvidsort/commit/23e0c3e2a92d0fbf317a88816213b76fa29e9e0d)
after [all three checks passed](https://github.com/kurok/pyvidsort/actions/runs/52857558657).
Both merged trees matched the reviewed changes on their respective bases.

### Preview a selected offline shot

For [#2](https://github.com/kurok/pyvidsort/issues/2) and
[#31](https://github.com/kurok/pyvidsort/issues/31), the library can
[open a saved frame on selection](../guide/library.md#preview-on-offline-selection).
The [guided lookup](creator-trial.md#open-the-picture-when-choosing-a-clip)
also offers this option. [ADR 0023](../decisions/0023-offline-reference.md#preview-on-explicit-selection)
keeps the two timing protocols distinguishable. The earlier unsuccessful
lookup stands. A creator still needs to find and replay the intended shot.

[PR #341](https://github.com/kurok/pyvidsort/pull/341) merged at
[`911ad4f`](https://github.com/kurok/pyvidsort/commit/911ad4f9ae30fc55f54e33a5a6eb5125c085f235)
after [all three checks passed](https://github.com/kurok/pyvidsort/actions/runs/52944859390).
[PR #342](https://github.com/kurok/pyvidsort/pull/342) followed at
[`712130b`](https://github.com/kurok/pyvidsort/commit/712130be1e366b5d118a07899e7d6367b3d0af82)
after [all three checks passed](https://github.com/kurok/pyvidsort/actions/runs/52944873102).
Both merged trees matched the reviewed changes on their respective bases.

### Check the review sets before labeling

For [#2](https://github.com/kurok/pyvidsort/issues/2) and
[#31](https://github.com/kurok/pyvidsort/issues/31), [check the two
folders](creator-trial.md#check-the-folders-before-labeling) with
`tools.label_review --preflight`. It can rule out a storage goal or
a mismatched pair before anyone watches the clips. [ADR 0080](../decisions/0080-review-preflight.md)
keeps the check separate from saved labels, creator timings and
cleanup. No browser or external drive is needed.

[PR #343](https://github.com/kurok/pyvidsort/pull/343) merged at
[`2ec3a15`](https://github.com/kurok/pyvidsort/commit/2ec3a159739dbc7c6e507f2f4594d74d555b1085)
after [all three checks passed](https://github.com/kurok/pyvidsort/actions/runs/52948174653).
[PR #344](https://github.com/kurok/pyvidsort/pull/344) followed at
[`7b0edda`](https://github.com/kurok/pyvidsort/commit/7b0edda26fb7b708c40c4ca1d36038e5ec2f0f98)
after [all three checks passed](https://github.com/kurok/pyvidsort/actions/runs/52948186512).
Both merged trees matched the reviewed changes on their respective bases.

### Find repeated shots within one clip

For [#2](https://github.com/kurok/pyvidsort/issues/2) and
[#31](https://github.com/kurok/pyvidsort/issues/31), the library and
`find` can [show every matching range](../guide/library.md#choose-a-later-matching-shot)
while counting the clip once. A creator can choose a later match before
reconnecting. [ADR 0079](../decisions/0079-same-range-search.md#all-matching-ranges)
preserves the first seek and the original clip checks. Independent
identification and replay of a shot remain unverified.

[PR #345](https://github.com/kurok/pyvidsort/pull/345) merged at
[`52e6bc6`](https://github.com/kurok/pyvidsort/commit/52e6bc6e225fd54bc580ef6753b26277b82309c5)
after [all three checks passed](https://github.com/kurok/pyvidsort/actions/runs/52956447905).
[PR #346](https://github.com/kurok/pyvidsort/pull/346) followed at
[`944edc4`](https://github.com/kurok/pyvidsort/commit/944edc4c00284875d19b6abed534ae145ce256bc)
after [all three checks passed](https://github.com/kurok/pyvidsort/actions/runs/52956458421).
Both merged trees matched the reviewed changes on their respective bases.

### Review one saved shot at a time

For [#2](https://github.com/kurok/pyvidsort/issues/2) and
[#31](https://github.com/kurok/pyvidsort/issues/31), the library can
[pause after a saved shot](../guide/library.md#pause-after-a-saved-shot)
when a creator clicks its range button. [ADR 0065](../decisions/0065-offline-range-choice.md#pause-after-playing-a-saved-range)
keeps reconnect paused and the stop local to the player. A creator
still needs to identify and replay the intended shot independently.

[PR #347](https://github.com/kurok/pyvidsort/pull/347) merged at
[`29e99fd`](https://github.com/kurok/pyvidsort/commit/29e99fdcb846eed6b3f0fc6c2f05bed1105a3e89)
after [all three checks passed](https://github.com/kurok/pyvidsort/actions/runs/52959199640).
[PR #348](https://github.com/kurok/pyvidsort/pull/348) followed at
[`a70ea8e`](https://github.com/kurok/pyvidsort/commit/a70ea8eae388f0d11eb067de37cb9af6c12da97c)
after [all three checks passed](https://github.com/kurok/pyvidsort/actions/runs/52959210588).
Both merged trees matched the reviewed changes on their respective bases.

### Hand off the matching shots

For [#2](https://github.com/kurok/pyvidsort/issues/2) and
[#31](https://github.com/kurok/pyvidsort/issues/31), a creator can now
[export the matching shots](../guide/library.md#export-just-the-matching-shots)
and omit unrelated ranges from the same clip. The terminal supports
[CSV and JSON filters](../guide/batch-and-exchange.md#export-only-matching-ranges).
[ADR 0013](../decisions/0013-batches-and-exchange.md#export-matching-ranges)
preserves revision checks and the full export option. The creator
lookup and timed review remain unverified.

[PR #349](https://github.com/kurok/pyvidsort/pull/349) merged at
[`0b2ca9e`](https://github.com/kurok/pyvidsort/commit/0b2ca9e42435424aa59207418bc0ef6a95a7d5fb)
after [all three checks passed](https://github.com/kurok/pyvidsort/actions/runs/52991647573).
[PR #350](https://github.com/kurok/pyvidsort/pull/350) followed at
[`eee4024`](https://github.com/kurok/pyvidsort/commit/eee40240a2f93986c638ca7273eb2335ac1cc007)
after [all three checks passed](https://github.com/kurok/pyvidsort/actions/runs/52994483920).
The [CLI fix](https://github.com/kurok/pyvidsort/commit/71811f942b18892915ddbf3358715e27d193e1b1)
registers both new text filters for validation before opening the catalog.
Both merged trees matched the reviewed changes on their respective bases.

### Find a shot long enough for an edit

For [#2](https://github.com/kurok/pyvidsort/issues/2) and
[#31](https://github.com/kurok/pyvidsort/issues/31), [search by shot
duration](../guide/library.md#find-shots-by-duration) while the source
is offline. The browser and terminal can export matching shots using
the same limits. [ADR 0079](../decisions/0079-same-range-search.md#filter-by-shot-duration)
keeps the search independent of recording length and export handles.
The effect on creator review time still needs measurement.

[PR #351](https://github.com/kurok/pyvidsort/pull/351) merged at
[`304bb42`](https://github.com/kurok/pyvidsort/commit/304bb42b3c7469822e6bbe914d64974f2375516a)
after [all three checks passed](https://github.com/kurok/pyvidsort/actions/runs/52997446514).
[PR #352](https://github.com/kurok/pyvidsort/pull/352) followed at
[`95f8f63`](https://github.com/kurok/pyvidsort/commit/95f8f6359dd5c225434c6dbcff199d9c152f9624)
after [all three checks passed](https://github.com/kurok/pyvidsort/actions/runs/52997454605).
Both merged trees matched the reviewed changes on their respective bases.

### Keep track of viewed frames during lookup

For [#2](https://github.com/kurok/pyvidsort/issues/2) and
[#31](https://github.com/kurok/pyvidsort/issues/31), an organizer
can [show progress during the guided lookup](creator-trial.md#keep-track-of-the-frames-you-viewed).
A reviewer can then open the next unseen frame in the current results.
[ADR 0023](../decisions/0023-offline-reference.md#progress-in-a-guided-lookup)
keeps viewing history in the tab. The earlier wrong selection remains
part of the record. A fresh creator observation is still needed.

[PR #353](https://github.com/kurok/pyvidsort/pull/353) merged at
[`7f643a4`](https://github.com/kurok/pyvidsort/commit/7f643a443f5cddd4443b8d8171ae307cdb644a38)
after [all three checks passed](https://github.com/kurok/pyvidsort/actions/runs/53007606491).
[PR #354](https://github.com/kurok/pyvidsort/pull/354) followed at
[`8405ba7`](https://github.com/kurok/pyvidsort/commit/8405ba7048a8c0356025ecb264654a49e584744e)
after [all three checks passed](https://github.com/kurok/pyvidsort/actions/runs/53007616036).
Both merged trees matched the reviewed changes on their respective bases.

### Explain a rejection without credit

For [#2](https://github.com/kurok/pyvidsort/issues/2) and
[#31](https://github.com/kurok/pyvidsort/issues/31), the scorer and
optional debrief [explain uncredited rejections](creator-trial.md#explain-a-rejection-without-credit).
[ADR 0037](../decisions/0037-timed-review.md#explain-rejections-without-credit)
counts each once. The reason can help a reviewer explain a surprise
after timing. The cost judgment still belongs to the reviewer.

### Compare costs per reviewed GiB

For [#2](https://github.com/kurok/pyvidsort/issues/2), the
[review report and debrief](creator-trial.md#compare-costs-per-reviewed-gib)
show CPU seconds and final catalog bytes per GiB of eligible reviewed
copies. [ADR 0063](../decisions/0063-creator-trial-evidence.md#cost-per-reviewed-gib)
keeps the figures separate from goal completion and actual free space.
The creator still needs to judge whether assistance was worth the cost.

[PR #355](https://github.com/kurok/pyvidsort/pull/355) merged at
[`81324e5`](https://github.com/kurok/pyvidsort/commit/81324e58178b5a6cc6757a1c7d831c4c81efb467)
after [all three checks passed](https://github.com/kurok/pyvidsort/actions/runs/53011039557).
[PR #356](https://github.com/kurok/pyvidsort/pull/356) followed at
[`248f220`](https://github.com/kurok/pyvidsort/commit/248f220b4982d8296f1cddf0be52265b35d27150)
after [all three checks passed](https://github.com/kurok/pyvidsort/actions/runs/53011048210).
Both merged trees matched the reviewed changes on their respective bases.

### Find shots without keywords

For [#30](https://github.com/kurok/pyvidsort/issues/30) and
[#31](https://github.com/kurok/pyvidsort/issues/31), the library and
CLI can [find untagged shots on tagged clips](../guide/library.md#find-shots-without-keywords)
while the drive is offline. The same filter works in range exports.
[ADR 0079](../decisions/0079-same-range-search.md#check-keywords-on-each-shot)
keeps these matches separate from clip-wide status. Tag coverage
alone cannot establish whether a creator found the right shot.

[PR #357](https://github.com/kurok/pyvidsort/pull/357) merged at
[`c627505`](https://github.com/kurok/pyvidsort/commit/c627505a4dbe20c81132a25f31e204c725ec6ed5)
after [all three checks passed](https://github.com/kurok/pyvidsort/actions/runs/53015426559).
[PR #358](https://github.com/kurok/pyvidsort/pull/358) followed at
[`9adc9c3`](https://github.com/kurok/pyvidsort/commit/9adc9c30da42aa77960511ccbd0948c0b7f89b22)
after [all three checks passed](https://github.com/kurok/pyvidsort/actions/runs/53015432624).
Both merged trees matched the reviewed changes on their respective bases.

### Locate the storage goal in a review queue

For [#2](https://github.com/kurok/pyvidsort/issues/2) and
[#31](https://github.com/kurok/pyvidsort/issues/31), see
[how many exact copies could cover the goal](../guide/library.md#how-many-copies-could-cover-the-goal)
and jump to that row in Storage review. [ADR 0017](../decisions/0017-storage-review.md#locate-the-first-row-that-covers-the-goal)
limits the subtotal to verified bytes in the displayed queue.
A timed review is still needed to measure how long it takes to
decide which copies to give up.

[PR #359](https://github.com/kurok/pyvidsort/pull/359) merged at
[`f0c5d59`](https://github.com/kurok/pyvidsort/commit/f0c5d59098d16908daebb7f7e85aae1a4b602401)
after [all three checks passed](https://github.com/kurok/pyvidsort/actions/runs/53019594452).
[PR #360](https://github.com/kurok/pyvidsort/pull/360) followed at
[`0dab721`](https://github.com/kurok/pyvidsort/commit/0dab721e7426c7c2a6a70743cfeb9054dc26e1d6)
after [all three checks passed](https://github.com/kurok/pyvidsort/actions/runs/53019601781).
Both merges matched the reviewed files on their respective bases.

### Find a less common keyword

For [#30](https://github.com/kurok/pyvidsort/issues/30) and
[#31](https://github.com/kurok/pyvidsort/issues/31), [look up a saved
word by a fragment](../guide/library.md#find-a-less-common-keyword)
offline. [ADR 0012](../decisions/0012-creator-library.md#find-a-keyword-by-part-of-its-name)
keeps the clip selection separate from the list of words. Independent
labels and timed retrieval still require a creator.

[PR #361](https://github.com/kurok/pyvidsort/pull/361) merged at
[`8e08f9a`](https://github.com/kurok/pyvidsort/commit/8e08f9ac711d47048e88c2099b00f6538f4f4f20)
after [all three checks passed](https://github.com/kurok/pyvidsort/actions/runs/53031089834).
The initial run caught an unclassified CLI option. The fix records
keyword fragments as a display option in the test inventory.
[PR #362](https://github.com/kurok/pyvidsort/pull/362) followed at
[`7b5da84`](https://github.com/kurok/pyvidsort/commit/7b5da845a497fdc7ebec35309145c65dde8199e9)
after [all three checks passed](https://github.com/kurok/pyvidsort/actions/runs/53026082004).
Both merged trees matched the reviewed changes on their respective bases.

### Read a completed lookup result

For [#31](https://github.com/kurok/pyvidsort/issues/31), a reviewer
can [read the result after the window closes](creator-trial.md#read-the-result-after-closing-the-window).
[ADR 0063](../decisions/0063-creator-trial-evidence.md#summarize-a-completed-lookup)
keeps a missed shot separate from missing replay evidence. The
independent replay check remains open for a creator.

### Physical drive follow-up

The four direct recovery tests of [#162](https://github.com/kurok/pyvidsort/issues/162)
[passed on 30 December 2026](../results/macos-validation.md#direct-usb-recovery-trials)
on a USB drive with Mac OS Extended (Journaled). They are separate from the milestone
counts above. The earlier trials below prepared them.

On 30 December 2026 the [physical scan comparison](../results/macos-validation.md#one-denied-read-and-a-disconnected-drive)
passed on a FAT32 USB drive. A light scan protected one unreadable clip and
finished. Unplugging the read-only drive interrupted a second scan. Both
clip IDs remained available offline.

After [#309](https://github.com/kurok/pyvidsort/pull/309), the
[USB-backed APFS trial](../results/macos-validation.md#usb-backed-apfs-recovery-after-ejection)
covered all four recovery paths. A physical cable cycle preserved the detached
image. A file in macOS Trash blocked closure. A separate image remount
changed the device number and exercised restore and nested protection.
A [separate Finder trial](../results/macos-validation.md#finder-trash-and-put-back-on-a-local-image)
verified Move to Trash, refusal of closure, Put Back and byte-for-byte
restore on a local APFS image.

To repeat the direct trials, [check the candidate drive](testing.md#check-a-usb-drive-before-recovery-trials)
before you prepare any files. The tested FAT32 driver refused exclusive moves.

- [Restore after a device number change and check a nested volume](testing.md#check-a-returned-drive-and-scan-errors).
- [Prepare the interrupted purge trials](testing.md#prepare-an-interrupted-purge-on-usb)
  with the helper from [#308](https://github.com/kurok/pyvidsort/pull/308).
  It stops before removal for Finder Trash or before the journal update for
  missing-file closure.

Power loss during a write is still untested.

[PR #303](https://github.com/kurok/pyvidsort/pull/303) covers interrupted
[macOS image rehearsals](testing.md#use-disposable-disk-images).
[PR #305](https://github.com/kurok/pyvidsort/pull/305) moved ordinary APFS
and exFAT images to `diskutil` on supported Macs. The flush and label checks
now cover the remaining layouts in [PR #306](https://github.com/kurok/pyvidsort/pull/306)
under [ADR 0062](../decisions/0062-generated-image-layouts.md).
A flushed sample survived cloning and remount on all four filesystems.

### Hosted verification

On 30 December 2026 GitHub Actions was enabled and the [manual CI
run](https://github.com/kurok/pyvidsort/actions/runs/52720735993) tested
[`99c03b2`](https://github.com/kurok/pyvidsort/commit/99c03b2e7fad3f50d0ffffc3c3d01857c940ced2)
on `main` after #310.

| Job | Result |
| --- | --- |
| Install and check wheel | Passed |
| Browser and audio tests | Failed with six errors in 440 tests. Four involved deeply nested suggestion evidence. Two tests expected the old drive and cleanup checks. |
| Tests (Python 3.14) | Cancelled at the 20-minute limit before the full suite and lint finished. The partial log also showed failures in the lookup and volume tests. |

[PR #311](https://github.com/kurok/pyvidsort/pull/311) handles damaged suggestion evidence, updates the test
fixtures and allows 35 minutes for the Python job. All three jobs keep
their existing checks. The browser tests cover refusals during selection
and when a journal changes before preview.

The [push run on `main`](https://github.com/kurok/pyvidsort/actions/runs/52730823606)
at [`e0cc3bb`](https://github.com/kurok/pyvidsort/commit/e0cc3bbc55401c886f732138a64f66b6db9930aa)
passed all three jobs on 30 December 2026. This completes hosted verification
for [#293](https://github.com/kurok/pyvidsort/issues/293). The [push run after
#312](https://github.com/kurok/pyvidsort/actions/runs/52742026445) also passed
all three jobs at `794a472`. The [four USB trials](#physical-drive-follow-up)
passed later that day.

The [first browser job for the updated #326](https://github.com/kurok/pyvidsort/actions/runs/52808960019/job/163465449397)
failed while removing a temporary catalog after the saved-choice check.
The [test server](testing.md#browser-and-audio-tests-in-ci) now waits for
accepted requests before the fixture removes its files. Production
review and cleanup behavior stays the same.

## Known limits

| Area | Limit |
| --- | --- |
| Data safety | Power loss during an active write is untested. Keep a separate backup. |
| Drives | On the tested exFAT and FAT32 drivers you can review and scan, but cleanup is blocked. They do not report the [exclusive rename](../decisions/0011-volume-capabilities.md) that safe moves need. |
| Systems | macOS and Linux are tested. Native Windows is unsupported. |
| Python versions | Python 3.9 and newer are supported. Continuous integration runs Python 3.14 on Ubuntu. Python 3.9 and macOS need a [local run](testing.md#verify-the-python-distribution). |
| Browsers | Use Chrome or Chromium for the full workflow. [Firefox coverage](../guide/getting-started.md#which-browser-to-use) is limited to two guided trials. Safari is untested. |
| Camera files | Only a recording and its paired LRF preview can move together. Other companion groups and camera card folders are protected from cleanup, and archives refuse card layouts they do not support. |
| Suggestions | Similar takes, technical flags and tags are hints. Look at both originals before you decide. |
| Metadata | Some [export formats lose range data](../guide/batch-and-exchange.md#tags-sidecars-and-editor-ranges). Use sidecar files for camera masters, because embedded keywords go into new copies only. |
| Local models | Gemma 4 with MLX is tested on Apple silicon. The Ollama path is untested with a live model. |

## Verification history

<a id="latest-merge-verification"></a>

The [release checks](../results/release-checks.md) page holds the record for
each milestone and issue, and these snapshots:

- [Latest merge verification](../results/release-checks.md#latest-merge-verification),
  pull requests #74 to #102
- [Verification at 4aa4678](../results/release-checks.md#earlier-verification-at-4aa4678)
- [Verification at ee06b75](../results/release-checks.md#historical-verification--ee06b75)
- [Verification at a388a23](../results/release-checks.md#verification-snapshot)

Other measurements are listed in the [results index](../results/README.md).

## How work is tracked

Each issue keeps its own acceptance items. The [roadmap
audit](testing.md#verify-the-github-roadmap) compares the tracker, the
milestones and the issue states, and counts untracked community reports
separately.

Anyone can [report a
problem](https://github.com/kurok/pyvidsort/issues/new/choose). A report needs
no milestone until a maintainer plans the work, see [ADR
0048](../decisions/0048-community-triage.md).
