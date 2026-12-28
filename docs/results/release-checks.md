# Release checks and verification history

This page keeps the detailed evidence behind the [roadmap](../development/roadmap.md):
what was built for each issue, how it was checked, and the test runs after the
merges. Read the roadmap first if you only need the current status.

| Question | Answer |
| --- | --- |
| What was checked | Each acceptance item of the 30 implementation issues, and the merged files of pull requests up to #102. |
| On what | Generated clips, private camera copies that were only read, disposable APFS and exFAT images, and a physical FAT32 USB drive. |
| What it means | 114 of 119 acceptance items are verified. Automated checks cover the software. |
| What it does not show | No creator has completed a timed review or a tagging trial, so no time saving is proven. Power loss during an active write is untested. Cleanup is experimental. Keep a separate backup. |

The sections below were the roadmap page until 23 December 2026. They moved
here with their text and numbers unchanged. Test counts belong to the commit
that each section names. Later changes, from pull request #103 on, are in the
[applicability log](../decisions/applicability-log.md).

## Remaining release checks

No creator has completed the timed review or the tagging trial. On
23 December 2026 the maintainer decided to close these checks without that
evidence.
Their five criteria stay unchecked. See [ADR 0054](../decisions/0054-unverified-closure.md)
for the decision and the [handover](../development/handover.md) for how to resume them.

