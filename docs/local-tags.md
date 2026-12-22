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
- `--max-mib` defaults to 6,144 MiB. First, `fits` compares the model file
  size plus 1,536 MiB with your limit and available memory where known.
  Linux can include cgroup headroom. macOS may report only physical RAM.
- After that check passes, preview and apply measure the resident memory
  (RSS) of the private server and workers in its process group. If the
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
For each pass, `exact_retrievals` counts reference terms for which
`find --tag` would return exactly the expected set of exported clips.
Like offline search, it includes keywords on saved ranges. A range
tag can bring in a missing clip or add an unexpected one. Compare
`whole_clip_exact_retrievals` to see how many searches would succeed
with whole-clip keywords alone. The `correct`, `wrong` and `missed`
counts always measure whole-clip keywords.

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
The scorer checks that every accepted or renamed word is a whole-clip
keyword on the corresponding clip. Include inference in the assisted
wall time. A negative `seconds_saved` means the assisted pass took longer.
The evaluator rejects older reports that lack the clip list. These checks
detect inconsistent inputs. They cannot establish that a real person
performed a trial. See
[ADR 0018](decisions/0018-local-proposals.md) and
[ADR 0030](decisions/0030-tag-trials.md).
