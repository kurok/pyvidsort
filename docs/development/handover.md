# Handover: resume the creator checks

All six milestones have software in place. Five acceptance criteria remain
unverified in closed issues. They require independent observations from
people reviewing or tagging real footage.

| Item | State |
| --- | --- |
| Labeled review or tagging session | None completed |
| Maintainer decision, 23 December 2026 | Close [#1](https://github.com/kurok/pyvidsort/issues/1), [#2](https://github.com/kurok/pyvidsort/issues/2), [#30](https://github.com/kurok/pyvidsort/issues/30), [#31](https://github.com/kurok/pyvidsort/issues/31) and [#104](https://github.com/kurok/pyvidsort/issues/104) as not planned, see [ADR 0054](../decisions/0054-unverified-closure.md) |
| Roadmap count | 27 of 30 milestone issues complete, 114 of 119 acceptance items checked |
| Known software defects in the trial tools | Fixed, see [what is already fixed](#what-is-already-fixed) |

To resume, reopen #1 and the issue whose check you want to run. Then follow its
section below. The [roadmap](roadmap.md#remaining-release-checks) explains why
the checks are still missing.

## Prepare locally

For offline lookup and accuracy labeling, an organizer can [rehearse
with Firefox](testing.md#try-the-two-firefox-workflows) on generated clips
before choosing a browser for a participant. Record which browser you use.

Use the [local trial options](roadmap.md#creator-trials-without-usb) to verify
an existing tag worksheet, retain a completed lookup or ask about costs after
both timed passes. A rehearsal or an input check leaves the issue counts
unchanged. The four hardware checks in [#162](https://github.com/kurok/pyvidsort/issues/162)
[passed on 30 December 2026](../results/macos-validation.md#direct-usb-recovery-trials).

## Resume safely

1. Set up a clean checkout with the
   [contributor setup](../../CONTRIBUTING.md#set-up-a-checkout) and the
   [browser dependencies](testing.md#local-browser-review).
2. Look for changes since this handover before you create a branch.

   ```sh
   git status --short --branch
   git fetch origin main
   gh pr list --state open
   gh issue list --state open
   gh issue list --state all --limit 1000 --json number,state,stateReason,body,milestone |
     python -m tools.check_roadmap
   ```

3. Prepare disposable copies of the footage, an isolated work directory and a
   separate backup. Use generated clips for regression tests.

Keep file names, labels, catalogs, raw reports, screenshots and private session
links off GitHub. Publish aggregates only. Do not run cleanup or purge during a
trial.

## 1. Measure the walkthrough · [#31](https://github.com/kurok/pyvidsort/issues/31)

- [ ] Follow the
  [measurement protocol](../results/walkthrough.md#remaining-validation).
  Report hardware, formats, counts, cold and warm scans, CPU including children,
  peak RAM, reads when available, catalog bytes per clip, peak temporary and
  cache use, first preview and time to a reviewed storage target.
  [Compare first and repeat costs](../results/test-history.md#compare-first-and-repeat-costs)
  within each stage. Preserve the raw measurements and note absent readings.
  Use [`--summary`](../results/test-history.md#read-the-benchmark-summary)
  for a quick check and `--sample-storage` to compare observed peaks.
- [ ] Report exact-match errors, near-match precision and recall, and technical
  false alarms separately. Include the creator comparison from #2 and an offline
  lookup of a tagged range with playback after reconnect.
  Report the [search and first-frame times](creator-trial.md#read-the-lookup-timings)
  separately. Record an unavailable replay delay as unknown.

For the standalone lookup, add [`--summary`](creator-trial.md#read-the-result-after-closing-the-window)
to read the outcome in the terminal after **Close trial**. Save a
private report with `--report` if needed. Record unsuccessful attempts
as well as verified replays. Keep scripted rehearsals separate.

For the accuracy check, a reviewer can [label a sample in the browser](../results/accuracy.md#label-clips-in-the-browser)
before seeing any detector results. Keep the worksheet private and report
how many clips the reviewer skipped.
Use [the paired check](../results/accuracy.md#compare-previews-with-originals)
to see which detections change when previews are available. Record actual
LRF use and fallback counts alongside the costs.
For each pass, [break down the missed visual pairs](../results/accuracy.md#account-for-missed-visual-pairs).
Report extra false alarms alongside any additional correct matches
from the weak list. Keep the primary precision and recall visible.
Use [per-stage sampling](../results/accuracy.md#sample-memory-during-accuracy-checks)
to compare observed memory peaks. Report any unavailable readings.

For a separate library walkthrough, [choose a later matching shot](../guide/library.md#choose-a-later-matching-shot)
in a clip with repeated tags. Record the intended range and the first
frame on reconnect. Keep scripted results separate from creator timings.

When a clip has many ranges, [show only matching shots](../guide/library.md#show-only-matching-shots).
Choose one while the folder is offline, reconnect and verify the
paused start before playing. Record any wrong choice as well as
the time to the first frame.

For a shot with a known length, [filter the saved ranges by duration](../guide/library.md#find-shots-by-duration).
Include a shorter shot with the same tag. Record which shot opens
after reconnect. Keep this exercise separate from timed observations.

For an editor handoff after the lookup, [export the matching ranges](../guide/library.md#export-just-the-matching-shots).
Check that unrelated shots stay out of the CSV. Keep the export private.
A successful download does not verify the creator's choice of shot.

After the lookup, you can [play just the saved shot](../guide/library.md#pause-after-a-saved-shot)
to inspect the chosen sound and picture. Keep replays separate from
the time to first frame. Reconnecting still leaves the player paused.

For a reviewer who loses track of similar clips, [show viewed
frames](creator-trial.md#keep-track-of-the-frames-you-viewed) with
`--show-progress`. Keep this setting and `--preview-on-select`
consistent between comparable attempts. A viewed frame alone cannot
establish successful replay.

In the [previous guided attempt](creator-trial.md#creator-lookup-result) the
creator chose another clip. Six scripted successes do not establish creator
success.

## 2. Measure assisted tagging · [#30](https://github.com/kurok/pyvidsort/issues/30)

- [ ] Use the
  [guided tagging protocol](../results/tagging.md#guided-browser-trial).
  Collect independent labels before revealing suggestions. Compare manual and
  assisted tagging on the same set. Publish accepted, edited, wrong and missed
  terms, retrieval success, elapsed time, CPU, GPU where measurable, peak memory
  and disk cost. Identify the model and effective policy.
  [Check which errors survived review](../results/tagging.md#check-which-tag-errors-remain)
  even if the total number of errors stayed the same.
  For each pass, [count missing and extra search results](../results/tagging.md#why-an-offline-search-failed)
  separately. Include matches on saved ranges.
  [Compare the same keyword and clip](../results/tagging.md#compare-search-errors-across-passes)
  across passes even when the total number of misses is unchanged.

A reviewer who notices a mistake later can [correct a saved word](../guide/library.md#correct-a-saved-keyword)
on one clip. In a timed comparison, let the reviewer make corrections
during the pass. Keep the original exported result once timing ends.

Check [the effect of range keywords](../results/tagging.md#how-range-keywords-change-search-results)
within each pass. A new exact search can offset another that lost
precision. Record both counts before comparing the methods.

For a mistake on just one shot, [edit that range’s labels](../guide/library.md#edit-the-labels-on-one-shot)
in a disposable library. Repeat the search for both the old and new
keywords. Keep the original trial results and reference labels intact.

For an existing library, [find clips without keywords](../guide/library.md#find-clips-without-keywords)
to see how much tagging remains. A tag on one saved range is enough
to leave that list. The count cannot establish accuracy or retrieval
success against independent labels.

To review partially labeled clips, [find shots without keywords](../guide/library.md#find-shots-without-keywords).
A clip with tags of its own can still have untagged ranges. Keep any
follow-up corrections separate from the original trial exports.

For an informal search exercise, [browse the saved vocabulary](../guide/library.md#browse-keywords-in-search-results)
without connecting the drive. Keep this separate from blind labeling.
The counts reveal which words a reviewer already saved.

For the separate offline exercise, choose a tag below the first 20
and [look it up by a fragment](../guide/library.md#find-a-less-common-keyword).
Record whether the reviewer chose the intended tag and clip.
Keep suggested fragments out of the blind comparison.

Before review, the organizer can [check which reference terms narrow
a search](../results/tagging.md#check-which-keywords-can-narrow-a-search).
Record whether the set tests individual clips, groups or both. Keep
the worksheet and the results away from the reviewer.

Compare [precision, recall and F1](../results/tagging.md#compare-tagging-accuracy)
across manual tags, original proposals and reviewed tags. Keep the
underlying counts so a small sample is visible.

Use [`--summary`](../results/tagging.md#read-the-tagging-summary) to
discuss gains and losses with the reviewer after the trial. Keep the
aggregate report for model details and comparison across sessions.

An organizer can [run a manual baseline](../results/tagging.md#time-manual-tagging-without-a-model)
without an installed model. Save fresh material for the paired trial.
The baseline alone leaves the criterion above unverified.

## 3. Compare like-for-like reviews · [#2](https://github.com/kurok/pyvidsort/issues/2)

Start with the [folder check](creator-trial.md#check-the-folders-before-labeling)
to rule out impossible comparisons before organizing a session.
Keep the same goal and tolerances for labeling. Check for shared scenes
and comparable review difficulty separately.

- [ ] Have an organizer
  [label both sets](creator-trial.md#label-both-sets-in-the-browser). Have a
  different person [run the timed player](creator-trial.md#use-the-timed-player).
  Record manual and assisted time, wrong suggestions, missed unique moments and
  rescues. A rescue is a rejected clip that the reviewer finally keeps.
  [Separate partial marks from complete misses](creator-trial.md#check-coverage-of-important-moments)
  before interpreting the unique-moment count.
  [Check the moments on rescued clips](creator-trial.md#check-what-a-rescued-clip-contains).
  Record clip rescues separately from the number of labeled moments
  they contain.
- [ ] Ask whether the reviewed storage benefit justified USB reads, CPU and
  catalog size. Record surprises and the resulting default decision. Separate
  projected savings from measured free space. Quarantine alone frees zero bytes.
  Use the [optional debrief](creator-trial.md#ask-the-reviewer-about-cost)
  to check incomplete goals and review outcomes before asking about costs.
  Compare [costs per reviewed GiB](creator-trial.md#compare-costs-per-reviewed-gib)
  alongside raw totals. Record how many bytes earned credit in each pass.

If a pass fails despite covering the byte target, [check the rejection
reasons](creator-trial.md#explain-a-rejection-without-credit) alongside
the stopping condition. Record the counts for each pass separately.
Keep the original score even if the reviewer explains a mistake later.

Outside the timed trial, compare the [storage queue estimate](../guide/library.md#how-many-copies-could-cover-the-goal)
with the copies a reviewer would actually give up. Keep the queue
away from participants before the manual pass. Reaching the target
in the queue alone supplies no time to a reviewed goal.

## What is already fixed

These six defects could have spoiled a trial. Each one has a regression test.

| Issue | Defect | Now | Decision |
| --- | --- | --- | --- |
| #31 | Two identical 512 MiB recordings exceeded the fixed 1 GiB read allowance of the [read-only benchmark](../../tools/benchmark_readonly.py). | You can raise the limits. A stopped comparison reports its limits and a retry step, and never counts as zero duplicates. | [ADR 0051](../decisions/0051-trial-coverage.md) |
| #31 | A recording under `.takes/` was scanned but missing from the benchmark roster and the [accuracy snapshot](../../tools/evaluate_accuracy.py). | Both use the [scanner's exclusions](../../pyvidsort/scan.py). | [ADR 0051](../decisions/0051-trial-coverage.md) |
| #30 | A wrong keyword on an earlier clip could not be removed in the [guided trial](../../tools/tag_trial.js) once another change was saved. | A correction applies to one clip, with a preview. | [ADR 0052](../decisions/0052-tag-corrections.md) |
| #30 | The [tag scorer](../../tools/evaluate_tags.py) accepted a reference with no words at all. | It refuses such a set. Single clips without relevant words are allowed. | [ADR 0052](../decisions/0052-tag-corrections.md) |
| #2 | The [timed review](../../tools/observe_review.py) could propose the organizer's preferred copy and record a Useful rating without a warning. | The rating stays, and conflicts with the labels are counted separately. | [ADR 0053](../decisions/0053-review-comparisons.md) |
| #2 | The [review scorer](../../tools/evaluate_review.py) treated group sizes `[2, 4]` and `[3, 3]` as equal work. | It compares the eligible copies in each group before it reports a time difference. | [ADR 0053](../decisions/0053-review-comparisons.md) |

## Verify and hand back

Run the line that matches your change, and add a regression test for each new
defect. Exercise changed browser interactions in Chrome.

```sh
python -m unittest tests.test_benchmark_readonly tests.test_benchmark_coverage
python -m unittest tests.test_observe_tags tests.test_tag_workflow tests.test_tag_retrieval
python -m unittest tests.test_observe_review tests.test_review_sets tests.test_review_trial
```

1. Link the pull requests and the aggregate evidence in
   [#104](https://github.com/kurok/pyvidsort/issues/104).
2. Update the guide, the roadmap and the decision records that apply in each
   pull request.
3. Check CI and the live roadmap again after the merge.
4. Keep the five checks unchecked until independent observations support them.
   Automated runs and agent labels are rehearsals. They cannot supply a creator's
   judgment or timing.