After the [physical USB tests](macos-validation.md#recovery-across-a-physical-usb-reconnect),
27 of 30 implementation issues are complete. We have verified 114 of
119 acceptance items. The other five were not verified. They belong to the
three issues below, which are closed as not planned.
Power loss during an active write remains untested.

The [guided lookup](../development/creator-trial.md#try-an-offline-lookup-by-itself)
now compares saved frames and uses the same [reconnect action](../guide/library.md#reconnect-a-selected-clip)
as the library. Library search results show the matching time range
and its keywords offline. Six camera previews replayed inside the selected ranges.
The [USB rehearsal](walkthrough.md#eight-pairs-on-usb) covers both
assignments and playback orders. The [guided tagging check](test-history.md#guided-tagging-checks)
can run the combined Gemma policy. These automated checks leave the
five creator observations missing. See [ADR 0049](../decisions/0049-creator-rehearsals.md).

At the [earlier verification](#verification-snapshot), 23 of 30
implementation issues had all acceptance items checked. The follow-up
[MLX run for #29](https://github.com/kurok/pyvidsort/blob/c4b6aeefabf685733025cf69523975d643a1504a/TESTING.md#live-mlx-check)
verified both Gemma 4 models, memory admission, cancellation, retry
and worker exit in [PR #45](https://github.com/kurok/pyvidsort/pull/45).
The [matched worksheet run](https://github.com/kurok/pyvidsort/blob/d225d07d288a0866ef0309510da74df784e899ef/docs/walkthrough.md#matching-the-worksheet-to-the-benchmark)
in [PR #47](https://github.com/kurok/pyvidsort/pull/47) verified all six
scans against the same 16 recordings on internal storage. Only aggregate
numbers are published. The [physical USB benchmark](walkthrough.md#read-only-fat32-usb-results)
completes #7.

| Missing evidence | Issues | How to obtain it |
| --- | --- | --- |
| Independent creator observations | [#2](https://github.com/kurok/pyvidsort/issues/2), [#31](https://github.com/kurok/pyvidsort/issues/31) | Compare manual and assisted review on matched sets. Record missed moments, USB cost and time to the storage goal. Follow up on the missed lookup with a creator after the guide changes. |
| Independently labeled clips | [#30](https://github.com/kurok/pyvidsort/issues/30) | Measure manual and assisted tagging on the same labeled set, including corrections, missed terms, retrieval and resource costs. |

## M1 · Inventory and exact duplicates

For [#5](https://github.com/kurok/pyvidsort/issues/5) a read-only
[FAT32 trial](test-history.md#recording-holds-on-usb) preserved both
offline records and a tag across a normal mid-scan unmount. Inventory
now excludes marked masters and paired previews from exact savings.
An [interrupted confirmed remap](macos-validation.md#interrupted-root-changes)
retained the earlier tag on the physical drive and both test images.
After a [physical unplug during traversal](macos-validation.md#physical-usb-disconnect-during-inventory),
both earlier IDs and a tag remained available offline. A complete
rescan after reconnect verified one exact group.

| Issue | Implemented | Evidence or remaining check |
| --- | --- | --- |
| [#2](https://github.com/kurok/pyvidsort/issues/2) | Creator research and [walkthrough](walkthrough.md) | The [creator lookup](../development/creator-trial.md#creator-lookup-result) recorded a wrong selection and no reported aids. All eight [scripted passes](walkthrough.md#matched-playback-in-both-orders) reached the byte goal. Creator review and the USB cost comparison were [not done](../decisions/0054-unverified-closure.md). |
| [#3](https://github.com/kurok/pyvidsort/issues/3) | [18 generated examples](test-history.md#labeled-review-examples), private labels and redaction | Exact group, ranges and unchanged bytes checked. |
| [#4](https://github.com/kurok/pyvidsort/issues/4) | [CLI installation and diagnostics](../guide/getting-started.md), shared services and legacy copy preview | [Redacted diagnostics](../development/testing.md#check-local-capabilities) distinguish available tools, input protocols and the active Rust backend. macOS and Linux tested. Native Windows unsupported. |
| [#5](https://github.com/kurok/pyvidsort/issues/5) | [Named volumes](../guide/scanning.md#scan-a-usb-drive), repeated paths, RAW, card, companion and LRF handling | [Edit exclusions](../guide/scanning.md#scan-after-a-trim), changed roots and [interrupted APFS and exFAT scans](macos-validation.md#interrupted-inventory) tested. [Earlier tags survive interrupted replacements](test-history.md#changed-recordings-at-a-checkpoint). The [physical FAT32 pull](macos-validation.md#physical-usb-disconnect-during-inventory) also passed. |
| [#6](https://github.com/kurok/pyvidsort/issues/6) | [Local catalog and refresh](../decisions/0024-catalog-refresh.md), [bounded preview cache](../decisions/0029-preview-eviction.md) | 1,708 bytes per basic entry in the [10k trial](test-history.md#inventory-and-comparison-at-scale). Detailed timelines cost more. |
| [#7](https://github.com/kurok/pyvidsort/issues/7) | [Shared worker](../decisions/0026-shared-worker.md), pause, limits and resume | [Read-only FAT32 USB](walkthrough.md#read-only-fat32-usb-results) passed all six scans. Inventory used 0.0017 and 0.0016 CPU seconds with a 24 KiB catalog. Light and deep each probed 16 files per pass. [Repeat the test](test-history.md#repeat-the-usb-workload). |
| [#8](https://github.com/kurok/pyvidsort/issues/8) | [Full byte comparison](../decisions/0002-comparison.md), [named keeper roots](../guide/duplicates.md#prefer-a-keeper-on-another-volume) and backup exclusions | Three 2 GiB copies yielded 4 GiB logical potential together or 2 GiB for one target. [Unmounting the keeper](macos-validation.md#read-only-keeper-images) invalidated the report. |

The [matched review checks](test-history.md#matching-the-two-media-sets)
for #2 use full comparisons to detect a recording in both sets and
check durations and formats. Of three scripted camera preview trials,
one matched, one exceeded the duration limit and one repeated a shot.
The [creator comparison](../development/creator-trial.md#check-the-media) and #31
still lack independent labels and measured review times.

For #2 the [scripted lookup](test-history.md#timed-offline-lookup)
selected six of six camera preview copies by comparing displayed
frames alone after filtering. All six replayed in range. The separate
creator observation remains unchanged.

For #2, an [independent organizer](../development/creator-trial.md#label-both-sets-in-the-browser)
can label keepers and important ranges in a local player. A separate
reviewer gets fresh sessions without the answers. The
[timed study](../development/creator-trial.md#use-the-timed-player) accepts
`--evidence all` to include visual and technical suggestions even when
exact copies already cover the goal. The report separates available,
rated and wrong suggestions by kind. The generated regression rejected
two additional recordings without earning any extra storage credit.
The assisted player now [opens both matching moments](../decisions/0037-timed-review.md#paired-visual-playback)
for visual versions, including clips with different start times.

The [prepared folder rehearsal](../development/creator-trial.md#rehearse-on-two-prepared-folders)
plays both sets in the browser with optional USB counters, including
when exact copies are separated in the file list. It tests the review
workflow while leaving creator ratings and comparative savings unknown.

The [simulated editorial review](../development/creator-trial.md#simulated-editorial-choices)
for #2 identified both exact pairs in both modes. The manual reviewers
fully covered three of four reference moments and the assisted reviewers
covered two. The three partial marks overlapped their references.
Creator review and timing checks were not done.

## M2 · Similarity and quality

For [#10](https://github.com/kurok/pyvidsort/issues/10), use
[`--adaptive`](accuracy.md#adaptive-checks-on-long-recordings)
to check long versions for brief inserts outside the fixed windows.
It is available in the CLI, batch jobs and private evaluator.
[ADR 0039](../decisions/0039-adaptive-sampling.md) records the decoding
cost and the bounded report cache. Visual findings remain review aids.

The [optional Rust extension](../guide/duplicates.md#optional-rust-acceleration)
speeds up dense fingerprint comparisons and reduces the memory retained
for edit signatures. The [camera checks](accuracy.md#rust-comparison-costs)
show why decoder cost still matters on a fresh catalog.
[ADR 0040](../decisions/0040-native-visual.md) keeps both paths compatible.

For long adaptive checks on macOS, the [VideoToolbox option](../guide/duplicates.md#faster-adaptive-decoding-on-macos)
reduced first-pass CPU by 67.5% on the [camera copy test](accuracy.md#camera-copy-check).
Peak RSS increased by 13.7 MiB. [ADR 0041](../decisions/0041-videotoolbox.md)
keeps the default software decoder and separates cached reports by request.

| Issue | Implemented | Evidence or remaining check |
| --- | --- | --- |
| [#9](https://github.com/kurok/pyvidsort/issues/9) | [Sample coverage](../decisions/0017-storage-review.md), timestamped features, checked LRF fallback and [optional cached pictures](../decisions/0033-shared-samples.md) | Tests include variable rate, orientation, HDR markers, missing samples and reuse. |
| [#10](https://github.com/kurok/pyvidsort/issues/10) | [Likely versions](test-history.md#labeled-visual-and-storage-review), sound differences and weak matches | [Aligned comparison](accuracy.md#camera-preview-trials) found all 20 labeled pairs on each of two controlled sets. [Change locations](accuracy.md#similar-backgrounds) separated two takes in the original failure and kept all eight re-encodes in each of two generated trials. |
| [#11](https://github.com/kurok/pyvidsort/issues/11) | [Ordered overlap](test-history.md#ordered-pair-review), unchecked ranges and audio audition | Tested offsets and conflicting audio. Short or ambiguous matches remain inconclusive. |
| [#12](https://github.com/kurok/pyvidsort/issues/12) | [Quality evidence](../guide/finding-moments.md#inspect-and-dismiss-a-technical-flag), timestamped reasons and dismissals | [Generated signals](walkthrough.md#generated-signal-trial) show two additional blur warnings with LRFs. Verify focus on the master. |
| [#13](https://github.com/kurok/pyvidsort/issues/13) | [Storage queue](../guide/library.md#rank-a-storage-review) with exact and speculative totals, preferences and CSV or JSON | Conflicting holds, differing audio, ranking and shortfalls tested. |

## M3 · Terminal review and recovery

| Issue | Implemented | Evidence or remaining check |
| --- | --- | --- |
| [#14](https://github.com/kurok/pyvidsort/issues/14) | [Interactive review](../guide/library.md#terminal-review), project holds, history and undo | Decisions are separate from cleanup authorization. |
| [#15](https://github.com/kurok/pyvidsort/issues/15) | [Resumable jobs](../guide/batch-and-exchange.md) and decision exchange | Tests cover invalid jobs, stale reports, interruption, offline volumes and refilling evicted pictures during batch resume. |
| [#16](https://github.com/kurok/pyvidsort/issues/16) | [Frozen plans](../guide/cleanup.md), target gaps and separate last-copy warnings | Tampering and changes invalidate approval. A unique reject can only be isolated. |
| [#17](https://github.com/kurok/pyvidsort/issues/17) | [Quarantine and restore](../guide/cleanup.md#quarantine-and-restore) with a durable journal | [Paired moves](../guide/cleanup.md#quarantine-a-duplicate-and-its-lrf), interrupted recovery, alternate mount and keep-both collisions tested. Other companion groups remain protected. |
| [#18](https://github.com/kurok/pyvidsort/issues/18) | [Separate purge approval](../guide/cleanup.md#separate-permanent-removal) and survivor verification | Changed and missing survivors, [saved Keeps outside the current queue](test-history.md#saved-marks-across-queues), interrupted staging and separately confirmed LRF removal tested. |
| [#19](https://github.com/kurok/pyvidsort/issues/19) | [macOS validation and recovery](macos-validation.md#paired-lrf-recovery) and [Docker trials](test-history.md#measuring-recovery-and-purge) | APFS [recovered a pair](macos-validation.md#journal-reader-recheck) after remount at a new path. Both [keeper disconnects](macos-validation.md#read-only-keeper-images) passed. [A late Keep](macos-validation.md#saved-marks-across-queues) blocked quarantine before staging on APFS and Docker. Tested exFAT and FAT32 drivers support review only. |

For [#19](https://github.com/kurok/pyvidsort/issues/19), the
[late space test](macos-validation.md#low-space-after-the-journal-commit)
left the original in place with 11,722,752 bytes free on the APFS image.
On a [USB-backed APFS image](macos-validation.md#usb-backed-recovery)
the same check stopped the move with 11,853,824 bytes free. A separate
pair purge gained 9,388,032 image bytes. The
[near-full physical USB check](macos-validation.md#nearly-full-physical-usb-volume)
confirmed that FAT32 blocks cleanup before staging at 97.9% utilization.
Tests also cover lost survivors and renamed folders during a journal
write. A [fresh restore after USB reconnection](macos-validation.md#recovery-across-a-physical-usb-reconnect)
verified the original, keeper and protected file. A separate pair
purge gained 9,383,936 bytes inside the image. No USB filesystem
had a write in progress at the time of the pull.

[Paired quarantine checks](test-history.md#paired-quarantine-collisions-and-remounts)
also cover a lost keeper, a replaced archive and a reused recording name
during preview verification. Seven generated interruptions left both
entries recoverable after the conflicting files were reconciled.

The [final purge tests](test-history.md#changes-during-final-purge-checks)
now cover late changes to folders, survivor decisions and paired files.
[Native Undo](macos-validation.md#late-hold-after-purge-staging) restored
the staged original with a new hold still in place. The tested FAT32
and exFAT drivers remain limited to review.

For [#16](https://github.com/kurok/pyvidsort/issues/16), another registered
root covering the selected recording [blocks cleanup](test-history.md#saved-marks-across-queues).
Review and recovery remain available. For #17–#19 and #23,
[overlapping approvals](macos-validation.md#two-previews-for-the-last-live-copy)
left the last exact copy available on macOS and Docker. Frozen plans
also check duplicate originals selected for multiple trims.

## M4 · Local browser

The [drive workspace](../guide/library.md#drive-workspace) connects inventory
(#5), storage goals (#13), sorting and group edits (#24), comparison
and decisions (#14, #22), ranked segments (#21) and cleanup (#23).
Whole-recording rejects now have a batch preview before enabling writes.
The library can group [verified keeper copies](../guide/batch-and-exchange.md#verified-keeper-archives)
by recording date or format (#28). [ADR 0050](../decisions/0050-drive-workspace.md)
keeps purge separate and limits scans and copies to launch-time folders.
The remaining creator observations were not made.

| Issue | Implemented | Evidence or remaining check |
| --- | --- | --- |
| [#20](https://github.com/kurok/pyvidsort/issues/20) | [Loopback playback](../decisions/0008-web-review.md), checked media ranges and short fallback chunks | Large seeks, HEVC fallback, cancellation, cross-origin refusal and cached playback after disconnect tested. |
| [#21](https://github.com/kurok/pyvidsort/issues/21) | [Keyboard review](../guide/browser-review.md), filtering, reasons, range marks and clip choices | [Playback checks](test-history.md#soundtrack-and-three-take-checks) cover generated speech, a damaged recording, protection, reload and immediate CLI decision export. |
| [#22](https://github.com/kurok/pyvidsort/issues/22) | [Pair inspection](../guide/library.md#inspect-two-recordings), independent and linked playback, step and offset controls | [Numbered soundtracks](../decisions/0027-original-soundtracks.md) with silent LRF pictures, three related takes, cropped video and alternate audio tested. |
| [#23](https://github.com/kurok/pyvidsort/issues/23) | [Browser batch review](../guide/cleanup.md#review-a-batch-in-the-browser), pause, recovery and separate purge | [Browser fault checks](test-history.md#browser-batch-rehearsal) cover refresh between moves and a keeper withdrawn between preview and confirmation. All four files remained recoverable. |

## M5 · Search and export

| Issue | Implemented | Evidence or remaining check |
| --- | --- | --- |
| [#24](https://github.com/kurok/pyvidsort/issues/24) | [Labels, ratings and reusable selects](../guide/library.md#metadata-and-selects), bulk edits and undo | Overlapping ranges stay protected. Keyword merges have a preview. |
| [#25](https://github.com/kurok/pyvidsort/issues/25) | [Offline search](../guide/library.md#offline-and-browser-search), collections, optional frames and verified relinking | [10k search trial](test-history.md#offline-references-and-relinking), protected cache eviction and [browser playback after remount](walkthrough.md#offline-replay-on-disposable-camera-previews). |
| [#26](https://github.com/kurok/pyvidsort/issues/26) | [Portable JSON, CSV and XMP](../guide/batch-and-exchange.md#tags-sidecars-and-editor-ranges) | [Keyword sources](../guide/library.md#keyword-sources) work offline across merge and undo. Some formats lose range data. |
| [#27](https://github.com/kurok/pyvidsort/issues/27) | [Embedded keyword matrix](../embedded-keywords.md) for new MP4, MOV and MKV copies | Eight [isolated checks](test-history.md#embedded-keyword-compatibility) passed, including padded MKV tag targets and refusal after a tag changed tracks. Use sidecars for camera masters. |
| [#28](https://github.com/kurok/pyvidsort/issues/28) | [Select lists and verified archives](../guide/batch-and-exchange.md#verified-keeper-archives) | Resume, duplicate basenames, low space, failed verification and disconnect tested. Unsupported card layouts are blocked. |

## M6 · Optional model and field trials

The optional [terrain policy](tagging.md#water-trail-and-landscape)
for `gemma4-auto` recovered water and trail on the known boardwalk
recording. On 20 clips, correct water matches rose from three to five,
correct trail matches stayed at three and extra landscape matches
fell from eight to five. F1 across all terms fell from 0.885 to 0.865.
Keep v3 as the general default. [ADR 0046](../decisions/0046-gemma-terrain.md)
records that decision. The 12 reserved clips showed fewer landscape
errors but lacked positive water and trail examples. Check additional
routes and coastlines with creator labels before changing the default.

[Evidence-based Gemma tagging](tagging.md#evidence-prompt-comparison)
is available in `gemma4-auto`. On 16 new recordings, missed terms
fell from 20 to 15, extras from 21 to 17 and F1 rose from 0.842
to 0.877 against independent agent labels. Exact offline searches
rose from six to seven of 20, though one fewer query returned a
correct clip. Mean CPU time rose 5.1% on this sample and peak worker
group RSS stayed near 18.4 GiB. Check missed water, viewpoint and overused landscape
terms with creators on other scenes. [ADR 0045](../decisions/0045-gemma-evidence.md)
preserves both earlier policies and the need for human approval.

The [MLX worker check](tagging.md#worker-cpu-and-shutdown) repeats
the general and targeted samples separately. We traced the macOS
permission error to a process group check after E4B exited.
[ADR 0044](../decisions/0044-mlx-worker-lifecycle.md) bounds retries,
preserves verified shutdown and avoids repeating setup work.
[Regression checks](test-history.md#mlx-worker-regression-checks) cover
the failure path and the fresh decoding state required on each frame.
The [paired measurements](tagging.md#cpu-and-memory-on-identical-inputs)
showed 5.0% less CPU time on 16 clips with a 0.90 GiB increase in
peak MLX allocation. The four-clip handoff cost stayed similar.
All 162 proposals, timestamps and 33 offline result sets were
unchanged. Creator observations for #30 and #31 were not made.

[Coverage checks](../decisions/0043-gemma-coverage.md) now recheck sparse
descriptions and motion described only by shot size. [On 16 fresh clips](tagging.md#checking-stable-e4b-labels)
the revised auto policy sent two additional clips to 31B and recovered
one missed reference term. Both policies matched two of 21 raw offline
query sets. The original policy remains selectable to limit cost.
In a [separate check](tagging.md#additional-clips-selected-by-the-new-checks)
on four clips selected by the rule change, misses fell from nine to two.
Keep the two samples separate and validate them against creator labels.

The [original selective Gemma comparison](tagging.md#selective-review-results)
used a fresh sample of 16 clips. [Auto mode](../decisions/0042-gemma-routing.md)
sent six clips to 31B. Raw agreement rose from 0.744 F1 with E4B to
0.786 with auto, while 31B alone reached 0.862. Auto and E4B each
matched four of 19 offline queries exactly. After independent agent
review, auto matched six. Keep single-model choices available and
compare on fresh creator labels before recommending a default.

For [#30](https://github.com/kurok/pyvidsort/issues/30), the
[tag comparison](test-history.md#guided-tagging-checks) rejects proposals
that the current runtime could not produce. Both local Gemma models
passed the generated rehearsal. Independent creator labels and timed
human passes are missing.

The [blind agent comparison](tagging.md#blind-agent-tag-comparison)
used a frozen three-agent reference on 16 clips. The unassisted pass
matched 18 of 23 exact offline query sets. Reviewed E4B and 31B labels
matched 12 and 9, respectively. The comparison reports local inference
and agent review times separately.

The [cost scorer](../decisions/0030-tag-trials.md#resource-measurements-before-human-review)
now checks the model and prompt even without a review export. A
[four-clip camera check](test-history.md#measuring-inference-before-review)
accepted both local Gemma runs and refused four altered reports.

For [#31](https://github.com/kurok/pyvidsort/issues/31), the
[private detection checks](accuracy.md) cover 12 short recordings
and two controlled sets of re-encodes. Technical measurements and known
transformations establish the reference labels. Human judgments are missing.

The [matched trial](../development/creator-trial.md#check-both-sets-before-timing)
now checks the minimum number of keepers needed on each side before
timing. In a generated test the two sets had equal eligible bytes and
needed the same number of rejections, yet one required twice as many
keepers. The [scorer](../decisions/0037-timed-review.md#minimum-keeper-count)
withheld the apparent six-second advantage. A repeated JSON field in
a worksheet or decision report also stops the comparison. The scorer now
also compares [eligible copies per group](../decisions/0053-review-comparisons.md),
and the timed report counts exact suggestions that conflict with the labels.

The [sample inventory check](walkthrough.md#selecting-a-small-sample)
reduced median CPU for a 16-clip selection from 5.53 to 0.091 seconds
on 5,000 generated master and preview pairs. The selected catalog
remained 24 KiB. This measures selection before decoding.

The [long-recording trials](accuracy.md#adaptive-checks-on-long-recordings)
tested 60- and 120-second versions from 12 more camera sources.
On each set the adaptive check located 14 of 14 three-frame insert
occurrences, up from 2 of 14 with fixed windows. Both retained six
of six clean re-encodes. In the two-minute trial cold CPU rose from
3.95 to 11.75 seconds and the fresh catalog fell from 132 to 64 KiB.
Independent creator review of real decisions for #31 was not done. It
would include subtle edits and differences between previews and masters.

The [bounded edit check](accuracy.md#bounded-edit-checks) is available
in the CLI, batch jobs and the private evaluator. Both new-source trials
kept eight of eight full re-encodes and located 16 of 16 short edits.
On native DJI copies the extra pass increased cold CPU from 5.98 to
14.96 seconds. The repeat used 0.076 CPU seconds. Keep this optional
and review both originals. Human judgments and creator timing are missing.

The [earlier camera controls](accuracy.md#changed-endings-on-camera-previews)
found all eight exact copies without false positives. Aligned sampling
found all eight re-encodes and also flagged all 16 pairs with changed
endings. A second sample confirmed that a single late frame can miss
short edits. See the [scan, CPU and cache measurements](walkthrough.md#preparing-a-second-camera-sample-for-gemma)
for the 16-clip Gemma input.

The [worksheet check](../development/creator-trial.md#check-labels-against-the-recordings)
for #31 rejects a stale label after a same-size replacement outside
the exact groups. Independent creator labels are missing.

The [timed browser trial](../development/creator-trial.md#use-the-timed-player) checks a
creator's claimed goal against the labeled keeper and exact copies.
[Scripted camera passes](walkthrough.md#timed-review-rehearsal) verified
the controls and recording costs. The [USB rehearsal](walkthrough.md#first-frame-and-usb-reads)
measured 7,418,880 bytes during preparation and 2,310,144 bytes across
the first two passes. Independent timing, label accuracy and offline
retrieval were not verified.

On the [physical USB camera trial](walkthrough.md#camera-previews-on-a-physical-usb-drive),
each assisted pass found the same one eligible exact copy per set.
Median CPU was 0.100 s with automatic analysis and 1.042 s with full
analysis. Keep automatic analysis as the default. Full analysis added
no suggestions on these eight preview copies. Shared preparation used
0.321 CPU seconds at the median, including the light scans.

The [browser replay of agent decisions](walkthrough.md#browser-replay-of-agent-decisions)
ran eight passes on internal storage, crossing both set assignments
and starting orders. With full evidence enabled, median replay wall
time was 9.8284 s manual and 10.8441 s assisted. The same verified
copies gave 41,380,268 logical bytes across the two sets, with zero
physical reclamation. Creator timing and USB reads during creator
review were not measured.

| Issue | Implemented | Evidence or remaining check |
| --- | --- | --- |
| [#29](https://github.com/kurok/pyvidsort/issues/29) | [Local-only suggestions](../guide/local-tags.md), opt-in model checks and budgets | [Eight tag frames reused](test-history.md#shared-sample-benchmark) without new video decoding. [Sampled memory limit](test-history.md#model-memory-guard) interrupted six blocked requests on macOS and Linux. [Live Gemma 4 on MLX](test-history.md#live-mlx-check) passed with both models. With [constrained output](test-history.md#constrained-mlx-output), both completed four camera clips and reused all four on repeat. Live Ollama remains untested. |
| [#30](https://github.com/kurok/pyvidsort/issues/30) | [E4B with selective 31B review](../guide/local-tags.md#e4b-first-with-selective-31b-review), [proposal review](../guide/local-tags.md#review-before-adding-keywords), edits, dismissals, undo and private evaluation | [Trial checks](test-history.md#selective-gemma-checks) verify the producer for each clip. Independent creator labels and timed manual and assisted trials were [not done](../decisions/0054-unverified-closure.md). |
| [#31](https://github.com/kurok/pyvidsort/issues/31) | [Private footage measurements and reproducible generated walkthrough](walkthrough.md) | 16 private clips analyzed read-only. Peak observed work files totaled 442,936 bytes. [Four disposable versions](walkthrough.md#offline-replay-on-disposable-camera-previews) verified a scripted byte target and offline recall on APFS and exFAT. USB reads during a creator trial, human review time and accuracy on independently labeled camera footage were [not measured](../decisions/0054-unverified-closure.md). |

For [#30](https://github.com/kurok/pyvidsort/issues/30), the browser can
review one suggestion across checked clips. The [trial scorer](tagging.md#measure-usefulness-privately)
accepts a standalone manual baseline and verifies approved labels in a
paired export. It also rejects [conflicting file hashes](../decisions/0030-tag-trials.md#file-identity-in-exported-tag-trials)
and reports how many clips had comparable hashes. Offline searches on
generated clips agree with the scorer.
The [inference cost report](test-history.md#measuring-inference-before-review)
measured both Gemma 4 models on four recordings. The
[guided trial](tagging.md#guided-browser-trial) collects independent
labels separately and measures both methods. The
[scripted checks](test-history.md#guided-tagging-checks) exercise the
workflow, including Undo on a previously confirmed clip. The trial
reopens clips with restored proposals before accepting the final pass.
On [16 additional recordings](tagging.md#can-tags-find-the-source-clip),
E4B uniquely retrieved 9 source clips in 25.4 seconds of inference and
31B retrieved 6 in 127.9 seconds. The larger model tied for first six
times. Real creator timings and independent labels are missing.

The [combined terrain comparison](tagging.md#combined-terrain-review)
for [#30](https://github.com/kurok/pyvidsort/issues/30) and
[#31](https://github.com/kurok/pyvidsort/issues/31) covers 32 recordings.
V5 kept all 256 unrelated v3 pairs, recovered four water or trail
matches and removed nine incorrect landscape matches. Overall F1
rose from 0.850 to 0.868. Exact offline searches stayed at 3 of 24.
The [combined policy](../decisions/0047-gemma-combined.md) is optional
because it took 99 seconds longer. Look for fresh positive examples
of water and trails in future creator trials. The 12 reserved clips
had none by majority vote.

## Latest merge verification

On 23 December 2026 we verified the merge parents and file trees through
[`71ab3f7`](https://github.com/kurok/pyvidsort/commit/71ab3f71248ddbc6ccbf432bff76f83aea20829c).
The [roadmap check](../development/testing.md#verify-the-github-roadmap) counted
27 of 30 implementation issues complete and 114 of 119 criteria checked.
Two criteria were unchecked on #2, one on #30 and two on #31. Scripted reviews
cannot establish how much time a creator saves or which moments matter.

| Change | Automated verification |
| --- | --- |
| [#74](https://github.com/kurok/pyvidsort/pull/74) · Adaptive LRF checks | Located 28 of 28 known short insert occurrences across two sets, compared with 4 of 28 using fixed windows. [Folder measurements](accuracy.md#original-recordings-and-resource-costs) include the additional first-pass CPU cost. |
| [#75](https://github.com/kurok/pyvidsort/pull/75) · Private benchmark | Incomplete stages return a failure status. The eight-clip rehearsal found one exact group with no false exact matches, protected losses or source changes. The offline selection replayed at 2 s. |
| [#76](https://github.com/kurok/pyvidsort/pull/76) · Timed review | A pending In mark survives navigation and blocks a premature finish. Interrupted or mismatched reviews earn no time advantage. The organizer and [timed player](../development/creator-trial.md#use-the-timed-player) passed generated checks. |
| [#77](https://github.com/kurok/pyvidsort/pull/77) · Guided tags | Consecutive roster and clip failures recovered without replaying a write. Both [local Gemma checks](test-history.md#guided-tagging-checks) verified search with the test media offline. |
| [#78](https://github.com/kurok/pyvidsort/pull/78) · Roadmap | Checked the complete issue export against the tracker and milestone lists. |
| [#79](https://github.com/kurok/pyvidsort/pull/79) · Sample inventory | Selecting 16 of 216 recordings used [0.00694 CPU seconds](walkthrough.md#selecting-a-small-sample), down from 0.01738, with a 32 KiB inventory. |
| [#80](https://github.com/kurok/pyvidsort/pull/80) · Automated lookup | The [rendered-frame check](test-history.md#timed-offline-lookup) selected and replayed all six camera controls without requesting offline media. |
| [#81](https://github.com/kurok/pyvidsort/pull/81) · Evidence validation | Both [local model checks](test-history.md#guided-tagging-checks) passed with vocabulary and frame-count checks on proposal reports. |
| [#82](https://github.com/kurok/pyvidsort/pull/82) · Visual processing | Matching 61,920 five-anchor candidates used 35.677 ms of median CPU in optimized Python and 1.835 ms in Rust. Both produced the same 50 pairs and evidence. |
| [#83](https://github.com/kurok/pyvidsort/pull/83) · macOS decoding | All four runs on [216 camera recordings](accuracy.md#switching-decoders-on-216-recordings) produced the same pair evidence. VideoToolbox used more peak memory on the first pass. |
| [#84](https://github.com/kurok/pyvidsort/pull/84) · Timed comparison | A generated pair opened at 2.4 s and 1.3 s. Chrome ignored stale seeks after navigation, closing and repinning. |
| [#85](https://github.com/kurok/pyvidsort/pull/85) · Tag export identity | An ordinary export had zero hash matches, a portable export had one, and changing the worksheet digest stopped scoring without disclosing the path. |
| [#86](https://github.com/kurok/pyvidsort/pull/86) · Matched workloads | A difference in required keepers suppressed a false six-second saving. Repeated fields stopped scoring across seven private input files. |
| [#87](https://github.com/kurok/pyvidsort/pull/87) · Inference costs | Both local Gemma models completed four camera clips. Four altered model or prompt reports were refused. |
| [#88](https://github.com/kurok/pyvidsort/pull/88) · Prepared folder rehearsal | Chrome played the displayed order on generated sets. Both assignments passed on eight camera copies with no source changes. |
| [#89](https://github.com/kurok/pyvidsort/pull/89) · Preparation cost | Eight paired [USB camera rehearsals](walkthrough.md#camera-previews-on-a-physical-usb-drive) verified the same duplicate credit in both analysis modes. Preparation included both light scans. |
| [#90](https://github.com/kurok/pyvidsort/pull/90) · Diagnostics | [Redacted reports](../development/testing.md#check-local-capabilities) distinguished the Rust backend, missing tools and invalid work directories. |
| [#91](https://github.com/kurok/pyvidsort/pull/91) · Agent labels | A [three-agent reference](tagging.md#blind-agent-tag-comparison) yielded 139 clip and tag pairs. Raw F1 was 0.721 for E4B and 0.842 for 31B. |
| [#92](https://github.com/kurok/pyvidsort/pull/92) · Editorial simulation | [Four reviewers](../development/creator-trial.md#simulated-editorial-choices) kept every distinct recording. Three of eight marks overlapped part of the reference interval. |
| [#93](https://github.com/kurok/pyvidsort/pull/93) · Browser replay | [Eight scripted passes](walkthrough.md#browser-replay-of-agent-decisions) checked both orders and set assignments. Manual and assisted passes gave the same logical copy credit. |
| [#94](https://github.com/kurok/pyvidsort/pull/94) · Selective Gemma review | [The original policy](tagging.md#selective-review-results) sent six of 16 clips to 31B. Sequential workers verified shutdown and reused all completions. |
| [#95](https://github.com/kurok/pyvidsort/pull/95) · Coverage review | [Stable E4B labels](tagging.md#checking-stable-e4b-labels) triggered two additional reviews in the general sample. The targeted four-clip comparison recovered seven reference terms. |
| [#96](https://github.com/kurok/pyvidsort/pull/96) · Worker CPU and release | [Paired runs](tagging.md#cpu-and-memory-on-identical-inputs) used 5.0% less CPU on the 16-clip sample. Repeated handoffs completed on all four previously interrupted clips. |
| [#97](https://github.com/kurok/pyvidsort/pull/97) · Evidence prompt | [Matched v2 and v3 searches](tagging.md#evidence-prompt-comparison) gained one exact query on 16 clips but lost the only correct water result. |
| [#98](https://github.com/kurok/pyvidsort/pull/98) · Terrain prompt | [V4 improved the three focus terms](tagging.md#water-trail-and-landscape) on 20 clips but missed other subjects, so v3 remained the default. |
| [#99](https://github.com/kurok/pyvidsort/pull/99) · Combined tagging | [V5 preserved unrelated tags](tagging.md#combined-terrain-review) on 32 clips and reduced extra landscape matches from 11 to two. |
| [#100](https://github.com/kurok/pyvidsort/pull/100) · Community setup | When this was merged, the contributor checks covered Python 3.9 and 3.14, the installed wheel and its license. Since [#144](https://github.com/kurok/pyvidsort/pull/144), [CI](../../CONTRIBUTING.md#before-opening-a-pull-request) uses Python 3.14 only, and Python 3.9 is [checked locally](../development/testing.md#verify-the-python-distribution). |
| [#101](https://github.com/kurok/pyvidsort/pull/101) · Native build | The merged tree matches the reviewed maturin requirement update. |
| [#102](https://github.com/kurok/pyvidsort/pull/102) · Offline selections | [Library reconnect](../guide/library.md#reconnect-a-selected-clip) reopened six scripted LRF selections inside their tagged ranges. |

For #82 with the [Rust extension](../decisions/0040-native-visual.md), macOS
Python 3.14 discovered 558 tests, passed 553 and skipped five optional
metadata tests. Docker Desktop core used Python alone, passing 533 of
558 with 25 skips. Its separate metadata image passed all eight tests,
including the five skipped on macOS. The suites overlap. All eight
extension integration tests passed on macOS Python 3.9 and 3.14, and
all seven Rust tests passed. The [measurements](accuracy.md#rust-comparison-costs)
cover matching, edit signatures, memory and the full adaptive command.

The [VideoToolbox checks](../development/testing.md#videotoolbox-checks) passed
the generated boundary edit and repeat on macOS. The 51 focused
tests passed with each setting. All 98 integration and regression
tests passed with the option enabled and the generated edit check
also passed without Rust. The [216-recording trial](accuracy.md#switching-decoders-on-216-recordings)
returned identical pair evidence after changing decoder requests
and on both cached repeats. Docker Desktop's ARM64 Python suite
passed 543 of 568 with 25 skips and the metadata image passed all
eight tests. The Linux checks exercise the software path.

### Earlier verification at 4aa4678

On 2026-12-22, [`4aa4678`](https://github.com/kurok/pyvidsort/commit/4aa467843bd309386e89b2ffaf89ba09e47c2b04)
on `main` matched the files tested together. We verified the source and
target commits for each merge.

- [#57](https://github.com/kurok/pyvidsort/pull/57) keeps earlier tags
  searchable when a drive change stops mid-scan.
- [#58](https://github.com/kurok/pyvidsort/pull/58) reopens pending
  suggestions after Undo during guided tagging.
- [#61](https://github.com/kurok/pyvidsort/pull/61) landed through
  [#59](https://github.com/kurok/pyvidsort/pull/59). Reviewers can
  evaluate visual and technical cues after reaching the storage goal.
  The study records first-frame latency and separates shared USB reads
  from each review pass.
- [#60](https://github.com/kurok/pyvidsort/pull/60) leaves a recoverable
  record if a keeper or archived file changes during paired quarantine.
- [#62](https://github.com/kurok/pyvidsort/pull/62) fixes an intermittent
  MKV export refusal found after the first five merges. The
  [metadata checks](test-history.md#embedded-keyword-compatibility)
  distinguish a padded track ID from a tag that changed tracks.

| Check repeated on main | Passed | Skipped | Failed |
| --- | ---: | ---: | ---: |
| macOS ARM64 · Python 3.14 | 417 | 5 | 0 |
| macOS ARM64 · system Python 3.9 | 375 | 47 | 0 |
| Docker Desktop · Linux ARM64 core | 403 | 19 | 0 |
| Docker Desktop · Linux AMD64 focused tests | 97 | 5 | 0 |
| Docker Desktop · Linux ARM64 metadata | 8 | 0 | 0 |

Both macOS suites and the ARM64 core suite each discovered 422 tests.
The suites overlap. The metadata container exercised the five optional
tests skipped on Python 3.14. Chrome passed review, recovery and purge.
The focused AMD64 run covered timed review, USB counters, matched sets,
guided tagging, scan interruptions, cleanup plans and export preflight.
The eight metadata tests also passed in a separate AMD64 container on
the identical files before the merge.

All 44 generated files matched their original hashes after the
[controlled USB unmount](macos-validation.md#interrupted-root-changes).
The [scripted USB review](walkthrough.md#first-frame-and-usb-reads)
measured 9,729,024 whole-disk bytes read across preparation and both
passes. A separate purge on a disposable APFS image freed 9,388,032
bytes. The [remaining checks](#remaining-release-checks) require
independent creator observations.

## Historical verification · ee06b75

On 2026-12-22 the merged files on [`ee06b75`](https://github.com/kurok/pyvidsort/commit/ee06b750440621d924a50127f866265189379d72)
matched the tested integration. Each merge retained the expected source
and target commits. The stacked changes landed together.

| Area | Merged work |
| --- | --- |
| Recovery | [#55](https://github.com/kurok/pyvidsort/pull/55) into [#51](https://github.com/kurok/pyvidsort/pull/51) rechecked active folders, protections, survivors and the master decision before permanent removal. |
| USB inventory | [#48](https://github.com/kurok/pyvidsort/pull/48) preserved tags during interrupted rescans. [#52](https://github.com/kurok/pyvidsort/pull/52) excluded protected recordings from savings. [#53](https://github.com/kurok/pyvidsort/pull/53) recorded six read-only USB scans. |
| Creator trials | [#49](https://github.com/kurok/pyvidsort/pull/49) added guided tagging. [#54](https://github.com/kurok/pyvidsort/pull/54) into [#50](https://github.com/kurok/pyvidsort/pull/50) added timed review on matched sets. Scripted runs cannot establish human performance. |

| Check repeated on main | Passed | Skipped | Failed |
| --- | ---: | ---: | ---: |
| macOS ARM64 · Python 3.14 | 399 | 4 | 0 |
| macOS ARM64 · system Python 3.9 | 359 | 44 | 0 |
| Docker Desktop · Linux ARM64 core | 386 | 17 | 0 |
| Docker Desktop · Linux AMD64 focused tests | 188 | 0 | 0 |
| Docker Desktop · Linux ARM64 metadata | 6 | 0 | 0 |

The first three suites each discovered 403 tests. The focused runs overlap
with them. The metadata container covered the four optional tests skipped
on Python 3.14. Chrome passed review, recovery and purge. A disposable
APFS image preserved the original through [late hold recovery](macos-validation.md#late-hold-after-purge-staging).
A separate paired purge freed 9,388,032 bytes on the image. The exFAT
image refused staging. This earlier run used no physical disconnect.

## Verification snapshot

The post-merge run used [`a388a23`](https://github.com/kurok/pyvidsort/commit/a388a23c847a6286feb2387ea16d27bb607452cb)
on `main`. Each merge produced the same files as the pre-merge integration
test. [#33](https://github.com/kurok/pyvidsort/pull/33) supplied the shared
samples used by [#37](https://github.com/kurok/pyvidsort/pull/37).
The remaining merges covered [cleanup holds and survivors](https://github.com/kurok/pyvidsort/pull/35),
[offline replay](https://github.com/kurok/pyvidsort/pull/34),
[interrupted inventories](https://github.com/kurok/pyvidsort/pull/36),
[disk reads](https://github.com/kurok/pyvidsort/pull/38) and
[group keyword review](https://github.com/kurok/pyvidsort/pull/39).

| Environment | Passed | Skipped | Failed |
| --- | ---: | ---: | ---: |
| macOS ARM64 · Python 3.14 | 310 | 4 | 0 |
| macOS ARM64 · system Python 3.9 | 272 | 42 | 0 |
| Docker Desktop · Linux AMD64 full | 310 | 4 | 0 |
| Docker Desktop · Linux ARM64 core | 299 | 15 | 0 |

Each run discovered the same 314 tests. The separate metadata container
passed all six checks, including the four requiring optional media tools.
The core and system Python environments skip additional optional features.
These runs overlap. See [Testing](../development/testing.md) for setup and commands.

Chrome and Chromium passed review, recovery and purge. A generated
four-clip walkthrough found one exact pair and both expected visual
matches. Offline search made zero media requests. Playback resumed
at the marked range after reconnect, and source files stayed unchanged.
The [macOS image run](macos-validation.md#post-merge-recovery-check)
recovered the master and LRF and measured 9,379,840 bytes of net space
after separate APFS purges. The tested exFAT driver blocked cleanup.

Ruff, JavaScript syntax checks and the offline wheel install passed.
Installed Python modules and browser assets matched the checkout.
