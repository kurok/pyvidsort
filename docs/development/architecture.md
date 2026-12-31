# How pyvidsort works

This page is for contributors. It explains how the parts fit together, which
module does what, and which rules a change must not break. For user help, start
with the [documentation index](../README.md). For terms such as LRF, keeper or
quarantine, see the [glossary](../guide/glossary.md).

On this page:

- [The idea in short](#the-idea-in-short)
- [Data flow](#data-flow)
- [One command, step by step](#one-command-step-by-step)
- [Module map](#module-map)
- [Where state lives](#where-state-lives)
- [State and failure boundaries](#state-and-failure-boundaries)
- [Measurement boundary](#measurement-boundary)

## The idea in short

pyvidsort is a Python command line program with an optional local web page. It
uses no remote service.

1. `scan` walks a folder on a drive and records what it finds in a local
   catalog. It does not change the drive.
2. Analysis commands read recordings, or their small LRF previews, and save
   measurements in the catalog. They return evidence, not decisions.
3. You review the evidence in the terminal or in the browser. Decisions go to a
   separate database.
4. Cleanup is a separate step with its own confirmation. It moves originals into
   a quarantine folder on the same volume. Permanent removal is one more
   separate step.

Three rules shape most of the code:

- **Evidence never authorizes a change.** No score, match, tag or rejection can
  move or remove a file.
- **Every read checks the file.** A recording that changed since the scan stops
  the operation.
- **All state is local.** Core analysis needs no network, account or upload.

## Data flow

Scan, analysis and review only read the drive:

```mermaid
flowchart LR
  D[Source folder] --> S[Scan and optional metadata probe]
  S --> C[(catalog.sqlite)]
  D --> F[Checked original or LRF]
  F --> E[Exact byte comparison]
  F --> V[Visual matches]
  F --> Q[Quality windows and timeline]
  F --> T[Repeated sequences and holds]
  C --> E
  V <--> C
  Q <--> C
  T <--> C
  T --> A[Optional sound check of holds]
  F --> A
  Q --> P[Segment ranking]
  T --> P
  A --> P
  P --> W[Browser review session]
  F --> W
  W <--> J[(review.sqlite)]
  E --> R[Terminal or JSON report]
  V --> R
  Q --> R
  T --> R
  P --> R
```

Cleanup, recovery and permanent removal use the saved decisions:

```mermaid
flowchart LR
  J[(review.sqlite)] --> L[Cleanup plan]
  L --> G[Typed confirmation]
  G --> X[Check again and stage the edit]
  X --> Y[(cleanup.sqlite journal)]
  Y --> Z[Move into quarantine]
  Z --> U[Undo or restore]
  U --> Y
  Y --> N[Select quarantined entries]
  N --> K[Check holds and surviving copies]
  K --> O[Second confirmation]
  O --> M[Remove and journal each file]
  M --> Y
```

These operations write outside the work directory:

| Operation | What it writes | Where |
| --- | --- | --- |
| `quarantine`, or cleanup in a browser started with `--allow-cleanup` | Moves originals, writes `recovery.json`, and adds the edited copy for a trim | The source volume |
| `restore`, `web --restore-only` and Undo | Moves originals back | The source volume |
| `purge`, or a browser started with `--allow-purge` | Removes selected quarantined files | The source volume |
| `tags export --adjacent` | One new sidecar next to one recording | The source volume |
| `archive`, `organize` and `tags embed` | New copies | The destination you name |
| Reports, plans and exports | New files, never replacing one | The path you name |

## One command, step by step

[cli.py](../../pyvidsort/cli.py) runs almost every command in the same order:

1. Parse the arguments and resolve the work directory: `--work-dir`, then
   `PYVIDSORT_HOME`, then `~/.pyvidsort`. Refuse a path or a selection
   [without a value](../guide/commands.md#options-without-a-value).
2. Refuse a scan folder that overlaps the work directory or is a symlink.
3. For work that reads recordings, take the media slot. One account runs one
   media job at a time, even with several catalogs, see
   [ADR 0026](../decisions/0026-shared-worker.md).
4. Take `worker.lock` in the work directory without waiting. A second command on
   the same catalog stops with a message.
5. Open the catalog. For work that reads recordings, create a `Budget` from the
   limits for bytes, time, free space and duty.
6. Call the module for the command. It returns a dictionary.
7. Print a readable report, or JSON with `--json` or `--redact`. `web` starts its
   local server instead.

| Exit status | Meaning |
| --- | --- |
| 0 | Complete |
| 1 | Finished in part, with errors, warnings or conflicts in the report |
| 2 | Stopped with an error |
| 130 | Interrupted with Ctrl-C |

`batch` calls the same entry point once for each stage. `organize` is older and
simpler: it takes the media slot and copies files without a catalog. The
workspace, library, recovery and purge pages take the media slot for each
operation and release it while idle.

## Module map

### Entry points and shared services

| Component | Responsibility |
| --- | --- |
| [cli.py](../../pyvidsort/cli.py) | Parse commands, isolate the work directory, lock writers, format reports and exit status. |
| [resources.py](../../pyvidsort/resources.py) | Coordinate [one media worker across catalogs](../decisions/0026-shared-worker.md), apply cooperative limits and collect CPU and memory counters including children. |
| [media.py](../../pyvidsort/media.py) | Check file identity and open regular files without following links. Probe selected metadata through inherited descriptors. Report local capabilities for `doctor`. |
| [batch.py](../../pyvidsort/batch.py) | Validate read-only jobs and checkpoint per-stage reports and input signatures privately. |

### Inventory

| Component | Responsibility |
| --- | --- |
| [scan.py](../../pyvidsort/scan.py) | Walk a volume, recognize companions, card folders and protections, and probe only stale metadata. |
| [incomplete.py](../../pyvidsort/incomplete.py) | Save why a scan did not finish and with which options, and say why a volume cannot be used. |
| [failures.py](../../pyvidsort/failures.py) | Remember which clips a scan could not read, [until a light or deep scan reads them](../decisions/0060-unreadable-clips.md). |
| [catalog.py](../../pyvidsort/catalog.py) | Own the catalog schema, scan generations, volume identity, path matching and the size limit of the preview folder. Split file names into stem and extension, and decide which recordings a neighboring file can belong to. Scan, archive, quarantine and purge share these rules. Invalidate measurements and batch reuse on a forced refresh. |

### Comparison

| Component | Responsibility |
| --- | --- |
| [duplicates.py](../../pyvidsort/duplicates.py) | Narrow equal-length files by fingerprints and verify whole-file equality. For [named keeper reports](../decisions/0028-named-keepers.md), count only copies on the target root. |
| [visual.py](../../pyvidsort/visual.py) | Select and validate previews, collect cached observations for both matchers and compare whole clips. |
| [edits.py](../../pyvidsort/edits.py) and [edit_windows.py](../../pyvidsort/edit_windows.py) | Check short intervals in aligned candidates, validate the decoded timeline and report potential changes for playback. |
| [adaptive.py](../../pyvidsort/adaptive.py) and [adaptive_cache.py](../../pyvidsort/adaptive_cache.py) | Share candidate decodes across pairs, refine suspected differences and cache a bounded set of reports for one selection per volume. |
| [overlap.py](../../pyvidsort/overlap.py) | Show which passages two chosen recordings share, for `compare`. |
| [native.py](../../pyvidsort/native.py) and the [Rust extension](../../native/src/lib.rs) | Optionally compare bounded visual fingerprints and pack edit signatures in memory. The extension receives no paths or file handles. |

### Quality and ranking

| Component | Responsibility |
| --- | --- |
| [quality.py](../../pyvidsort/quality.py) | Measure luminance, edges and motion using optional NumPy. Score short windows and coordinate per-clip work. |
| [segments.py](../../pyvidsort/segments.py) | Read keyframes across the timeline, merge evidence and estimate bytes for review. |
| [redundancy.py](../../pyvidsort/redundancy.py) | Reuse the segment decoder, align sparse visual fingerprints by time offset and report non-overlapping evidence and separate estimates for long holds. |
| [audio.py](../../pyvidsort/audio.py) | Decode bounded original audio spans, measure levels and spectral cues, run local voice detection and narrow the low-change estimate. |
| [ranking.py](../../pyvidsort/ranking.py) | Select disjoint review targets, combine quality, repetition, sound and size, explain the score and separate estimates by action. |
| [priority.py](../../pyvidsort/priority.py) | Build a storage review with separate exact, visual and technical evidence and consistent JSON and CSV ordering. |
| [evidence.py](../../pyvidsort/evidence.py) | Turn cached quality windows into timestamped flags for `inspect` and the library, and remember dismissals. |

### Review, library and search

| Component | Responsibility |
| --- | --- |
| [review.py](../../pyvidsort/review.py) | Freeze ranked targets, check volume and file identity, store local mark revisions and resolve saved interval protections across queues. |
| [inspection.py](../../pyvidsort/inspection.py) | Join the ranked queue to whole-clip choices and verify a selected pair byte by byte. |
| [library.py](../../pyvidsort/library.py) | Store creator metadata, normalized keywords and bulk revisions. Enforce whole-clip holds and verify exact survivors before rejection. |
| [undo_trial.py](../../pyvidsort/undo_trial.py) | Try the steps of a refused undo on a copy of the labels, and name the first step and its effect on other clips. |
| [versions.py](../../pyvidsort/versions.py) | Move labels and holds to the new clip ID of the same recording after a scan. List labels that stayed with an earlier version. |
| [label_file.py](../../pyvidsort/label_file.py) | Notice that `review.sqlite` is missing, empty or another file, refuse then, and record that a person accepts the loss. |
| [holds.py](../../pyvidsort/holds.py) | Explain which earlier version holds a path, and end or restore the holds of one such version. |
| [marks.py](../../pyvidsort/marks.py) | List the marks of the segment review, name those behind a refusal or after a scan, and end or restore a single one. |
| [library_cli.py](../../pyvidsort/library_cli.py) and [library_web.py](../../pyvidsort/library_web.py) | Handle terminal decisions, metadata previews, dynamic collections and offline queries. |
| [searches.py](../../pyvidsort/searches.py) | Save, list, replace, rename and delete the filters of a collection, and refuse damaged ones. |
| [options.py](../../pyvidsort/options.py) | Hold the help texts that several commands share. Refuse an option that selects or protects clips, or a folder or file, without a value, before a command reads or writes a clip. |
| [needs.py](../../pyvidsort/needs.py) | Say which program, extra or model program is missing, what needs it and which step installs it. It installs nothing itself. |
| [commands.py](../../pyvidsort/commands.py) | Write every command that a person can copy to `sh` or `zsh`, with the work folder if the person gave it. Mark the lines of a message for a page. |
| [previews.py](../../pyvidsort/previews.py) | Read checked JPEGs, bind optional sample checksums to visual results and share preview space with explicit references. |
| [references.py](../../pyvidsort/references.py) | Save one requested JPEG for a clip version, for offline recall. |

### Browser

| Component | Responsibility |
| --- | --- |
| [web.py](../../pyvidsort/web.py) | Serve private loopback sessions, checked media ranges and temporary previews. |
| [workspace.py](../../pyvidsort/workspace.py) | Run the drive workspace: scan and rank jobs in a background thread, counts and links to the other views. |
| [web_plans.py](../../pyvidsort/web_plans.py) | Count what waits for cleanup, and hold one expiring, single-use approval for a reviewed browser batch. |
| [static/](../../pyvidsort/static/) | Render the pages below. There is no build step and no external script. |

| Page | Files | Opened by |
| --- | --- | --- |
| Segment review and cleanup | `index.html`, `style.css`, `app.js` (queue, players, marks), `basket.js` (batches) | `web`, `web --allow-cleanup`, `web --restore-only` |
| Quarantine purge | `index.html` with `purge.js` | `web --allow-purge` |
| Library and storage review | `library.html`, `library.css`, `library.js`, `storage.js`, `storage.css` | `web --library`, `/library` and `/storage` in the workspace |
| Drive workspace | `workspace.html`, `workspace.css`, `workspace.js` | `web --workspace` |
| Shared parts | `text.js` (file sizes, counts, names of decisions, control characters in names) | All pages |
| Shared parts | `inspect.js` and `inspect.css` (full timelines, two recordings, verified copies), `workspace-nav.js` (link back to the workspace) | Review and library pages |

### Cleanup and recovery

| Component | Responsibility |
| --- | --- |
| [cleanup.py](../../pyvidsort/cleanup.py) | Read the latest marks, merge cuts, protect retained ranges, compute estimates and bind confirmations to a snapshot. |
| [plans.py](../../pyvidsort/plans.py) | Rebuild frozen selections, verify exact keeper identity and digest, bind a single approval and restore selected journal entries at a checked root. |
| [survivors.py](../../pyvidsort/survivors.py) | Read outstanding dependencies from the recovery journal, resolve current exact keepers and reuse checked file digests within one planning pass. |
| [quarantine.py](../../pyvidsort/quarantine.py) | Encode from checked originals, journal linked operations, move exclusively and reconcile interrupted restores and alternate names. |
| [mounts.py](../../pyvidsort/mounts.py) | Tell from the list of mounts which folders are on other drives, and read those in another process with a time limit. |
| [purge.py](../../pyvidsort/purge.py) | Resolve selected journal IDs, verify live survivor bytes and current holds, issue single-use confirmations and measure reclaimed space. |
| [retire.py](../../pyvidsort/retire.py) | Show a damaged journal entry, let a person end it and refuse older decisions after that. See [ADR 0057](../decisions/0057-retire-damaged-entry.md). |
| [retire_volume.py](../../pyvidsort/retire_volume.py) | Take a volume whose drive is gone out of the catalog, and tell the cleanup checks which files its holds still protect. See [ADR 0061](../decisions/0061-retire-a-volume.md). |

### Copies and exchange

| Component | Responsibility |
| --- | --- |
| [archive.py](../../pyvidsort/archive.py) | Preview keeper copies, validate destinations and companions, resume checked prefixes, verify and publish archived bytes. |
| [exchange.py](../../pyvidsort/exchange.py) | Validate metadata interchange, merge attributed labels and export selects without transferring cleanup permissions. |
| [embed.py](../../pyvidsort/embed.py) | Stage derivative copies, verify tags in two readers and compare encoded packets before publication. |
| [organize.py](../../pyvidsort/organize.py) | Preview or explicitly copy by date or format without overwriting. Recognize the helper files of macOS, also for scans. The launcher `pyvidsort.py` in the repository root keeps the original two-path command. |
| [flush.py](../../pyvidsort/flush.py) | Ask a drive to store copies and moves, and say if it confirmed this. |

### Optional local models

| Component | Responsibility |
| --- | --- |
| [suggestions.py](../../pyvidsort/suggestions.py) | Decode bounded pictures for eligible Keep clips and review proposals independently of approved labels. |
| [local_model.py](../../pyvidsort/local_model.py) | Manage a private, short-lived loopback Ollama process, verify capability, constrain responses and stop the group at the time or memory limit. |
| [mlx_runtime.py](../../pyvidsort/mlx_runtime.py) and [mlx_worker.py](../../pyvidsort/mlx_worker.py) | Validate local Gemma 4 files and send single JPEGs over private pipes to an offline Apple silicon worker. See [ADR 0036](../decisions/0036-offline-mlx.md). |
| [routing.py](../../pyvidsort/routing.py) | Check for conflicting labels and [gaps in stable descriptions](../decisions/0043-gemma-coverage.md). Bind the policy to both installed models and the [matching prompt](../decisions/0045-gemma-evidence.md). |
| [model_memory.py](../../pyvidsort/model_memory.py) | Sample resident bytes for the private server group on macOS and Linux. See [ADR 0034](../decisions/0034-runtime-memory.md). |

The scripts for trials and measurements are not part of the package. The [tools
index](../../tools/README.md) describes each one.

## Where state lives

All files below are in the work directory. The only state on the source drive is
the `.pyvidsort-quarantine` folder.

| File | Contents | If it is lost |
| --- | --- | --- |
| `catalog.sqlite` | Roots, clips, cached measurements and clips that no scan could read (`roots`, `clips`, `signatures`, `failures`), schema 3, and the reason of an unfinished scan (`incomplete`) | A new scan rebuilds it for each connected drive. Search no longer knows the drives that are offline. |
| `review.sqlite` | Segment marks, choices, keywords, ranges, collections, suggestions and their history | Your decisions and tags are gone. Everything that must know them refuses until a backup is back or a person accepts the loss. |
| `label-record.sqlite` | The ID of the `review.sqlite` in use, if it has labels, and each accepted loss | The next command that reads the labels makes it again. If both files are lost, only a plan or a quarantine shows that there were labels. |
| `cleanup.sqlite` | The recovery journal for quarantine, restore and purge | Undo, restore and purge no longer work for existing entries. |
| `plans.sqlite` | Digests of frozen plans | Saved plan files stop working. |
| `batches.sqlite` | Checkpoints of batch jobs | Jobs start from the first stage. |
| `archive.sqlite`, `archive-*.jsonl` | Archive transfers and their manifests | Unfinished copies cannot resume. |
| `previews/` | Managed JPEGs. The limit, 128 MiB by default, applies to samples. Saved frames can exceed it | Pictures are created again when needed. Save reference frames again. |
| `worker.lock`, `batch.lock` | Locks for one catalog | Created again. Do not remove them while a job runs. |
| `pause` | Created by you to pause budgeted work | Work continues. |

The shared media slot is a lock file outside the work directory:
`/tmp/.pyvidsort-worker-<user id>`.

Signatures are keyed by volume, path and mode. Each analysis has its own mode,
for example `segments:`, `redundancy:`, `audio:holds` or `adaptive:1`. One mode
can therefore change without clearing the others.

## State and failure boundaries

These are the rules a change must keep. Each part links to the decision record
with the alternatives.

### Roots and scans

A root is one named folder, device and directory inode. Starting a scan marks
the root incomplete.

The scanner checks each opened directory descriptor against the device and inode
recorded for the root or observed in its parent. It keeps only pending
directories in memory. A mismatch or an unvisited selection leaves the root
incomplete, even if the mount returns before the final path check. Unvisited
rows remain in the catalog.

When a master file's stamp changes at an existing path, the scanner stages the
new row and any probe result in a connection-local SQLite temporary table. The
final transaction publishes those rows, prunes absent paths and marks the root
complete together. New and unchanged entries keep their normal checkpoints. See
[ADR 0001](../decisions/0001-local-catalog.md).

Search treats an incomplete volume as offline until a complete rescan.
Comparisons require a complete traversal, which can still include individual
protected probe failures.

A volume with pending cleanup operations cannot be rebound to another folder by
a scan.

### Schema changes

Schema 3 adds a per-root refresh counter to the roots, clips and per-mode
signatures of schema 2. [ADR 0024](../decisions/0024-catalog-refresh.md) defines
migration, checkpoint reuse and the handling of coarse master and preview
clocks.

An explicit refresh invalidates probes and signatures before traversal,
including when a scan stops early. The migration from schema 1 clears old
metadata so that attached pictures can be told apart from playable tracks.

Back up the local catalog with all jobs stopped before a schema upgrade.
Preserve matching media and journals when rolling back. The program rejects
unknown schema versions.

### Reading media

The media tools run locally and use FFmpeg's `fd` protocol. The program opens
the file, checks it and hands over the open descriptor, so a tool never opens a
path by itself. A source that changes during a read invalidates that operation.

Input identity (device, inode, size, times and link count) is an optimization
for analysis. Cleanup, restore and purge verify the content.

### Analysis passes

**Whole clips.** [ADR 0002](../decisions/0002-comparison.md) defines exact
matches and the choice between a preview and the original. If an LRF cannot be
used, for example because its duration differs, the analysis reads the original.

**Repetition.** The `redundancy` pass stores versioned signatures separately
from quality and whole-clip comparisons. Its candidate buckets exist only during
a run. Matching, uncovered intervals and estimated bytes are recomputed from the
selected files. [ADR 0005](../decisions/0005-redundancy.md) describes the limits
on memory, temporal accuracy and sound evidence.

**Sound.** The optional [audio pass](../decisions/0006-audio.md) receives the
selected holds and opens the matching originals again. It uses an installed
voice detector and saves per-region evidence in `audio:holds`. Raw audio,
spectra and transcripts stay out of SQLite. Protected, missing and unknown
evidence never increases the estimate. Other analyses can run without the audio
package.

**Ranking.** The [ranking pass](../decisions/0007-ranking.md) asks for the
existing `redundancy` and `segments` features together. A cache miss decodes the
selected stream once and feeds both measurements. Sound evidence reuses
`audio:holds` for the same hold set. Additional intervals use `audio:rank`, so
they cannot displace that cache. The ranking and eligibility rules run every
time. Ranking itself saves neither scores nor decisions.

**Two chosen recordings.** `overlap.py` reads ordered pairs from the same
fingerprint store as `redundancy.py`. It uses original recordings for bounded
edge refinement and optional two-second sound checks. It returns evidence and
gaps directly to the caller. See [ADR 0019](../decisions/0019-pair-overlap.md).

**Technical flags.** `evidence.py` turns cached quality windows into timestamped
observations for `inspect` and the library. Optional short audio checks use
original samples in memory. `priority.py` filters dismissed technical concerns
from the storage queue. See [ADR 0022](../decisions/0022-technical-flags.md).

**Storage goal.** The [storage review](../decisions/0017-storage-review.md)
shares one read budget across exact, visual and technical jobs. A checked sample
cache serves both coverage reports and pair matching. Only the exact column
reduces the requested gap. No score or suggestion can create an approval.
While ranking the displayed rows, the queue records the first subtotal
that reaches a positive goal. The [coverage summary](../decisions/0017-storage-review.md#locate-the-first-row-that-covers-the-goal)
travels with the report. Browser navigation uses that rank without
starting another comparison.

### Aligned, edit and adaptive comparison

[ADR 0035](../decisions/0035-aligned-comparison.md) separates the aligned
sampling cache from default keyframes and opt-in tagging images. Both modes
compare edge changes on the same 16 × 16 fingerprint grid. [ADR
0017](../decisions/0017-storage-review.md) keeps weak resemblances out of the
storage queue. The comparison version invalidates old batch reports
independently of the sample cache. No extra media index is needed.

[ADR 0038](../decisions/0038-edit-windows.md) adds an opt-in check for short
edits. It pins each recording to the same source used for alignment. The
existing signatures table holds compact measurements for up to eight seconds per
candidate. Raw grids stay in memory. An incomplete decode cannot give the pair a
clean result. The extra pass is limited to CLI, batch and private evaluation. It
never approves a cleanup operation.

[ADR 0039](../decisions/0039-adaptive-sampling.md) adds full-timeline screening
to those three entry points. Each participating clip supplies one slice at a
time to every compatible pair. Grids and signatures expire with the slice. The
catalog stores only the latest bounded set of adaptive reports and a membership
key per participating clip. Invalidation of one member prevents reuse of the
set. Aligned samples use their existing cache. The fixed-window mode remains
available.

[ADR 0040](../decisions/0040-native-visual.md) keeps matching and signature
encoding interchangeable between Python and Rust. Python retains the duration
window, source checks, comparison policy, evidence and storage. FFmpeg continues
to decode and resize frames through checked descriptors. Set
`PYVIDSORT_NATIVE=0` to use Python only.

[ADR 0041](../decisions/0041-videotoolbox.md) lets a macOS process request
VideoToolbox for adaptive slices with `PYVIDSORT_VIDEOTOOLBOX=1`. The captured
decoder request travels with the adaptive report and separates its cache and
batch checkpoint from software-only evidence. The preview and master selection
rules remain shared.

### Browser sessions

The [review session](../decisions/0008-web-review.md) snapshots the ranked queue
under the catalog lock and releases it before serving the browser. It rechecks
root identity, generation and file stamps on demand. Mark requests briefly
acquire the lock again. Stale revisions and sessions are rejected. Revision
history lives in `review.sqlite`.

The server listens on `127.0.0.1` only. A random token in the link, checks of
the host and origin, and an eight-hour limit protect the session. The default
session rejects cleanup writes.

Only the selected players request media ranges. Visible queue rows request small
posters. The browser uses the audio in the selected source for direct playback.
Compatibility playback renders chunks of up to 12 seconds that combine the
selected picture with original audio. `web.py` cancels preview work on
disconnect.

`inspection.py` joins the ranked queue to current clip revisions and serves
checked byte comparisons. `library_web.py` runs decisions under the shared
worker lock. For sources with several soundtracks, the session binds the track
count to the playback token. `web.py` checks the track number and selects audio
from the master. The preview cache key includes that choice. See [ADR
0020](../decisions/0020-browser-inspection.md) and [ADR
0027](../decisions/0027-original-soundtracks.md).

The [drive workspace](../decisions/0050-drive-workspace.md) takes its scan
folder and archive destination from the launch command only. A page cannot
change them. Purge stays out of the workspace.

### Cleanup plans and quarantine

The [cleanup workflow](../decisions/0009-reversible-cleanup.md) uses the same
planner for the CLI and the browser. The planner reads current marks and checks
media and reference identity. For each preview, `CleanupGuards` looks up
overlapping registered roots and saved Keep and reference intervals. These
checks can block a cut. Only the displayed selection can supply cuts to a
single-recording approval. Apply and purge load the protections again under the
worker lock.

A write-enabled browser keeps single-use approvals in memory and holds the
catalog worker lock through each operation. The work directory owns the
authoritative recovery log in `cleanup.sqlite`. The copy in `recovery.json` on
the drive is for people. The scan excludes `.pyvidsort-quarantine`.

Only the edited copy is encoded. Original bytes are preserved through
same-volume moves. Restore can run independently of analysis or an up-to-date
ranking.

[Frozen terminal plans](../decisions/0016-frozen-plans.md) bind a digest to the
exact local plan document in `plans.sqlite`. Saved segment evidence in
`review.sqlite` allows revalidation without fresh ranking. Both the interactive
CLI and an explicitly approved batch use the same quarantine journal and
non-overwriting moves. A plan cannot grant purge authority.

After the local journal commits an intent,
[quarantine](../decisions/0009-reversible-cleanup.md#after-the-journal-commit)
reopens the recording and recovery folders and compares their identities with
the pinned descriptors. Apply also rechecks the decision snapshot, dependencies
and free-space reserve. Restore can reconcile an original that never moved.
Purge checks the archive again before staging, then uses the existing survivor
and hold checks before unlinking.

[Survivor checks](../decisions/0016-frozen-plans.md#survivors-across-operations)
span separate cleanup sessions in the same catalog. The verifier reconstructs
active dependencies from local recovery records. It can reject a pinned path
without reading its payload. For an original of a matching size, the single-file
planner checks the full digest and, if needed, looks for an eligible independent
live original. The CLI charges these reads to its current budget. Proofs expire
with the planning pass.

[Paired recovery](../decisions/0025-paired-recovery.md) adds an opt-in master
and LRF comparison to the same frozen planner. The journal commits both prepared
rows before the first move. Each member has a separate history and a separate
purge decision. Restore can resolve one conflict under a generated sibling name.
The CLI can check a temporary path for the same root without changing the
original journal or catalog mapping.

[Browser batches](../decisions/0021-browser-batches.md) use `web_plans.py`. It
offers reviewed selections by opaque IDs and keeps one expiring plan per
write-enabled server. `plans.py` revalidates the selection and journals each
operation, with progress and a pause check between recordings.
`static/basket.js` never submits filesystem paths.

[macOS volume checks](../decisions/0011-volume-capabilities.md) query the kernel
through an open directory descriptor. A valid exclusive rename capability is
required for cleanup plans, purge and recovery moves. The check is repeated
during confirmation. A recovery entry already in its final location can be
reconciled without moving a file. Offline approval attempts consume the ticket
even if volume validation fails.

### Storing files on the drive

On macOS, `os.fsync` hands a file to the drive, but the drive can keep it in its own
memory. The name of a new file is not covered either. `F_FULLFSYNC` asks the drive to
store everything that was synced before on the volume. `flush.py` makes this call:

- `organize` syncs every file and folder and then makes one full flush per volume, before
  it prints the counts. A stopped run does this for the clips that it already reported.
- `archive` makes two for each file: before the transfer log names the part file, and
  after the final name, before the manifest and the report say that the file is in place.
- Quarantine, restore and purge make one before each journal state that says where a file
  is. This is also done if the file was found in place, because the run that moved it can
  have been killed before its flush. Two moves that directly follow each other in a
  quarantine share one, because `prepared` allows both places for each file. Purge makes
  one before it removes a file. It covers the files that stay and the hidden name.

The journal is often on another drive, usually the one in the computer. If both drives lose
power, a file must not be in quarantine without a journal entry. So each journal state is
stored on its own drive before the next file step starts. SQLite commits by deleting its
rollback journal, and does not store that step, even with `PRAGMA fullfsync`. A full flush
of the work folder does. `fullfsync` is set too, because without it the drive can reorder
the writes of a commit, and a power loss can then damage the whole database. If a write was
interrupted, the next command undoes it before it reads.

`tests.test_power_loss` checks these rules for `archive` and cleanup. It cuts the power at
every step, with each combination of what the two drives can have stored, and recovers. It
also fails if one of these requests is taken away. A new request, or a new step between two
of them, needs a case there.

Every connection that can write is made by `flush.connect`, which sets `fullfsync` before
SQLite reads the file. What differs is the last change:

| Database | After a power loss | Reason |
| --- | --- | --- |
| `review.sqlite` | It has every change that was reported as saved | Nobody can make the decisions, holds, labels and undos of a person again |
| `cleanup.sqlite` | It has every state that was saved | It is the only record of the files in quarantine |
| `archive.sqlite` | It can lack the last records, except that a part file is verified | Without this record, a file with the final name blocks every later run |
| `label-record.sqlite` | It has the ID before `review.sqlite` has the first label | Without the ID, nobody notices that all labels are gone |
| `catalog.sqlite` | It can lack the last changes | A scan makes them again. But a scan needs the drive, and a damaged catalog stops nearly every command |
| `plans.sqlite`, `batches.sqlite` | They can lack the last change | You can make a plan again, and a job repeats a stage. The flush before the first move of a file also stores that its plan is used |

For `review.sqlite`, the commit itself makes the full flush of the work folder
(`flush.Stored`), so no command can forget it. If the drive reports an error then, SQLite has
already saved the change. The error is `flush.Unstored`, and its text says so. Code that catches
SQLite errors must not report such a change as failed. A scan still reports the labels that it
moved, and adds the error. If the drive or system does not support
the request, nothing says so. A flush also stores all earlier writes in the same folder.
`PRAGMA synchronous=EXTRA` is no replacement on macOS: SQLite then syncs the folder, but the
last change was still missing on a copied image.

The SQLite of Apple, which the Python of the Command Line Tools uses, treats `fullfsync` in
another way. One commit took 1 ms with it, and 14 ms with the original SQLite code in
another Python. This fits `F_BARRIERFSYNC`, which keeps the order of the writes but does not
wait for them. So pyvidsort makes the full flush after the commit itself.

A connection that only reads cannot undo an interrupted write. So each command first opens
`review.sqlite` and `cleanup.sqlite` for writing if SQLite left a rollback journal beside them.
No database uses the WAL mode of SQLite, because a copy of the single file could then lack the
last changes.

If SQLite finds a damaged file, its message does not name it. The command then checks each
database in the work directory and adds the names (`flush.explain`).

`restore` does not open `review.sqlite`, so it also works if that file is damaged. Purge, new
plans, exact comparison and the library must know the holds, so they refuse then.

SQLite makes a missing file again without a word, and an empty file has no holds. So
`label_file.check` runs before each use of the labels: in `library.connect`, `held_paths` and
`labeled`, in `Decisions`, in `versions.used` and in the search for survivors. A new
reader of `review.sqlite` must call it too. The first label of a work directory is saved in
four steps: the file has an ID, `label-record.sqlite` has the same ID, the label follows, and
then the record says that there are labels. The drive stores each step before the next one. See
[decision record 0058](../decisions/0058-lost-labels.md).

If a drive refuses `F_FULLFSYNC`, the copy commands say that they could not confirm the
result. Any other error stops the command. For a lost drive, macOS reports an error only
for `F_FULLFSYNC`, not for `os.fsync`.

Linux has no such call. There, `os.fsync` runs on each file, on its folder and on each new
folder above it. The [manual page](https://man7.org/linux/man-pages/man2/fsync.2.html)
says that this includes the cache of the drive, except on old kernels and some filesystems.
So a file or folder counts as stored if its own `os.fsync` succeeded. `organize` also syncs
the folders above the destination, because an interrupted run can have created them. It
stops at another drive and at the first folder that is read-only for your account. One
refusal is enough
for the message. `EROFS` is not a refusal there, because ext4 reports it only after a
failure of the drive. No drive was disconnected on Linux to test this.

### The journal states

| State | Meaning | Next |
| --- | --- | --- |
| `prepared` | The intent is saved. The original may or may not have moved. | `applied` or `restoring` |
| `applied` | The original is in quarantine. | `restoring` or `purging` |
| `restoring` | A move back has started. | `restored` |
| `restored` | The original is back in place. An edited copy stays in quarantine. | `purging`, only for that edited copy |
| `purging` | A removal has started under a private staging name. | `purged`, `missing`, or back to `applied` when you restore |
| `purged` | The selected file was removed and verified. | Final |
| `missing` | The file was gone after an interruption and you closed the entry. | Final |

Cleanup is experimental, and power loss during an active write is untested. The
[USB field checks](../results/macos-validation.md#recovery-across-a-physical-usb-reconnect)
cover removal of a read-only drive and restoration on a USB-backed APFS image.

### Permanent purge

[Permanent purge](../decisions/0010-permanent-purge.md) uses a separate loopback
session or an interactive terminal. Both use the same verifier. The journal
binds each new quarantine to its review revisions, original identity and any
retained edit. A preview reads the selected files and survivors sequentially.
Only the server or terminal process holds the approval and its exact selection
in memory. No media index is built.

Each removal reacquires current evidence under the worker lock. The journal
moves from `applied` or `restored` through `purging` to `purged`. The
intermediate state records a private staging name, so a fresh process can locate
and verify the file after an interruption.

A missing file after an interrupted unlink requires inspection. `purge
--close-missing` checks the folder, the file ID and the survivor, then records
`missing` after a typed confirmation. It never moves or unlinks a file. Only a
completed operation contributes to the logical total. Free-space deltas are
independent measurements on the volume.

The verifier retains a small set of directory and file stamps for one item at a
time. After checking holds and reading the paired content, it reopens dependent
paths beneath the same volume and compares the live names to the pinned
directories before unlink. A rejected exact copy cannot serve as the survivor,
including for a quick browser quarantine without a frozen keeper. See [the last
checks before
unlink](../decisions/0010-permanent-purge.md#last-checks-before-unlink).

### Library, search and exchange

[Creator metadata](../decisions/0012-creator-library.md) lives in
`review.sqlite` and is independent of segment scoring and cache pruning. The
library can search recorded metadata across disconnected volumes. Only the
selected drive can supply checked media to its browser session. Whole-clip holds
take precedence over pending cleanup and purge.

A clip ID stands for one exact file version. After a complete scan,
[labels move to the new ID](../decisions/0055-labels-and-versions.md) of the same
recording. The table `versions` holds the file stamp and a content sample of each
labeled version.

[Keyword attribution](../decisions/0031-keyword-sources.md) replays a selected
clip's local revisions for `find --origins` and the browser library. Ordinary
search and tag exports do not replay history.

The library and guided trial share [keyword correction](../decisions/0081-library-keyword-correction.md).
The browser previews one clip revision, then submits the existing
single-use ticket. The metadata transaction also updates reviewed
suggestions that supplied the word. The last browser undo restores
both parts together.

[Range label edits](../decisions/0082-range-label-edits.md) address
one saved index on one clip revision. The server takes the timestamps,
origin and hold from the catalog. Only the name, keywords and notes
come from the form. The ordinary library transaction and undo history
record the change independently of whole-clip suggestion decisions.

[Offline visual recall](../decisions/0023-offline-reference.md) uses
`references.py`, which saves an explicitly requested JPEG in the `previews`
directory. A new frame must fit the cap, but only `cache prune` evicts saved
frames, so a lower cap does not shrink them. `unused_frames.py` finds the frames whose
clip changed or left the list, for `catalog stats` and `cache prune --unused-frames`.
`library_web.py` serves a frame from the cache by versioned clip ID. The CLI can
include its private path in Find results. The catalog and storage monitor share the [managed preview
rules](../decisions/0029-preview-eviction.md). Viewing an image refreshes the
access time on the open local descriptor.

The library shows saved-frame availability from the existing search
response. [Pinning](../decisions/0023-offline-reference.md#compare-two-saved-frames-in-the-library)
copies the open canvas and its clip label in the browser. The pin
requires no server request, catalog field or additional JPEG. Only
the current selection participates in reconnect.

The [saved keyword filter](../decisions/0012-creator-library.md#saved-keyword-availability)
checks the current clip and its ranges using the catalog data already
loaded for search. It excludes unknown records from both groups. It
does not read pending suggestions to decide whether a clip is tagged.

[Keyword counts](../decisions/0012-creator-library.md#keyword-counts-in-search-results)
use the records already selected by the query, before pagination.
The CLI and browser share the counting rule. A same-range search
uses the returned range indexes to avoid counting unrelated shots.
The selection step keeps only the top 20 candidates instead of sorting
the entire vocabulary. It adds no persistent index or extra media reads.

The optional [keyword fragment](../decisions/0012-creator-library.md#find-a-keyword-by-part-of-its-name)
limits the vocabulary before the top 20 are selected. Both interfaces
use the same normalized keys. The clip query and saved collections
remain independent of the count request.

The CLI and browser [saved frame filters](../decisions/0023-offline-reference.md#filter-on-local-frame-availability)
check local entries for the matching clip IDs before pagination.
Only an explicit filter needs the full candidate list. Ordinary web
searches still check frame availability on the current page alone.
The temporary filter never enters the saved search format.

[Preview on selection](../decisions/0023-offline-reference.md#preview-on-explicit-selection)
runs only after an explicit offline selection. The browser serializes
individual picture reads and keeps the latest waiting selection.
A selection change invalidates late replies. The guided trial fixes
the option at launch and records it with the aggregate results.

The [saved frame grid](../decisions/0078-saved-frame-grid.md) sends
one `reference-sheet` request per group of up to nine IDs. The library
checks their catalog versions together without probing source files.
It returns local pictures by ID and leaves unavailable entries empty.
While a request is in flight, the browser keeps only the latest group
requested. It discards late results when the group changes or closes.

The [single-range option](../decisions/0079-same-range-search.md)
requires the positive search terms to match one saved range before
pagination. The CLI and browser use the same playback position.
This temporary filter needs no new index or change to collections.

[Range keyword status](../decisions/0079-same-range-search.md#check-keywords-on-each-shot)
uses the saved keyword list on each range. It shares the range matcher
with terminal exports. The clip-level status still checks the combined
vocabulary of the clip and all its ranges.

[Shot duration limits](../decisions/0079-same-range-search.md#filter-by-shot-duration)
use the same range matcher for library searches, reconnect and terminal
exports. Clip duration remains a separate filter. Matching happens
before result counts, pagination and export handles. The filter reads
only the saved endpoints and adds no media reads or storage.

[All matching ranges](../decisions/0079-same-range-search.md#all-matching-ranges)
travel as indexes into the ranges already returned with each clip.
The browser marks the results without repeating the search in JavaScript.
The first hit sets the default seek. Choosing a different start uses
the existing reconnect request and its revision and bounds checks.
The [matching shot view](../decisions/0065-offline-range-choice.md#show-only-matching-shots)
uses these indexes in playback order. Choosing an offline hit sets
the existing reconnect control. The display option never modifies
the search response or the indexes used for export.

The [optional pause](../decisions/0065-offline-range-choice.md#pause-after-playing-a-saved-range)
belongs to the library player. Only a range button sets a stop.
The browser clears it after use or when the selected clip changes.
It uses the existing video element and needs no preview file,
server timer or change to the reconnect request.

The shared library query sets a playback offset from matching range text,
matched tags and start time. It reads no media for this step. A spelling merge
uses the existing revision store. Ambiguous reconnects use the content-verified
tag importer.

[Batch jobs and metadata exchange](../decisions/0013-batches-and-exchange.md)
share the scanner, resource controls and library services. Job checkpoints live
in `batches.sqlite`. A job can read catalog labels. Only a separate explicit
import can apply metadata.

For a [filtered selects export](../decisions/0013-batches-and-exchange.md#export-matching-ranges),
the terminal reuses the range search predicate. The browser submits
indexes from displayed results with each clip revision. The server
validates the selection before passing saved ranges to the existing
CSV writer. Neither path modifies the catalog labels or source media.

[Keeper archives](../decisions/0014-verified-archives.md) share the library's
identity and review checks. The transfer journal and manifests remain separate
from the quarantine journal. Archive verification never approves a source
operation.

[Keyword embedding](../decisions/0015-copy-only-keywords.md) reads approved
labels and a pinned recording. Independent readers inspect the temporary copy
before publication. It enters the catalog only after a separate scan.

On rescan, [recorded edit filtering](../decisions/0032-generated-edits.md) reads
the matching volume's local journal. It reuses file statistics already collected
by the scanner. Restore and purge perform their own content verification.

### Local model suggestions

[Local model suggestions](../decisions/0018-local-proposals.md) are optional.
[Shared samples](../decisions/0033-shared-samples.md) let an opt-in visual pass
supply the JPEG without a second video decode. The batch stage only prepares
pictures. Only an explicit CLI tagging job can send pictures to a private
loopback Ollama server or an isolated MLX worker. Both backends use the same
JSON schema during generation. The client validates each response before
recording any suggestions for the clip. Each worker has a dedicated process
group. Its deadline and shutdown logic cover runners even if the server exits
first.

[Selective Gemma review](../decisions/0042-gemma-routing.md) shares a single job
deadline across two sequential workers. After E4B exits, 31B can recheck the
same pictures on flagged clips. The final worker for each clip supplies all its
pending labels. A failed handoff preserves the previous proposals on that clip.

[Prompt selection](../decisions/0045-gemma-evidence.md) happens before checking
for reusable results. The scorer checks the policy, prompt and paired model
identity against the reported producer and source moments.

[Terrain instructions](../decisions/0046-gemma-terrain.md) affect the worker's
choice of subjects and shot type within the same limits. No label is inferred
from another keyword. For example, `coast` can be proposed without `water`. A
keyword reaches offline search only after approval.

[Combined review](../decisions/0047-gemma-combined.md) uses v3 to choose the
final producer. Only that worker can recheck a selected picture with v4. At each
timestamp, v4 can add water or trail and must confirm a v3 landscape. A
first-person cycling view with a visible bicycle in v3 suppresses landscape even
if both prompts agree. Each suggestion records which prompt supplied each
moment. The worker completes both passes before publishing the clip.

[MLX setup and shutdown](../decisions/0044-mlx-worker-lifecycle.md) keeps one
validated inventory per installation. Each worker retains up to two rendered
prompts and a grammar template for the latest schema. Auto mode can request a
larger Metal submission threshold within the [memory
budget](../guide/local-tags.md#control-the-cost). Each picture starts with fresh
decoding state. A transient macOS permission error on the exit check triggers a
bounded recheck. The next worker still requires a reaped leader and confirmed
process group disappearance.

Browser review reads proposals from `review.sqlite`. Only approved labels enter
the keyword index or exports. Cleanup scoring never consumes machine or manual
tags.

The library intersects search results with pending clip IDs on request. The
temporary filter returns label and proposal IDs for one page. A five-minute,
single-use preview binds each selected proposal to its clip revision, evidence
and decision. The server checks the files again and compares the current rows
with the preview before applying one batch. An incomplete dismissal group cannot
be undone in part from the browser.

## Measurement boundary

The programs in [tools/](../../tools/README.md) measure and rehearse the
package. They do not run during normal use, and their labels never enter the
operational review database.

### Accuracy worksheet

[Private accuracy checks](../results/accuracy.md) use
`tools/evaluate_accuracy.py` to bind a local worksheet to file versions, run the
existing read-only commands in temporary catalogs and compare unordered pairs
and sampled quality conditions. The tools that write a private worksheet or
comparison choose its place with `private_target` in `tools/benchmark_readonly.py`.
It refuses the checkout and the folders with the clips.

[`tools/label_accuracy.py`](../../tools/label_accuracy.py) uses the
[restricted local player](../../tools/observe_review.py) to collect
reference answers before scoring. The browser returns labels in sample order.
Python supplies the file identities, validates the answers and rechecks
the source before saving the worksheet. See
[ADR 0069](../decisions/0069-guided-accuracy-labels.md).
[ADR 0074](../decisions/0074-firefox-creator-trials.md) limits browser
selection to the accuracy player and guided offline lookup. The same
local sessions and media access checks apply in either browser.

The [visual miss breakdown](../decisions/0070-paired-source-accuracy.md#account-for-missed-visual-pairs)
works on the validated pair sets from each scoring pass. It compares
primary candidates with the union of primary and weak candidates.
Only aggregate counts and rates leave the scorer. The additional
calculation needs no decoding or catalog access.

For [paired source checks](../results/accuracy.md#compare-previews-with-originals),
the evaluator shares one exact comparison and gives each visual and
quality pass a fresh catalog. [The comparison helper](../../tools/accuracy_comparison.py)
counts changes by unordered pair or by clip before the scorer discards
identifiers. [ADR 0070](../decisions/0070-paired-source-accuracy.md)
defines the common measurement set and the direction of cost differences.
[ADR 0073](../decisions/0073-accuracy-stage-memory.md) applies the
[process-tree sampler](../../tools/trial_memory.py) to each scoring
command. Only the shared exact check has a single window across both passes.

### Read-only benchmark

`tools/benchmark_readonly.py` restricts private input to the scan, exact
comparison, visual analysis, ranking and in-memory frame readers. It checks
source stamps between passes and emits aggregate counters. The snapshot uses the
scanner's list of excluded folders. The exact comparison has its own read and
time limits, and an unfinished one reports unknown duplicates, see [ADR
0051](../decisions/0051-trial-coverage.md).

The report [compares repeat costs](../decisions/0077-repeat-scan-costs.md)
within each profile after measurement. The comparison uses the existing
cold and warm records and retains unavailable readings as null. It
does not start a worker, rescan media or infer disk traffic.
The [terminal summary](../results/test-history.md#read-the-benchmark-summary)
reads completed stage records and the differences already in the report.
It only displays fixed labels and aggregate measurements. Peak cache
and temporary file differences use the optional storage sampler.

After the stages finish, [`--system-info`](../decisions/0068-benchmark-system-info.md)
can add four system details to the aggregate report. The benchmark skips
this collection by default.

An opt-in worker samples only the current temporary profile. It reads directory
entries and file sizes without following links. The main thread checks sampler
errors before publishing the counters. The first in-memory preview takes the
[shared media slot](../decisions/0026-shared-worker.md).

For a requested whole-disk measurement,
[device_reads.py](../../tools/device_reads.py) checks the root and disk identity
and measures changes in the OS counter around each stage. Only aggregate deltas
leave the benchmark. These observations have no effect on read budgets, cache
validity, review or cleanup. A [scan-only
run](../results/test-history.md#whole-disk-read-measurements) omits comparison, visual analysis,
ranking and preview.

`tools/benchmark_walkthrough.py` creates its own fixtures before exercising
decisions, offline lookup and checked playback. See the
[measurements](../results/walkthrough.md).

### Creator comparison

The [creator comparison](creator-trial.md) uses `tools/evaluate_review.py`
outside the application. Private single-volume exact reports use
`library.clip_id` for each verified member. The scorer can compare group
membership and byte lengths to the worksheet before review, then match the same
member IDs to the decision exports. It checks both workloads, including the
[eligible copies in each group](../decisions/0053-review-comparisons.md), before
reporting a time difference. It reads no catalog, drive, plan or journal. Only
aggregate observations leave the scorer.
[Moment coverage](../decisions/0072-review-moment-coverage.md) compares
marks within each clip and returns counts for all labeled intervals and
for the subset outside exact groups. The scorer intersects those
labels with the validated set of rescued clip IDs during the same
pass. Only counts enter the [rescue breakdown](../decisions/0072-review-moment-coverage.md#moments-in-rescued-clips)
and the debrief. No further media reads are needed.

In the [offline lookup](creator-trial.md#read-the-lookup-timings),
`tools/observe_lookup.py` measures library reconnect and first-frame
delivery in the page. The frame's media position determines range
membership. Only the elapsed time and outcome enter the report.
[ADR 0023](../decisions/0023-offline-reference.md#observing-an-offline-lookup)
keeps these observations out of the normal library.

The [guided progress aid](../decisions/0023-offline-reference.md#progress-in-a-guided-lookup)
keeps a set of displayed clip IDs in the trial tab. The count uses
the intersection with the current results. An explicit request for
an unseen frame goes through the same preview checks. The report
records the setting, and the temporary set stays in the browser.

The [organizer preflight](../decisions/0080-review-preflight.md)
builds a temporary catalog from two local folders. It shares the
labeler's checks for compatible media and possible holds. It verifies
the original versions and folder contents before printing aggregate
diagnostics. No worksheet or session survives this check.

The optional [media check](creator-trial.md#check-the-media) runs
`tools/prepare_review.py` separately before timing. It reads one trusted local
catalog in a read-only transaction, uses the shared media slot and a single
budget for both roots, and writes a new private report. The scorer can then
check every clip version, stream profile, duration and cross-set byte match
without reopening the recordings. No new tables, media indexes, model requests
or write permissions are needed.

The [timed player](creator-trial.md#use-the-timed-player) combines these checks
in one private process. It starts each pass with its own snapshot of the same
fresh catalog. The browser sees short-lived playback URLs and the current set.
Labels and the exact preflight remain in Python. Choices use the decision export
structure in memory. They never enter the library, cleanup journal or approval
flow. See [ADR 0037](../decisions/0037-timed-review.md).

For each scored pass, [rejection reasons](../decisions/0037-timed-review.md#explain-rejections-without-credit)
partition the uncredited decisions. The scorer reuses protection,
group membership and keeper choices. Only aggregate counts leave
the scorer. The player receives no new hints during review.

After both passes and source checks, the [optional terminal debrief](creator-trial.md#ask-the-reviewer-about-cost)
reads the scored totals. It can explain an incomplete goal without
reopening a catalog or sending labels to the player. [ADR 0063](../decisions/0063-creator-trial-evidence.md#review-outcomes-before-feedback)
keeps display and feedback separate from the measurements.
The [resource calculation](../decisions/0063-creator-trial-evidence.md#cost-per-reviewed-gib)
uses the same eligible copies as the goal check. The scorer derives
both rates once per pass and the terminal reads those fields.

[`tools/trial_report.py`](../../tools/trial_report.py) handles exclusive
publication of the organizer worksheet and the optional aggregate reports
for guided lookup, review and tagging. It keeps an open directory descriptor
throughout a trial and publishes only after the trial returns. See
[ADR 0067](../decisions/0067-private-trial-reports.md).

### Tagging comparison

[Reference coverage](../decisions/0063-creator-trial-evidence.md#check-keyword-coverage)
uses the validated sets of normalized terms already in memory during
`--verify-labels`. It counts how many clips each keyword matches and
how many clips share identical sets. Only aggregate counts leave the
process. The comparison still checks both actual offline catalogs.

For a private trial, the CLI reports completed clip IDs and new proposal IDs
after each transaction. The [trial scorer](../decisions/0030-tag-trials.md)
checks those IDs against the two keyword exports and review evidence without
opening footage. It requires the resolved keywords in the assisted export and
can score a separate manual baseline without any model report.
For paired reports, it compares sets of original and final whole-clip
keywords against the same reference. [ADR 0071](../decisions/0071-tag-review-outcomes.md)
keeps these counts separate from action totals and range-aware search.
For each pass, the scorer compares the clip sets for each reference
keyword, including hits on saved ranges. It reports aggregate
[search errors](../decisions/0075-offline-search-errors.md) from the
same exports without another scan or model call.
Paired reports also [compare individual errors](../decisions/0075-offline-search-errors.md#compare-errors-across-passes)
by keyword and clip within the scorer. Only aggregate counts reach
the report. A failed query can contain several errors.

The [optional search measurement](../decisions/0075-offline-search-errors.md#measure-offline-search-verification-separately)
wraps the existing retrieval check in `tools/observe_tags.py` after
the numbered copies go offline. Each catalog gets its own counters.
Only the batch totals enter the report. The tag pass and its memory
sampler have already stopped.

The [range keyword comparison](../decisions/0075-offline-search-errors.md#measure-the-effect-of-range-keywords)
compares two sets inside each pass. For each reference word the
scorer counts the additional expected and unexpected clips found
through ranges and checks whether the complete result became exact
or lost that property. It reuses the validated exports. Only counts
enter the report and summary.

The scorer [pools correct, wrong and missed pairs](../decisions/0030-tag-trials.md#measure-whole-clip-accuracy)
separately for manual tags, original suggestions and the final reviewed
export. Precision, recall and F1 use those counts after validation.
This adds no inference, search or disk access.

The optional [terminal summary](../decisions/0030-tag-trials.md#summarize-completed-trials)
reads the completed trial result after any requested report has been
published. It formats selected counts and cost differences on standard
error outside the timed passes. This adds no queries or model requests.

The [guided comparison](../results/tagging.md#guided-browser-trial) uses
[`tools/observe_tags.py`](../../tools/observe_tags.py) to open fresh library
sessions on the same numbered copies. Playwright adds trial controls only to
those windows. The reference belongs to a separate session and stays outside the
reviewer UI. The tool checks revisions, scores both exports and verifies each
keyword through offline search. Trial controls can [correct one saved
keyword](../decisions/0052-tag-corrections.md) on the open clip. The library
preview and single-use ticket still apply. A reviewed suggestion that supplied
the word changes in the same transaction.

For a [manual baseline](../results/tagging.md#time-manual-tagging-without-a-model),
the same tool opens only the manual session. It checks the reference
against the copies, scores the export with `manual_baseline` and verifies
actual offline search results. [ADR 0076](../decisions/0076-guided-manual-tagging.md)
keeps this path independent of model setup and paired measurements.

## Change history

Read the [architecture decision records](../decisions/README.md) for
alternatives, consequences and the tests that validate these boundaries. The
[applicability log](../decisions/applicability-log.md) lists changes that
followed an existing decision. The [testing guide](testing.md) shows how to
repeat the checks.
