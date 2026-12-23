# Handover · Resume the creator checks

[Roadmap #1](https://github.com/kurok/pyvidsort/issues/1) · [Creator trial issue #104](https://github.com/kurok/pyvidsort/issues/104) · [Release checks](roadmap.md#remaining-release-checks)

**Status** — The software work is complete. The five unchecked items below need independent creator observations. No labeled review or tagging session was completed, and on 23 December 2026 the maintainer decided to close #1, #2, #30, #31 and #104 as not planned. See [ADR 0054](../decisions/0054-unverified-closure.md). The roadmap counts 27 of 30 milestone issues as complete and 114 of 119 acceptance items as checked.

**To resume** — Reopen #1 and the issue whose check you want to run, then follow its section below. The earlier software failures are fixed, see [ADR 0051](../decisions/0051-trial-coverage.md), [ADR 0052](../decisions/0052-tag-corrections.md) and [ADR 0053](../decisions/0053-review-comparisons.md).

## Resume safely

From a clean checkout, use the [contributor setup](../../CONTRIBUTING.md#set-up-a-checkout) and [browser dependencies](testing.md#local-browser-review). Check for changes since this handover before branching.

```sh
git status --short --branch
git fetch origin main
gh pr list --state open
gh issue list --state open
gh issue list --state all --limit 1000 --json number,state,stateReason,body,milestone |
  python -m tools.check_roadmap
```

Use generated fixtures for regressions. For real trials use disposable copies, an isolated work directory and a separate backup. Keep file names, labels, catalogs, raw reports, screenshots and private session links off GitHub. Publish aggregates only. Leave cleanup and purge disabled.

## 1. Measure the walkthrough · [#31](https://github.com/kurok/pyvidsort/issues/31)

- [x] In [the read-only benchmark](../../tools/benchmark_readonly.py), two identical 512 MiB recordings require the full 1 GiB comparison plus 128 KiB of edge reads. The fixed allowance stops the run. Test the boundary with simulated reads. Keep the inexpensive default, allow an explicit bounded increase, and report the limit, incomplete coverage and retry instructions. Never count an incomplete comparison as zero duplicates.
- [x] Align the benchmark roster and [accuracy snapshot](../../tools/evaluate_accuracy.py) with [scanner exclusions](../../pyvidsort/scan.py). A recording under `.takes/` can be scanned but missing from the first-preview roster. A changed sidecar there can escape the label check. Test both cases and keep excluded system folders out.
- [ ] Follow the [measurement protocol](../results/walkthrough.md#remaining-validation). Report hardware, formats, counts, cold and warm scans, CPU including children, peak RAM, reads when available, catalog bytes per clip, peak temporary and cache use, first preview and time to a reviewed storage target.
- [ ] Report exact-match errors, near-match precision and recall, and technical false alarms separately. Include the creator comparison from #2 and an offline tagged-range lookup with playback after reconnect. The [previous guided attempt](creator-trial.md#creator-lookup-result) chose another clip. Six scripted successes do not establish creator success.

## 2. Make tagging corrections reliable · [#30](https://github.com/kurok/pyvidsort/issues/30)

- [x] In the [guided trial](../../tools/tag_trial.js), add a wrong keyword to A, save a change on B, then return to A. The editor adds words and Undo remembers only the latest batch. Provide a scoped correction with preview, preserving B, other labels and pending decisions. Verify the saved export and offline search.
- [x] Reject an entirely empty reference vocabulary in [the shared scorer](../../tools/evaluate_tags.py) for both manual and paired reports. It can currently report a timing difference with zero retrieval queries. Allow individual clips with no relevant words when the set has other labels.
- [ ] Use the [guided tagging protocol](../guide/local-tags.md#guided-browser-trial). Collect independent labels before revealing suggestions. Compare manual and assisted tagging on the same set. Publish accepted, edited, wrong and missed terms, retrieval success, elapsed time, CPU, GPU where measurable, peak memory and disk cost. Identify the model and effective policy.

## 3. Compare like-for-like reviews · [#2](https://github.com/kurok/pyvidsort/issues/2)

- [x] In [the timed review](../../tools/observe_review.py), a cue can propose the organizer’s preferred copy for review and receive a Useful rating. Preserve that rating. Separately count exact candidates conflicting with independent keeper or protection labels. Keep identities private.
- [x] In [the comparison scorer](../../tools/evaluate_review.py), group sizes `[2, 4]` and `[3, 3]` can pass aggregate checks with different opportunities per keeper. Compare eligible copies per group before reporting a speedup. Preserve individual observations when withholding a comparison.
- [ ] Have an organizer [label both sets](creator-trial.md#label-both-sets-in-the-browser). Have a different person [run the timed player](creator-trial.md#use-the-timed-player). Record manual and assisted time, wrong suggestions, missed unique moments and rescues.
- [ ] Ask whether the reviewed storage benefit justified USB reads, CPU and catalog size. Record surprises and the resulting default decision. Separate projected savings from measured free space. Quarantine alone frees zero bytes.

## Verify and hand back

Run the relevant line for each PR and add a regression for each defect. Exercise changed browser interactions in Chrome.

```sh
python -m unittest tests.test_benchmark_readonly tests.test_benchmark_coverage
python -m unittest tests.test_observe_tags tests.test_tag_workflow tests.test_tag_retrieval
python -m unittest tests.test_observe_review tests.test_review_sets tests.test_review_trial
```

Link the PRs and aggregate evidence in [#104](https://github.com/kurok/pyvidsort/issues/104). Update the guide, roadmap and applicable decision records in each PR. Recheck CI and the live roadmap after integration. Keep the five field checks unchecked until supported by independent observations. Automated runs and agent labels are useful rehearsals. They cannot supply a creator’s judgments or timing.
