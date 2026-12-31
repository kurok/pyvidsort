# Architecture decision records

A decision record explains one design choice: the problem, the choice, the
alternatives and the checks that prove it. Read a record before you change the
behavior it describes. If you are new to the code, start with
[how pyvidsort works](../development/architecture.md).

The index below lists every record. The
[applicability log](applicability-log.md) lists the changes that followed an
existing decision and needed no new record.

## Rules

- **Your change alters a decision.** Copy [the template](template.md) to
  `NNNN-short-title.md` with the next free number. Add one row to the index in
  the same pull request.
- **Your change fits an existing decision.** Add a short, dated entry at the
  top of the [applicability log](applicability-log.md). Name the records that
  still apply and say what you checked.
- **Your decision replaces an older one.** Link the two records in both
  directions. Do not delete the old record.
- **Keep the index current.** Update it in each pull request that touches a
  record.

Every record states the context, the decision, the alternatives and
consequences, and a check that others can repeat without private footage.
Records 0001 to 0003 were written after the code they describe. Record 0004
came with the segment feature.

## Index

| Record | Status | Scope |
| --- | --- | --- |
| [0001](0001-local-catalog.md) | Accepted | Read-only inventory, portable CLI and local state |
| [0002](0002-comparison.md) | Accepted | Exact matches, preview selection and evidence |
| [0003](0003-quality.md) | Accepted | Optional analysis dependencies and scoring |
| [0004](0004-segments.md) | Accepted | Timeline boundaries and reviewed storage estimates |
| [0005](0005-redundancy.md) | Accepted | Partial visual overlap, low-change holds and conservative review estimates |
| [0006](0006-audio.md) | Accepted | Original audio checks for low-change intervals and revised space estimates |
| [0007](0007-ranking.md) | Accepted | Combined review priority, overlap handling and separate space estimates |
| [0008](0008-web-review.md) | Accepted | Private browser review, synchronized playback and reversible segment marks |
| [0009](0009-reversible-cleanup.md) | Accepted | Shared dry runs, per-recording confirmation, quarantined originals and crash recovery |
| [0010](0010-permanent-purge.md) | Accepted | Separate purge approval, survivor verification, interruption handling and measured space |
| [0011](0011-volume-capabilities.md) | Accepted | Verify macOS rename capability before preparing writes and preserve safe recovery |
| [0012](0012-creator-library.md) | Accepted | Whole-clip review, versioned selects, cleanup holds, offline search, keyword availability, counts and fragment lookup |
| [0013](0013-batches-and-exchange.md) | Accepted | Resumable analysis, decision exchange, portable metadata and filtered range exports |
| [0014](0014-verified-archives.md) | Accepted | Reviewed full-file archives, destination checks, resumable verification and handoff |
| [0015](0015-copy-only-keywords.md) | Accepted | Embedded clip keywords, derivative-only output and packet-level verification |
| [0016](0016-frozen-plans.md) | Accepted | Frozen terminal plans, expiring local batch approval and verified recovery |
| [0017](0017-storage-review.md) | Accepted | Sample coverage, weak visual matches and the first queue row that covers a storage goal |
| [0018](0018-local-proposals.md) | Accepted for an opt-in experiment | Opt-in local vision proposals and explicit human review |
| [0019](0019-pair-overlap.md) | Accepted | Ordered overlaps, boundary samples and brief soundtrack comparisons |
| [0020](0020-browser-inspection.md) | Accepted | Full recordings, independent playheads, byte checks and clip holds |
| [0021](0021-browser-batches.md) | Accepted | Browser quarantine approvals and pauses between journaled moves |
| [0022](0022-technical-flags.md) | Accepted | Per-signal evidence, brief audio levels and reversible dismissals |
| [0023](0023-offline-reference.md) | Accepted | Offline JPEGs, selection previews, filters, pins, guided lookup progress and timing, spelling correction and verified relinking |
| [0024](0024-catalog-refresh.md) | Accepted | Forced rechecks, coarse clocks and invalidating batch reports |
| [0025](0025-paired-recovery.md) | Accepted | Explicit paired LRF moves, separate purge approvals, remounted recovery and collisions |
| [0026](0026-shared-worker.md) | Accepted | One media job across catalogs, bounded browser requests, process-exit recovery and USB scan measurement |
| [0027](0027-original-soundtracks.md) | Accepted | Audition a checked original track with the selected picture in a bounded preview |
| [0028](0028-named-keepers.md) | Accepted | Named keeper preference, target-only estimates and invalidation on disconnect |
| [0029](0029-preview-eviction.md) | Accepted | Managed preview names, explicit access times and checked eviction |
| [0030](0030-tag-trials.md) | Accepted | Verify clips and proposal IDs, compare whole-clip precision, recall and F1, and summarize tag trials |
| [0031](0031-keyword-sources.md) | Accepted | Resolve each whole-clip keyword to its local source and revision on demand |
| [0032](0032-generated-edits.md) | Accepted | Filter generated trim outputs from inventory using local operation records |
| [0033](0033-shared-samples.md) | Accepted | Reuse opt-in color samples under the shared preview cap for local tagging |
| [0034](0034-runtime-memory.md) | Accepted | Stop a private model job when the sampled server group exceeds its memory budget |
| [0035](0035-aligned-comparison.md) | Accepted | Compare corresponding playback positions when keyframe spacing differs |
| [0036](0036-offline-mlx.md) | Accepted | Run local Gemma 4 through a network-isolated MLX worker on Apple silicon |
| [0037](0037-timed-review.md) | Accepted | Time matched reviews, explain uncredited rejections and track first frames and shared USB preparation with temporary catalogs |
| [0038](0038-edit-windows.md) | Accepted | Check short edits and different endings in bounded windows on aligned candidates |
| [0039](0039-adaptive-sampling.md) | Accepted | Screen long candidate videos and refine possible edits without storing a timeline index |
| [0040](0040-native-visual.md) | Accepted | Accelerate fingerprint matching and edit signatures with an optional Rust extension |
| [0041](0041-videotoolbox.md) | Accepted | Request VideoToolbox for adaptive decoding on macOS and separate reports by decoder request |
| [0042](0042-gemma-routing.md) | Accepted | Recheck uncertain E4B clips with a separate 31B worker and preserve one final producer per clip |
| [0043](0043-gemma-coverage.md) | Accepted | Check stable E4B descriptions for sparse context or missing viewpoint information |
| [0044](0044-mlx-worker-lifecycle.md) | Accepted | Reuse validated MLX setup and confirm process group exit after transient macOS permission errors |
| [0045](0045-gemma-evidence.md) | Accepted | Ask for visible evidence behind search terms and pair each auto policy with its prompt |
| [0046](0046-gemma-terrain.md) | Accepted | Distinguish visible water, trails and landscape composition in Gemma auto suggestions |
| [0047](0047-gemma-combined.md) | Accepted | Recheck selected v3 pictures with v4 while preserving unrelated suggestions and their timestamps |
| [0048](0048-community-triage.md) | Accepted | Keep community reports outside release counts until they enter a milestone or tracker |
| [0049](0049-creator-rehearsals.md) | Accepted | Reopen a verified offline selection and separate scripted costs from creator decisions |
| [0050](0050-drive-workspace.md) | Accepted | Connect scan, library, storage goals and cleanup in a drive-scoped browser session |
| [0051](0051-trial-coverage.md) | Accepted | Explicit exact comparison limits, unknown partial results and one folder rule for trials |
| [0052](0052-tag-corrections.md) | Accepted | Correct one saved keyword in guided tagging and keep suggestion decisions consistent |
| [0053](0053-review-comparisons.md) | Accepted | Match eligible copies per group and count exact suggestions that conflict with labels |
| [0054](0054-unverified-closure.md) | Accepted | Close the creator checks as not planned and report them as unverified |
| [0055](0055-labels-and-versions.md) | Accepted | Move labels to the new clip ID of the same recording, never to another one |
| [0056](0056-release-earlier-holds.md) | Accepted | Let a person end the holds of one earlier clip version, after a preview |
| [0057](0057-retire-damaged-entry.md) | Accepted | Let a person retire a damaged journal entry, after a preview and a typed phrase |
| [0058](0058-lost-labels.md) | Accepted | Record the ID of the label file, and refuse to work without the labels until a person accepts their loss |
| [0060](0060-unreadable-clips.md) | Accepted | Protect a clip that no scan could read until a light or deep scan reads it |
| [0061](0061-retire-a-volume.md) | Accepted | Let a person retire a volume whose drive is gone, and keep its protections for the same files |
| [0062](0062-generated-image-layouts.md) | Accepted | Generate and verify disposable macOS disk image layouts without physical media |
| [0063](0063-creator-trial-evidence.md) | Accepted | Check tag inputs and keyword coverage, keep lookup reports and show outcomes and costs per reviewed GiB before feedback |
| [0064](0064-measuring-trial-passes.md) | Accepted | Measure live process-tree memory per trial stage and compare the same exact searches across tagging passes |
| [0065](0065-offline-range-choice.md) | Accepted | Show matching shots, verify offline range choice and optionally pause at the end |
| [0066](0066-review-goal-counts.md) | Accepted | Match the number of copies and exact groups that can each satisfy the storage goal |
| [0067](0067-private-trial-reports.md) | Accepted | Save aggregate results of completed local creator trials without overwriting earlier reports |
| [0068](0068-benchmark-system-info.md) | Accepted | Include optional, limited system details after the measured benchmark stages |
| [0069](0069-guided-accuracy-labels.md) | Accepted | Review clips in a local player and save independent accuracy labels separately from scoring |
| [0070](0070-paired-source-accuracy.md) | Accepted | Compare previews and originals against independent labels and account for missed visual pairs |
| [0071](0071-tag-review-outcomes.md) | Accepted | Count missed and incorrect tags before and after review on the same clips |
| [0072](0072-review-moment-coverage.md) | Accepted | Show mark coverage for labeled moments, including those in rescued clips |
| [0073](0073-accuracy-stage-memory.md) | Accepted | Sample resident memory separately for each scoring stage and compare observed peaks |
| [0074](0074-firefox-creator-trials.md) | Accepted | Offer a managed Firefox session for offline lookup and accuracy labeling |
| [0075](0075-offline-search-errors.md) | Accepted | Count missing and extra clips, isolate range contributions, compare errors and measure offline verification cost |
| [0076](0076-guided-manual-tagging.md) | Accepted | Time a standalone manual tagging pass without an inference runtime |
| [0077](0077-repeat-scan-costs.md) | Accepted | Summarize benchmark stages and compare repeat costs and storage peaks |
| [0078](0078-saved-frame-grid.md) | Accepted | Browse saved pictures in small groups without opening source clips |
| [0079](0079-same-range-search.md) | Accepted | Match saved ranges by text, keywords, keyword status and duration, then seek to the first hit |
| [0080](0080-review-preflight.md) | Accepted | Check whether two folders can support a storage review before collecting labels |
| [0081](0081-library-keyword-correction.md) | Accepted | Correct a whole-clip keyword in the library and undo the suggestion decision with it |
| [0082](0082-range-label-edits.md) | Accepted | Edit one saved shot’s labels without changing its timing or protection |
