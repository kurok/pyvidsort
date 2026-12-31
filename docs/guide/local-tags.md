# Get keyword suggestions from a local model

A vision model on your own computer can look at one to three small pictures of a clip and suggest
keywords such as "boat" or "wide shot". You check every word. Only the words you accept reach your
library and offline search.

This feature is optional and experimental:

- Keep tagging by hand as your normal way of working, above all on a computer with little memory.
  The [library](library.md) needs no model.
- No creator has completed a timed tagging trial. We cannot say that suggestions save time or that
  they are right for your footage. See [what the trials show](#what-the-trials-show).
- pyvidsort never installs or downloads a model. You need one that already works on your computer.

## Try it on one clip

1. Scan the drive so that pyvidsort knows the length of each clip.

   ```sh
   pyvidsort scan /Volumes/SHOOT -r --profile light
   ```

2. Mark the whole clip Keep. Replace `CLIP_ID` with its ID from `pyvidsort find --volume SHOOT`.

   ```sh
   pyvidsort decide CLIP_ID --keep
   ```

3. Preview the job. This checks the model and the memory. No picture is sent.

   ```sh
   pyvidsort suggest-tags --clip CLIP_ID --model gemma4-fast --frames 1 --max-mib 8192 --preview
   ```

   Look for `"selected": 1` and `"fits": true`. A `skipped` line with a reason means that the job
   cannot run. The command also prints the reason as a message. It ends with status 1 if the model
   cannot run, and with status 0 if no clip fits, for example because none is marked Keep.

4. Run the same command with `--apply` instead of `--preview`.
5. [Review the suggestions](#review-before-adding-keywords).

## Check eligibility

A clip gets suggestions only if all of this is true:

- You marked the **whole clip** Keep. A saved range or a segment mark is not enough.
- Its drive is connected and the last scan of the drive is complete.
- The scan found a duration. Use the light or deep profile.
- The scan does not protect the clip. RAW files, hard links, clips with a sidecar file or a `.keep`
  marker, and all clips in camera card folders such as `DCIM` are left out. To tag clips from a
  card, copy them to an ordinary folder and scan that folder.

Add `--volume SHOOT` to stay on one drive, or repeat `--clip ID` to name clips. With neither option,
the job considers all eligible clips on all connected drives.

If the scan paired an LRF preview with a clip, the pictures come from the preview. Check the same
moment in the original, because a preview can hide details.

## Choose a model program

| | MLX | Ollama |
| --- | --- | --- |
| Computer | Mac with Apple silicon | Mac or Linux |
| Models | Gemma 4 E4B (small) and 31B (large) | An installed Gemma model that can read pictures |
| `--model` | `gemma4-fast`, `gemma4` or `gemma4-auto` | The exact tag, for example `gemma3:4b` |
| Works on | The Apple GPU | One processor thread, no GPU |
| Tested with | mlx-vlm 0.8.6 and llguidance 1.11.0 on macOS | Simulated replies only, never a real Ollama model |

Use software and model files that you trust. Do not change them during a job.

## Gemma 4 with MLX

| `--model` | Default folder of the model | Example `--max-mib` |
| --- | --- | ---: |
| `gemma4-fast` | `~/models/mlx/gemma-4-e4b-it-4bit` | 8192 |
| `gemma4` | `~/models/mlx/gemma-4-31b-it-4bit` | 24576 |
| `gemma4-auto` | Both folders above | 24576 |

Always set `--max-mib`. The default of 6144 is too small for these models. The job is then
skipped, and the message names the memory that the model needs.

The default Python is `~/.venvs/mlx-vlm/bin/python`. Choose another one with `--mlx-python PATH`.
Use `--mlx-model-dir DIRECTORY` if the same model is in another folder. Both options take local
paths only. The installation also needs llguidance, which limits replies to the allowed words.

A preview starts the separate Python program without loading the model. The first picture loads it.
Other model servers on your computer are left alone, so this program needs memory in addition to
theirs.

After a job, check `runtime_released` in the report. `true` means that the model program was gone
when checked. If it is `false`, wait until that program ends, then preview again. Do not give it
extra macOS permissions.

<a id="e4b-first-with-selective-31b-review"></a>

## Use both models

With `gemma4-auto`, the small model looks at each clip first. The large model looks again only at
clips with a doubtful first answer. You need memory for the large model even if it checks one clip,
and up to 150 MiB of free disk space for pictures.

```sh
pyvidsort suggest-tags --volume SHOOT --model gemma4-auto --limit 16 --frames 2 --max-mib 24576 --max-seconds 420 --preview --json
pyvidsort suggest-tags --volume SHOOT --model gemma4-auto --limit 16 --frames 2 --max-mib 24576 --max-seconds 420 --apply --json
```

**Finish your pending review first.** For each clip it completes, this mode replaces all earlier
pending suggestions, including those from a single model. On a clip that gets a second look, the
answer of the large model is final, even if it is empty. All pending suggestions of that clip can then
disappear. If the large model fails on a clip, the old suggestions stay. Accepted keywords and your
earlier decisions always stay.

**The second look has a price.** If many clips need it, this mode can cost more than the large model
alone.

The report counts second looks in `escalated` and gives the `reasons` for each clip:

| Reason | What the small model's answer showed |
| --- | --- |
| `missing_category` | A picture has no subject, setting or shot type. |
| `actions` | There are several actions, or the pictures disagree about them. |
| `shot_type` | The shot types differ between pictures. |
| `low_overlap` | Two pictures share fewer than half of their combined words. |
| `sparse_context` | The clip has five words or fewer, and an action or only a general setting such as outdoors. |
| `motion_scale_only` | Something moves, but the shot words describe only size, such as wide shot. |

These are visible signs, not a measure of confidence. Wrong words that look consistent get no second
look. The last two checks run only when the first four find nothing.

`--auto-policy` changes the instructions to the models. Give the same policy to the preview and the
apply command.

| `--auto-policy` | When to use it |
| --- | --- |
| `clip-evidence-v3` | The default. Asks for objects and actions that are clearly visible. |
| `clip-combined-v5` | Keeps the v3 words and [checks some pictures again](../results/tagging.md#combined-terrain-review) for water, trails and landscapes. Takes longer. |
| `clip-terrain-v4` | [Different instructions](../results/tagging.md#water-trail-and-landscape) for routes and coasts. Can lose other words. |
| `clip-coverage-v2`, `clip-disagreement-v1` | Older rules. Use them only to continue or repeat earlier work. |

A new policy runs the models once more on every eligible clip. If the large model is in another
folder, name it with `--mlx-review-dir DIRECTORY`. The rules are in decision records
[0042](../decisions/0042-gemma-routing.md), [0043](../decisions/0043-gemma-coverage.md),
[0045](../decisions/0045-gemma-evidence.md), [0046](../decisions/0046-gemma-terrain.md) and
[0047](../decisions/0047-gemma-combined.md).

## Gemma with Ollama

```sh
pyvidsort suggest-tags --volume SHOOT --model gemma3:4b --limit 10 --frames 2 --preview
pyvidsort suggest-tags --volume SHOOT --model gemma3:4b --limit 10 --frames 2 --apply
```

pyvidsort starts its own Ollama program for this one job and stops it afterwards. The job is skipped
if Ollama or the model is missing, the model runs in the cloud or cannot read pictures, memory is
short, or the start-up messages do not confirm local-only operation. Some Ollama versions can fail
that last check. A change of the installed model during the job stops it.

## Control the cost

| Option | Default | What it limits |
| --- | --- | --- |
| `--limit` | 10 | Clips in one job, 1 to 100. |
| `--frames` | 2 | Pictures per clip, 1 to 3. |
| `--max-seconds` | 120 | The whole job, up to 3,600. |
| `--max-mib` | 6144 | Memory for the model program. |
| `--max-bytes` | No limit | Reading from the drive. Each new picture counts as the full size of its file. |

**Memory.** `fits` compares the model size plus a working allowance with your limit and with the
memory that the computer reports. On a Mac this is all installed memory, not the free part. During
the job, pyvidsort measures the model program about four times a second and stops it above the
limit. Short peaks can escape. The limit does not cover pyvidsort, the video decoder or separate GPU
memory, so leave room for other programs. Use a memory limit of the operating system if you need a
strict one.

**Stopping.** Press Ctrl-C to cancel. The model program gets up to three seconds to end. Suggestions
already saved for finished clips stay. You get no report, and the exit status is 130.

**Running again.** Unchanged, finished clips are skipped and counted as `reused`. After a change of
the model, the next job looks at all clips again. It also looks again at a clip with a
[damaged suggestion](troubleshooting.md#decisions-and-tags). If the saved
evidence is nested too deeply to display, pyvidsort flags that suggestion
and continues listing the others. Rerun `suggest-tags` for the affected clip
to replace unreviewed suggestions. Your own labels stay in place.

**Changes during the job.** A clip gets no suggestions if it changes, disappears, leaves the
catalog, becomes protected or loses its Keep mark while the job runs, or if its labels
are damaged. This also applies if you change its tags or notes. The clip is listed in
`errors`, and the job continues with the next clip. The `left_out` field counts failures by
reason. Correct the cause and repeat the job.

| Report shows | Meaning | What to do |
| --- | --- | --- |
| `skipped`, and `"selected": 0` | No clip fits. Nothing failed, so the exit status is 0 if there are no `warnings`. | Mark clips Keep, or [check eligibility](#check-eligibility). Then preview again. |
| `skipped`, clips are selected, and `errors` is empty | The job did not start. For example, the model is missing or does not fit. The reason is also in `warnings`, and the exit status is 1. If `unfinished_clips` is there but empty, all clips are finished, and only the end of the model program failed. The exit status is then 0 if there are no other `warnings`. | Do what the reason says. Then preview again. |
| The same reason in `skipped` and `errors` | The job stopped before all clips were finished. For example, the model changed, the model program ended or used more memory than `--max-mib`, or a result could not be saved. The exit status is 1. | Read the reason and correct the cause. Then repeat the job. |
| `errors` with a `clip` | This clip failed. `left_out` counts such clips for each reason. The exit status is 1. | Read the reason. Correct the cause or scan again, then repeat the job. |
| `Time budget reached` or `Media byte budget reached` in `errors` | The job used up `--max-seconds` or `--max-bytes`. The exit status is 1. | Raise the limit and repeat the job. Finished clips are reused. |
| `Paused` in `errors` | The work directory has a pause file. The exit status is 1. | Remove the pause file. Then repeat the job. |

After `--apply`, `analyzed_clips` and `reused_clips` list the IDs of the finished clips.
`unfinished_clips` lists those that the job did not reach or finish. A clip that failed is only in
`errors`. Clips over `--limit` are in none of these lists. If the database saved a
clip but the drive did not confirm the write, that clip stays in `analyzed_clips`.
Check the warning and review the saved suggestions before retrying.

`runtime_memory.peak_rss_bytes` and `mlx_peak_bytes` can count the same memory. Do not add them. The
use of the GPU is not measured.

## Reuse visual samples

If you also [compare clips by picture](duplicates.md), save the small pictures once and use them for
both jobs. You can do this before you mark any clip Keep.

```sh
pyvidsort analyze --volume SHOOT --samples 3 --cache-samples --cache-mib 32
```

This saves private pictures of **every clip it samples**. Limit it with `--clip 'folder/clip.mp4'`.
The pictures share one size limit with your saved offline frames. New pictures push out older
pictures, but never a saved frame. The pictures of the current job go last. If they do not all fit,
the command keeps all results. At the end it says how many pictures are missing and which
`--cache-mib` is enough. A later run with `--cache-samples` reads those clips again.

Tagging then uses a saved picture if the clip has not changed, and counts it in `reused_frames`. Add
`--max-bytes 0` to the tagging job to forbid any new reading of video. The job then stops at the
first missing picture. See the
[measured savings](../results/test-history.md#shared-sample-benchmark).

`pyvidsort cache prune --max-mib 0` deletes the saved pictures **and** the saved offline frames.
Keywords and decisions stay.

## Review before adding keywords

In the browser, run `pyvidsort web --volume SHOOT --library` and open the clip. Under **Suggested
keywords**, use the time buttons to see the original at that moment. Then choose **Accept**,
**Rename** or **Dismiss** and confirm with **Save changes**. **Rename** takes one keyword without a
comma and with up to 100 characters. If your text is refused, it asks again and keeps the text.

If you discover an error after saving, [correct the saved keyword](library.md#correct-a-saved-keyword)
on the open clip. Removing a word supplied by an accepted or renamed
suggestion dismisses that suggestion. Use **Undo last edit** in the
same browser session to restore both the word and the decision.

To review one word on several clips:

1. Select **Pending suggestions** under the search controls.
2. Check the clips, or **Select page** for up to 100 clips on this drive. Open each clip and look at
   the moments. A new search or page clears the selection.
3. Under **Review checked clips**, choose the word. Only checked clips with that suggestion change.
   To change the open clip alone, clear the checkboxes first.
4. Choose **Accept**, **Rename** or **Dismiss**. Check the file names and times, then choose **Save
   changes** or **Cancel**. After five minutes, or if a clip has changed, start this step again.
5. **Undo last edit** reverses the group. A word that you had added by hand stays.

In the terminal, list the suggestions and use their IDs. You can give several IDs. Without
`--apply`, these commands only show what would change.

```sh
pyvidsort suggestions list --volume SHOOT
pyvidsort suggestions accept SUGGESTION --apply
pyvidsort suggestions rename SUGGESTION --as sailboat --apply
pyvidsort suggestions dismiss SUGGESTION --apply
pyvidsort suggestions undo BATCH_ID --apply
```

Each change prints a `batch` ID for `undo`. For accepted and renamed words, undo any later change of
the clip first. The refusal says how. A dismissed word stays away until you undo that or clear the
clip's suggestions.

`pyvidsort suggestions clear --volume SHOOT --preview` shows how many suggestions and decisions a
fresh start would delete. With `--apply`, the next job looks at those clips again. Keywords you
accepted stay.

## Privacy

- Pictures go only to the model program on this computer, one at a time and at most 320 pixels wide
  or high. File names, paths, your own keywords, sound and video files are not sent. A picture can
  still show private things.
- With MLX, macOS blocks the network for the model program. If that fails, no picture is sent.
- With Ollama, pyvidsort turns off cloud models and talks to a private local port. The system does
  not block the network, so you rely on Ollama itself.
- The model can choose only from a [fixed English word list](../../pyvidsort/local_model.py) of
  subjects, actions, settings and shot types. It cannot name people, change a keyword of yours, mark
  a clip for cleanup or write to a video.
- Reports contain clip IDs and details of your footage. Keep them private. These commands refuse
  `--redact`.

## What the trials show

- **Suggestions can be plainly wrong.** The small model proposed "river" and "water" for a
  computer-generated test pattern. Look at the picture before you accept a word.
- **The large model agreed more often with the reference, at a price.** In a sample of 16 camera
  clips on an M5 Max, the small model took 17 seconds and 6 GiB, and the large model 93 seconds and
  18 GiB. Both models together, with the first routing rule, took 55 seconds and 18 GiB.
- **The reference answers came from software agents** that saw the same still pictures. They are not
  a creator's judgment, and nobody measured the time that a person needs.

All figures are in [tag suggestion trials and measurements](../results/tagging.md). To find out
whether this helps you, run the [guided browser trial](../results/tagging.md#guided-browser-trial)
on three to eight short clips.
