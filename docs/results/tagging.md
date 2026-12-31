# Tag suggestion trials and measurements

To use the feature, read [Get keyword suggestions from a local model](../guide/local-tags.md).
This page holds the evidence behind that guide and the steps to measure the
suggestions on your own clips.

## Summary

| Question | Answer |
| --- | --- |
| What was measured | How often suggested keywords agree with keywords that independent agents gave to the same pictures, whether offline searches find the right clips, and what the models cost in time, CPU and memory. |
| On what | Cached LRF pictures from private camera recordings, in scored samples of 4 to 32 clips. All runs used the local 4-bit Gemma 4 models E4B and 31B with mlx-vlm 0.8.6 on one Apple M5 Max with 128 GiB. |
| What it does not show | Accuracy against a creator's own judgment, time saved, sound or events between the sampled pictures, other computers, or a live Ollama model. No creator has completed the [guided trial](#guided-browser-trial). See [ADR 0054](../decisions/0054-unverified-closure.md). |

What the results mean:

- **E4B alone** (`gemma4-fast`) is the fastest and needs about 6 GiB. It agreed
  least with the reference in each of the three samples that compared both models.
- **31B alone** (`gemma4`) needs about 18 GiB. It had the highest raw agreement
  in each of those three samples.
- **Both models** (`gemma4-auto`) scored between the two in the two samples that
  tested all three modes. This mode needs as much memory as 31B. It can use more CPU time than 31B alone when many clips need a second look.
- **Search stays inexact.** A keyword search returned exactly the expected clips
  for a minority of the reference words in most raw runs. Check every suggestion.
- **Water, trails and landscapes.** On 32 recordings, the `clip-combined-v5`
  policy found four more correct water and trail keywords than the default and
  added three wrong ones. It found no more landscapes, but suggested nine fewer
  wrong ones. It took 98.8 seconds longer.

## On this page

