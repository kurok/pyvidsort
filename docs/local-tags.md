# Optional local tag suggestions

**Recommendation for low-power computers** — keep manual tagging as the
default. On [16 camera recordings](#can-tags-find-the-source-clip),
E4B was faster and used less memory. Label accuracy and creator
time savings still need independent trials. The integration
is experimental. The [library](library.md) works without any model.

## Check eligibility

Use an installed vision-capable Gemma model with MLX or Ollama.
Pyvidsort has no installation or pull step.
Run a light scan, inspect the footage and mark whole clips Keep. Use
the same work directory. Supply a volume or repeat `--clip ID` to
limit the job. With neither option it considers eligible online Keep
decisions across the library.

## Gemma 4 with MLX

On Apple silicon, use an installed MLX vision environment and a local
Gemma 4 model directory. Only the following aliases select this worker.

| `--model` | Default local directory | Example `--max-mib` |
| --- | --- | ---: |
| `gemma4-fast` | `~/models/mlx/gemma-4-e4b-it-4bit` | 8192 |
| `gemma4` | `~/models/mlx/gemma-4-31b-it-4bit` | 24576 |
| [`gemma4-auto`](#e4b-first-with-selective-31b-review) | Both directories above | 24576 |

The default interpreter is `~/.venvs/mlx-vlm/bin/python`. Override it
with `--mlx-python PATH` or use `--mlx-model-dir DIRECTORY` for another
local installation of the same model. Use trusted software and local,
indexed safetensors files. These flags accept no server URL or repository
ID. We tested mlx-vlm 0.8.6 with llguidance 1.11.0 on macOS.
Preflight checks for structured JSON support before requesting frames.
An installation without it skips the job. The ordinary 6144 MiB default
will skip both tested installations. Start with a preview and leave
memory for other applications and any models already running.

```sh
pyvidsort suggest-tags --volume Trial --model gemma4-fast --limit 1 --frames 1 --max-mib 8192 --preview
pyvidsort suggest-tags --volume Trial --model gemma4-fast --limit 1 --frames 1 --max-mib 8192 --apply --json
```

The preview checks local files and starts an isolated interpreter.
Only the first picture request loads weights. The worker uses private
pipes, a temporary home, offline library settings and macOS network
denial. If isolation fails, tagging stops. Pyvidsort leaves any other
model servers alone. Its separate worker can use additional memory.

The worker restricts generation to the allowed categories and words.
The parent checks the reply again. The `visible-mlx-v2` revision
deliberately runs again on clips processed only by the earlier revision.
Existing keywords and dismissal decisions stay in place. Check every
proposal against the picture. Even with these constraints the small model
suggested water on a [generated test pattern](../TESTING.md#live-mlx-check).

Check `runtime_released` after the job. A true value means the private
process group was gone when checked. `mlx_peak_bytes` measures peak
MLX allocations on an applied run. This can overlap resident memory.
Do not add these figures. The worker checks allocation peaks after each
reply and discards the current result if the limit was exceeded. This
cannot prevent a brief spike. GPU utilization is unavailable.

The MLX identity combines the installed runtime version and metadata
about local files. This cache key avoids reading the full weight files.
It cannot prove byte equality. Keep the installation unchanged during a run. See
[the generated hardware trial](../TESTING.md#live-mlx-check) for memory
use, cancellation and repeat costs.

## E4B first with selective 31B review

Use this mode when you can fit 31B but want to spend less time tagging.
For the smallest memory footprint use `gemma4-fast`. For the best raw
agreement on our [held-out recordings](#selective-review-results), use
`gemma4`. All three modes leave suggestions pending for you to review.

Use the same work directory as the light scan and Keep decisions.
Preview checks both local installations and starts the isolated E4B
interpreter without loading weights. Check `fits` before applying.

```sh
pyvidsort suggest-tags --volume Trial --model gemma4-auto --limit 16 \
  --frames 2 --max-mib 24576 --max-seconds 420 --preview --json
pyvidsort suggest-tags --volume Trial --model gemma4-auto --limit 16 \
  --frames 2 --max-mib 24576 --max-seconds 420 --apply --json
pyvidsort suggestions list --volume Trial
```

If needed, use `--mlx-model-dir` for E4B and `--mlx-review-dir` for 31B.
The latter option applies only to auto mode. Supply both supported
Gemma 4 vision variants in distinct local directories. A missing model,
swapped configurations or insufficient memory stops the job before it
sends a picture. There is no download or server fallback.

E4B looks at each new clip first. Any of the following cues sends the
whole clip to 31B. These cues describe the sampled pictures and can miss
consistent mistakes. They are not confidence probabilities.

| Reason in the private JSON report | What prompted the second look |
| --- | --- |
| `missing_category` | A frame lacks a subject, setting or shot type. |
| `actions` | Multiple actions occur or frames disagree about actions. A still scene can have none. |
| `shot_type` | The sets of shot types differ across frames. |
| `low_overlap` | Two pictures share fewer than half the distinct tags in their combined lists. |

Use two or three frames to detect disagreement. With a single frame only
missing categories or multiple actions can trigger review. The E4B worker
must exit before 31B can start. The second worker receives the same
sampled JPEGs for flagged clips. It never seeks the video again. The
report gives the count in `escalated`, worker statistics in `stages` and
the final `producer` and `reasons` for each completed clip in `analyzed_clips`.
Keep this report private.

**Applying auto replaces earlier pending proposals on each successfully
processed clip**, including proposals from a single-model run. On a
flagged clip the final 31B list wins, even when empty. A failed second
pass leaves that clip's old proposals intact. Inspect `errors` and
`skipped` and retry. Earlier completed clips stay available. Manual
keywords and resolved review decisions survive. Pending terms only enter
the library and offline search after [review](#review-before-adding-keywords).

The job shares one deadline and input byte budget. Allow temporary space
in the work directory for flagged pictures, at most 150 MiB at the
100-clip, three-frame limit. The anonymous file closes with the job.
The larger estimate sets memory admission. `model_bytes` includes both
installed bundles. Peak memory is the larger observed worker peak.
Reusing all clips needs no new prediction and leaves 31B unloaded.
See [ADR 0042](decisions/0042-gemma-routing.md) for cache and retry rules.

## Gemma with Ollama

Use an existing vision-capable installation and specify its exact tag.

```sh
pyvidsort suggest-tags --volume Trial --model gemma3:4b --limit 10 --frames 2 --preview
pyvidsort suggest-tags --volume Trial --model gemma3:4b --limit 10 --frames 2 \
  --max-seconds 120 --max-mib 6144 --apply --json
```

Preview inspects the local runtime and model before any frame requests.
The second command explicitly enables inference. A missing executable
or model, cloud-backed entry, lack of vision capability, unverified
local-only startup or memory shortfall skips inference. Check `skipped`
and `errors` in the result. Plain CLI output is also local JSON.
No library server session can start inference.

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

## Control the cost

- One through 100 clips per run, one through three frames per clip.
  Both backends handle one picture at a time and request up to 128
  generated tokens. Ollama requests one CPU thread, no GPU layers and
  a 2,048-token context. MLX can use Apple GPU acceleration.
- `--max-mib` defaults to 6,144 MiB. First, `fits` compares the model file
  size plus 1,536 MiB with your limit and available memory where known.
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

## Reuse visual samples

To share work with visual comparison, save small pictures during the
first sampling pass. This step can run before Keep decisions. It writes
private images for **all sampled clips** in scope. Use `--clip` with a
relative path to restrict sampling.

```sh
pyvidsort analyze --volume Trial --samples 3 --cache-samples --cache-mib 32
pyvidsort catalog stats
```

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

Run `pyvidsort cache prune --max-mib 0` to clear **both** samples and
saved offline references. Labels and decisions survive eviction.
See the [generated comparison](../TESTING.md#shared-sample-benchmark)
for the measured storage and CPU trade-off.

## Review before adding keywords

```sh
pyvidsort suggestions list --volume Trial
pyvidsort web --volume Trial --library
pyvidsort suggestions accept "$proposal" --preview
pyvidsort suggestions accept "$proposal" --apply
pyvidsort suggestions rename "$other" --as sailboat --apply
pyvidsort suggestions dismiss "$unwanted" --apply
pyvidsort suggestions undo "$batch" --apply
pyvidsort suggestions list --volume Trial --state all
pyvidsort suggestions clear --volume Trial --preview
```

In the library, select the clip and use a suggestion's timestamp to
inspect the corresponding original. Check whether the label is relevant,
then accept, rename or dismiss it. Review the confirmation dialog. Undo
reverts the last unchanged batch. The CLI accepts multiple pending
proposal IDs for bulk review. Its default is a preview. A dismissed word
stays dismissed for this recording version until undone or cleared.

To review the same word on several clips in the browser, follow these steps.

1. Select **Pending suggestions** under the search controls. The count
   reflects clips matching your other filters. This temporary filter
   cannot be saved as a collection.
2. Check individual clips or **Select page** for up to 100 editable clips
   on the current drive. Open each recording and use the timestamp buttons
   to inspect the original. Changing the search or page clears the selection.
3. Under **Review checked clips**, choose the proposed word. If only one
   of two checked clips has “boat”, accepting it updates that clip alone.
   To edit a suggestion on the open clip alone, clear the checkboxes first.
4. Choose **Accept**, **Rename** or **Dismiss**. Verify the filenames,
   sample sources, times and model details in the dialog. **Cancel** leaves
   everything unchanged. **Save changes** applies the group together.
   Refresh and preview again if a clip, its metadata or a proposal changed
   or the five-minute preview expired.
5. Use **Undo last edit** to reverse the unchanged batch. An accepted word
   that was already present manually survives undo.

Only explicit acceptance or correction adds a keyword. The model is
restricted to a small English vocabulary of visible subjects, actions,
settings and shot types. The validator rejects arbitrary prose and
unknown fields. It cannot issue file commands, add cleanup evidence,
automatically embed labels or alter a manual tag. The clear command with
`--apply` removes machine proposals, dismissals and reuse records for
the selected current clips. Existing approved tags and human history stay.

## Guided browser trial

This checkout tool measures how long a reviewer takes to tag the same
clips with and without local Gemma 4 suggestions. It needs the
[browser test environment](../TESTING.md#local-browser-review), FFmpeg
and ffprobe. The assisted pass also needs the [installed MLX worker](#gemma-4-with-mlx).
Use three to eight short, playable MP4 or DJI LRF files totaling at most
96 MiB. Choose different recordings. Keep their order fixed between
commands. A selected LRF becomes the numbered video for this trial.
Check the original master separately for anything the preview omits.

### Prepare independent answers

An organizer should define useful search terms before the reviewer sees
any suggestions. Agree on a vocabulary and granularity. Keep the expected
terms for each clip private. With the virtual environment active, choose
an unused worksheet path in a private directory outside the media folders.

```sh
python -m tools.observe_tags --label "$trial/answers.json" clip1.LRF clip2.LRF clip3.LRF
```

Choose **Start reference pass**, play each numbered recording and add
whole-clip keywords. Choose **Preview changes**, then apply. Confirm each
clip, including any needing no keywords. Use **Undo last edit** to correct
a recent mistake. The set needs at least one reference keyword.
No model runs during labeling. The new owner-only file contains numbered
names, content checksums and keywords. Keep it off GitHub.

### Time both methods

Have a different person review the same files. Start with either method.
Alternate which comes first across reviewers or separate sets to reduce
the effect of remembering earlier answers.

```sh
python -m tools.observe_tags --compare "$trial/answers.json" \
  --model gemma4-fast --first manual clip1.LRF clip2.LRF clip3.LRF
```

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
pictures per clip, a shared 240 seconds and 24,576 MiB. The tool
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
[measurement notes](../TESTING.md#guided-tagging-checks).

## Can tags find the source clip?

This test asks whether the words from the middle sample distinguish
the right clip from others in a small collection. It needs no answer
key beyond the source clip identity. It cannot tell whether the words
describe the scene correctly.

From a checkout, use a fresh private work directory with 2–100 eligible
Keep clips on one volume and [cached LRF samples](#reuse-visual-samples).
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

The [scoring rule](decisions/0030-tag-trials.md#source-clip-retrieval)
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
Independent creator labels and timed human review remain open in
[#30](https://github.com/kurok/pyvidsort/issues/30).

## Selective review results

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
[isolated catalogs](../TESTING.md#selective-gemma-checks) with disposable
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
repeat. The [creator trial](#guided-browser-trial) remains open.

## Measure usefulness privately

Use [the evaluation protocol](../TESTING.md#optional-local-vision-model)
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
[measurements on camera clips](../TESTING.md#measuring-inference-before-review).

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
counts above the model limit. Human corrections can use any valid
library keyword. The first MLX prompt (`visible-mlx-v1`) has a legacy
format without the current category checks. These checks test report
consistency. They cannot authenticate a reference or a reviewer.

The scorer checks that every accepted or renamed word is a whole-clip
keyword on the corresponding clip. Include inference in the assisted
wall time. A negative `seconds_saved` means the assisted pass took longer.
The evaluator rejects older reports that lack the clip list. These checks
detect inconsistent inputs. They cannot establish that a real person
performed a trial. See
[ADR 0018](decisions/0018-local-proposals.md) and
[ADR 0030](decisions/0030-tag-trials.md).
