# Optional local tag suggestions

**Recommendation for low-power computers** — keep manual tagging as the
default. Local model accuracy, RAM use and operator time savings have
not been measured on this Mac. The integration is experimental. The
[library](library.md) works without Ollama, model files or network access.

## Check eligibility

Use a trusted local Ollama installation with an already installed
vision-capable Gemma model. Pyvidsort has no installation or pull step.
Run a light scan, inspect the footage and mark whole clips Keep. Use
the same work directory. Supply a volume or repeat `--clip ID` to
limit the job. With neither option it considers eligible online Keep
decisions across the library.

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

The runtime runs for one job on a private loopback port. Pyvidsort sets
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
  Jobs request one CPU thread, no GPU layers, one parallel request,
  a 2,048-token context and up to 128 generated tokens per picture.
  Hardware and runtime behavior can differ.
- `--max-mib` checks a rough admission estimate of model file size plus
  1,536 MiB. Use the reported memory figure cautiously. Linux can report
  available memory and cgroup headroom. Other systems may only provide
  physical RAM or no reading. This is not a hard process memory limit.
- `--max-seconds` defaults to 120 seconds. `--max-bytes` charges the
  input file size for each attempted seek. Ctrl-C cancels the current
  job. The helper stops the job’s process group, including runners
  that remain after the server exits. It allows the server up to three
  seconds within the remaining budget to shut down, then forcibly stops
  any remaining group members. Previously committed suggestions remain
  available. Model weights stay installed.
- Prefer validated LRF pictures and reuse checked sample timestamps
  where available. Each supporting frame is decoded on demand. No
  prompt images are written by pyvidsort. Unchanged completed clips
  reuse results by version, model digest, sampling count, preview
  identity and prompt version. Use the clear operation for a fresh run.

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

## Measure usefulness privately

Use [the evaluation protocol](../TESTING.md#optional-local-vision-model)
before adopting this workflow. Missing inference, a test double and
an unlabeled collection cannot establish real performance.

You can score a timed manual pass before installing a model. From a
checkout, use the private label manifest and the whole-clip tag export
for the same set of clips.

```sh
python -m tools.evaluate_tags truth.json manual.json --manual-only \
  --manual-seconds "$manual_seconds"
```

The result reports wrong and missed keywords and how many reference
terms retrieve exactly the expected set of exported clips. It makes
no claim about assisted review or time saved.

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
The scorer checks every accepted or renamed word on the corresponding
clip. Include inference in the assisted wall time. A negative
`seconds_saved` means the assisted pass took longer. The evaluator
rejects older reports that lack the clip list. These checks detect inconsistent inputs. They cannot establish
that a real person performed a trial. See
[ADR 0018](decisions/0018-local-proposals.md) and
[ADR 0030](decisions/0030-tag-trials.md).