- Measure your own clips: [guided browser trial](#guided-browser-trial),
  [source clip retrieval](#can-tags-find-the-source-clip) and
  [private reports](#measure-usefulness-privately)
- One model or two: [blind comparison](#blind-agent-tag-comparison),
  [first routing rule](#selective-review-results) and
  [coverage rule](#checking-stable-e4b-labels)
- Prompts and policies: [evidence prompt](#evidence-prompt-comparison),
  [terrain prompt](#water-trail-and-landscape) and
  [combined review](#combined-terrain-review)
- Cost: [worker CPU and shutdown](#worker-cpu-and-shutdown)
- Limits, reuse and shutdown in detail: [technical notes](#technical-notes)

The sections below were part of the guide until 23 December 2026. They moved
here with their text and numbers unchanged. Generated test patterns and the
checks for contributors are in the [test history](test-history.md#optional-local-vision-model).

## Guided browser trial

This checkout tool measures how long a reviewer takes to tag the same
clips with and without local Gemma 4 suggestions. It needs the
[browser test environment](../development/testing.md#local-browser-review), FFmpeg
and ffprobe. The assisted pass also needs the [installed MLX worker](../guide/local-tags.md#gemma-4-with-mlx).
Use three to eight short, playable MP4 or DJI LRF files totaling at most
96 MiB. Choose different recordings. Keep their order fixed between
commands. A selected LRF becomes the numbered video for this trial.
Check the original master separately for anything the preview omits.

### Prepare independent answers

An organizer should define useful search terms before the reviewer sees
any suggestions. Agree on a vocabulary and granularity. Keep the expected
terms for each clip private. With the virtual environment active, choose
an unused worksheet path in a private directory outside the checkout and
the media folders. The tool refuses a path inside the checkout or at any
depth inside a folder with the clips before the browser opens. It knows
only the clips that you name, so it accepts a folder above them.

```sh
python -m tools.observe_tags --label "$trial/answers.json" clip1.LRF clip2.LRF clip3.LRF
```

Choose **Start reference pass**, play each numbered recording and add
whole-clip keywords. Choose **Preview changes**, then apply. Confirm each
clip, including any needing no keywords. Use **Undo last edit** right after
a mistake, or [correct a saved keyword](#correct-a-saved-keyword) later. The
set needs at least one reference keyword. Single clips can stay empty.
No model runs during labeling. The new owner-only file contains numbered
names, content checksums and keywords. Keep it off GitHub.

### Verify the labels before review

Before inviting the reviewer, check the private answer file against the same
clips in the same order. This step works without a browser, FFmpeg or Gemma.

```sh
python -m tools.observe_tags --verify-labels "$trial/answers.json" clip1.LRF clip2.LRF clip3.LRF
```

The command reads up to 96 MiB of clip data, compares each checksum with
its numbered entry and checks that the files stayed unchanged during the
read. It makes no copies and creates no catalog. For these three matching
clips it prints `{"verified_clips": 3, "source_changes": 0}`. No keywords,
hashes or paths appear in the result. If it refuses, check the order, the
clip versions and the worksheet. At least one clip must have a keyword.

This verifies the inputs only. The timed comparison checks them again.
Only an independent reviewer can tell whether the terms are useful.

### Check which keywords can narrow a search

A keyword shared by every clip can give a perfect search result even
though it does nothing to narrow the list. Before inviting a reviewer,
add `--coverage` to [the label check](#verify-the-labels-before-review)
to see what the proposed reference set can test.

```sh
python -m tools.observe_tags --verify-labels "$trial/answers.json" --coverage \
  clip1.LRF clip2.LRF clip3.LRF
```

The optional `coverage` object contains counts only. The tool uses
the terms it already validated, without reading the clips again.
It treats equivalent spellings on one clip as one keyword.

| Fields | What they count |
| --- | --- |
| `labeled_clips`, `empty_clips` | Clips with at least one keyword and clips with none |
| `distinct_terms`, `clip_term_pairs` | Different keywords and their total appearances across clips |
| `singleton_terms` | Keywords that identify a single clip |
| `shared_terms` | Keywords that match several clips but leave some out |
| `ubiquitous_terms` | Keywords that match every clip in the set |
| `clips_with_unique_term` | Clips identifiable by at least one single-clip keyword |
| `clips_with_duplicate_term_sets` | Clips whose complete keyword set matches another clip's, including repeated empty sets |

For example, give three clips the labels `coast, boat`, `coast, boat`
and `coast, pier`. Only `pier` picks out one clip. Two clips have the
same keyword set. A search for `coast` returns all three. Such a set
can test retrieval of a group, but the first two clips cannot be
distinguished by these keywords alone.

Keep the vocabulary faithful to the footage. A shared term or an
empty clip can be useful. The check neither rejects these cases nor
predicts what a reviewer or model will find. Actual offline searches
run during the [guided trial](#guided-browser-trial).

### Time manual tagging without a model

Use this mode to measure manual tagging and offline search before setting
up a model. Have an organizer [prepare the answers](#prepare-independent-answers)
and a different person tag the same clips in the same order. The reviewer
should have no access to the answers.

```sh
python -m tools.observe_tags --manual-only "$trial/answers.json" \
  --report "$trial/manual-baseline.json" clip1.LRF clip2.LRF clip3.LRF
```

Use a new report name in a private directory outside the checkout and
clip folders. Omit `--report` for terminal output only. Add
`--sample-memory` before the clips for optional process-tree sampling.
Leave out `--model`, `--auto-policy` and `--first`.

Click **Start manual pass**. Play each numbered copy, enter the words
you would search for, preview and apply changes, then confirm the clip.
Finish the pass after the last clip. Closing the browser cancels the trial.

Read the `manual` section for elapsed time, CPU seconds, work directory
size and label counts. The timer excludes clip preparation, export and
the offline check. The tool temporarily hides the numbered copies and
checks actual offline searches against the export. Compare
`offline_exact_retrievals` with `queries`, then check [missing and extra
matches](#why-an-offline-search-failed). The report omits the search terms
and clip names.

A standalone pass cannot establish time saved. To compare methods, use
the paired command below with fresh material or another reviewer. Reusing
the same reviewer and clips can give the second session an advantage.

### Time both methods

Have a different person review the same files. Start with either method.
Alternate which comes first across reviewers or separate sets to reduce
the effect of remembering earlier answers.

```sh
python -m tools.observe_tags --compare "$trial/answers.json" \
  --model gemma4-fast --first manual clip1.LRF clip2.LRF clip3.LRF
```

To [save the aggregate result](../development/creator-trial.md#save-a-private-trial-report),
add `--report "$trial/tagging.json"` before the clips. Use a new name each
time. This option works with `--manual-only`, `--compare` and scripted `--check` runs.
Keep the answer file separate. The labeling and verification commands
refuse `--report`.

Each pass opens a new library. Choose **Start** when ready. The manual
pass accepts your own words. In the assisted pass, inspect the displayed
sample times, accept, rename or dismiss every proposal and add any missing
words. Confirm each clip. Finish the pass to continue. Closing the window
cancels the comparison. A running model call may take time to finish.
The start screen allows ten minutes and each review allows twenty.

In the guided review, **Rename** opens a keyword field. Type the
correction, choose **Preview rename**, inspect the proposed change
and choose **Apply**. Cancel or Escape leaves the suggestion pending.
Use **Accept** to keep a suggestion as written. Blank or equivalent
replacements keep the dialog open.

Add [`--sample-memory`](test-history.md#sample-memory-for-each-stage) to
`--compare` or `--check` to measure each timed pass separately. The assisted
pass includes model inference. Labeling, preparation, export and offline
checks fall outside these windows. The model's own memory limit still
applies. Avoid adding the overlapping process and model measurements.

#### Correct a saved keyword

All three passes show **Correct** beside each saved keyword. Use it when a
wrong word is on an earlier clip and you have saved another clip since.
Open that clip and choose **Correct**. Type the right word and choose
**Preview correction**, or choose **Preview removal**. The preview lists the
keywords the clip will have. Choose **Apply** and confirm the clip again.

A correction changes one keyword on the open clip. Other keywords, other
clips and pending suggestions stay unchanged. If the word came from an
accepted or renamed suggestion, that decision changes too. A new word counts
as edited, the suggested word counts as accepted and a removal counts as
dismissed. Enter one keyword at a time, without commas. **Undo last edit** restores
the keyword and the earlier decision.

If the browser loses contact while saving, choose **Retry refresh**.
This reads the current library without resending the edit. Inspect the
result before confirming. A lost reply can leave the outcome unknown.
In that case the previous Undo target is cleared. The trial waits for
a successful refresh before accepting another confirmation.

If **Undo last edit** restores a dismissed suggestion on a confirmed
clip, the trial reopens that clip and clears its confirmation. Review
the suggestion and confirm the clip again. The assisted pass checks all
clips for pending suggestions before finishing. If that check fails,
the timer keeps running and you can retry by confirming the clip again.

Use `--model gemma4 --first assisted` for the larger model with the
assisted pass first. The worker takes one midpoint sample per copy,
with a 120-second inference budget and an 8,192 MiB E4B or 24,576 MiB
31B limit. For `--model gemma4-auto` the guided trial requests two
pictures per clip, a shared 240 seconds and 24,576 MiB. To test
[combined terrain review](#combined-terrain-review) add
`--auto-policy clip-combined-v5` to the auto comparison. It allows
420 seconds for the extra checks. Both `--compare` and `--check` record
the effective auto policy, including the default `clip-evidence-v3`.
Keep the independent labeling pass free of model options. The tool
gives only the temporary copies Keep decisions so
they qualify for inference. It never marks the source library.

Timing starts when the tool receives the start click. It includes library
loading, any model work and review through final confirmation. Preparation,
export and search checks fall outside this time. The test temporarily
renames only the copy folder, runs each reference keyword through
`find --offline-only` in both catalogs and compares the returned paths
with the exports. It prints aggregate JSON. `seconds_saved` is manual
time minus assisted time. Check both retrieval counts and errors before
deciding whether any time saving is useful. See the
[measurement notes](test-history.md#guided-tagging-checks).

### Read the tagging summary

Add `--summary` before the clips in a manual or paired trial. For example,
after the organizer has [verified the labels](#verify-the-labels-before-review),
run the following with a different reviewer.

```sh
python -m tools.observe_tags --compare "$trial/answers.json" \
  --model gemma4-fast --first manual --sample-memory --summary \
  clip1.LRF clip2.LRF clip3.LRF
```

The summary goes to standard error after the trial succeeds. Standard
output and any `--report` file still contain the same JSON. You can also
use `--summary` with `--manual-only`. Labeling, verification and scripted
checks refuse it.

Read whole-clip errors separately from offline searches. A search can
miss two expected clips even when the remaining clips have the right
tags.
In a paired run, **gained** counts searches that returned exactly the
right clips only with assistance. **Lost** counts the reverse. One gain
and one loss can leave the total unchanged. Proposal errors describe
the model's original suggestions, before the reviewer fixed any tags.

The cost difference subtracts manual from assisted. For example,
`-3.0000 s elapsed` means the assisted pass took three seconds less.
Inference is already part of that pass. **Work** measures files in the
work directory at the end of each pass. Compare peak resident memory
only when both passes have samples. An unavailable reading differs
from a measured zero. Keep the JSON for the full trial details.

### Measure the offline search check

Add `--measure-search` to a guided tagging pass to see what the
offline check costs. You can use the manual baseline without a model.

```sh
python -m tools.observe_tags --manual-only "$trial/answers.json" --measure-search --summary clip1.LRF clip2.LRF clip3.LRF
```

With `--compare` the manual and assisted passes each get their own
`offline_search_cost` object. The same field is available under
`manual` for `--manual-only`. Read it separately from the time and
CPU spent tagging.

| Field | Meaning |
| --- | --- |
| `queries` | Number of distinct normalized reference keywords checked in that catalog |
| `elapsed_seconds` | Wall time for the batch of offline searches and result checks |
| `cpu_seconds` | CPU time for that batch in the trial process and its completed children |

These totals include comparing results with the export. They exclude
tagging, inference and the folder rename. They measure an automated
check. A reviewer looking for a shot also spends time choosing terms
and inspecting results. Use the [guided lookup](../development/creator-trial.md#read-the-lookup-timings)
for that question.

The option reuses the same searches. A zero can reflect rounding.
An omitted field means the cost was not measured. `--check` can
rehearse measurement without claiming creator accuracy. Omit
`--measure-search` when collecting or verifying reference labels.

### Compare tagging accuracy

Use the same independent labels for every comparison. A paired trial
reports three sets of whole-clip tags.

| JSON field | What it measures |
| --- | --- |
| `manual` | The reviewer’s tags without assistance |
| `model_proposals` | The model’s original suggestions before review |
| `assisted` | The final tags after edits, dismissals and additions |

A manual baseline reports only `manual`. In each set, read `precision`,
`recall` and `f1` next to `correct`, `wrong` and `missed`. JSON uses
fractions from 0 to 1. [`--summary`](#read-the-tagging-summary) shows
percentages. Scripted browser checks omit these accuracy results.

For example, suppose the model suggested four tags across the clips.
Three matched the reference, one was wrong and two expected tags
were missing.

| Measure | How to read it | Example |
| --- | --- | --- |
| Precision | What share of the supplied tags was correct? | 3 of 4, or 75% |
| Recall | What share of the expected tags did we find? | 3 of 5, or 60% |
| F1 | Twice the correct count divided by twice the correct count plus wrong and missed counts | 6 of 9, about 67% |

Each distinct clip and normalized keyword pair counts once. Totals
are pooled across clips, so a clip with more terms contributes more
pairs. If there are no predictions, precision is `null` and both recall
and F1 are zero. If every prediction is wrong, precision is zero.

A keyword on a saved range can still find the right clip in an
[offline search](#compare-the-same-searches). These scores count only
whole-clip terms. Check both views before drawing conclusions about
whether the tags helped a creator.

### Compare the same searches

In a paired report from `tools.evaluate_tags` or a completed human
`tools.observe_tags --compare` session, read `retrieval_comparison` alongside
the two `exact_retrievals` totals. Each distinct reference keyword counts
once. An exact search must return every expected clip and no others.
The scorer includes keywords on saved ranges. The guided session also
checks the actual offline results against each export.

| Field | Which pass returned the exact set |
| --- | --- |
| `both` | Both passes |
| `manual_only` | Manual tagging alone |
| `assisted_only` | Assisted tagging alone |
| `neither` | Neither pass |

For example, two passes can each get two of four searches right. If each
bucket holds one, assistance gained one successful search and lost another.
The counts reveal that exchange without publishing any keyword or clip name.
A manual-only report and a scripted tagging check omit this comparison.

### Why an offline search failed

A search for **coast** should find clips A and B. Finding only A and
finding A, B and C both count as failed searches. The first result hides
a shot you wanted. The second leaves you another clip to check.
Read `retrieval_errors` under `manual` or `assisted` to tell them apart.

| Field | What it counts | Example results for **coast** |
| --- | --- | --- |
| `missing_only` | Searches that missed expected clips without adding others | A alone, or no clips |
| `extra_only` | Searches that found all expected clips and added others | A, B and C |
| `mixed` | Searches that both missed and added clips | A and C, or C alone |

Add those three counts to `exact_retrievals` to get `queries`. The other
two fields measure how many matches were missing or extra across all
queries. Returning C alone adds one to `mixed`, two to `missing_matches`
and one to `extra_matches`.

Each reference keyword counts once after normalization. A clip counts
once for that keyword even if several saved ranges match. A keyword
outside the reference never creates a query. Compare the counts across
passes before interpreting a change in search accuracy. The report
keeps the keywords and clip names private.

Both the [guided manual pass](#time-manual-tagging-without-a-model)
and [manual export scorer](#measure-usefulness-privately) work without a model.
The export scorer predicts results within the labeled set.
The guided comparison also runs the searches offline. Scripted checks
and inference-only reports omit these scores.

### How range keywords change search results

A creator looking for **boat** expects two clips. Neither has a
whole-clip keyword, but a saved shot on each clip has that tag.
Searching the ranges recovers both clips and makes one search exact.
If a third clip also has **boat** on a range, both expected clips
still return, but the search now has an extra result.

Read `range_retrieval` inside each available pass (`manual` or
`assisted`). It compares whole-clip keywords with whole-clip and
range keywords together, using that pass’s export.

| Field | What changes when the search includes ranges |
| --- | --- |
| `recovered_matches` | Expected keyword and clip pairs that only a range supplied |
| `extra_matches` | Unexpected keyword and clip pairs added by ranges |
| `gained_exact` | Searches that now return exactly the expected clips |
| `lost_exact` | Previously exact searches that now include an unwanted clip |

A range on a clip already found by the same keyword adds nothing.
Repeated spellings count once after normalization. Only keywords
in the reference answers are queried. For a cross-check, add
`gained_exact` to `whole_clip_exact_retrievals` and subtract
`lost_exact`. The result should equal `exact_retrievals`.

Use [the terminal summary](#read-the-tagging-summary) for a quick
reading. Keep the original [whole-clip scores](#compare-tagging-accuracy)
for tag quality. These counts measure whether a keyword leads to a
clip. They cannot tell you whether the saved shot has the right
boundaries. Older reports without this breakdown leave its counts
unknown.

#### Generated offline check

On 31 December 2026 the [two-catalog test](../../tests/test_tag_workflow.py)
used two generated clips and a simulated model. The folder was
hidden before running the actual offline searches.

| Pass | Exact searches using whole clips | Exact searches including ranges | What the ranges added |
| --- | ---: | ---: | --- |
| Manual fixture | 1 of 2 | 2 of 2 | Two expected `boat` matches |
| Assisted fixture | 2 of 2 | 1 of 2 | One unexpected `coast` match |

The test deliberately places those labels to exercise both outcomes.
It measures neither a creator’s performance nor a model’s accuracy.

### Compare search errors across passes

Two searches can miss the same number of clips and still miss different shots.
Suppose **coast** should find A, B and C. Manual tagging finds only A
and assisted tagging finds only B. Both searches miss C. Only the
manual search misses B, and only the assisted search misses A.

In a paired report, open `retrieval_error_comparison`. Read the counts
once for `missing_matches` and again for `extra_matches`.

| Field | Meaning | Missing matches in the example |
| --- | --- | --- |
| `both` | The same clip for the same keyword was wrong in both passes | 1 (C) |
| `manual_only` | The error occurred only with manual tagging | 1 (B) |
| `assisted_only` | The error occurred only with assisted tagging | 1 (A) |

For each kind of error, add `both` to one method's count to get that
method's total under `retrieval_errors`. The example has two misses per
method and one failed query per method. Use `retrieval_comparison` for
whole queries. The counts compare the two final exports, regardless of
which pass ran first. They cannot identify the cause of a mistake.

### Check which tag errors remain

In a paired `tools.evaluate_tags` report or a completed
`tools.observe_tags --compare` trial, read `review_outcomes` alongside
`accepted`, `edited` and `dismissed`. Actions tell you what the reviewer
did. Outcomes compare the original suggestions with the final whole-clip
keywords, using the same reference throughout.

| Original suggestion relative to the reference | Present after review | Absent after review |
| --- | --- | --- |
| Expected and suggested | `correct_kept` | `correct_lost` |
| Expected and missing | `missed_recovered` | `missed_remaining` |
| Suggested but unexpected | `incorrect_remaining` | `incorrect_removed` |
| Neither expected nor suggested | `new_incorrect` | Outside the comparison |

Suppose a clip needs **trail** and **water**. The model suggests **trail**
and **road**. The final export contains **water** and **sky**. The wrong
and missed totals are still one each. The report shows that **road**
disappeared, **water** was recovered, **trail** was lost and **sky** was
added outside the reference vocabulary.

Each normalized keyword counts once per clip. A rename can remove one
wrong word and recover a missed one. A dismissed word that appears again
in the final export still counts as present. Keywords on saved ranges
affect [offline retrieval](#compare-the-same-searches) only. A synonym
missing from the reference can still be useful. Review the vocabulary
before drawing conclusions about the model.

The comparison publishes counts only and requires no additional inference
or media reads. Manual baselines, inference-only reports and scripted
browser checks omit it.

## Can tags find the source clip?

This test asks whether the words from the middle sample distinguish
the right clip from others in a small collection. It needs no answer
key beyond the source clip identity. It cannot tell whether the words
describe the scene correctly.

From a checkout, use a fresh private work directory with 2–100 eligible
Keep clips on one volume and [cached LRF samples](../guide/local-tags.md#reuse-visual-samples).
Use a separate copy of that directory for each model. Set `home` to the
copy. Keep the input reports private. They contain paths and proposal
details. Save them outside the media tree before reviewing any proposal.

```sh
umask 077
trial=$(mktemp -d)
pyvidsort suggest-tags --work-dir "$home" --volume Trial --model gemma4-fast \
  --limit 16 --frames 3 --max-bytes 0 --max-mib 8192 --max-seconds 420 --preview
pyvidsort suggest-tags --work-dir "$home" --volume Trial --model gemma4-fast \
  --limit 16 --frames 3 --max-bytes 0 --max-mib 8192 --max-seconds 420 --apply --json > "$trial/run.json"
pyvidsort suggestions list --work-dir "$home" --state all --json > "$trial/pending.json"
python -m tools.evaluate_tag_retrieval "$trial/run.json" "$trial/pending.json"
```

Verify the eligible roster separately in the library. Set `--limit` to
its size in both commands. Before applying, check the preview's selected
count and memory fit. Use `gemma4` and 24576 MiB for the larger model. A warm reuse
report, a reviewed proposal or a clip without three distinct labeled
LRF times invalidates the trial. Only counts leave the scorer.

On 22 December 2026, we ran both 4-bit Gemma 4 models sequentially on an
M5 Max with 128 GiB, macOS 27.2.1, mlx-vlm 0.8.6 and `visible-mlx-v2`.
We spaced the sample across 110 candidates outside the reserved trials.
A protected recording failed the light scan eligibility check, so we
replaced it with the next candidate before either inference run. We
confirmed identical input images for all 48 samples from 16 recordings.
Each model ran once from a fresh catalog and once with saved proposals.

| Model | Unique first | Tied first | Missed first | Strict top three | Proposals | Wall s | CPU s | Mean CPU, one core | Peak group RSS |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| E4B | 9/16 | 0 | 7 | 12/16 | 148 | 25.399 | 21.028 | 82.8% | 6.00 GiB |
| 31B | 6/16 | 6 | 4 | 13/16 | 154 | 127.932 | 32.258 | 25.2% | 18.33 GiB |

The [scoring rule](../decisions/0030-tag-trials.md#source-clip-retrieval)
counts a top-three hit only when the entire tie fits. E4B took about a
fifth of the time. 31B's lower average CPU percentage reflects its longer
elapsed time. It consumed more total CPU. GPU utilization was unavailable.
Both jobs released their workers, read zero additional media bytes and
grew the review database by 65,536 bytes. Each work directory ended at
684,166 bytes including 405,638 bytes of cached images, excluding weights.
Repeats reused all 16 clips in 0.625 and 0.849 seconds respectively.

The models shared 118 of 184 distinct clip and word combinations.
In disposable catalogs a script temporarily accepted those 118 and
dismissed the rest. All 21 word searches returned the expected clip sets
for each model with the volume reported offline by a test double and
again online. Rename and undo also passed. Undo restored every pending
proposal. No suggestion entered the user's library. These checks measure
search behavior and model agreement. Only an independent reviewer can
measure wrong or missing labels and time saved.

## Blind agent tag comparison

On 22 December 2026 we ran both installed Gemma 4 MLX models on an
M5 Max. We chose 16 evenly spaced midpoint positions from 116 sorted
eligible master and preview pairs outside two reserved samples in a
collection of 216 recordings. Separate fresh workspaces used scripted
Keep decisions and cached three LRF pictures per clip. Every participant
saw the same two pictures per clip. Both models reused those 32 cached
pictures with zero fresh decoding.

Three fresh blind annotators (two Astra and one Sol) independently
labeled the 32 pictures using the Gemma vocabulary. Each annotator's
two sets of picture labels were combined per clip before voting. The
frozen reference required at least two votes per clip and tag. It
contained 139 clip and tag pairs across 23 terms. All three agreed on
124 pairs and two agreed on 15. Mean pairwise annotator F1 was 0.939.
One fresh Sol agent labeled the pictures unassisted and
one fresh Sol agent reviewed each anonymized proposal set.

| Labels | Precision | Recall | F1 | Matched | Extra | Missed | Exact offline queries |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Unassisted Sol | 0.970 | 0.921 | 0.945 | 128 | 4 | 11 | 18/23 |
| E4B proposals (`gemma4-fast`) | 0.737 | 0.705 | 0.721 | 98 | 35 | 41 | 5/23 |
| E4B proposals after Sol review | 0.813 | 0.878 | 0.844 | 122 | 28 | 17 | 12/23 |
| 31B proposals (`gemma4`) | 0.842 | 0.842 | 0.842 | 117 | 22 | 22 | 6/23 |
| 31B proposals after Sol review | 0.897 | 0.878 | 0.887 | 122 | 14 | 17 | 9/23 |

Precision, recall and F1 pool all clip and tag pairs. A label counts as extra
or missed when it appears only in the tested set or only in the
reference, respectively. The replay resolved proposals in private
clones and checked the results with `tools.evaluate_tags.score`.
An exact query returned the same full clip set as the reference.
Raw suggestions stay out of search by default. To measure retrieval
for all five label sets, we reindexed 16 checksum-verified temporary
preview copies and staged each label set separately as searchable
keywords. We temporarily moved the scratch media directory, ran
`find --offline-only --tag TERM` for all 23 reference terms, and checked
reconnection after restoring the directory.

31B scored higher than E4B against each annotator separately. For
actions, 31B proposed two extra labels and missed one. E4B proposed
12 extra and missed three. Both models struggled with shot types,
missing 13 and 19 of 34 reference pairs respectively. The two assisted
passes each recovered 122 pairs overall. Their remaining errors affected
different searches. A single wrong clip makes a query inexact.

| Agent pass | Accepted | Edited | Dismissed | Added | Agent wall s | Local replay wall s | Local replay CPU s | Replay work area growth |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Unassisted | 0 | 0 | 0 | 132 | 25.61 | 0.057 | 0.055 | 32 KiB |
| E4B review | 113 | 4 | 16 | 33 | 28.56 | 0.130 | 0.123 | 52 KiB |
| 31B review | 127 | 2 | 10 | 7 | 36.74 | 0.087 | 0.083 | 44 KiB |

Agent wall time runs from the first marker to the answer file write.
It includes agent tool calls and excludes local Gemma inference and
the separate replay of the finished answers.

| MLX pass | Wall s | CPU s | Peak RSS | Peak MLX allocation | Model files | Review database growth |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| E4B | 17.46 | 12.08 | 5.98 GiB | 5.57 GiB | 4.82 GiB | 56 KiB |
| 31B | 87.55 | 24.59 | 18.39 GiB | 18.26 GiB | 17.18 GiB | 56 KiB |

Peak RSS is the largest process high-water mark. The separate sampled
runtime group peaked at 5.99 GiB for E4B and 18.39 GiB for 31B.
GPU utilization was unavailable. Both workers exited at the end of
inference. Shared cache preparation took 3.09 wall seconds and 2.99 CPU
seconds and stored 48 pictures in 418,956 bytes. The fresh catalog and
review databases together used 192 KiB before inference.

Unassisted Sol had the highest F1 and the most exact query matches in
this simulation. Sol review yielded more exact query matches for each
proposal set than its raw run. There was one pass per condition.
The reference annotators and reviewers used related models, and the
common vocabulary and still pictures constrained every pass. These
results describe agreement with the agent reference on this sample.
Independent creator labels and timed human review were not done, and
[#30](https://github.com/kurok/pyvidsort/issues/30) is
[closed without them](../decisions/0054-unverified-closure.md).

## Selective review results

These historical results use `clip-disagreement-v1`. The
[coverage comparison](#checking-stable-e4b-labels) tests v1 and v2.
The [prompt comparison](#evidence-prompt-comparison) tests v2 and v3.

On 22 December 2026 we selected **16 different recordings** at evenly
spaced positions in 100 eligible master and LRF pairs. We excluded the
previous 16 recordings and both reserved creator samples. We fixed the
routing rule before examining the new votes. All three modes used the
same two cached LRF frames per clip, with zero additional video seeks.

Three independent agents (two Astra and one Sol) labeled each frame
without seeing proposals. We combined the two frames per agent and
clip, then required two votes for a tag. The frozen reference contained
141 clip and tag pairs across 19 terms. All three agreed on 112 pairs
and two agreed on 29. Mean pairwise F1 was 0.914. A separate Sol agent
labeled the clips unassisted. Three other Sol agents each reviewed one
anonymized proposal set. We replayed decisions through the app and
checked the exports.

| Pass | Precision | Recall | F1 | Matched | Extra | Missed | Exact offline queries |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Unassisted agent | 0.896 | 0.794 | 0.842 | 112 | 13 | 29 | 7/19 |
| E4B | 0.821 | 0.681 | 0.744 | 96 | 21 | 45 | 4/19 |
| Auto | 0.851 | 0.730 | 0.786 | 103 | 18 | 38 | 4/19 |
| 31B | 0.859 | 0.865 | 0.862 | 122 | 20 | 19 | 5/19 |
| E4B reviewed | 0.875 | 0.943 | 0.908 | 133 | 19 | 8 | 7/19 |
| Auto reviewed | 0.887 | 0.943 | 0.914 | 133 | 17 | 8 | 6/19 |
| 31B reviewed | 0.881 | 0.943 | 0.911 | 133 | 18 | 8 | 6/19 |

Auto sent six clips to 31B. Five had changing shot types, three had low
overlap and one had action uncertainty. These groups overlap. All 16
final outputs matched their corresponding standalone model. On the six
rechecked clips F1 rose from 0.759 to 0.857. On the ten retained clips,
E4B reached 0.733 and 31B would have reached 0.865. **The rule misses
some consistent errors.** Auto beat E4B against each individual voter,
but 31B alone had the highest raw agreement against all three.

For auto, the reviewer accepted 113 suggestions, renamed one, dismissed
seven and added 36 keywords. Each offline query needed exactly the
reference set of recordings. We ran all 19 queries per pass in
[isolated catalogs](test-history.md#selective-gemma-checks) with disposable
LRF copies offline. The search results always matched the keywords in
that catalog. The differences in the table reflect which words were
assigned. Installing raw terms in scratch catalogs simulated accepting
every proposal. The original library and media were unchanged.

### Cost of selective review

Measured on an Apple M5 Max with mlx-vlm 0.8.6 and the two local 4-bit
models. The table shows a fresh run per mode on the final code. Each
reproduced all the terms from an earlier run before the replay and
cache safeguards were finalized.

| Mode | Wall s | CPU s | Mean CPU, one core = 100% | Peak RAM GiB | Review growth KiB | Warm s |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| E4B | 17.26 | 11.76 | 68.1% | 6.05 | 44 | 0.60 |
| Auto | 54.55 | 23.66 | 43.4% | 18.31 | 64 | 0.61 |
| 31B | 92.89 | 22.72 | 24.5% | 18.29 | 60 | 0.60 |

Auto finished 41% sooner than 31B alone on this run. The trade-off
is clear in elapsed time. CPU time varied between runs. The earlier
run used 12.67 CPU seconds for E4B, 25.57 for auto and 39.58 for 31B.
We saw no reliable CPU or peak memory saving over 31B.

Preparation took 3.18 wall seconds and 3.09 CPU seconds for 48 cached
pictures totaling 390,563 bytes. The two databases started at 192 KiB.
Preview initialized 20 KiB of review tables. The table counts additional
growth during apply. Time excludes preparation, preview, agent decisions
and search. Peak RAM is sampled process-group RSS. GPU utilization was
unavailable. Every worker exited. Repeating the job in place reused
all 16 clips. At 8,192 MiB the auto run stopped before inference.

The cost of loading both models can vary. This small sample used still
frames, a common vocabulary and related agent models. One reviewer per
pass cannot establish whether the small differences after review will
repeat. The [creator trial](#guided-browser-trial) was not run.

## Checking stable E4B labels

The v2 coverage policy caught **one additional reference term** on a
fresh 16-clip sample. It lost none and added no extra terms. It also
required 13.16 more seconds and 9.94 more CPU seconds than the original
auto mode. For this batch, 31B alone gave the highest raw agreement and
used less CPU time than either auto policy. E4B alone finished fastest
and used much less memory.

On 22 December 2026 we selected 16 evenly spaced recordings from 84
candidate pairs outside the two previous 16-clip studies and the
reserved creator samples. We set the coverage rules using the previous
study and froze them before examining the new votes. Three independent
agents labeled the same 32 cached LRF pictures without seeing any
predictions. Each agent's two frame lists were combined before a
two-of-three vote per recording and keyword. The reference contained
133 pairs across 21 terms, including 113 unanimous pairs. Mean
pairwise F1 was 0.920.

| Pass | Precision | Recall | F1 | Matched | Extra | Missed | Exact offline sets |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| E4B | 0.723 | 0.707 | 0.715 | 94 | 36 | 39 | 2/21 |
| Original auto (v1) | 0.780 | 0.744 | 0.762 | 99 | 28 | 34 | 2/21 |
| Coverage auto (v2) | 0.781 | 0.752 | 0.766 | 100 | 28 | 33 | 2/21 |
| 31B | 0.821 | 0.827 | 0.824 | 110 | 24 | 23 | 3/21 |
| Unassisted agent | 0.872 | 0.925 | 0.898 | 123 | 18 | 10 | 11/21 |
| E4B reviewed | 0.854 | 0.970 | 0.908 | 129 | 22 | 4 | 8/21 |
| Original auto reviewed | 0.880 | 0.940 | 0.909 | 125 | 17 | 8 | 9/21 |
| Coverage auto reviewed | 0.853 | 0.872 | 0.862 | 116 | 20 | 17 | 8/21 |
| 31B reviewed | 0.853 | 0.917 | 0.884 | 122 | 21 | 11 | 6/21 |

V1 sent nine clips to 31B. V2 sent those nine and two more with
movement described only by shot size. On the seven clips that v1
kept with E4B, matches rose from 38 to 39 of 58 and F1 from 0.704 to
0.716. All 16 outputs under each policy matched the corresponding
standalone producer. Both policies returned at least one expected clip
for 19 terms. Exact matches require the entire expected set.

One agent labeled without help and four others reviewed one anonymized
proposal set each. We replayed all edits through the application.
The v2 reviewer accepted 116 terms, renamed two, dismissed ten and
added 18. We ran all 189 searches with separately numbered preview
copies offline and checked every answer against the stored keywords.
Raw search simulated accepting every proposal in disposable catalogs.
The original library was unchanged. Reviewers differed, so a change
in reviewed scores cannot be attributed to routing alone. These small
agent trials measure agreement on still frames. Creator accuracy and
time savings were not measured.

### Resources on the 16 new clips

| Mode | Wall s | CPU s | Mean CPU, one core = 100% | Peak worker GiB | Review growth KiB | Warm s |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| E4B | 23.17 | 25.70 | 110.9% | 6.06 | 48 | 0.88 |
| Original auto | 84.99 | 45.36 | 53.4% | 18.40 | 68 | 1.44 |
| Coverage auto | 98.15 | 55.30 | 56.3% | 18.40 | 68 | 1.00 |
| 31B | 103.84 | 34.55 | 33.3% | 18.29 | 56 | 0.75 |

Each row measures one fresh apply on an M5 Max using local 4-bit
weights and mlx-vlm 0.8.6. We ran E4B, v1 from the previous release,
31B and v2 in sequence. The two databases began at 200 KiB. Sample
preparation took 4.05 wall seconds and 3.82 CPU seconds and cached 48
pictures in 428,017 bytes. Preview initialized 20 KiB of review tables
before the measured growth. Each job used 32 pictures with no new video
seeks. The workers exited and every warm run reused all 16 completions.
CPU time includes child processes. Peak memory is sampled worker group
RSS. GPU utilization was unavailable. These costs exclude preparation,
preview, agent review and offline search and can vary between runs.

### Additional clips selected by the new checks

We screened the remaining 68 candidate recordings separately. One
failed the light probe and stayed protected. E4B analyzed 134 cached
pictures from the other 67 clips in 74.65 wall seconds and 78.12 CPU
seconds with a 6.07 GiB peak worker group. Replaying both policies on
those predictions selected 45 clips for 31B under v1 and 49 under v2.
Three additional clips triggered the motion rule and one triggered the
sparse rule.

We tested **all four differences** with live v2 inference and a fresh
three-agent blind panel. These four were selected for a routing change,
so their scores cannot estimate the expected gain on a whole library.
The v1 comparison uses the unchanged E4B answers it would have retained.
The panel agreed on 31 clip and tag pairs covering 14 terms.

| Four changed clips only | F1 | Matched | Extra | Missed | Exact offline sets |
| --- | ---: | ---: | ---: | ---: | ---: |
| E4B retained by v1 | 0.733 | 22 | 7 | 9 | 7/14 |
| Coverage auto | 0.892 | 29 | 5 | 2 | 10/14 |

The new policy recovered seven terms across three clips and lost none.
It removed four extra terms and introduced two. One sparse clip supplied
four of the seven gains. The four-clip confirmation took 31.68 wall
seconds and 17.25 CPU seconds with an 18.39 GiB peak worker group.
We verified the same labels twice and reused all four results on repeat.

Two earlier attempts stopped during the handoff with a macOS permission
error. Neither published proposals or completions. Both subsequent
runs verified worker shutdown. The figures exclude the interrupted
attempts. The follow-up below identified where the denial occurred.

## Worker CPU and shutdown

On macOS the released worker in [PR #95](https://github.com/kurok/pyvidsort/pull/95)
stopped again on the four previously flagged clips. E4B had sent all
four to review. After shutdown signals succeeded, a signal-zero check
returned `EPERM`. One instrumented and one ordinary run stopped at that
point. Neither wrote a proposal or completion. Three separate macOS
tests using a child process that ignored the termination request
reproduced the denial followed by `ESRCH` on the next check. The
[revised handoff](../decisions/0044-mlx-worker-lifecycle.md) requires
that confirmation before 31B starts.

We reused the same 40 LRF pictures as in the two samples above.
Three independent agents labeled every picture without seeing model
output. We combined each agent's terms across a clip's two pictures
and required two votes. This is a fresh reference for a regression
test on known clips. Compare the versions within each row. Scores from
earlier studies used different labels.

| Sample | Matching pairs | Extra | Missed | Precision | Recall | F1 | Exact offline searches |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 16 general clips | 97 | 31 | 23 | 0.758 | 0.808 | 0.782 | 4/19 |
| 4 previously flagged clips | 27 | 7 | 4 | 0.794 | 0.871 | 0.831 | 8/14 |

Each reference term counts as an exact search only if every expected
clip and no other clip appears. We simulated accepting all proposals
in disposable catalogs and took only the numbered copies offline.
All 33 result sets matched between versions. At least one correct
clip appeared for 19 of 19 general terms and 13 of 14 targeted terms.
In a real library, unreviewed proposals stay out of keyword search.
These trials cannot establish tagging accuracy against a creator's
judgment or time saved during review.

### CPU and memory on identical inputs

On an M5 Max with local 4-bit weights, MLX 0.33.0 and mlx-vlm 0.8.6,
the final 16-clip comparison ran in release, update, update, release
order. Each apply started from a fresh copy of the prepared catalog.
We used two pictures per clip, a 24,576 MiB limit and a zero source
byte budget for prediction. Both versions sent the same 11 of 16
clips to 31B. The separate handoff check sent all four. Every successful
comparison gave the same 128 and 34 proposals, including their source
times, categories, producers and routing reasons. Each completed job
verified shutdown. Each repeat reused all completions.

| Sample and version | CPU seconds by run | Mean CPU s | Mean wall s | CPU load | Peak group GiB | Peak MLX GiB |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 16 clips, release | 38.79, 36.94 | 37.86 | 85.02 | 44.5% | 18.38 | 18.26 |
| 16 clips, updated | 37.35, 34.60 | 35.97 | 84.60 | 42.5% | 18.39 | 19.16 |
| 4 clips, release | 19.83 | 19.83 | 36.13 | 54.9% | 18.28 | 18.26 |
| 4 clips, updated | 19.94, 19.59 | 19.77 | 35.22 | 56.1% | 18.39 | 19.16 |

CPU seconds include the parent and waited children. Load is CPU time
divided by wall time with one core at 100%. Peak group memory is the
largest sampled resident set of a worker group. MLX allocations can
overlap that memory. GPU utilization was unavailable. The interrupted
attempts above have no completed outputs to compare. One busy media
lock prevented a preview. We retried after the lock was free.

On the 16 clips, CPU time fell 3.7% and 6.3% in the two pairs, or
5.0% overall. The parent process averaged 0.300 and 0.199 CPU seconds
respectively. Checking both model inventories 100 times took a median
0.1221 CPU seconds before and 0.0206 after over three trials each. The worker
dominates the full job. Repeated timings varied, so these short runs
cannot predict the gain on another Mac. Review storage grew by 68 KiB
in each general run. The update adds no video index.

During development, reusing setup with native Metal
settings alone gave 48.45 and 32.69 CPU seconds on the same 16 clips,
versus 31.36 and 38.49 for the release. The 256 MiB pilot used 30.41 CPU
seconds with a 20.60 GiB MLX peak. We chose 128 MiB to limit the extra
allocation. All three initial four-clip runs of the shutdown fix using
native settings completed. Both final four-clip runs also completed.
Their CPU cost was close to the single successful baseline. The
[test protocol](test-history.md#mlx-worker-regression-checks)
keeps exploratory runs separate from the final comparison.

## Evidence prompt comparison

On **16 new clips**, the evidence prompt recovered ten missing
clip and tag pairs and lost five that v2 had found. It removed twelve
extra suggestions and introduced eight. These counts compare raw
model output to an independent agent reference.

| Sample | Policy | Correct | Extra | Missed | Precision | Recall | F1 | Exact searches | At least one correct hit |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 16 new | v2 | 109 | 21 | 20 | 0.838 | 0.845 | 0.842 | 6/20 | 19/20 |
| 16 new | v3 | 114 | 17 | 15 | 0.870 | 0.884 | 0.877 | 7/20 | 18/20 |
| 20 earlier | v2 | 124 | 38 | 27 | 0.765 | 0.821 | 0.792 | 2/19 | 19/19 |
| 20 earlier | v3 | 136 | 24 | 15 | 0.850 | 0.901 | 0.875 | 5/19 | 19/19 |

**What changed in search.** On the new clips, `bicycle` found all
12 expected recordings, up from ten, without adding any extra
recordings. `street` lost one false match and kept all seven expected
clips. `water` lost its only correct hit. Neither policy recovered the
one expected `trail` result. The new prompt found 14 of 16 expected
`wide shot` clips, up from ten. It also added six new `landscape`
matches absent from the reference and missed two more `point of view`
terms. Review these tags against the pictures before relying on them.

For each reference word, an **exact search** must return every
expected recording and no others. A search with one correct hit may
still miss clips or include extras. We confirmed pending suggestions
stayed out of search, previewed and accepted all proposals in disposable
catalogs, captured their keywords and undid the batches. We replayed
the resulting keyword sets on numbered preview copies and ran
`find --offline-only --tag` with the copies disconnected. Results
matched the saved keywords. Every preview hash matched after restoration.

**How we chose the prompt.** We tested two revisions on the 20 earlier
clips using their existing reference. The first improved F1 to 0.854
but added six incorrect viewpoint tags. The selected version asks for
visible first-person cues and checks for vehicles in the middle distance.
It recovered 19 missed terms, lost seven, removed 25 extras and
introduced eleven on those clips. The earlier four-clip handoff subset
was a weaker result. Its F1 fell from 0.831 to 0.820. Exact searches
on those four alone fell from eight to seven of 14.

**Independent check.** We excluded the 36 recordings used in the last
two policy comparisons. That left 92 unprotected masters larger than
15,000,000 bytes with a matching LRF. Before looking at predictions,
we chose the first 16 after sorting by the SHA-256 digest of the UTF-8
prefix `pyvidsort97:` followed by each relative path.
Two Astra agents and one Sol agent labeled the same 32 LRF pictures
separately, without predictions or original filenames. We combined
each agent's two lists per clip and required two of three votes. We
selected the final prompt using the earlier clips before scoring the
new sample. This small sample includes many similar scenes. Agent
agreement cannot establish creator accuracy or review time.

### Evidence prompt costs

| Sample | Policy | Clips sent to 31B | CPU s by run | Mean CPU s | Mean wall s | CPU load | Peak group GiB | Peak MLX GiB |
| --- | --- | ---: | --- | ---: | ---: | ---: | ---: | ---: |
| 16 new | v2 | 13 | 61.87, 45.59 | 53.73 | 107.91 | 49.8% | 18.39 | 19.16 |
| 16 new | v3 | 13 | 61.02, 51.88 | 56.45 | 120.67 | 46.8% | 18.34 | 19.28 |
| 20 earlier | v2 | 15 | 72.82 | 72.82 | 137.93 | 52.8% | 17.94 | 19.16 |
| 20 earlier | v3 | 13 | 50.79 | 50.79 | 117.46 | 43.2% | 18.34 | 19.28 |

On the new sample, both versions sent 13 clips to 31B. The new prompt
used 2.72 more CPU seconds on average (+5.1%) and took 12.76 seconds
longer (+11.8%). Its lower CPU load reflects the longer elapsed time.
Peak group RSS fell by 0.05 GiB while peak MLX allocation rose by
0.12 GiB. On the earlier sample, v3 sent two fewer clips to 31B and
used 30.3% less CPU time. Two paired runs on the new sample and one
on the earlier sample are too few to predict a speedup.

The 16-clip test used two fresh catalogs per policy in v2, v3, v3, v2
order. We measured one completed run per policy on the 20 earlier clips.
Each clip used the same two cached LRF pictures, with no additional
video decoding during inference. The M5 Max ran the installed 4-bit
models sequentially with mlx-vlm 0.8.6, a 24,576 MiB job limit and
the same Metal setting. CPU includes waited children. Load uses
100% for one core. Peak worker group RSS is sampled and can overlap
MLX allocations. GPU utilization was unavailable. Timings vary with
system load. See the [test protocol](test-history.md#gemma-evidence-checks).

## Water, trail and landscape

Use `--auto-policy clip-terrain-v4` on both preview and apply to try
the terrain instructions. The general default remains `clip-evidence-v3`.
Try one online Keep clip first. Replace `CLIP` with its ID from
`pyvidsort find --volume Trial`. Finish any pending review you want to
preserve before applying a different policy.

```sh
pyvidsort suggest-tags --volume Trial --model gemma4-auto --clip CLIP \
  --auto-policy clip-terrain-v4 --frames 2 --max-mib 24576 --max-seconds 420 --preview --json
pyvidsort suggest-tags --volume Trial --model gemma4-auto --clip CLIP \
  --auto-policy clip-terrain-v4 --frames 2 --max-mib 24576 --max-seconds 420 --apply --json
pyvidsort suggestions list --volume Trial --clip CLIP
```

Review the pictures next to each proposal.
The model can mistake a bright horizon for water or a roadside cycle
lane for a trail. A scenic view can include a road. A wide shot of
cyclists does not by itself establish that the scene is a landscape.
After approval, search a disconnected volume with these commands.

```sh
pyvidsort find --volume Trial --offline-only --tag water
pyvidsort find --volume Trial --offline-only --tag trail
pyvidsort find --volume Trial --offline-only --tag landscape
```

**Results on 20 clips.** For the three requested words together, micro
F1 rose from 0.629 to 0.706. Across all terms it fell from 0.885 to
0.865. Exact offline searches fell from six to four of 21. The only
correct `beach` match disappeared. Check suggestions for unrelated
bicycles and riders when trying v4.

| Search | Expected clips | Correct v3 → v4 | Missed v3 → v4 | Extra v3 → v4 |
| --- | ---: | ---: | ---: | ---: |
| `water` | 7 | 3 → 5 | 4 → 2 | 0 → 1 |
| `trail` | 4 | 3 → 3 | 1 → 1 | 0 → 0 |
| `landscape` | 5 | 5 → 4 | 0 → 1 | 8 → 5 |

Six filenames also appeared in older experiments. On the remaining
14 clips, all-term F1 fell from 0.905 to 0.852. The water gain was
concentrated in the overlapping clips. The 14 had two correct water
hits with either policy and one extra with v4.

**Known examples.** In the coastal boardwalk clip the new policy
suggested both water and trail on both frames. It lost water on
another coastal road. On these 12 recordings v4 found all six
expected landscapes and eliminated six extra matches.

**Reserved check.** Three other agents independently labeled 24
shuffled frames from 12 additional recordings. We scored these clips
after the final prompt choice. V4 kept all five expected landscapes
and reduced extras from three to one. Neither the agents' majority
nor either policy assigned water or trail, so the set cannot test
recall for those words. Exact searches rose from six to eight of 16,
but the only correct `cloud` hit disappeared.

| Sample | Policy | Correct | Extra | Missed | Precision | Recall | F1 | Exact | At least one correct hit |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 20 clips | v3 | 154 | 27 | 13 | 0.851 | 0.922 | 0.885 | 6/21 | 21/21 |
| 20 clips | v4 | 147 | 26 | 20 | 0.850 | 0.880 | 0.865 | 4/21 | 20/21 |
| 12 reserved | v3 | 87 | 15 | 9 | 0.853 | 0.906 | 0.879 | 6/16 | 16/16 |
| 12 reserved | v4 | 89 | 10 | 7 | 0.899 | 0.927 | 0.913 | 8/16 | 15/16 |
| 12 known | v3 | 85 | 15 | 10 | 0.850 | 0.895 | 0.872 | 8/19 | 18/19 |
| 12 known | v4 | 89 | 5 | 6 | 0.947 | 0.937 | 0.942 | 12/19 | 19/19 |

**How to read the results.** We chose 20 recordings from 92 eligible
master and LRF pairs outside the [previous 36](#evidence-prompt-comparison).
The selection emphasized coastal views and paths, with ordinary roads
and riders for comparison. Three agents labeled 40 shuffled pictures
without filenames or predictions. For each clip, we combined each
agent's terms across its two frames, then required two votes. A single
vote does not establish a match. Agents can disagree about narrow
paths and framing. This test cannot measure a creator's review time.

The 12 known clips used their previous labels. The first draft removed
every landscape match and missed the boardwalk trail. We selected the
second before scoring the 20 clips. After seeing those results, we
also tried a third draft on the known clips. It missed water and trail
on the boardwalk. We retained the second draft and reserved a separate
12-clip check for that choice.
Both models kept the same output limits. A subject such as water can
displace another term when all three slots are occupied.

**Offline verification.** In disposable catalogs, we checked that
pending words stayed out of the library. We previewed, accepted and
undid the proposals. We replayed the accepted keywords on numbered
LRF copies and moved just those copies offline. Every result set
matched the saved keywords. Every copy matched its original hash after
restoration. An exact result contains all and only the expected clips.
We counted queries with a correct hit separately. Both counts use
terms present in the reference.

| Sample | Policy | Sent to 31B | CPU s | Elapsed s | CPU load | Peak RSS GiB | Peak MLX GiB | Review growth KiB |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 20 clips | v3 | 17 | 62.97 | 155.91 | 40.4% | 18.34 | 19.28 | 104 |
| 20 clips | v4 | 14 | 45.46 | 128.34 | 35.4% | 18.29 | 19.56 | 100 |
| 12 reserved | v3 | 9 | 32.25 | 75.75 | 42.6% | 18.40 | 19.28 | 56 |
| 12 reserved | v4 | 10 | 27.99 | 81.38 | 34.4% | 18.31 | 19.56 | 52 |
| 12 known | v3 | 10 | 38.61 | 91.55 | 42.2% | 12.11 | 19.28 | 56 |
| 12 known | v4 | 10 | 33.96 | 90.27 | 37.6% | 18.28 | 19.56 | 52 |

On the 20 clips, v4 sent three fewer recordings to 31B and used 27.8%
less CPU time. On the reserved sample, v4 sent one more clip to 31B and
took 7.4% longer despite using 13.2% less CPU time. Budget for 31B
even on short lists. The low v3 RSS reading on the known sample
did not recur in the other runs.

Each comparison used one fresh catalog per policy on an
M5 Max with local 4-bit E4B and 31B models, mlx-vlm 0.8.6 and a
24,576 MiB limit. V3 ran first on the 20 clips and the known examples.
V4 ran first on the reserved sample. CPU load uses 100% for one core.
Each clip used the same two cached LRF pictures.
Inference required no additional video decoding. Repeating each
job reused every completion. CPU seconds include waited child
processes. Sampled worker group RSS and MLX allocation can overlap.
GPU utilization was unavailable. A single run per configuration cannot
establish a repeatable speed or memory change.

See [how to repeat the checks](test-history.md#terrain-tag-checks).

## Combined terrain review

Choose `clip-combined-v5` when you want a second look at water, trails
and landscape framing without replacing the other v3 suggestions.
Start with one online Keep recording. Replace `CLIP` with its ID.
Review outstanding suggestions before switching policies. A successful
apply replaces pending proposals on that clip, while approved keywords
and resolved decisions survive.

```sh
pyvidsort suggest-tags --volume Trial --clip CLIP --model gemma4-auto \
  --auto-policy clip-combined-v5 --frames 2 --max-mib 24576 --max-seconds 420 --preview --json
pyvidsort suggest-tags --volume Trial --clip CLIP --model gemma4-auto \
  --auto-policy clip-combined-v5 --frames 2 --max-mib 24576 --max-seconds 420 --apply --json
pyvidsort suggestions list --volume Trial --clip CLIP
```

V3 still decides which recordings need 31B. The final worker rechecks
a picture with v4 if v3 found a landscape, coast, beach, lake, river,
harbor, waves, bridge or trail. It also checks an outdoor cycling
point of view unless the picture has a street tag. These are cues to
inspect the same JPEG. They do not supply keywords.

| Browser marker | What supports this timestamp |
| --- | --- |
| v3 | V3 supplied the word. This includes any water and trail matches already present. |
| v4 | V4 added water or trail at this time. Its other new words are ignored. |
| v3 + v4 | Both prompts described a landscape in this picture. Agreement across different pictures does not count. |

If v3 supplies bicycle, cycling and point of view together, v5 omits
landscape for that moment even when both prompts agree. A panoramic
view from a bike can still be worth tagging manually. The filter
leaves other timestamps and existing approved keywords alone.

The report's `terrain_frames` counts additional prompt calls on
successfully published clips. Preview and reuse need none. Each
request keeps the three-term category limit. A combined frame can keep
three original subjects and add both water and trail. The browser
shows the source prompt beside each timestamp before you approve
a proposal for offline search.

### What changed in the 32-recording comparison

On 22 December 2026 we compared the three policies on two cached
DJI LRF previews per recording. Each of three independent agents per
batch labeled the shuffled pictures without filenames or predictions.
We combined each agent's two lists per clip, then required two votes
for a keyword. Scores measure agreement with those votes on the
sampled pictures. They cannot establish creator preferences or account
for events between samples.

The first 20 clips included 12 regression cases and eight recordings
outside earlier reports. Prompt agreement alone kept all seven
incorrect landscape results in that group. We used it to refine the
cycling filter, then reran v5 from a clean catalog. We reserved 12
more clips for verification. Eight followed the same fixed ordering
by path hash. A separate agent screened the remaining 20 pairs of
previews for scenic subjects and selected four for independent
labeling. Those 12 clips had just one majority landscape label and
no majority water or trail labels. They can expose extra suggestions
but provide little evidence for recovering missed terrain.

| Policy | Correct | Extra | Missed | Precision | Recall | F1 | Exact searches | Any correct hit |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| v3 | 236 | 41 | 42 | 0.852 | 0.849 | 0.850 | 3/24 | 21/24 |
| v4 | 226 | 38 | 52 | 0.856 | 0.813 | 0.834 | 1/24 | 20/24 |
| v5 | 240 | 35 | 38 | 0.873 | 0.863 | 0.868 | 3/24 | 21/24 |

Counts are recording and keyword pairs. F1 combines precision and
recall across all 278 reference pairs. F1 across water, trail and
landscape alone rose from 0.526 for v3 and 0.649 for v4 to 0.778 for
v5. The table below shows correct matches, extra matches and misses
in that order.

| Search | Reference clips | v3 | v4 | v5 |
| --- | ---: | ---: | ---: | ---: |
| Water | 7 | 3 / 0 / 4 | 4 / 3 / 3 | 6 / 2 / 1 |
| Trail | 4 | 2 / 0 / 2 | 3 / 0 / 1 | 3 / 1 / 1 |
| Landscape | 6 | 5 / 11 / 1 | 5 / 5 / 1 | 5 / 2 / 1 |

V5 retained all 256 v3 pairs outside these three terms with the
same final producers and all 443 moments. It gained four correct
pairs, added three extras and removed nine incorrect landscape
matches. On the initial 20 clips overall F1 was 0.848, 0.833 and
0.868 for v3, v4 and v5. On the reserved 12 it was 0.854, 0.835
and 0.867. V5 matched the one reference landscape in that group and
reduced extra landscapes from four to one.

We previewed, accepted and undid each batch in temporary catalogs,
then replayed the approved words on numbered copies of the previews.
With the copies offline, every returned set matched the approved
tags across 26, 27 and 26 searches respectively. All copy hashes
matched after restoration. The 24 terms with reference matches form
the search denominator above. An exact search returns every reference
recording and no extras. V5 improved individual results without
increasing the number of exact searches over v3.

### What the second pass costs

| Policy | Clips sent to 31B | Additional pictures checked with v4 | CPU s | Wall s | CPU load | Peak RSS GiB | Peak MLX GiB | Review growth KiB |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| v3 | 24 | 0 | 102.35 | 221.52 | 46.2% | 18.34 | 19.28 | 148 |
| v4 | 23 | 0 | 89.61 | 218.57 | 41.0% | 18.34 | 19.56 | 140 |
| v5 | 24 | 37 | 107.55 | 320.32 | 33.6% | 18.39 | 19.56 | 164 |

V5 used 5.20 more CPU seconds and took 98.80 seconds longer than
v3. Its lower average CPU load reflects the longer elapsed time.
V3 remains the default. Choose v5 when the extra terrain matches
justify the wait and check the added water and trail proposals.

Each policy used three fresh catalogs on the same Apple M5 Max
with 4-bit E4B and 31B via mlx-vlm 0.8.6 and a 24,576 MiB limit.
The figures sum one inference run per batch of 20, eight and four
clips. They omit the pilot, preview preparation, approval and search.
CPU includes child processes. CPU load is CPU seconds divided by
elapsed seconds, where 100% is one fully busy core. The two memory
columns show the highest sampled worker group RSS and peak MLX
allocation across the batches. They can overlap and should not be
added. The review file growth is summed across the three catalogs.

All policies reused 64 cached pictures with no new video decodes
during inference. Repeating the same jobs skipped all 32 completed
recordings in 2.81, 3.19 and 3.12 seconds respectively. Additional
calls in v5 use the exact JPEGs already
seen by the final worker.

See [ADR 0047](../decisions/0047-gemma-combined.md) and the
[test protocol](test-history.md#combined-gemma-checks).

## Measure usefulness privately

Use [the evaluation protocol](test-history.md#optional-local-vision-model)
before adopting this workflow. Missing inference, a test double and
an unlabeled collection cannot establish real performance.

To measure a model before review, save the private JSON from one
`suggest-tags --apply --json` pass as `run.json`. Run this command
from the checkout.

```sh
python -m tools.evaluate_tags --inference-only run.json
```

The report includes clip and proposal counts, inference time, CPU time,
memory, model size and review database growth. It requires a fresh,
complete pass. A skipped clip, a repeated run that reused results or a
failed request invalidates the measurement. It omits labels, paths and
IDs. It makes no claims about accuracy, acceptance or time saved.

The cost check validates the model name and prompt version together.
Use the original report without editing the runtime fields. An MLX
prompt belongs to a supported MLX model. Older MLX reports using
`visible-mlx-v1` are accepted for cost and paired scoring. The
[source retrieval test](#can-tags-find-the-source-clip) requires the
current prompt. Local Ollama reports use their own prompt.

For MLX reports, check `mlx_peak_bytes` and
`runtime_memory.peak_rss_bytes` separately. They may overlap. The
evaluator also checks `runtime_released`. GPU utilization can be
unavailable even when MLX reports allocated bytes. See
[measurements on camera clips](test-history.md#measuring-inference-before-review).

You can score a timed manual pass before installing a model. From a
checkout, use the private label manifest and the JSON `tags export`
for the same set of clips.

```sh
python -m tools.evaluate_tags truth.json manual.json --manual-only \
  --manual-seconds "$manual_seconds"
```

The manual baseline makes no claim about assisted review or time saved.
For stronger file identification, use a worksheet with a full SHA-256
per clip and add `--portable` to each `tags export`. This reads each
selected file in full during export. Keep those reads outside the review
timer and account for them separately on a USB drive.

Each pass reports `reference_hash_matches`, the number of clips with
matching digests in the worksheet and that export. A paired run adds
`export_hash_matches` for the two exports. Compare each count with
`clips`. Missing or empty digests add no matches. A malformed digest or
conflicting values for the same path stop scoring. The scorer compares
the supplied values without reopening your videos.

For each pass, `exact_retrievals` counts reference terms for which
`find --tag` would return exactly the expected set of exported clips.
Like offline search, it includes keywords on saved ranges. A range
tag can bring in a missing clip or add an unexpected one. Compare
`whole_clip_exact_retrievals` to see how many searches would succeed
with whole-clip keywords alone. The `correct`, `wrong` and `missed`
counts always measure whole-clip keywords.
See [why an offline search failed](#why-an-offline-search-failed) for
missing and extra results in each pass.

`incorrect_proposals` counts suggested words absent from the reference
for their clip. `missed_proposals` counts reference words the model never
suggested for that clip, even when a person later supplied them. These
counts depend on the chosen vocabulary. A useful synonym can still differ
from the expected word. Compare them with `assisted.wrong` and
`assisted.missed` after review.

The private JSON run report includes `analyzed_clips`. Each entry lists
a completed clip ID and its newly inserted proposal IDs. An empty list
means that the completed pass added no new terms for that clip. This
differs from a skipped, failed or reused clip. The report contains no
frame data. Keep the original reports private and share only the checked
aggregate output.

For a comparison, use the same volume name and unchanged footage for
both work directories. Export only the labeled set from each. Review
every proposal, keep the complete review list and avoid combining
different runs. Export the assisted keywords **after** confirmation.
Use distinct source files. Byte-identical inputs invalidate the guided
trial. The scorers reject duplicated JSON keys, repeated normalized
proposals on one clip and inconsistent report types. The retrieval
scorer also rejects multiple clip IDs at the same path. A rename
equivalent to the original after keyword normalization is counted as
an acceptance when scoring an existing report.

For current local Gemma reports, each proposed word must belong to
the model's vocabulary and category. The comparison rejects unknown
prompt versions, mixed picture sources on one clip, repeated moments
for a proposal, more than three frame times per clip and category
counts above the model limit per request. The combined policy also
checks each moment's prompt and counts an agreed landscape against
both requests. Human corrections can use any valid
library keyword. The first MLX prompt (`visible-mlx-v1`) has a legacy
format without the current category checks. These checks test report
consistency. They cannot authenticate a reference or a reviewer.

The scorer checks that every accepted or renamed word is a whole-clip
keyword on the corresponding clip. Include inference in the assisted
wall time. A negative `seconds_saved` means the assisted pass took longer.
The evaluator rejects older reports that lack the clip list. These checks
detect inconsistent inputs. They cannot establish that a real person
performed a trial. See
[ADR 0018](../decisions/0018-local-proposals.md) and
[ADR 0030](../decisions/0030-tag-trials.md).

## Technical notes

These paragraphs come from the earlier guide, also unchanged. The current
[guide](../guide/local-tags.md) gives the short version.

### MLX worker

The worker restricts generation to the allowed categories and words.
The parent checks the reply again. The `visible-mlx-v2` revision
deliberately runs again on clips processed only by the earlier revision.
Existing keywords and dismissal decisions stay in place. Check every
proposal against the picture. Even with these constraints the small model
suggested water on a [generated test pattern](test-history.md#live-mlx-check).

Check `runtime_released` after the job. A true value means the private
process group was gone when checked. `mlx_peak_bytes` measures peak
MLX allocations on an applied run. This can overlap resident memory.
Do not add these figures. The worker checks allocation peaks after each
reply and discards the current result if the limit was exceeded. This
cannot prevent a brief spike. GPU utilization is unavailable.

On macOS, the last worker can take a moment to disappear after exit.
Pyvidsort now [rechecks the group](../decisions/0044-mlx-worker-lifecycle.md)
for up to 250 ms within the remaining deadline. A permission error
never establishes that it is safe to start the next worker. If
`runtime_released` is false, check for a remaining private worker,
allow it to exit and preview again. Inspect `skipped` and `errors`
before counting results. No elevated account or change to macOS
permissions is needed for the transient case.

The MLX identity combines the installed runtime version and metadata
about local files. This cache key avoids reading the full weight files.
It cannot prove byte equality. Keep the installation unchanged during a run. See
[the generated hardware trial](test-history.md#live-mlx-check) for memory
use, cancellation and repeat costs.

### Two models in one job

If needed, use `--mlx-model-dir` for E4B and `--mlx-review-dir` for 31B.
The latter option applies only to auto mode. Supply both supported
Gemma 4 vision variants in distinct local directories. A missing model,
swapped configurations or insufficient memory stops the job before it
sends a picture. There is no download or server fallback.

For example, a boat, coast and wide shot can be a complete quiet scene.
Add sailing and the short list qualifies for a second look. On a longer
list, sailing with only a wide shot still qualifies. Adding an aerial or
point-of-view tag to that longer list clears the motion check. Only a
model's observed tags can enter the proposal list. The rule never adds
an action, object or viewpoint on its own.

Use two or three frames to detect disagreement. Even one picture can
trigger the coverage checks. A tag repeated on two frames counts once.
See [ADR 0043](../decisions/0043-gemma-coverage.md) for the exact vocabulary.
The E4B worker
must exit before 31B can start. The second worker receives the same
sampled JPEGs for flagged clips. It never seeks the video again. The
report gives the count in `escalated`, worker statistics in `stages` and
the final `producer` and `reasons` for each completed clip in `analyzed_clips`.
Keep this report private.

**Choosing a policy.** The default `clip-evidence-v3` asks both models to
look for specific objects, distinguish visible actions from plausible
ones and consider framing separately from perspective. For instance, a
road alone cannot show driving. A wide shot can also show the rider's
viewpoint. The [measured comparison](#evidence-prompt-comparison) includes
mistakes that remain.

| Option for both preview and apply | MLX prompt | When to use it |
| --- | --- | --- |
| `--auto-policy clip-evidence-v3` | `visible-mlx-v3` | Default for general use. Uses all six checks and the visual evidence instructions. |
| `--auto-policy clip-combined-v5` | `visible-mlx-v3+v4` | [Keep v3's other tags](#combined-terrain-review) and recheck selected pictures with v4. Allow extra time. |
| `--auto-policy clip-terrain-v4` | `visible-mlx-v4` | Optional [terrain instructions](#water-trail-and-landscape) for routes and coasts. Uses all six checks. |
| `--auto-policy clip-coverage-v2` | `visible-mlx-v2` | Keep v2 completions. Uses the same six checks on the earlier prompt's labels. |
| `--auto-policy clip-disagreement-v1` | `visible-mlx-v2` | Keep the first auto behavior and its completions. Uses the first four checks only. |

Switching policies causes one fresh inference per eligible clip when
you apply. Preview first and finish any pending review you want to
preserve. Cached JPEGs can still be reused. The standalone modes keep
their existing cache keys. The trial scorers require the matching
prompt for each policy. See [ADR 0045](../decisions/0045-gemma-evidence.md)
and [ADR 0046](../decisions/0046-gemma-terrain.md).

The job shares one deadline and input byte budget. Allow temporary space
in the work directory for flagged pictures, at most 150 MiB at the
100-clip, three-frame limit. The anonymous file closes with the job.
The larger estimate sets memory admission. `model_bytes` includes both
installed bundles. Peak memory is the larger observed worker peak.
Reusing all clips needs no new prediction and leaves 31B unloaded.
See [ADR 0042](../decisions/0042-gemma-routing.md) for cache and retry rules.

On a Mac with enough memory, the preview reports `metal_buffer_mib: 128`
when auto mode requests larger batches of GPU work. This can reduce
CPU time at the cost of [higher temporary MLX allocations](#worker-cpu-and-shutdown).
The job limit and reported physical memory must both cover 24,576 MiB
and the larger bundle plus 3,072 MiB. With less room, auto keeps the
native settings. Standalone jobs always use those defaults. Leave
space for other applications. A higher limit does not guarantee a
faster run.

### Ollama process

Keep the model store unchanged throughout an applied job. Before each
image and once more before saving that clip's results, pyvidsort asks
the local service for its model inventory. A missing or ambiguous name,
a remote entry, a size change or a different digest stops the job.
Check the installed model and preview again. The interrupted clip gets
no new proposals or reuse record. Earlier completed clips stay available.
These local requests carry no images. They detect changes at checkpoints
and cannot lock the model store against another program.

The Ollama process runs for one job on a private loopback port. Pyvidsort sets
`OLLAMA_NO_CLOUD=1` and checks the child process log for cloud-disabled
and local listening messages. See [Ollama's local-only configuration](https://docs.ollama.com/faq).
This guard can refuse versions with different startup messages.
The client connects directly to that loopback endpoint, ignores proxy
settings and refuses redirects. It uses the [local generation API](https://docs.ollama.com/api/generate)
with one downsized JPEG in memory per request. It sends no names, paths,
manual metadata, audio or video files. The image itself can contain
private details. Only use trusted local software and an existing local
model store. This process guard is not an OS network sandbox.

### Limits, changed files and reuse

- One through 100 clips per run, one through three frames per clip.
  Both backends handle one picture at a time and request up to 128
  generated tokens. Ollama requests one CPU thread, no GPU layers and
  a 2,048-token context. MLX can use Apple GPU acceleration.
- `--max-mib` defaults to 6,144 MiB. First, `fits` compares each model's
  size plus a working allowance with your limit and available memory
  where known. The allowance is 1,536 MiB, rising to 3,072 MiB when
  auto requests the 128 MiB Metal threshold. Auto reports the larger
  of its two model estimates.
  Linux can include cgroup headroom. macOS may report only physical RAM.
- After that check passes, preview and apply measure the resident memory
  (RSS) of the private process group. If the
  reading fails or exceeds your limit, the job stops. A failed initial
  reading prevents all picture requests. A failed check before commit
  rolls back that clip's proposals so you can retry it.
- Inspect `runtime_memory.peak_rss_bytes`, `samples`, `limit_exceeded`
  and the top-level `skipped` reason. A preview measures the idle service.
  Only an applied job can measure inference. The sampler checks about
  every 250 ms and at request and commit boundaries. Brief spikes can
  escape detection, and shared pages can count twice. The limit excludes
  pyvidsort, decoders and separate GPU allocations. Leave system headroom
  and use an OS memory limit if you require strict enforcement.
- `--max-seconds` defaults to 120 seconds. `--max-bytes` charges the
  input file size for each attempted seek. Ctrl-C cancels the current
  job. The helper stops the job’s process group, including runners
  that remain after the server exits. It allows the server up to three
  seconds within the remaining budget to shut down, then forcibly stops
  any remaining group members. Previously committed suggestions remain
  available. Model weights stay installed.
- The job prefers a validated LRF. Unchanged completed clips reuse
  results by version, model digest, sampling count, preview identity
  and prompt version. Clear the proposals to request a fresh run.

Before each picture request and after the last response, the tagger
rechecks the original and any LRF used for the pictures. If either
changed or disappeared, the clip appears in `errors`. Its new proposals
and completion record are discarded, even if the model returned no
labels. Reconnect and rescan before retrying. If a preview is already
unavailable when extraction starts, a fresh single-model job can still
use the unchanged master within the byte budget. Auto requires the paired
LRF identity to match the scan at both stages. Rescan a missing LRF.

A completed run counts as `reused` only after the original and the
paired LRF in the scan still match. These checks open files for
metadata only. They add no frame decodes or model requests.

### Saved samples

Each usable sample gets a JPEG up to 320 pixels on its longest side.
The private preview directory shares one size limit with offline
references. Older frames can be evicted. A repeated sampling pass
can refill missing pictures. Use `--force` to replace damaged pictures.
Without this option to save pictures, analysis retains only features
and timestamps. The tagging command never writes prompt images.

Use the same catalog and reconnect the same source for tagging.
Only reviewed Keep clips are eligible. A cache hit still checks the
original and any selected LRF against the scan, then verifies the JPEG
checksum. The recorded playback time accompanies the label. Missing
or invalid frames require a new seek. The byte budget still applies.
Use `--max-bytes 0` on the tagging job to prevent media probes and
decodes when a picture is missing. A budget failure stops the job.
The JSON fields `reused_frames` and `reused_frame_bytes` measure JPEG
reuse. `reused` counts completed clips skipped entirely.
