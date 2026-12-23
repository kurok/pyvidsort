# How pyvidsort works

The current delivery supports local inventory, read-only analysis, browser
review of ranked segments, optional reversible cleanup, separately confirmed
quarantine purge, verified copies and optional local label proposals.
The [USB field checks](../results/macos-validation.md#recovery-across-a-physical-usb-reconnect)
cover read-only physical removal and restoration on a USB-backed APFS
image. Independent creator comparisons remain on the
[roadmap](https://github.com/kurok/pyvidsort/issues/1).

## Data flow

```mermaid
flowchart LR
  D[Source folder] --> S[Scan and optional metadata probe]
  S --> C[(Local SQLite catalog)]
  C --> E[Exact byte comparisons]
  C --> V[Visual matches]
  C --> Q[Quality windows or timeline]
  C --> T[Repeated sequences and holds]
  D --> E
  D --> F[Checked original or LRF descriptor]
  F --> V
  F --> Q
  F --> T
  T --> C
  T --> R
  T --> A[Optional audio review of holds]
  D --> O[Checked original soundtrack]
  O --> A
  A --> C
  A --> R
  Q --> P[Segment review ranking]
  T --> P
  A --> P
  P --> R
  P --> W[Local review session]
  F --> W
  W --> B[Browser queue and synchronized playback]
  B --> M[Validated segment marks]
  M --> J[(Separate review SQLite)]
  J --> W
  J --> L[Cleanup plan]
  P --> L
  L --> R
  L --> B
  B --> H[Write-enabled one-recording confirmation]
  H --> X[Validate and stage edit]
  X --> Y[(Local recovery journal)]
  Y --> Z[Exclusive moves and Undo]
  Y --> AA[Select quarantine operation IDs]
  AA --> AB[Verify holds and surviving files]
  AB --> AC[Loss acknowledgment and fresh batch confirmation]
  AC --> AD[Recheck each file and journal permanent removal]
  AD --> Y
  V --> C
  Q --> C
  E --> R[Terminal or JSON]
  V --> R
  Q --> R
```

| Component | Responsibility |
| --- | --- |
| [cli.py](../../pyvidsort/cli.py) | Parse commands, isolate the work directory, lock writers, format reports and exit status. |
| [scan.py](../../pyvidsort/scan.py) and [catalog.py](../../pyvidsort/catalog.py) | Walk external volumes, recognize companions, persist scan generations and invalidate measurements and batch reuse on forced refresh. |
| [media.py](../../pyvidsort/media.py) | Check file identity and open regular files without following links. Probe selected metadata through inherited descriptors. |
| [resources.py](../../pyvidsort/resources.py) | Coordinate [one media worker across catalogs](../decisions/0026-shared-worker.md), apply cooperative limits and collect CPU and memory counters including children. |
| [duplicates.py](../../pyvidsort/duplicates.py) | Narrow equal-length files by fingerprints and verify whole-file equality. For [named keeper reports](../decisions/0028-named-keepers.md), count only copies on the target root. |
| [visual.py](../../pyvidsort/visual.py) | Select and validate previews, collect cached observations for both matchers and compare whole clips. |
| [native.py](../../pyvidsort/native.py) and the [Rust extension](../../native/src/lib.rs) | Optionally compare bounded visual fingerprints and pack edit signatures in memory. The extension receives no paths or file handles. |
| [edits.py](../../pyvidsort/edits.py) and [edit_windows.py](../../pyvidsort/edit_windows.py) | Check short intervals in aligned candidates, validate the decoded timeline and report potential changes for playback. |
| [adaptive.py](../../pyvidsort/adaptive.py) and [adaptive_cache.py](../../pyvidsort/adaptive_cache.py) | Share candidate decodes across pairs, refine suspected differences and cache a bounded set of reports for one selection per volume. |
| [previews.py](../../pyvidsort/previews.py) | Read checked JPEGs, bind optional sample checksums to visual results and share preview space with explicit references. |
| [quality.py](../../pyvidsort/quality.py) | Measure luminance, edges and motion using optional NumPy. Score short windows and coordinate per-clip work. |
| [segments.py](../../pyvidsort/segments.py) | Read keyframes across the timeline, merge evidence and estimate bytes for review. |
| [redundancy.py](../../pyvidsort/redundancy.py) | Reuse the segment decoder, align sparse visual fingerprints by time offset and report non-overlapping evidence and separate estimates for long holds. |
| [audio.py](../../pyvidsort/audio.py) | Decode bounded original audio spans, measure levels and spectral cues, run local voice detection and narrow the low-change estimate. |
| [ranking.py](../../pyvidsort/ranking.py) | Select disjoint review targets, combine quality, repetition, sound and size, explain the score and separate estimates by action. |
| [review.py](../../pyvidsort/review.py) | Freeze ranked targets, check volume and file identity, store local mark revisions and resolve saved interval protections across queues. |
| [embed.py](../../pyvidsort/embed.py) | Stage derivative copies, verify tags in two readers and compare encoded packets before publication. |
| [archive.py](../../pyvidsort/archive.py) | Preview keeper copies, validate destinations and companions, resume checked prefixes, verify and publish archived bytes. |
| [batch.py](../../pyvidsort/batch.py) | Validate read-only jobs and checkpoint per-stage reports and input signatures privately. |
| [exchange.py](../../pyvidsort/exchange.py) | Validate metadata interchange, merge attributed labels and export selects without transferring cleanup permissions. |
| [library.py](../../pyvidsort/library.py) | Store creator metadata, normalized keywords and bulk revisions. Enforce whole-clip holds and verify exact survivors before rejection. |
| [library_cli.py](../../pyvidsort/library_cli.py) and [library_web.py](../../pyvidsort/library_web.py) | Handle terminal decisions, metadata previews, dynamic collections and offline queries. |
| [web.py](../../pyvidsort/web.py) | Serve private loopback sessions, checked media ranges and temporary previews. |
| [static/](../../pyvidsort/static/) | Render the queue and evidence, align players, collect marks and export JSON in the browser. |
| [local_model.py](../../pyvidsort/local_model.py) | Manage a private, short-lived loopback model process, verify capability, constrain responses and stop the group at the time or memory limit. |
| [mlx_runtime.py](../../pyvidsort/mlx_runtime.py) and [mlx_worker.py](../../pyvidsort/mlx_worker.py) | Validate local Gemma 4 files and send single JPEGs over private pipes to an offline Apple silicon worker. See [ADR 0036](../decisions/0036-offline-mlx.md). |
| [routing.py](../../pyvidsort/routing.py) | Check for conflicting labels and [gaps in stable descriptions](../decisions/0043-gemma-coverage.md). Bind the policy to both installed models and the [matching prompt](../decisions/0045-gemma-evidence.md). |
| [model_memory.py](../../pyvidsort/model_memory.py) | Sample resident bytes for the private server group on macOS and Linux. See [ADR 0034](../decisions/0034-runtime-memory.md). |
| [suggestions.py](../../pyvidsort/suggestions.py) | Decode bounded pictures for eligible Keep clips and review proposals independently of approved labels. |
| [priority.py](../../pyvidsort/priority.py) | Build a storage review with separate exact, visual and technical evidence and consistent JSON and CSV ordering. |
| [plans.py](../../pyvidsort/plans.py) | Rebuild frozen selections, verify exact keeper identity and digest, bind a single approval and restore selected journal entries at a checked root. |
| [survivors.py](../../pyvidsort/survivors.py) | Read outstanding dependencies from the recovery journal, resolve current exact keepers and reuse checked file digests within one planning pass. |
| [cleanup.py](../../pyvidsort/cleanup.py) | Read the latest marks, merge cuts, protect retained ranges, compute estimates and bind confirmations to a snapshot. |
| [quarantine.py](../../pyvidsort/quarantine.py) | Encode from checked originals, journal linked operations, move exclusively and reconcile interrupted restores and alternate names. |
| [purge.py](../../pyvidsort/purge.py) | Resolve selected journal IDs, verify live survivor bytes and current holds, issue single-use confirmations and measure reclaimed space. |
| [organize.py](../../pyvidsort/organize.py) | Preview or explicitly copy by date or format without overwriting. |

## State and failure boundaries

A root is one named folder, device and directory inode. Starting a scan marks
the root incomplete. The scanner checks each opened directory descriptor
against the device and inode recorded for the root or observed in its
parent. It keeps only pending directories in memory. A mismatch or an
unvisited selection leaves the root incomplete even if the mount returns
before the final path check. Unvisited rows remain in the catalog.
When a master file's stamp changes at an existing path, the scanner
stages the new row and any probe result in a connection-local SQLite
temporary table. The final transaction publishes those rows, prunes
absent paths and marks the root complete together. New and unchanged
entries retain their normal checkpoints. See [ADR 0001](../decisions/0001-local-catalog.md).
Search treats this volume as offline until a complete rescan. Comparisons
require a complete traversal, which can still include individual protected
probe failures.
The CLI serializes work in each catalog with a nonblocking file lock.

Schema 3 adds a per-root refresh counter to the roots, clips and per-mode
signatures of schema 2. [ADR 0024](../decisions/0024-catalog-refresh.md)
defines migration, checkpoint reuse and coarse master and preview clock
handling. An explicit refresh invalidates probes and signatures before
traversal, including when a scan stops early. The migration from
schema 1 clears old metadata so attached pictures can be distinguished from
playable tracks. Back up the local catalog with all jobs stopped before a
schema upgrade. Preserve matching media and journals when rolling back.
The scanner rejects unknown schema versions.

The `redundancy` pass stores versioned signatures separately from
quality and whole-clip comparisons. Its candidate buckets exist only during
a run. Matching, uncovered intervals and estimated bytes are recomputed from
the selected files. The [decision record](../decisions/0005-redundancy.md)
describes limits on memory, temporal accuracy and sound evidence.

The optional [audio pass](../decisions/0006-audio.md) receives the selected
holds and opens the corresponding originals again. It uses an installed
voice detector and saves per-region evidence in `audio:holds`. Raw audio,
spectra and transcripts stay out of SQLite. Protected, missing and unknown
evidence never increases the estimate. Other analyses can run without the
audio package.

The [ranking pass](../decisions/0007-ranking.md) asks for the existing
`redundancy` and `segments` features together. A cache miss decodes the
selected stream once and feeds both measurements. Sound evidence reuses
`audio:holds` for the same hold set. Additional intervals use `audio:rank`
so they cannot displace that cache. The ranking and eligibility rules run
on every ranking run. Ranking itself persists neither scores nor decisions.

The [review session](../decisions/0008-web-review.md) snapshots the ranked
queue under the catalog lock and releases it before serving the browser.
It rechecks root identity, generation and file stamps on demand. Mark
requests briefly acquire the lock again. Stale revisions and sessions
are rejected. Revision history lives in a separate `review.sqlite` file.
The default server rejects cleanup writes. Only the selected
players request media ranges. Visible queue rows request small posters.
The browser uses the audio in the selected source for direct playback.
Compatibility playback combines the selected picture with original audio.

The media tools run locally and use the `fd` protocol. Core analysis requires
no network, external service or upload. A source changing during a read
invalidates that operation. Input identity is an optimization for analysis.
The [cleanup workflow](../decisions/0009-reversible-cleanup.md) uses the same
planner for the CLI and browser. The planner reads current marks and
checks media and reference identity. For each preview, `CleanupGuards`
looks up overlapping registered roots and saved Keep and reference
intervals. These checks can block a cut. Only the displayed selection
can supply cuts to a single-recording approval. Apply and purge load
the protections again under the worker lock. A write-enabled browser retains
single-use approvals in memory and holds the catalog worker lock through
each operation. The work directory owns the authoritative recovery log
in `cleanup.sqlite`. The scan already excludes `.pyvidsort-quarantine`.
Only the edited copy is encoded. Original bytes are preserved through
same-volume moves. Restore can run independently of analysis or an
up-to-date ranking.

[Frozen terminal plans](../decisions/0016-frozen-plans.md) bind a digest to
the exact local plan document in `plans.sqlite`. Saved segment evidence
in `review.sqlite` allows revalidation without fresh ranking. Both the
interactive CLI and an explicitly approved batch use the same quarantine
journal and non-overwriting moves. A plan cannot grant purge authority.

After the local journal commits an intent, [quarantine](../decisions/0009-reversible-cleanup.md#after-the-journal-commit)
reopens the recording and recovery folders and compares their identities
with the pinned descriptors. Apply also rechecks the decision snapshot,
dependencies and free-space reserve. Restore can reconcile an original
that never moved. Purge checks the archive again before staging, then
uses the existing survivor and hold checks before unlinking.

[Survivor checks](../decisions/0016-frozen-plans.md#survivors-across-operations)
span separate cleanup sessions in the same catalog. The verifier
reconstructs active dependencies from local recovery records. It can
reject a pinned path without reading its payload. For an original of a
matching size, the single-file planner checks the full digest and, if
needed, looks for an eligible independent live original. The CLI charges
these reads to its current budget. Proofs expire with the planning pass.

[Paired recovery](../decisions/0025-paired-recovery.md) adds an opt-in
master and LRF comparison to the same frozen planner. The journal commits
both prepared rows before the first move. Each member has a separate
history and a separate purge decision. Restore can resolve one conflict
under a generated sibling name. The CLI can check a temporary path for
the same root without changing the original journal or catalog mapping.
A volume with pending operations cannot be rebound by a scan.

[Permanent purge](../decisions/0010-permanent-purge.md) uses a separate
loopback session or an interactive terminal. Both use the same verifier.
The work-directory journal binds each new quarantine to its review revisions,
original identity and any retained edit. A preview reads the selected
files and survivors sequentially. Only the server or terminal process holds
the approval and its exact selection in memory. No media index is built.

Each removal reacquires current evidence under the worker lock. The
journal moves from `applied` or `restored` through `purging` to `purged`.
The intermediate state records a private staging name so a fresh process
can locate and verify the file after interruption. A missing file after
an interrupted unlink requires inspection. `purge --close-missing` checks
the folder, the file ID and the survivor, then records `missing` after a
typed confirmation. It never moves or unlinks a file. Only a completed
operation contributes to the logical total. Free-space deltas are
independent measurements on the volume.

The verifier retains a small set of directory and file stamps for
one item at a time. After checking holds and reading the paired content,
it reopens dependent paths beneath the same volume and compares the live
names to the pinned directories before unlink. A rejected exact copy
cannot serve as the survivor, including for a quick browser quarantine
without a frozen keeper. See [ADR 0010](../decisions/0010-permanent-purge.md#last-checks-before-unlink).

[macOS volume checks](../decisions/0011-volume-capabilities.md) query the
kernel through an open directory descriptor. A valid exclusive rename
capability is required for cleanup plans, purge and recovery moves.
The check is repeated during confirmation. A recovery entry already
in its final location can be reconciled without moving a file. Offline
approval attempts consume the ticket even if volume validation fails.

[Creator metadata](../decisions/0012-creator-library.md) lives in
`review.sqlite` and is independent of segment scoring and cache pruning.
The library can search recorded metadata across disconnected volumes.
Only the selected drive can supply checked media to its browser session.
Whole-clip holds take precedence over pending cleanup and purge.

[Batch jobs and metadata exchange](../decisions/0013-batches-and-exchange.md)
share the scanner, resource controls and library services. Job checkpoints
live in `batches.sqlite` beside the other private databases. A job can
read catalog labels. Only a separate explicit import can apply metadata.

[Keeper archives](../decisions/0014-verified-archives.md) share the library's
identity and review checks. The transfer journal and manifests remain
separate from the quarantine journal. Archive verification never
approves a source operation.

[Keyword embedding](../decisions/0015-copy-only-keywords.md) reads approved
labels and a pinned recording. Independent readers inspect the temporary
copy before publication. It enters the catalog only after a separate scan.

[Storage review](../decisions/0017-storage-review.md) shares a read budget
across exact, visual and technical jobs. A checked sample cache serves
both coverage reports and pair matching. Only the exact column reduces
the requested gap. No score or suggestion can create an approval.

[Local model suggestions](../decisions/0018-local-proposals.md) are optional.
[Shared samples](../decisions/0033-shared-samples.md) let an opt-in visual
pass supply the JPEG without a second video decode. The batch stage
only prepares pictures. Only an explicit CLI tagging job can send
pictures to a private loopback Ollama server or an isolated MLX worker.
Both backends use the same JSON schema during generation. The client
validates each response before recording any suggestions for the clip.
Each worker has a dedicated process group. Its deadline and shutdown
logic cover runners even if the server exits first.
[Selective Gemma review](../decisions/0042-gemma-routing.md) shares a single
job deadline across two sequential workers. After E4B exits, 31B can
recheck the same pictures on flagged clips. The final worker for each
clip supplies all its pending labels. A failed handoff preserves
the previous proposals on that clip.
[Prompt selection](../decisions/0045-gemma-evidence.md) happens before
checking for reusable results. The scorer checks the policy, prompt and paired
model identity against the reported producer and source moments.
[Terrain instructions](../decisions/0046-gemma-terrain.md) affect the
worker's choice of subjects and shot type within the same limits.
No label is inferred from another keyword. For example, `coast`
can be proposed without `water`. A keyword reaches offline search
only after approval.
[Combined review](../decisions/0047-gemma-combined.md) uses v3 to choose
the final producer. Only that worker can recheck a selected picture
with v4. At each timestamp, v4 can add water or trail and must
confirm a v3 landscape. A first-person cycling view with a visible
bicycle in v3 suppresses landscape even if both prompts agree. Each
suggestion records which prompt supplied each moment. The worker
completes both passes before publishing the clip.
[MLX setup and shutdown](../decisions/0044-mlx-worker-lifecycle.md) keeps
one validated inventory per installation. Each worker retains up to
two rendered prompts and a grammar template for the latest schema.
Auto mode can request a larger Metal
submission threshold within the [memory budget](../guide/local-tags.md#control-the-cost).
Each picture starts with fresh decoding state.
A transient macOS permission error on the exit check triggers a
bounded recheck. The next worker still requires a reaped leader and
confirmed process group disappearance.
Browser review reads proposals from `review.sqlite`. Only approved
labels enter the keyword index or exports. Cleanup scoring never consumes
machine or manual tags. For a private trial, the CLI reports completed
clip IDs and new proposal IDs after each transaction. The
[trial scorer](../decisions/0030-tag-trials.md) checks those IDs against
the two keyword exports and review evidence without opening footage.

The library intersects search results with pending clip IDs on request.
The temporary filter returns label and proposal IDs for one page. A
five-minute, single-use preview binds each selected proposal to its
clip revision, evidence and decision. The server checks the files again
and compares the current rows with the preview before applying one batch.
An incomplete dismissal group cannot be undone in part from the browser.
The trial scorer requires the resolved keywords in the assisted export
and can score a separate manual baseline without any model report.
The [guided comparison](../guide/local-tags.md#guided-browser-trial) uses
[`tools/observe_tags.py`](../../tools/observe_tags.py) to open fresh
library sessions on the same numbered copies. Playwright adds trial
controls only to those windows. The reference belongs to a separate
session and stays outside the reviewer UI. The tool checks revisions,
scores both exports and verifies each keyword through offline search.
Trial controls can [correct one saved keyword](../decisions/0052-tag-corrections.md)
on the open clip. The library preview and single-use ticket still apply.
A reviewed suggestion that supplied the word changes in the same transaction.

[Keyword attribution](../decisions/0031-keyword-sources.md) replays a
selected clip's local revisions for `find --origins` and the browser
library. Ordinary search and tag exports do not replay history.

On rescan, [recorded edit filtering](../decisions/0032-generated-edits.md)
reads the matching volume's local journal. It reuses file statistics
already collected by the scanner. Restore and purge perform their own
content verification.

## Change history

Read the [architecture decision records](../decisions/README.md) for alternatives,
consequences and the tests that validate these boundaries.

## Measurement boundary

[Private accuracy checks](../results/accuracy.md) use `tools/evaluate_accuracy.py`
to bind a local worksheet to file versions, execute the existing read-only
commands in temporary catalogs and compare unordered pairs and sampled
quality conditions. Labels never enter the operational review database.
[ADR 0035](../decisions/0035-aligned-comparison.md) separates the aligned
sampling cache from default keyframes and opt-in tagging images.
Both modes compare edge changes on the same 16 × 16 fingerprint grid.
[ADR 0017](../decisions/0017-storage-review.md) keeps weak resemblances
out of the storage queue. The comparison version invalidates old batch
reports independently of the sample cache. No extra media index is needed.

[ADR 0038](../decisions/0038-edit-windows.md) adds an opt-in comparison
pass. It pins each recording to the same source used for alignment.
The existing signatures table holds compact measurements for up to eight
seconds per candidate. Raw grids stay in memory. An incomplete decode
cannot give the pair a clean result. The extra pass is limited to CLI,
batch and private evaluation. It never approves a cleanup operation.

[ADR 0039](../decisions/0039-adaptive-sampling.md) adds full-timeline
screening to those three entry points. Each participating clip supplies
one slice at a time to every compatible pair. Grids and signatures
expire with the slice. The catalog stores only the latest bounded set
of adaptive reports and a membership key per participating clip.
Invalidation of one member prevents reuse of the set. Aligned samples
use their existing cache. The fixed-window mode remains available.

[ADR 0040](../decisions/0040-native-visual.md) keeps matching and signature
encoding interchangeable between Python and Rust. Python retains the
duration window, source checks, comparison policy, evidence and storage.
FFmpeg continues to decode and resize frames through checked descriptors.

[ADR 0041](../decisions/0041-videotoolbox.md) lets a macOS process request
VideoToolbox for adaptive slices. The captured decoder request travels
with the adaptive report and separates its cache and batch checkpoint
from software-only evidence. The preview and master selection rules
remain shared.

`tools/benchmark_readonly.py` restricts private input to the scan, exact
comparison, visual analysis, ranking and in-memory frame readers. It checks
source stamps between passes and emits aggregate counters. The snapshot uses
the scanner's list of excluded folders. The exact comparison has its own read
and time limits, and an unfinished one reports unknown duplicates
([ADR 0051](../decisions/0051-trial-coverage.md)). An opt-in worker
samples only the current temporary profile. It reads directory entries and
file sizes without following links. The main thread checks sampler errors
before publishing the counters. The first in-memory preview takes the
[shared media slot](../decisions/0026-shared-worker.md).

For a requested whole-disk measurement, [device_reads.py](../../tools/device_reads.py)
checks the root and disk identity and measures changes in the OS counter
around each stage. Only aggregate deltas leave the benchmark. These
observations have no effect on read budgets, cache validity, review or
cleanup. A [scan-only run](testing.md#whole-disk-read-measurements)
omits comparison, visual analysis, ranking and preview. The separate
`tools/benchmark_walkthrough.py` creates its own fixtures before exercising
decisions, offline lookup and checked playback. See [measurements](../results/walkthrough.md).

[Creator comparison](creator-trial.md) uses `tools/evaluate_review.py`
outside the application. Private single-volume exact reports use
`library.clip_id` for each verified member. The scorer can compare group
membership and byte lengths to the worksheet before review, then match
the same member IDs to the decision exports. It checks both workloads,
including the [eligible copies in each group](../decisions/0053-review-comparisons.md),
before reporting a time difference. It reads no catalog, drive, plan
or journal. Only aggregate observations leave the scorer.

The optional [media check](creator-trial.md#check-the-media) runs
`tools/prepare_review.py` separately before timing. It reads one
trusted local catalog in a read-only transaction, uses the shared
media slot and a single budget for both roots, and writes a new private
report. The scorer can then check every clip version, stream profile,
duration and cross-set byte match without reopening the recordings.
No new tables, media indexes, model requests or write permissions
are needed.

The [timed player](creator-trial.md#use-the-timed-player) combines these
checks in one private process. It starts each pass with its own snapshot
of the same fresh catalog. The browser sees short-lived playback URLs
and the current set. Labels and the exact preflight remain in Python.
Choices use the decision export structure in memory. They never enter
the library, cleanup journal or approval flow. See [ADR 0037](../decisions/0037-timed-review.md).

## Selected pair inspection

`overlap.py` reads ordered pairs from the same fingerprint store as
`redundancy.py`. It uses original recordings for bounded edge refinement
and optional two-second sound checks. It returns evidence and gaps
directly to the caller. See [ADR 0019](../decisions/0019-pair-overlap.md).

## Whole-clip browser review

`inspection.py` joins the ranked queue to current clip revisions and
serves checked byte comparisons. `library_web.py` runs decisions under
the shared worker lock. `static/inspect.js` handles full timelines for
the library and ranked queue. `web.py` cancels preview work on disconnect.
The cleanup, recovery and purge controllers remain independent.
For multi-track sources the session binds the track count to the
playback token. `web.py` checks the ordinal and selects audio from
the master. The preview cache key includes that choice. See
[ADR 0020](../decisions/0020-browser-inspection.md) and
[ADR 0027](../decisions/0027-original-soundtracks.md).

## Browser batch execution

`web_plans.py` offers reviewed selections by opaque IDs and retains one
expiring plan per write-enabled server. `plans.py` revalidates the
selection and journals each operation, with progress and a pause check
between recordings. `static/basket.js` never submits filesystem paths.
See [ADR 0021](../decisions/0021-browser-batches.md).

## Technical flags

`evidence.py` turns cached quality windows into timestamped observations
for `inspect` and the library. Optional short audio checks use original
samples in memory. `priority.py` filters dismissed technical concerns
from the storage queue. See [ADR 0022](../decisions/0022-technical-flags.md).

## Offline visual recall

`references.py` saves an explicitly requested JPEG in the capped
`previews` directory. `library_web.py` serves it from the cache by
versioned clip ID. The CLI can include its private path in Find results.
The catalog and storage monitor share the [managed preview rules](../decisions/0029-preview-eviction.md).
Viewing an image refreshes the access time on the open local descriptor.
The shared library query sets a playback offset from matching range
text, matched tags and start time. It reads no media for this step.
A spelling merge uses the existing revision store. Ambiguous reconnects
use the content-verified tag importer. See
[ADR 0023](../decisions/0023-offline-reference.md).
