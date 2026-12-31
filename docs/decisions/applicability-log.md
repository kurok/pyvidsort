# Applicability log

This log lists changes that left the [decision records](README.md) intact. Each
entry names the records that apply and the checks that were made. New entries
go at the top. Earlier counts describe the project on the date shown.

- 31 December 2026 · [Keyword fragments](0012-creator-library.md#find-a-keyword-by-part-of-its-name)
  use the same [matching shots](0079-same-range-search.md) as the
  counts panel. Checks cover the CLI option inventory, rare terms,
  unchanged clip results and redacted output.

- 31 December 2026 · [Storage goal coverage](0017-storage-review.md#locate-the-first-row-that-covers-the-goal)
  keeps [cleanup planning](0016-frozen-plans.md) separate. Checks
  cover equality, excess, limited queues, missing goals and navigation
  to a later page.

- 31 December 2026 · [Offline verification costs](0075-offline-search-errors.md#measure-offline-search-verification-separately)
  retain the [timed pass boundaries](0064-measuring-trial-passes.md).
  Checks cover manual and paired reports, omitted measurements
  and separate totals in the terminal.

- 31 December 2026 · [Keywords on each shot](0079-same-range-search.md#check-keywords-on-each-shot)
  use the [filtered export](0013-batches-and-exchange.md#export-matching-ranges)
  selection order. Checks cover mixed labels, the first matching
  start, invalid filters and the ranges included in the output.

- 31 December 2026 · [Matching shot buttons](0065-offline-range-choice.md#show-only-matching-shots)
  use the [returned range indexes](0079-same-range-search.md#all-matching-ranges).
  The browser check covers playback order, offline selection and
  the return to an online clip.

- 31 December 2026 · [Rejections without credit](0037-timed-review.md#explain-rejections-without-credit)
  use the existing [review debrief](0063-creator-trial-evidence.md#review-outcomes-before-feedback).
  Synthetic decisions check overlapping holds, missing keepers and
  clips outside labeled groups.

- 31 December 2026 · [Costs per reviewed GiB](0063-creator-trial-evidence.md#cost-per-reviewed-gib)
  use the [timed review](0037-timed-review.md) credit rules. Checks
  distinguish a measured zero from missing credit and cover older
  reports without rates.

- 31 December 2026 · [Missed visual pairs](0070-paired-source-accuracy.md#account-for-missed-visual-pairs)
  retain the [private report](0067-private-trial-reports.md) boundary.
  Checks cover weak and insufficient evidence, empty denominators,
  overlapping candidates and separate results for each source.

- 31 December 2026 · [Guided lookup progress](0023-offline-reference.md#progress-in-a-guided-lookup)
  keeps [trial reports](0067-private-trial-reports.md) free of viewing
  history. Browser checks exercise filtered results, repeated previews
  and explicit confirmation on generated clips.

- 31 December 2026 · [Benchmark summaries](0077-repeat-scan-costs.md#display-stage-costs)
  preserve [coverage requirements](0051-trial-coverage.md). Checks
  cover missing samples, signed differences, unchanged JSON output
  with the display enabled and retry advice for incomplete comparisons.

- 31 December 2026 · [Shot duration limits](0079-same-range-search.md#filter-by-shot-duration)
  use [the existing export order](0013-batches-and-exchange.md#export-matching-ranges).
  Focused checks cover fractional endpoints, invalid bounds and the
  effect of handles on exported times.

- 31 December 2026 · [Range contributions to search](0075-offline-search-errors.md#measure-the-effect-of-range-keywords)
  reuse the [tag trial](0030-tag-trials.md) exports. Checks cover
  repeated keywords, recovered and unexpected clips, offsetting
  gains and losses, and private aggregate output.

- 31 December 2026 · [Filtered range exports](0013-batches-and-exchange.md#export-matching-ranges)
  reuse [same-range matches](0079-same-range-search.md#all-matching-ranges)
  and checked clip revisions. Focused tests cover text and tags,
  time handles, early refusal of blank filters, invalid selections
  and omitted private notes.

- 31 December 2026 · [Pause at range end](0065-offline-range-choice.md#pause-after-playing-a-saved-range)
  keeps the checked reconnect and [local player](0008-web-review.md).
  Focused browser checks cover continuing after a stop and changing
  the selected range. Playback alone never changes a mark.

- 31 December 2026 · [Range label edits](0082-range-label-edits.md)
  use [versioned metadata](0012-creator-library.md) and leave the
  [whole-clip correction](0081-library-keyword-correction.md) separate.
  Focused checks cover stale edits, label scope and undo.

- 31 December 2026 · [All matching ranges](0079-same-range-search.md#all-matching-ranges)
  keep [offline range choice](0065-offline-range-choice.md) intact.
  Focused CLI and library checks cover playback order, selection of
  a later hit and one result per clip.

- 31 December 2026 · [Review preflight](0080-review-preflight.md)
  uses the existing [workload counts](0066-review-goal-counts.md)
  and [comparison rules](0053-review-comparisons.md). Organizer
  tests cover the result of a mismatch and refusal after source changes.

- 31 December 2026 · [Preview on selection](0023-offline-reference.md#preview-on-explicit-selection)
  reuses saved frames and preserves [reconnect verification](0065-offline-range-choice.md).
  The library and guided lookup checks use generated clips. Explicit
  confirmation and the distinction between scripted and human trials remain.

- 30 December 2026 · [Search within one range](0079-same-range-search.md)
  reuses [versioned labels](0012-creator-library.md) and the existing
  [reconnect checks](0065-offline-range-choice.md). The CLI and
  browser tests distinguish a matching range from terms spread
  across a clip.

- 31 December 2026 · [Library correction](0081-library-keyword-correction.md)
  extends [guided correction](0052-tag-corrections.md) to the regular
  browser. Both use the same versioned preview. Focused checks cover
  changing one word and preserving other labels through undo.

- 31 December 2026 · [Keyword counts](0012-creator-library.md#keyword-counts-in-search-results)
  reuse [matching range indexes](0079-same-range-search.md#all-matching-ranges)
  and versioned labels. Focused tests cover counting across pages
  and repeated terms. The display option leaves collections intact.

- 31 December 2026 · [Saved keyword availability](0012-creator-library.md#saved-keyword-availability)
  follows the current clip version and includes saved ranges. Focused
  checks cover missing and damaged labels, pending suggestions,
  offline search and reconnect. No new collection fields are needed.

- 31 December 2026 · [Reference keyword coverage](0063-creator-trial-evidence.md#check-keyword-coverage)
  uses the existing [tag validation](0030-tag-trials.md).
  [Focused tests](../../tests/test_observe_tags.py) check normalized
  counts and keep the default verification output unchanged.

- 31 December 2026 · [Tag accuracy](0030-tag-trials.md#measure-whole-clip-accuracy)
  reuses the [review outcomes](0071-tag-review-outcomes.md) and keeps
  [search errors](0075-offline-search-errors.md) separate. Scorer and
  summary tests cover empty predictions, measured zeros and edits.

- 30 December 2026 · The [saved frame grid](0078-saved-frame-grid.md)
  reuses [opt-in JPEGs](0023-offline-reference.md) and keeps
  [reconnect verification](0065-offline-range-choice.md) separate.
  [Library checks](../../tests/test_reconnect_selection.py) cover
  stale IDs and group limits. The browser check uses generated clips.

- 30 December 2026 · [Saved frame filters](0023-offline-reference.md#filter-on-local-frame-availability)
  use the existing cache entry checks for the CLI and web library.
  [Reconnect](0065-offline-range-choice.md) still checks the selected
  clip and range. The filter neither creates pictures nor changes
  [eviction](0029-preview-eviction.md).

- 30 December 2026 · [Moments in rescued clips](0072-review-moment-coverage.md#moments-in-rescued-clips)
  use the existing [timed review](0037-timed-review.md) decisions.
  [Scorer checks](../../tests/test_review_trial.py) and
  [debrief checks](../../tests/test_observe_review.py) cover exact
  groups, missing labels and multiple moments in a single rescue.

- 30 December 2026 · [Tagging summaries](0030-tag-trials.md#summarize-completed-trials)
  use the existing [offline search counts](0075-offline-search-errors.md)
  and [pass measurements](0064-measuring-trial-passes.md).
  [Synthetic checks](../../tests/test_observe_tags.py) cover output
  separation, mixed search outcomes and optional memory sampling.

- 30 December 2026 · [Pinned frame comparison](0023-offline-reference.md#compare-two-saved-frames-in-the-library)
  keeps a single browser snapshot and leaves [cache eviction](0029-preview-eviction.md)
  unchanged. The [reconnect check](../development/testing.md#local-browser-review)
  compares pixels from two generated frames while the media is offline.

- 30 December 2026 · [Review outcomes before feedback](0063-creator-trial-evidence.md#review-outcomes-before-feedback)
  reuse [timed review scores](0037-timed-review.md) and [moment coverage](0072-review-moment-coverage.md).
  [Debrief tests](../../tests/test_observe_review.py) check incomplete
  goals, available comparisons and the distinction between missing data
  and measured zero. These checks collect no creator observations.

- 30 December 2026 · [Offline search errors](0075-offline-search-errors.md)
  use the [tag trial](0030-tag-trials.md) search rules and preserve the
  [paired comparison](0064-measuring-trial-passes.md). The generated
  [two-catalog check](../../tests/test_tag_workflow.py) exercises a
  range that adds an unexpected clip to an otherwise exact search.

- 30 December 2026 · [Repeat costs](0077-repeat-scan-costs.md) preserve
  the [coverage checks](0051-trial-coverage.md) and use only
  [stage samples](0064-measuring-trial-passes.md) for memory differences.
  The [benchmark fixtures](../../tests/test_benchmark_coverage.py) keep
  missing readings distinct from measured zero.

- 30 December 2026 · [Paired search errors](0075-offline-search-errors.md#compare-errors-across-passes)
  follow [the same reference and range rules](0030-tag-trials.md).
  The [scorer tests](../../tests/test_tag_workflow.py) distinguish
  different missed clips when the totals agree. The standalone
  [manual baseline](0076-guided-manual-tagging.md) stays independent.

- 30 December 2026 · [Guided manual tagging](0076-guided-manual-tagging.md)
  reuses [tag scoring](0030-tag-trials.md), [private report publication](0067-private-trial-reports.md)
  and the [offline error counts](0075-offline-search-errors.md). The
  [trial tests](../../tests/test_observe_tags.py) cover mode selection,
  worksheet checks and offline agreement without a model.

- 30 December 2026 · [Firefox for two creator trials](0074-firefox-creator-trials.md)
  retains the [offline lookup](0023-offline-reference.md) request restrictions
  and the [labeling](0069-guided-accuracy-labels.md) worksheet format.
  The required browser job includes the lookup module because its
  launch tests exercise the Chromium path override.
  Both [generated checks](../development/testing.md#try-the-two-firefox-workflows)
  passed in a Linux container. The macOS browser could not open its
  temporary profile. No independent observations were collected.

- 30 December 2026 · [Guided replay timing](0023-offline-reference.md#replay-timing-after-reconnect)
  uses the existing video frame callback after the disposable volume
  returns. The [lookup checks](../../tests/test_lookup.py) keep timing
  independent of the selected clip and the verified media range.
  [Browser selection](0074-firefox-creator-trials.md) is unchanged.

- 30 December 2026 · [Stage memory for accuracy scoring](0073-accuracy-stage-memory.md)
  uses [0064](0064-measuring-trial-passes.md) with the paired comparison
  in [0070](0070-paired-source-accuracy.md). A four-clip check produced
  readings in all seven stages. Restricted process access gave unavailable
  peaks and differences. The readings provide no creator evidence.

- 30 December 2026 · [Moment coverage](0072-review-moment-coverage.md)
  extends [0037](0037-timed-review.md) without changing the scoring of a
  full mark or the credit for reviewed copies. Synthetic cases separated
  adjacent marks, overlapping marks, gaps and contact at an endpoint.
  No creator observation was collected.

- 30 December 2026 · [Browser review](0008-web-review.md) keeps its
  production shutdown behavior. The [test server](../../tests/test_web.py)
  waits for handlers before temporary catalog removal. The regression
  covers a pending request after its client disconnects.

- 30 December 2026 · [Tag review outcomes](0071-tag-review-outcomes.md)
  keep the evidence checks of [0030](0030-tag-trials.md) and the search
  rules of [0064](0064-measuring-trial-passes.md). Synthetic tests tracked
  exchanged errors at equal totals, normalized spelling and range-only
  keywords. No private labels or model calls were needed.

- 30 December 2026 · [Paired source accuracy](0070-paired-source-accuracy.md)
  builds on [0035](0035-aligned-comparison.md), [0067](0067-private-trial-reports.md)
  and [0069](0069-guided-accuracy-labels.md). With five generated clips,
  one shared exact check found the copy pair. Both passes found the same
  five expected visual pairs. The private report matched stdout and the
  sources were unchanged. No creator observation was collected.

- 30 December 2026 · The [direct USB recovery trials](../results/macos-validation.md#direct-usb-recovery-trials)
  leave [0011](0011-volume-capabilities.md) as it is. The driver for Mac OS
  Extended (Journaled) reported exclusive rename support on a physical USB drive,
  and all four recovery cases returned or kept the original bytes. Power loss
  during a write stays untested.

- 30 December 2026 · [Guided accuracy labels](0069-guided-accuracy-labels.md)
  use the sample and version checks of [0035](0035-aligned-comparison.md)
  and the private file creation rules of [0067](0067-private-trial-reports.md).
  Chrome kept a reference at 2 seconds, blocked a group conflict and
  required confirmation after a correction. The generated check confirmed
  three of four clips and skipped one. Focused tests covered cancellation,
  redirection and changed inputs. No creator evidence was collected.

- 30 December 2026 · [Benchmark system details](0068-benchmark-system-info.md)
  preserve the coverage checks in [0051](0051-trial-coverage.md) and the
  timing boundaries of [0064](0064-measuring-trial-passes.md). Six scan
  passes on a generated clip on macOS completed without source changes.
  Focused tests covered default omission, unrecognized labels and missing
  memory readings. The USB trials remain deferred.

- 30 December 2026 · [Private trial reports](0067-private-trial-reports.md)
  extend [0063](0063-creator-trial-evidence.md). A scripted Chrome review
  saved exactly the JSON printed on stdout, with mode 0600 and no change to
  the generated sources. Focused tests covered both tagging modes, debrief
  answers, replaced folders and output collisions. A library regression
  interrupted a request during JSON output and verified that the diagnostic
  went to stderr. The five creator criteria
  in [0054](0054-unverified-closure.md) remain unverified.

- 30 December 2026 · [Review goal counts](0066-review-goal-counts.md)
  extend [0053](0053-review-comparisons.md). Generated sets with equal
  totals and minimum counts exposed different chances of finishing with
  one copy or one group. Checks covered organizer holds and scoring
  past reviews without revealing any clips. The observation requirements
  in [0054](0054-unverified-closure.md) still apply.

- 30 December 2026 · [Offline range choice](0065-offline-range-choice.md)
  extends [0049](0049-creator-rehearsals.md). Chrome paused at the default
  and alternative start times on generated clips without requesting media
  offline. Focused tests rejected stale selections and checked that the
  files and catalog stayed unchanged. This adds no creator observations.

- 30 December 2026 · [Trial measurements](0064-measuring-trial-passes.md)
  extend [0030](0030-tag-trials.md) and [0037](0037-timed-review.md).
  Generated local scans and a Chrome rehearsal produced separate memory
  readings. Paired scoring distinguished searches gained and lost despite
  equal totals. Checks covered missing observers and failures during a pass.
  [0034](0034-runtime-memory.md) still governs the local model limit.
  Under [0054](0054-unverified-closure.md), the five missing observations
  remain unchecked.

- 30 December 2026 · [Local creator trials](0063-creator-trial-evidence.md)
  keep the observation rules of [0023](0023-offline-reference.md),
  [0030](0030-tag-trials.md) and [0037](0037-timed-review.md). Focused
  checks covered changed inputs, skipped feedback and report collisions.
  A scripted Chrome lookup on four generated clips replayed the target
  range with zero offline media requests. The owner-only report matched
  stdout. Under [0049](0049-creator-rehearsals.md) and
  [0054](0054-unverified-closure.md), all five creator criteria remain
  unverified. The USB cases are deferred.

- 30 December 2026 · The [USB drive check](../development/testing.md#check-a-usb-drive-before-recovery-trials)
  reuses the macOS capability query in [0011](0011-volume-capabilities.md).
  It stops before creating trial files. A passing report grants no approval
  for a move or removal. Preparation repeats the checks and keeps the
  confirmations required by [0009](0009-reversible-cleanup.md) and
  [0010](0010-permanent-purge.md). Focused tests covered a reported pass,
  refusal, symlink loops and incompatible modes. The [Finder trial](../results/macos-validation.md#finder-trash-and-put-back-on-a-local-image)
  confirmed that a file in Trash still blocks closure and remains recoverable
  after Put Back. The four direct USB tests remain open.

- 30 December 2026 · All three [hosted jobs on main after #311](https://github.com/kurok/pyvidsort/actions/runs/52730823606)
  passed at `e0cc3bb`. This verifies the fixes under [0018](0018-local-proposals.md),
  [0021](0021-browser-batches.md) and [0050](0050-drive-workspace.md).
  The Linux jobs provide no evidence about macOS USB capabilities under
  [0011](0011-volume-capabilities.md).

- 30 December 2026 · The [volume of a saved search](../guide/commands.md#decide-tag-and-history)
  keeps record [0014](0014-verified-archives.md) in force. A command that changes,
  exports or copies clips refuses a volume that differs from the saved one. Tests
  cover the refusal for every such command. For a search without a volume and for
  the same volume, they cover `tag`. `find` and `review` can still replace the
  saved volume. No saved data changes.

- 30 December 2026 · The [hosted CI findings](https://github.com/kurok/pyvidsort/actions/runs/52720735993)
  retain [0018](0018-local-proposals.md). If Python can decode suggestion
  evidence but cannot safely encode it again, the pending suggestion
  is damaged and can be retried. The browser checks follow
  [0021](0021-browser-batches.md) and [0050](0050-drive-workspace.md).
  A damaged journal blocks a fresh selection and a preview of a selection
  made before the damage. The scan message test now uses the current
  drive availability check. The image fixture now models creation before
  attachment. The Python job gets 35 minutes to run the same checks
  after the previous 20-minute limit interrupted the suite.

- 30 December 2026 · The [USB-backed APFS trial](../results/macos-validation.md#usb-backed-apfs-recovery-after-ejection)
  follows [0009](0009-reversible-cleanup.md), [0010](0010-permanent-purge.md)
  and [0011](0011-volume-capabilities.md). Closure verified the survivor
  and credited zero bytes. A staged copy in macOS Trash blocked closure
  and was restored byte for byte. After a device number change, `--at-root`
  restored the original and a parent plan respected the nested volume.
  Exclusive moves were available only inside the image. Direct USB
  recovery and the Finder interface remain unverified.

- 30 December 2026 · The [physical scan comparison](../results/macos-validation.md#one-denied-read-and-a-disconnected-drive)
  confirms records [0001](0001-local-catalog.md) and [0060](0060-unreadable-clips.md).
  A denied read protected one clip. Loss of the read-only USB drive left
  the scan incomplete and both IDs available offline. Under
  [0011](0011-volume-capabilities.md), FAT32 failed the exclusive move
  check. The recovery cases under 0009 and 0010 remain open on hardware.

- 30 December 2026 · [Interrupted USB purge trials](../development/testing.md#prepare-an-interrupted-purge-on-usb)
  follow records 0009, 0010 and 0011. A contributor tool creates a private
  pair on a checked USB mount, keeps the journal on the Mac and uses the
  regular purge prompt. It stops at a generated file's removal or the final
  journal update. Closure and restore still require their own approvals.
  Local checks exercised both stops and cancellation. Physical reconnect
  and Finder Trash remain unverified.

- 30 December 2026 · [Manual CI runs](../development/testing.md#what-ci-does)
  follow [ADR 0048](0048-community-triage.md). The manual trigger reuses
  the same three jobs, read-only permissions and synthetic inputs as push
  and pull request runs. Physical tests stay local. The trigger does not
  enable Actions or supply a hosted test result.

- 30 December 2026 · Records 0009, 0010 and 0011 still govern recovery and
  filesystem capabilities. [ADR 0062](0062-generated-image-layouts.md) covers
  only the generated images used to test them. A flushed sample survived
  cloning and remount on APFS, journaled HFS+, exFAT and FAT32. A physical
  power loss remains untested.

- 30 December 2026 · [Disk image commands](https://github.com/kurok/pyvidsort/issues/293)
  retain records 0009, 0010 and 0011. Choose the available commands before
  creating a fixture. Match the generated image path to its whole disk before
  ejection. Preserve the folder if detachment cannot be confirmed. Disposable
  APFS and exFAT images passed a write, read-only remount and eject on macOS
  27.2.1. A changed-device rehearsal restored the original bytes. A mocked
  formatting failure left the image marked as possibly attached. Physical
  power loss remains untested.

- 30 December 2026 · [Failed light scans](https://github.com/kurok/pyvidsort/issues/293)
  still follow record [0060](0060-unreadable-clips.md). When a saved size is zero,
  the file stamp can show that the failed recording had content. Stale video
  metadata cannot clear that error. The regression checks a failed retry,
  refusal of Reject and a successful forced read. The schema is unchanged.
- 28 December 2026 · [Review and reliability fixes](https://github.com/kurok/pyvidsort/issues/293)
  keep the existing decisions in force. No catalog migration is needed.
  - Records 0005, 0007, 0013 and 0019 keep estimates advisory. Apply current creator
    holds after loading observations. Recompute earlier batch reports that lack this
    check. A partial overlap report names its limit.
  - Records 0010 and 0056 cover release previews. The preview names quarantine
    dependencies without changing holds or approving a purge.
  - Records 0009, 0016 and 0021 keep approval separate from selection. A replacement
    at a reserved name gets a refusal. An interrupted operation blocks the batch.
    A selectable row still needs full verification.
  - Records 0012, 0013, 0018 and 0058 cover earlier reasons, suggestion IDs and
    first-label failures. Redaction keeps counts and removes private text.
  - Records 0014 and 0050 cover damaged transfer records, mark evidence and catalog
    sizes. Refuse unsafe operations and show unknown totals when needed.
  - Records 0024, 0026 and 0055 cover interrupted scans, exclusive catalog access
    and labels tied to a recording. A command waits briefly for a page. Explicit
    unlock prevents a copied file descriptor from extending the lock. A probable
    rename is still only a hint and does not transfer a decision.
- 28 December 2026 · The [file protection fixes](https://github.com/kurok/pyvidsort/issues/293)
  keep the existing decisions in force.
  - Records 0009 and 0010 apply to markers added after a scan, including folder and
    sidecar markers. Live file identity and the saved state in quarantine can link a
    Keep mark to another path. A copied file with the same size alone does not qualify.
  - Record 0014 requires verified copies. The macOS archive asks the drive to store
    file contents before the rename. Linux already waits in `fsync`. A failed request
    leaves the temporary name. An unsupported request keeps the unconfirmed warning.
  - Record 0057 requires an unambiguous folder before a damaged entry can be retired.
    The checks include missing IDs, a claim from another volume and a claim that
    appears during confirmation.
  - Generated checks cover blocked moves and purges, original bytes after recovery,
    interrupted archive copies and safe retries. No physical power failure was tested.
- 28 December 2026 · The [macOS rehearsal helpers](https://github.com/kurok/pyvidsort/issues/293)
  still follow records 0009, 0010 and 0011. Ctrl-C waits for an image command
  to finish and for the helper to record the mount state. Detach targets the
  device that belongs to the exact generated image. If ownership or release
  is unclear the helper keeps the image. Tests simulate interrupted operations
  and a device that stays attached. No physical drive was involved.
- 28 December 2026 · The documents name commits by the IDs of the present history. No decision
  record changes.
  - The history was rewritten on 26 December 2026, so every commit got a new ID. Files, dates and
    titles of the commits stayed the same.
  - 14 old IDs on 25 lines were replaced, 9 of them in links that no longer opened. Two headings in
    the [release checks](../results/release-checks.md) contain such an ID, so links to them changed too.
  - 13 of the new IDs come from the saved list of old and new IDs. The last one replaces a commit of a
    pull request that was never on `main`: `db8a432` has the same change and the same program code.
  - Each new ID belongs to a commit on `main`.
- 28 December 2026 · [#162](https://github.com/kurok/pyvidsort/issues/162) separates
  [image results from physical USB checks](../results/macos-validation.md#direct-usb-recovery-trials).
  Records 0009, 0010 and 0011 still apply. The rehearsal stops a stalled command
  before detaching its images and reports an invalid response by command name
  ([#293](https://github.com/kurok/pyvidsort/issues/293)). The checks cover
  timeout, cancellation, malformed replies and cleanup without touching a physical drive.
  Under record 0055 the remount check now expects a label only on the new ID of
  the same recording. Replacement footage and identical copies at another path
  must not receive it.
- 25 December 2026 · No command prints a raw control character or a line break from a name, for
  [#201](https://github.com/kurok/pyvidsort/issues/201). No decision record changes.
  - `wording.safe` decides this for all commands. A name that can be printed stays as it is. Any
    other name appears in quotes with escapes. Errors and warnings go through it as a whole, so a
    message with a raw name in it appears in quotes too.
  - A message with real lines must be built with `Lines`. All other line breaks are escaped.
  - Lines of JSON inside of a text report, for example in `history`, get JSON escapes, so a script
    reads the same values. The output of `--json`, saved files and exit codes do not change.
  - `commands.py` still decides how a name appears in a command to copy.
  - A test takes the list of commands from the parser and runs each one with such names.
- 25 December 2026 · Every option and argument has a help text, for
  [#205](https://github.com/kurok/pyvidsort/issues/205).
  - Only texts change. A comparison of all parsers before and after showed the same options, defaults,
    choices and rules on Python 3.9 and 3.14.
  - [0009](0009-reversible-cleanup.md) and [0010](0010-permanent-purge.md) stay the same. The help of
    `quarantine`, `restore`, `purge` and `web` now says what moves or deletes a file, and that you
    confirm it first.
  - [0012](0012-creator-library.md) stays the same. The help of `decide` and `tag` says which choices,
    ranges and marks keep cleanup away.
  - The text of an option that several commands share is in `options.py`.
  - A test compares each default of the parser with the help, as a whole value. For a default that a
    command sets later, it runs the command without the option and compares the value that the code
    uses. For the time limit of a storage goal in `web`, it calls the functions of the page instead,
    and for the work folder it only reads the arguments. This covers the limits of time, bytes and
    work, `review --evidence`, `duplicates --samples`, the format of an export, the storage goal and
    the work folder.
  - The test does not compare the default of `scan --volume`, `reference --at`, `tags --merge`, the
    format of an import, or `--auto-policy` and the `--mlx-` options of `suggest-tags`. It lists them,
    except the format of an import. A new option with such a default must come into the test or its
    list.
- 25 December 2026 · Every printed command names the work folder that a person gave, for
  [#255](https://github.com/kurok/pyvidsort/issues/255). No decision record changes.
  - One place decides this. A command keeps what the person typed for as long as it runs, so also for
    all threads of a page. `commands.command` and `commands.exact` then add the option themselves.
    A test reads the source and refuses a printed command that comes from anywhere else.
  - Only `--work-dir` counts. If the folder comes from `PYVIDSORT_HOME` or the default, the commands
    stay short. If `--work-dir` names the default folder, they name it as well, because the
    terminal in which a person pastes the command can have another `PYVIDSORT_HOME`.
  - This replaces a rule of [#269](https://github.com/kurok/pyvidsort/issues/269): pages and
    comparison reports did not show the folder and asked to add `--work-dir`. Such a command did
    not work as it was. The page is private: only this computer can open it, with the key in its
    link, as in [0008](0008-web-review.md). All other texts on a page still say `the work directory`.
  - Reports in the terminal and the commands in `--json` show the folder too. With `--redact`, no
    command gets it.
  - A printed command that replaces a saved search has the new filters, or the word `FILTERS`,
    which find refuses. Without them, a copied command would save a search that finds every clip.
  - A page shows no folder of a volume, so its advice to scan again says `FOLDER`.
  - No condition for a refusal changes, and no field of a JSON report. The commands in these fields
    now name the folder too.
- 25 December 2026 · A person can retire a volume whose drive is gone, for
  [#160](https://github.com/kurok/pyvidsort/issues/160). Record
  [0061](0061-retire-a-volume.md) is new.
  - [0001](0001-local-catalog.md) stays the same. The tables `retired_volumes` and `last_scans` need
    no new schema version, because an earlier pyvidsort ignores them.
  - [0009](0009-reversible-cleanup.md) and [0010](0010-permanent-purge.md) stay the same. A plan, a
    quarantine and a purge check the holds and marks of retired volumes too. In doubt they refuse.
    No later name, folder or retirement ends such a hold. A copy on another drive is free again only
    if the retired folder itself is connected, scanned under its name, and still has the held clip.
    Device and folder number and an unchanged clip of the old list must show this.
  - Labels still move by the rules of [0055](0055-labels-and-versions.md). A
    [release](0056-release-earlier-holds.md) can end a hold of a retired volume without its drive,
    because no drive can show more. The preview names the clips that this hold protects, also if
    the name has a new list. Frames of a retired volume stay, and
    [`cache prune --unused-frames`](0029-preview-eviction.md) no longer asks for a scan of its drive.
  - A volume that does not answer cannot be retired. A retired one is never asked. The refusal of a
    cleanup beside a silent share now names this command and no longer the scan of an empty folder.
  - A [damaged journal entry](0057-retire-damaged-entry.md) still blocks its volume. Such a volume
    cannot be retired.
  - The undo of a change on a clip of a retired volume is refused, but the drive can come back. So the
    trial of a refused undo names this and does not call the undo impossible. The undo of a release
    needs no drive, and the hold then protects the same files again.
- 25 December 2026 · `catalog.split_name` splits all names of clips, companions and destinations,
  for [#220](https://github.com/kurok/pyvidsort/issues/220). No decision record changes.
  - Python 3.14 finds no extension in a name like `..mp4`. The function keeps the rule of Python
    3.9 to 3.13, so a catalog from these versions stays correct without a migration. A catalog
    that Python 3.14 wrote lacks such clips until the next scan.
  - The checks of [0009](0009-reversible-cleanup.md) and [0010](0010-permanent-purge.md) have the
    same conditions as before. On Python 3.14 they now also see a `..keep` file beside `..mp4`.
  - The journal reader still accepts the names that older versions wrote on Python 3.14.
  - `tests.test_dot_names` runs scan, plan, quarantine, purge and archive with both rules of
    pathlib on any Python version. It also fails if other code splits a name with pathlib. The
    exceptions are the name of a batch job, the files of a model and that journal reader.
- 25 December 2026 · Terminal messages say what was wrong and what to do next, for
  [#192](https://github.com/kurok/pyvidsort/issues/192).
  - [0010](0010-permanent-purge.md) stays the same. A purge approval still ends after one attempt,
    five minutes or a new preview, and nothing else is accepted. Only a wrong phrase for an
    approval that is still valid has its own message.
  - A restore into a missing folder is refused as before, and pyvidsort does not create the
    folder. It checks the drive first, so a lost drive is not reported as a missing folder.
  - The interactive review still asks for `REJECT` for every clip. It names the exact copy if the
    full comparison of this session found one, and if that copy was not rejected in this session.
    The checks before a cleanup do not change.
  - An output file is still created only if nothing has its name. A new choice clears the
    reason of the earlier one in the same new revision, so the history and the undo keep it. The
    rule is in the one function that edits labels, so the terminal and the pages do not differ. A
    `decisions` file always has a reason. An unchanged one counts as the earlier reason.
  - No refusal and no exit status changes, except that `tools.fixtures` ends without a traceback.
    JSON reports keep their fields and get `not_taken`, `private_left_out` and `cleared_reasons`.
    Error texts in them change.
- 25 December 2026 · A refused undo says at once whether the way through the later changes ends
  well, for [#263](https://github.com/kurok/pyvidsort/issues/263). No decision record changes.
  - The refusal takes the same steps as a person: it undoes the later batches one after the
    other, and then tries the undo itself. It uses the code of the real undo, so every rule for
    holds, damaged labels, copies and drives counts, and there is no second version of a rule.
  - A Reject needs a copy that is not rejected. If that is missing, the refusal also tries the undo
    of the Reject of each copy, and another order of the same steps. It says that an undo is not
    possible only if every way needs a step that nothing can allow. In all other cases it says that
    it found no way, and names what blocked it.
  - No printed step changes a clip outside of the batch without a word. The search takes the way
    that costs the fewest holds of other clips, and then the one that changes the fewest of them.
    If a hold of another clip must go, the command follows the request to decide first.
  - The trial ends after 3 seconds. It has its own thread, because nothing else can end a read of a
    drive that does not answer. It does not start to compare files over 64 MiB. Both are no proof
    against the undo, so the next step is printed with the note that not all steps are tested. The
    undo itself has no limit and takes no file as equal.
  - The steps run on a copy of `review.sqlite` in memory. A transaction that is rolled back
    would lock the labels for other commands while it compares whole files, and a killed command
    would leave a journal file. The copy needs as much memory as the file has bytes.
  - The rule for a Reject in [0012](0012-creator-library.md) stays the same. An undo still
    compares the clip with a copy byte by byte. One refusal compares each pair once and says that
    this can take long. The printed command compares again, because files can change in between.
  - Holds under [0055](0055-labels-and-versions.md) and
    [0056](0056-release-earlier-holds.md) are read from the copy during the trial.
    Every other check still reads the saved file.
  - The copy is no label file, so a trial writes nothing to `label-record.sqlite`. Each check of
    the holds, and the end of the trial, still refuse if the saved labels are lost.
  - `tests.test_undo_chain` covers both sequences of the issue, causes that can end, read errors
    and limits, a lock, a page of the browser library, a folder that cannot be printed, and random
    changes whose ways are all walked to the end. Another random test compares each answer with a
    search that tries the undos in every order and does not use the rules of the program.
- 25 December 2026 · The remaining refusals of a cleanup name the clip, the file that causes them
  and a next step, for [#188](https://github.com/kurok/pyvidsort/issues/188).
  - The refusals of [0009](0009-reversible-cleanup.md), [0016](0016-frozen-plans.md) and
    [0010](0010-permanent-purge.md) have the same conditions as before. Only their text and the
    details in JSON changed. These gain `path` for the clip and `file` for the cause. With
    `--redact`, an error is still only a count.
    A page has no options, so it shows these steps in its own words.
  - A step never asks for a name that exists, because a move in the terminal can replace a file.
    If a step ends the protection of a clip, the message says so.
  - A changed LRF or reference of a mark still stops every plan of the volume, also for one clip.
    A file that got another name has a new state, so nobody can tell whether it is the clip that
    a person wants to clean up. The message says this and names the file.
  - A scan, a plan and an [archive](0014-verified-archives.md) report an LRF file with the full
    name of a clip, such as `clip.mp4.LRF`. It still pairs with no clip, and it still stops a
    cleanup of that clip.
- 25 December 2026 · `archive`, quarantine and purge ask the drive to store files less often, for
  [#243](https://github.com/kurok/pyvidsort/issues/243). The rules of #222 for
  [archives](0014-verified-archives.md), [cleanup](0009-reversible-cleanup.md) and
  [purge](0010-permanent-purge.md) stay the same, and so do the order of the steps and each
  journal state.
  - `archive` no longer writes `published` to its log. No version has ever read it. A resume looks
    for the file under both names. Archives of earlier versions keep the word, and an earlier
    version can resume an archive of this one.
  - Purge asks once before the removal, no longer at its first move too. The entry has both names
    of the file. The request that stays also stores the file that must survive.
  - Recording and LRF, and the original and the edit of a trim, share one request in a quarantine.
    The state `prepared` allows both places for each file.
  - The restore of a trim still asks after each of its two moves. If the edit has changed, the
    error says that the original is restored, and the history keeps that text.
  - `tests.test_power_loss` works out what two drives can have stored at each step, puts the files
    and the journal into each of these states and recovers. It covers macOS, where only the request
    stores something, and Linux, where `os.fsync` does. It leaves out the request of each line in
    turn and must then find a problem. This also works on the code before this change, where it named
    the first moves of a purge and of a trim as not needed.
  - The check found one limit that is older than this change. The name of a finished copy can be on
    the drive without its content. A resume then refuses this file. The source is not affected, and
    no report had named the copy.
  - 100 clips need 500 instead of 600 requests and log writes in `archive`, 100 instead of 200 in
    a resume, and 400 instead of 500 requests in a purge. 50 pairs of recording and LRF need 250
    instead of 300 in a quarantine. A quarantine of whole clips without an LRF is unchanged.
  - One run on the internal drive of a busy Mac, with 100 clips of 200 KB, before and after:
    `archive` 7.9 and 4.6 seconds, a resume 1.9 and 0.6, a purge 6.4 and 6.9, a quarantine 6.3 and
    9.5. The quarantine makes the same requests, so its difference shows how much times vary here.
    The counts above are exact.
  - The check takes a rename and the order of SQLite commits for granted. No real power loss and no
    external drive was tested.
- 25 December 2026 · The preview of `purge --close-missing` names the role of the missing file and
  of each survivor, for [#163](https://github.com/kurok/pyvidsort/issues/163).
  - [0010](0010-permanent-purge.md) stays the same. The evidence, the typed phrase, the second
    check and the state `missing` do not change. A role is only a text. It comes from the journal
    entry and decides nothing.
  - The words for survivors are those of the purge preview. If the entry contradicts the kind of
    survivor that its purge saved, the preview says that the roles are not known. An entry without
    a saved kind still gets its roles from the other fields. A damaged entry stays refused.
  - The JSON preview keeps its fields and gets three new ones.
- 24 December 2026 · The texts of the browser pages say what happened, for
  [#191](https://github.com/kurok/pyvidsort/issues/191). [0020](0020-browser-inspection.md)
  asks for a last-copy warning before each whole-clip Reject. One case now has another
  text: a full byte comparison in this tab found the other clip to be an exact copy. The
  dialog then names that clip, and the page sends the Reject without the acknowledgment for
  a unique clip. The server decides as before: it refuses if no other verified copy without
  a Reject is left. The page forgets the pair before a new check starts, and after each
  error, difference, rebuilt queue or cleanup action. It also asks the server for the file
  if a player fails. Then the warning is back, and only a new full comparison takes it away.
  Two names of one file are never a verified pair. A message keeps on every page the
  lines that pyvidsort marked in it (`Lines`). The page writes out any other line break or
  mark, because it can come from a file name. The terminal prints the same text as before. A ranked, visual or missing comparison
  keeps the warning. The page keeps verified pairs only in memory, so a reload brings the
  warning back too. The purge, quarantine and restore rules, the confirmation phrases and
  the fields of the JSON output do not change. Two reasons of the storage review and one
  hint of the quality check say "clip" instead of "recording", also in the terminal. The
  library now sends which clips of a page have a saved
  frame under [0023](0023-offline-reference.md). It looks for the files by name and opens
  none. The list of words is in the
  [contributor guide](../../CONTRIBUTING.md#words-of-the-browser-pages).
  `tests.test_page_labels` checks the texts in a windowless Chrome. The pages have only a
  dark theme, so there was no light mode to check. `python -m tools.make_tour` made the
  pictures of the tour again.
- 25 December 2026 · Commands other than cleanup do not wait without end for a volume that does not
  answer, for [#274](https://github.com/kurok/pyvidsort/issues/274), and a test of saved holds no
  longer fails by chance, for [#273](https://github.com/kurok/pyvidsort/issues/273).
  - The rules of [0001](0001-local-catalog.md) and [0009](0009-reversible-cleanup.md) stay the
    same. The commands use the list of mounts and the reading process of #161. There is no second
    way to ask a drive.
  - A volume has a third state besides connected and disconnected: nobody knows. It is `null` in
    JSON, never `false`, and nothing about it is saved. A share that gives up by itself with a
    time limit or an unreachable host counts as this state too, also for the checks of cleanup.
  - A search asks a volume on another drive only if a saved clip there fits. All these are asked
    at once, so several silent shares need one wait. Volumes on the drive of the work folder are
    read directly, as before.
  - A search and an export name what they leave out and end with code 1. `archive`, a named clip,
    an import and every change refuse instead, because a smaller result could pass for the whole.
  - A new file must not land in a registered folder. This check reads a share only if the share
    saved the number of the drive of the file, because only then its folder can be a link to it.
    No answer refuses the file.
  - The library page keeps its reading process, so only the first search waits. A late answer ends
    the silence, and the next search asks again.
    A new mount at the same path ends it too, because the old one never answers.
  - `tag undo` and `tag release --earlier` ask the volume before they say why a clip is not
    listed. An import by content asks only volumes with a clip of the size of an unmatched row. A
    volume with an interrupted scan counts as not connected without a look.
  - A volume whose only fitting clip has a damaged entry is needed too. If no damaged clip can
    belong to the selection, nobody asks the volume. A volume without an answer is named instead of
    its damaged clips, unless the search shows the last scan.
  - A list of marks reads the volume of each mark through the other process too, with one wait for
    all marks. No answer means that nobody knows what a mark protects. The mark can still be
    ended, because this needs no drive.
  - `tests.test_drive_calls` lists each function that looks at a volume directly, with the reason
    why it can. Commands on the files of their own volume still wait, and the guide says so.
  - The test of #273 used the number after that of a new folder as one that no folder has. It can
    belong to the clip inside. The test counted a match with the clip as a match with the folder.
    It now uses the highest possible number.
- 25 December 2026 · A clip that no scan could read stays protected until a light or deep scan
  reads it, for [#241](https://github.com/kurok/pyvidsort/issues/241). Record
  [0060](0060-unreadable-clips.md) is new.
  - [0001](0001-local-catalog.md) stays the same. A scan without a profile still opens no video,
    and an interrupted scan still does not replace the list. The new table `failures` in
    `catalog.sqlite` needs no new schema version, because an earlier pyvidsort ignores it.
  - [0009](0009-reversible-cleanup.md) and [0012](0012-creator-library.md) stay the same. A plan
    and a Reject refuse a protected clip as before. The refusal now names the option that helps.
  - Labels still move by the rules of [0055](0055-labels-and-versions.md). The protection does not
    need evidence of the same recording, because in doubt it only refuses more.
  - An older test expected that another recording at the path of an unreadable clip has no
    protection after a scan without a profile. This was the defect, so the test now expects the
    protection. Another one used the same defect between its two rounds. It now reads the clip there.
- 24 December 2026 · A person can [retire a damaged journal entry](0057-retire-damaged-entry.md),
  for [#216](https://github.com/kurok/pyvidsort/issues/216). The next steps in messages about
  damaged entries are safe to follow and to repeat, for
  [#269](https://github.com/kurok/pyvidsort/issues/269) and
  [#242](https://github.com/kurok/pyvidsort/issues/242).
  - A [purge](0010-permanent-purge.md) that refuses an entry with a damaged file state names each
    protection that it still finds. It says that there can be more, and to protect the clip before
    it is rejected again. Before, a restore, a new reject and a purge could remove a clip that was
    protected under another path, without a warning.
  - After the restore, a hold is also found if the damaged state had another file number, size or
    time. The comparison then uses the four numbers of the entry, so it matches more holds and not
    fewer. If an entry does not have these either, a hold counts for each file with the same
    number, size and time.
  - A mark on a passage under another path still does not stop a purge, as
    [before](0010-permanent-purge.md), because no command could clear it. The purge preview now
    names it, in the terminal and in the browser.
  - The same time range with the same name, tags and notes is saved once, so `tag add` can be
    repeated. Messages tell you to use another file name for an export and `--resume` for an
    archive.
  - Refusals name the damaged clip and its volume. Damaged clips on a volume without any clip
    that can belong to the selection no longer change the result. In doubt they are named.
  - Printed commands name the work folder if it is not the usual one. Before, a copied command
    could protect a clip in another catalog. Messages on pages and comparison reports do not show
    the work folder. If it is not the usual one, they say once to add `--work-dir`.
  - An entry can be retired only on a drive that has its own quarantine folder with its
    `recovery.json`. A path, numbers and the folder of a healthy entry are not enough, because two
    drives can share or have them. Without this folder, the entry keeps blocking its volume.
    [#160](https://github.com/kurok/pyvidsort/issues/160) stays open for a drive that is gone.
  - Clips with [damaged labels](https://github.com/kurok/pyvidsort/issues/237) count as protected
    when an entry is retired. The preview names those that can be the clip of the entry.
  - A saved list of streams without video counts as incomplete, so an ordinary scan reads the
    clip again.
- 25 December 2026 · A scan names clips and folders that cause trouble later, and a refusal gives
  the exact cause, for [#203](https://github.com/kurok/pyvidsort/issues/203).
  - [0001](0001-local-catalog.md) still applies. Only `complete` in the table `roots` decides
    whether a volume can be used. The new table `incomplete` explains a refusal and is never
    evidence. If it is missing, damaged or from an earlier scan, the volume stays refused with a
    general text. A damaged table does not stop a scan. An earlier pyvidsort ignores the table, so
    the catalog keeps schema 3.
  - A scan saves its options before it reads the folder. So a scan that was killed also leaves a
    command that repeats it. Limits such as `--max-seconds` are not repeated.
  - No printed command has `--confirm-root`, also if the interrupted scan had it. Another drive
    can be at the same path since then. A saved device number is no proof, because it changes
    with a new mount and another drive can get the same one. The plain command checks the drive
    and refuses a different one. The text says when a person can add the option.
  - A clip without a duration does not change the exit status of a scan. The list is complete,
    exact comparison works, and a script would otherwise fail on every scan of such a folder.
    `analyze` and `quality` still end with status 1, because they skipped the clip.
  - An error while opening a folder has only the last part of its path. The scan finds the folder
    from the order of its walk. If a folder lets nobody read the details of its files, the scan
    names the folder once and not each file, because only the folder can be corrected.
  - Labels stay with the path under [0055](0055-labels-and-versions.md), also if the file moved and
    another recording took its name. The scan only names the moved clip. The match uses saved
    file details, so it is probable and not certain.
  - `tests.test_incomplete` covers these cases, runs the printed commands, and checks that no saved
    reason makes an incomplete volume usable.
- 24 December 2026 · A missing or empty `review.sqlite` no longer looks like clips without a
  hold, for [#271](https://github.com/kurok/pyvidsort/issues/271). The new record is
  [0058](0058-lost-labels.md). The holds in [0012](0012-creator-library.md) and
  [0056](0056-release-earlier-holds.md), the marks in [0008](0008-web-review.md) and the
  purge in [0010](0010-permanent-purge.md) keep their rules. They now also need the file that
  had the labels. The catalog schema stays 3.
  - In the code before this change, a protected clip was rejected again, quarantined and purged
    after its `review.sqlite` was removed, emptied or replaced.
  - [0029](0029-preview-eviction.md) still applies. Without the labels, a frame that does not name
    its clip stays, as with a damaged `review.sqlite`.
  - Some older tests made a quarantine entry without any decision, or removed `review.sqlite`
    to start again. They now save a decision, or reset the record too.
  - Findings of the review of #238 are corrected too: the status of `batch` and `suggest-tags`
    in the changelog, the message of an unconfirmed change in `batch`, a `ROLLBACK` that was
    reported as saved, the name of a damaged database on the pages, and a catalog that
    stayed open after an error. An undone script in `executescript` can still be reported as saved.
    No command runs one.
- 24 December 2026 · Missing programs, extras and models are named with a step that installs them,
  for [#189](https://github.com/kurok/pyvidsort/issues/189). Both kinds of tagging job check a clip
  again before its suggestions are saved, for
  [#248](https://github.com/kurok/pyvidsort/issues/248).
  - The advice installs the packages of an extra by name, with the Python that runs pyvidsort. This
    needs no folder and no option `-e`, so it fits an installation from a folder, a wheel or an
    editable checkout. A Python that refuses packages gets a virtual environment instead. The
    package list is in `needs.py`, and a test compares it with `pyproject.toml`.
  - [Local proposals](0018-local-proposals.md) and [Gemma routing](0042-gemma-routing.md) still
    apply. Nothing is downloaded, and no picture is sent before the checks. A job whose model
    cannot run now ends with status 1, also as a preview. A job whose clips are all finished keeps
    status 0 if only the end of the model program failed. A job without a clip that fits also keeps
    status 0, because nothing failed, but its reason is now printed.
  - A job with one model now follows the rule of the automatic mode: the clip must be unprotected,
    unchanged, marked Keep and without a new decision. The last check is inside the transaction
    that saves the suggestions. The original can still replace an unreadable LRF. Labels that became
    damaged during the job refuse the clip too. If the drive does not confirm a save, the job stops,
    and the saved clip counts as analyzed.
  - The [workspace](0050-drive-workspace.md) looks for the packages and FFmpeg without loading
    them. It shows the commands only to the person with the private link.
  - `doctor --redact` names the missing parts but leaves out the commands, because they can hold a
    path. Tested without the programs, without the packages and with simulated models. No real
    model was used, and no package was installed.

- 24 December 2026 · Saved reference frames that no listed clip uses can be counted and
  deleted on their own, for [#217](https://github.com/kurok/pyvidsort/issues/217). The
  [amendment in 0029](0029-preview-eviction.md#amendment--frames-that-no-clip-uses) has the
  rules and the reasons.
  - [0023](0023-offline-reference.md) still applies. A frame belongs to one clip ID and proves
    nothing about a recording. No plan, hold or purge reads one, so none loses evidence.
  - Labels still move to a new ID under [0055](0055-labels-and-versions.md), and frames do not.
  - `tests.test_unused_frames` covers a changed and a deleted clip, a new ID for the same
    recording, a clip that returns, disconnected drives, an unfinished scan, a lost catalog with
    frames that name no clip, a volume name that leads to another folder, two
    cards with the same numbers, a damaged entry, foreign files, links, an interruption, and
    changes between the preview and the deletion.
- 24 December 2026 · Cleanup of one drive does not wait without end for an unrelated volume, for
  [#161](https://github.com/kurok/pyvidsort/issues/161), and names the folder of a volume that
  overlaps, for [#157](https://github.com/kurok/pyvidsort/issues/157).
  - The rule for a refusal in [0009](0009-reversible-cleanup.md) and
    [0010](0010-permanent-purge.md) stays the same. Only the way to the answer changed. The
    check compares the device and file number of another folder with the target and its parents.
    A folder on another file system can be equal to one of these only through a link there.
  - The list of mounts tells which file system a path is on. Linux has it in
    `/proc/self/mountinfo`, and macOS returns it from `getfsstat` with `MNT_NOWAIT`. Neither
    asks a drive. A path is followed from `/`, and links are read only on file systems of the
    target and its parents, because these have just answered.
  - A saved device number proves no identity. After a reconnect, the target's drive can have the
    number that another volume saved, and a link can have taken the place of that volume's folder.
    So a folder on another file system is read if its volume saved the number of the target's
    drive, if both volumes list the same file, or if a record can be the clip. Before a purge,
    the paths of holds that the last scan does not list are read too.
  - Another file system alone does not make a volume unrelated. If its recordings, holds, marks or
    journal name a file with the number, size and time of the target, only a look at the folder
    shows whether this is a copy on a connected drive. The same is true for a damaged entry of
    this size. No answer is then a refusal that names the volume, never a guess. So is an error
    other than a missing path. A folder on the drive of the target is read directly. Without
    access rights it counts as missing there, as before.
  - The list does not settle some paths: a mount that starts when someone looks at it, this
    drive mounted below a share, the name of a mount in another spelling, and a computer without
    a readable list. These are read, and no answer refuses the cleanup.
  - A file call on a dead mount cannot be ended from inside the process, also not by a thread
    with a time limit. So another process makes the call, and the check waits for its answer for
    10 seconds. It is then ended by its own process ID. If the system does not let go of it, it
    stays until the mount answers, but cleanup does not wait for it.
  - One pass reads each other folder at most once. A plan, each recheck before a move and each
    check of a purge is a pass of its own, with a new list of mounts.
  - The list of `/` on macOS has another device number than the files there, and so has Btrfs.
    Both numbers count as the target's drive. Equal numbers only lead to a direct read, as before.
  - If none of this is true, a folder on any other drive that became a link to the drive of the
    target after its last scan is not followed. A scan saves the path without links, so this
    needs a change on that drive. After a copy to the target's drive, the files have new numbers,
    and a look at the link does not show an earlier protection. The guide names this limit.
  - The refusal prints commands only if they can work. A scan needs the folder at its path with
    the saved numbers, and a name that cannot be printed gives no command. `--redact` shows
    neither a name nor the notice about a slow volume.
  - The tests cannot mount a share. They use a list with one more entry and a reader that waits
    at a pipe, and fail at any file call on the share in the main process. A run in a container
    blocked the calls themselves with a preloaded library. A real mount that hangs, on Linux or
    macOS, was not tested.
- 24 December 2026 · A person can list each mark on a passage and end it, also if the review does
  not show it, for [#239](https://github.com/kurok/pyvidsort/issues/239).
  - A mark does not move to the new clip ID, also if the content stayed the same. A label under
    [0055](0055-labels-and-versions.md) describes a recording. A mark under
    [0008](0008-web-review.md) approves or protects what a person saw in one exact state of the
    clip and of its match, and its key contains both. A content sample covers up to 256 KiB, so it
    cannot show that the marked passage is the same. A moved Trim or Delete could then cut a
    passage that nobody saw.
  - A Keep mark and a reference still count while the file number, size and modification time are
    the same. This rule did not change, so a harmless change does not end a protection.
  - `tag release MARK_ID` appends the same cleared revision as **Clear** in the review. The saved
    evidence stays, so `tag undo` can set the mark again. It is a preview without `--apply`, as for
    holds in [0056](0056-release-earlier-holds.md). It also works without the drive, because it
    ends one named mark and says that it uses the last scan. The browser shows the refusal with
    the command and has no control for it, as in 0056.
  - The list and a refused plan use the same check, so a mark that the refusal names is in the
    list as well. A mark whose match changed stopped every plan of the volume, and one with
    damaged or missing evidence stopped every cleanup. Their refusals name the mark now, and so
    does the refusal because of a mark in another volume. All these checks refuse as before.
  - The list and the preview also name clips of other volumes that a mark blocks, with the check
    that a plan of the other volume uses. If a damaged entry hides this, they say so and do not
    say that the mark blocks nothing.
  - The cleanup page reads the marks that block clips once for all clips, and only these marks. A
    test counts the reads. No result lasts longer than one request.
  - A refusal prints no path of the work folder. If this is not the usual folder, the refusal asks
    for `--work-dir`. The commands after a scan contain the option if the scan had it.
  - A scan compares the marks before and after it, and names those that fit no longer or protect
    less. It never changes a mark. An interrupted scan replaces no clip, so the next complete one
    names them. A new device number still ends the protection by a mark, but no longer without a
    message.
  - A purge compares the decisions of a quarantined clip with their revisions, as in
    [0010](0010-permanent-purge.md). If a person ends the mark that moved the clip, only a restore
    remains. The preview says so.
  - Checked with generated clips: Keep, Trim, Delete and references, each after a change of the
    clip or of its match, with the printed command run as a shell reads it.
- 24 December 2026 · A power loss on a Mac no longer damages the saved labels, for
  [#238](https://github.com/kurok/pyvidsort/issues/238). The labels in
  [0012](0012-creator-library.md) and the marks in [0008](0008-web-review.md)
  are the work of a person, and no scan can make them again. No schema or record changes.
  - The code before this change failed the new check: `python -m tools.check_labels` copies a disk
    image during and directly after each change. 1 of 33 copies on APFS and 4 of 27 on Mac
    OS Extended had a readable `review.sqlite` with every reported change. With the fix it
    was 40 of 40 on both, and the catalog in the same folder opened too.
  - Apple's manual page for `fsync` says that the drive can keep the data and write it in
    another order, and that `F_FULLFSYNC` is for databases that need a strict order. SQLite
    uses it only with `PRAGMA fullfsync`, which is off by default. So every private
    database is now opened with it, as the first statement.
  - The order alone is not enough for the last change. SQLite commits by deleting its
    rollback journal and does not store that step. In 12 of 12 changes, the copy directly
    after the commit had lost the last one, also with `synchronous=EXTRA`. So a commit to
    `review.sqlite` ends with a full flush of the work folder, like the recovery journal
    since #222.
  - `catalog.sqlite`, `plans.sqlite` and `batches.sqlite` get the order but no flush after
    each commit. A scan, a new plan or a repeated stage makes the last change again. The
    order is needed: a damaged catalog stops nearly every command, and a scan needs drives
    that can be offline. `archive.sqlite` and `cleanup.sqlite` keep their rules from #222.
  - `journal_mode=TRUNCATE` also passed on the images, but Apple's own SQLite seems to
    treat `fullfsync` as a request for the order only. In the WAL mode, a backup
    of the one file could lack changes.
  - If only the flush fails, SQLite has already saved the change. The message says so. A scan
    still reports the labels that it moved, with the error and status 1. Nobody should put
    back an older file then.
  - SQLite does not name a damaged file, and a damaged journal stops a scan like a damaged
    catalog. So the message now names each damaged database.
  - A connection that only reads cannot undo an interrupted write, so `duplicates` failed
    until another command wrote. Each command now undoes it first.
  - `restore` does not read `review.sqlite`, because the hold on a clip cannot forbid its
    return. All commands that must know the holds still refuse a file that they cannot read.
  - Measured on the internal drive with generated clips, with two Python versions. One
    label took 29 to 34 instead of 15 to 19 ms. One label on each of 5,000 clips took 1.2 to
    1.5 instead of 1.0 to 1.5 seconds, because it is one commit. A scan of 5,000 clips
    commits every 200 files. It took about 0.6 instead of 0.1 seconds, and up to 2.8 on a
    busy Mac.
  - A copy of an image shows in which order macOS hands the writes over. It says nothing
    about the cache of a real drive, a USB adapter or a drive that ignores the request. No
    real power loss was tested.
- 24 December 2026 · An option that selects or protects clips, or names a folder or
  file, is refused without a value, for
  [#254](https://github.com/kurok/pyvidsort/issues/254). The selections of the
  [library](0012-creator-library.md), [exchange](0013-batches-and-exchange.md),
  [archives](0014-verified-archives.md) and [local proposals](0018-local-proposals.md)
  stay the same for every option with a value. One check in `options.py` runs before a
  command opens the catalog, so it covers all commands and not only those with
  `--collection`. The parser itself refuses an empty path, because `Path("")` is the
  same as a dot afterwards. A dot stays allowed. An empty `PYVIDSORT_HOME` is refused
  and does not mean `~/.pyvidsort`, because a script that sets it wants another catalog.
  A volume can have a name of only spaces from an earlier version, so an existing
  catalog is opened to look up such a name, and its labels stay in reach. Without a
  catalog, the command stops before it creates the work directory. A scan gives no new
  volume such a name. `scan --volume ""` still takes the name of the folder, and an
  empty text for a field in `decide` and `tag` still clears it. The same goes for the
  reminder of `decide`. A batch job is checked before its first stage. It never accepted
  a name of only spaces, so a volume with such a name is scanned with `scan`. The
  browser page sends every field, so an empty one, or one with only spaces, stays "no
  filter" there. It copies and exports only clips that a person selected, and it takes
  no folder or pattern. A saved search from an earlier version can have a filter without
  a value. It is refused like the same `find` command, also if its other filters have a
  value, because it can find more clips than the person asked for. For `archive`,
  `--collection favorites` keeps its meaning. If a saved search has this name too, the
  archive stops before it looks for clips, because a new meaning would copy other files
  than before. `--favorite` and `--saved-search` select each of the two.
- 24 December 2026 · A [purge](0010-permanent-purge.md) refuses a journal entry whose state from
  the start of the purge belongs to another file, for
  [#267](https://github.com/kurok/pyvidsort/issues/267). More safety checks have a test that
  fails without them, for [#193](https://github.com/kurok/pyvidsort/issues/193) and
  [#164](https://github.com/kurok/pyvidsort/issues/164).
  - `purge.stamp` finds the holds that name the file before it got its hidden name. The purge now
    compares its device number, file number, size and modification time with the entry, as it
    does for `stamp` and `stored_stamp`. If one differs, it refuses and names the file. A
    restore still works.
  - A missing or unreadable `purge.stamp` does not stop the purge. The four numbers of the entry
    then stand for each state of the file, so they match more holds and not fewer. Entries of
    earlier versions have no such field.
  - For the archived edit of a restored trim, the purge does not use `purge.stamp`, so a wrong
    one does not matter. A refusal would block the volume for good, because nothing can restore
    an edit.
  - A wrong change time or link count in `purge.stamp` cannot be found. No other field of the
    entry has them.
  - Purges that main and earlier versions began, before and after the hidden name, were finished
    with this change. This was done for clips, LRF files and archived edits.
  - The new tests for archived edits cover the restored original, overlapping volumes, saved
    marks, holds and ranges, the catalog, unfinished scans and hold files. The
    [test history](../results/test-history.md#saved-marks-across-queues) says at which times.
    Other new tests cover files that are replaced during a permission error, the
    [archive](0014-verified-archives.md), the time limit and pause of an exact comparison, and the
    place of private trial files. No check was changed for them.
- 24 December 2026 · One check decides where the checkout tools can write a private
  worksheet or comparison, for [#249](https://github.com/kurok/pyvidsort/issues/249).
  `tools.observe_tags --label` under [0030](0030-tag-trials.md) refused only the folder of
  a clip itself. It now refuses the checkout and every depth of a folder with the clips,
  also through a link or another spelling, before the browser opens. It saves to the
  folder that it checked, even if a link in the path changes later.
  `tools.evaluate_accuracy --prepare`, `tools.label_review` under
  [0037](0037-timed-review.md) and `tools.prepare_review` use the same check in place of
  their own copies. They refuse the same places as before, and
  `tools.evaluate_accuracy --prepare` now refuses the checkout before the scan. Each
  refusal says which place is wrong and what to choose, without a path. `observe_tags`
  knows only the clips that it gets, so a folder above them is accepted, as is the folder
  above the root of the other tools. A subfolder that Linux mounts a second time
  elsewhere is not recognized, because its parents there are different.

- 24 December 2026 · A [purge](0010-permanent-purge.md) finds a protection under another path
  of the clip after that path is gone, for
  [#225](https://github.com/kurok/pyvidsort/issues/225), and a damaged entry without its
  survivor stops other volumes too, for
  [#223](https://github.com/kurok/pyvidsort/issues/223).
  - A hold and a mark name the exact state of a file, and the move to quarantine changes that
    state. A purge compared only the fields that stay the same, so it did not recognize a hold.
    It now compares the state of the file in quarantine and the state before the move, each by
    clip ID and without the device number as in [0055](0055-labels-and-versions.md). The state
    before the move is a new field, `stamp`, in the [journal](0009-reversible-cleanup.md). Entries
    without it stay valid. For them, a protection from before the move is found only while the
    other path is mounted.
  - A path that shows the file now needs no equal state. A purge therefore looks at each path
    with a hold that the last scan does not list in the state of the hold, and compares the file
    number.
  - A restore gives the clip a new state, so a second plan and purge would not recognize a hold
    of a path that is gone. The journal also keeps the state in quarantine, as `stored_stamp`.
    Plan and purge compare a hold with both states of all entries of the clip, unless a purge
    removed that file. A purge of the archived edit leaves the original at its old path, so the
    states of such an entry still count. The state `purged` alone does not tell the two apart,
    only the field `prior` does. Without a readable one, the states count. Only a second mount
    can show the clip under another path in one of these states, so a renamed clip is not
    refused. Marks do not use the earlier states. Nobody could clear such a mark, because the
    review shows only the marks of the current state. The refusal warns about this.
  - The start of a purge gives the file a hidden name, and so another state again. A hold that
    came back while the purge was interrupted was not recognized. The journal now keeps the
    state before the new name in the field `purge`. A purge that an earlier version began does
    not have it. An archived edit has no saved state at all, because the restore moved it. In
    both cases a hold with the same file number, size and time counts, also with another change
    time. This can refuse a clip that was renamed, and the refusal names the command that ends
    the hold. If the file is already gone, no hold keeps the entry open.
  - Damage in the two fields stops the purge of that clip, but never its restore. In an entry of
    a restored clip, it stops the next cleanup of the same file if a hold can be on it.
  - This rule and the rule about paths in [0056](0056-release-earlier-holds.md) both apply. On a
    case-sensitive drive, a new spelling of a folder leaves the file as it was, so its hold still
    stops a purge, as it stops a plan. The refusal names the command that ends the hold, and
    that command names the entry in quarantine. The cleanup page asks the check of the plan about
    other paths, so it calls no such clip ready. For a hold on another volume, the refusal names
    only the volume, and the preview of `tag release` does not name the entry.
  - Plan, quarantine and purge still use one rule. A purge also compares holds under other file
    names, because it cannot be undone. A plan does not, and neither does a purge on a drive
    that keeps the change time of a moved file. There, each renamed clip would be refused.
  - A purge looks for the file in quarantine before all other checks. A new clip with the
    number of a missing file cannot change the advice any more. For the purge of an LRF file
    after its clip, a path that shows the number of the purged clip has a new file. This is not
    true for a clip that was closed as missing, because it can still exist.
  - An entry of a whole clip that was not the last copy, or of a pair, needs a survivor. If it
    names none, only the size is known, because a survivor is an exact copy. Clips of that size
    are refused on every volume, except on another drive while the drive of the entry is connected
    in its place and still has a clip that did not change since its last scan. A trim normally
    has no survivor in its entry. If damage removes one there, this cannot be seen.
- 24 December 2026 · A damaged saved result is measured again, for
  [#247](https://github.com/kurok/pyvidsort/issues/247). Each kind of result has one
  function that reads and checks it, next to the code that makes it. The check accepts
  only what this code can save, so a result with a wrong part is the same as no result.
  The schema and the saved results are unchanged, and earlier results stay valid. A
  changed number that is still possible, such as another brightness, cannot be found,
  because these results have no checksum. No decision, tag or protection depends on them:
  they only order or suggest clips for a review. `suggest-tags` reads the saved pictures
  of an analysis with the same function, and takes new ones if they are damaged. Under
  [0018](0018-local-proposals.md), a suggestion with damaged evidence cannot become a
  keyword. A new job replaces it if it is pending. A reviewed suggestion stays, because
  the decision is the work of a person. Before, `--check-edits` named a damaged result and
  asked for `--force`. Now it reads the clip again. The adaptive pair reports already had
  a checksum.
- 24 December 2026 · Damaged labels affect one clip, for
  [#237](https://github.com/kurok/pyvidsort/issues/237). One function reads saved labels
  everywhere. It uses the same field checks as a change, because no version saved other
  fields or wider limits. Under [0012](0012-creator-library.md) and
  [0009](0009-reversible-cleanup.md), labels that pyvidsort cannot read count as a hold,
  also if the saved mark says that there is none. They are neither a Reject nor a copy
  that remains. The last step before each write checks the labels again, so nothing
  replaces them. A repair by a command was left out: the labels are the work of a
  person, and only a backup has them. Under [0055](0055-labels-and-versions.md), a scan
  joins nothing with damaged labels and names their clip. A damaged history entry can
  have been any change. So it ends no hold, the scan asks again about a Reject, and the
  source of earlier keywords is unknown. Undo is still for a whole change: if one entry
  of it is damaged, nothing of it is undone. A damaged later entry counts as a
  difference, so an undo of an earlier batch stops there. If damage hides which change
  such an undo took back, the undo counts as a change of its own. An import by content
  still compares a clip with damaged labels, because its file is good. The clip is
  named, gets nothing and never counts as done. The exact report names such a clip and
  does not compare it, so it is neither a copy nor a saving, and no other clip counts as
  copied because of it. Under [0056](0056-release-earlier-holds.md), `--earlier` ends no
  hold with damaged labels. A purge finds damaged labels under another path of the file
  too. A damaged path of labels counts as damaged labels, and the ID leads to the clip in
  the list. Reminders have one form, `YYYY-MM-DD`: earlier versions saved each form that
  their Python accepted, so reading changes these forms and calls none of them damaged.
  Commands under [0013](0013-batches-and-exchange.md) treat
  such a clip like one with a damaged catalog entry: they leave it out of a selection
  and refuse it by name.
- 24 December 2026 · A command that changes nothing on a clip saves no revision for it,
  for [#251](https://github.com/kurok/pyvidsort/issues/251). Under
  [0012](0012-creator-library.md), every matched clip is still checked, and a batch is
  still saved as a whole. An undo still appends a revision and never overwrites a later
  change. A scan under [0055](0055-labels-and-versions.md) follows the newest word of a
  person, so a repeat can matter to it. An unchanged clip is left out only if no other
  version of its path is saved, or if its own changes after the newest change of every
  other version already show each of its labels, and for a decision the choice. A
  decision that ends the reminder of a Reject is saved, and so is an accepted suggestion
  under [0018](0018-local-proposals.md). A release under
  [0056](0056-release-earlier-holds.md) does not use this path. In 300 random runs with
  scans and changed files, the labels, holds and reminders were the same as with every
  repeat saved. One case differs on the way: a repeat on a clip that never had a saved
  change now leaves no evidence of its file, as if the command had not run. A scan that
  cannot read the file then leaves labels unchecked, and the next one that can moves them.
  Batches can now be undone one after the other. [0031](0031-keyword-sources.md) and 0055
  read `undo` as the undo of the change just before it. This stays true: an undo of an
  earlier batch has the new origin `undo of an earlier batch`, and both find the change
  that it takes back by going through the history. No schema changes. An older pyvidsort
  reads the new origin as an ordinary change. A later change without a difference does
  not block an undo, except if it accepted a suggestion or the clip has another version.
  A refused undo first tries the later undo without saving it, with the same checks, and
  prints its command only if they pass. An undo still cannot reject a clip that has a hold,
  and it still takes no acknowledgment for a unique clip. If a scan moved labels to a new
  clip ID, the undo of an earlier batch stays refused, because it belongs to the earlier ID.
  In 300 random runs with rejects, undos and scans, each printed command worked, each batch
  that a refusal called impossible was refused, and no refusal changed the database.
- 24 December 2026 · `python -m tools.check_device_number` repeats the check of a real
  new device number on a Mac, for
  [#165](https://github.com/kurok/pyvidsort/issues/165). pyvidsort itself is unchanged.
  The command confirms with two disk images what the tests only simulate: the amendment
  in [0025](0025-paired-recovery.md) for restore, and the guard in
  [0009](0009-reversible-cleanup.md) for a folder that another volume covers. If the
  number stays the same, the exit status is 3 and not 0. Each pyvidsort command runs in
  its own process, because a file that an interrupted command leaves open on an image
  would keep macOS from detaching it. The tool finds its own images by the path of the
  image file in `hdiutil info`, so it can also detach an image whose device was not
  reported. It deletes its folder only when macOS lists none of its images. Disk images
  are no evidence for a physical USB drive.
- 24 December 2026 · `duplicates` explains what it excludes and what it did not find, for
  [#185](https://github.com/kurok/pyvidsort/issues/185). The rules of
  [comparison](0002-comparison.md), [storage review](0017-storage-review.md) and [named
  keepers](0028-named-keepers.md) stay the same. Holds, camera folders and backup patterns
  stay out of every group, and no saving counts them. A second pass after the groups
  compares excluded clips with files of the same size, and its result has fields of its
  own without bytes. It uses what is left of the limits, so a limit there takes no group
  away. It skips pairs that the first pass found different. Clips that are empty or can
  still be recording, and backup patterns, are not read. An excluded clip that
  disappeared, changed or cannot be read is an error with status 1, because the report now
  makes a statement about it. The storage review, the batch stage `exact` and the
  measuring tools `benchmark_readonly` and `evaluate_accuracy` leave this pass out, so the
  limits and costs under [0013](0013-batches-and-exchange.md) and
  [0051](0051-trial-coverage.md) do not change. The review gives the number of clips that
  it did not compare and the command for them. With named keepers, a check covers every
  video of the target, excluded or not: with a copy on another volume, without one, or not
  compared, with the cause. A person can read a list of matches as permission to erase a
  card, so a video without a match must be named. After the last read, the command opens
  every listed file again: first the videos without a match, then the members of each
  match. This is the rule of 0002 for groups, and it now also covers the time of the
  second pass. A match counts for a video only if the video and a copy of it are both
  unchanged. A path that failed can stand for other paths of its file or for a group, so
  files of this size without a match are then not compared. As for visual results in 0013,
  a saved `exact` result now needs the current comparison version, because an older one
  can list a held clip. A hold now counts for each spelling that leads the drive to the
  same file, as in cleanup since [#199](https://github.com/kurok/pyvidsort/issues/199).
  Before, a report could list such a clip as a copy. Cleanup refused it already.
- 24 December 2026 · Reports name the clips that a limit of the visual search affects, for
  [#190](https://github.com/kurok/pyvidsort/issues/190). The limits in
  [0002](0002-comparison.md) and [0005](0005-redundancy.md) are unchanged, and so is the
  partial report with status 1: a match can be missing, and a script must be able to see
  that. It can tell a limit from a failure, because `errors` is empty and `truncated` or
  `dropped_offsets` is more than 0. Clips with too few usable pictures keep status 0, as
  before. A check of fewer clips is suggested only after the vote for time shifts was
  repeated for one clip or two, from the same pictures, and gave shifts that were not
  tested. Not every pair is tried, because this can take longer than the search, and the
  message says so. Of three generated clips of 100, 110 and 120 seconds, the second one
  alone tests more, although no pair does. For one generated clip of 180 seconds, 110 of
  238 time shifts were not tested. Split into parts of 90, 60, 45 and 30 seconds, 252,
  377, 472 and 584 were not tested, so the guide does not advise to split a clip.
- 24 December 2026 · The companion rule in the [inventory](0001-local-catalog.md) now
  connects `C0001I01.PPN` and `C0001M02.KLV` to `C0001.MP4` and `C0001.MXF`, for
  [#218](https://github.com/kurok/pyvidsort/issues/218). The public Adobe XMP Toolkit SDK
  is the source for the PPN name. The comment in `XDCAMEX_Handler.cpp` lists
  `709_001_01I01.PPN`, the picture pointer file, next to `709_001_01.MP4`.
  `XDCAM_Handler.cpp` lists `C0001I01.PPN` for the clip `C0001` in a disc layout where the
  picture is in `C0001V01.MXF`. No source was found that shows a PPN file next to
  `C0001.MXF`, so that pair follows only from the clip name. No Sony document with a PPN
  name was found. The Sony PDW-F800 manual lists `C*M02.KLV`, the user metadata file, next
  to `C*.MXF` and `C*M01.XML` in the Clip directory. It does not describe MP4 clips. The
  SDK also searches for `I02` to `I99`, and one of its lists has the pattern
  `MIXXXX_YYINN.PPN`. Both examples with real numbers end in `I01`. So
  only `I01.PPN` and `M02.KLV` match, and a file with another number is reported by name.
  The clip format does not matter, as for the XML and BIM files. If `C0001I01.MP4` is in the
  same folder, the file protects both clips and the
  [archive](0014-verified-archives.md) refuses both. A clip never counts as the file of
  another clip. `COMPANIONS` in `scan.py` is now the only list of types. It takes the Sony
  types from the table of the name rule, and the archive leaves out only LRV, SMI and CPI
  files. The live checks in [0009](0009-reversible-cleanup.md),
  [0010](0010-permanent-purge.md) and [0025](0025-paired-recovery.md) use the same
  function, so a plan from an older catalog stops before any file moves. The catalog schema
  and the transfer log are unchanged. Rescan a volume to apply this. Checked with 2,000
  random folders against a separate model of the names, and with a catalog, a plan and an
  archive that the earlier code made from generated clips. No camera wrote these files.
- 24 December 2026 · A tags file for a whole drive can be imported in parts, for
  [#184](https://github.com/kurok/pyvidsort/issues/184). The rule of
  [0013](0013-batches-and-exchange.md) stays: an ambiguous match is never applied. A clip
  gets labels only if it is the one exact match of one row with labels, or if a person
  selects the row and the clip. A row that shares its clip with another row is ambiguous
  too, and equal paths decide nothing. The preview now names these rows, and `--apply`
  still refuses the file. `--skip-unclear` imports the clear rows in one batch and ends
  with status 1, so a part never looks like the whole. A repeated partial import saves no
  revision for a clip that has its labels, so the undo of the first one still works. A
  row counts as done only if a copy has its labels and still has the hold of its ranges.
  One copy settles one row, unless every copy has the labels, so two rows with equal
  labels need two copies. If several rows compete for too few copies, all of them stay in
  the list, in any order of the file. An import does not bring back a released hold; the
  report names the clip and says what does, and the exit status stays 0, because a person
  released it. A rejected clip cannot get the hold of ranges, so its row needs a decision
  too. A clip that cannot be compared can be a copy too, so it makes the rows of its size
  ambiguous. Rows without labels carry nothing and do not count as ambiguous. A complete
  import saves the same as before. The file still has no Keep, favorite or project hold
  ([0012](0012-creator-library.md)), and the report says so when it leaves out a row. 700
  random series of imports, choices and released holds with generated files gave the same
  result as a simple model.
- 24 December 2026 · Saved searches can be listed, renamed, replaced and deleted, for
  [#204](https://github.com/kurok/pyvidsort/issues/204). Under
  [0012](0012-creator-library.md), a saved search still holds filters and no clips, so
  none of these changes touches a clip, a label, a choice or a hold. The schema is the
  same, and there is no history of saved searches. Instead, each change reports the
  `find` or `rename` command that takes it back, with `--work-dir` if the person gave
  it. Tests run this command for every filter and compare both databases in full.
  `delete` and `rename` need `--apply`. `--replace` is explicit, so it saves at once
  like `--save-as`, and refuses a name that does not exist, because that is more
  likely a typing mistake. The library page can only save under an unused name, as
  before. A command now refuses a saved search with a filter that it does not know.
  Every version so far saved the same set of filters, so this affects only damaged
  entries and those of a later version. The check and the change of a name are one
  transaction, also for a program that does not take the catalog lock.
- 24 December 2026 · `archive` says why a folder is refused and what to do, for
  [#187](https://github.com/kurok/pyvidsort/issues/187), and its preview reads each source
  folder once, for [#194](https://github.com/kurok/pyvidsort/issues/194). The checks of
  [0014](0014-verified-archives.md) are unchanged, and they refuse the same folders and
  clips. An archive folder that was scanned still cannot be continued, because a scanned
  folder is a possible source. The guide now says not to scan it, and how to compare an
  archive with a separate work directory. The message names each volume that overlaps. It
  advises a new folder, because no command removes a volume from the catalog. `--resume`
  is named only if the saved transfer fits the clip itself. If one of its companions
  changed, `--resume` still refuses that file by name.
  - The preview sorts the names of a folder once and looks up each clip. The check directly
    before the copies still reads the folder again for each clip. It uses the sorted names
    again only if all names are the same, so it notices a companion that appears later.
  - The old and the new code gave the same refusals, word for word except for the two new
    messages, on 4,300 random folders on Linux and macOS. The folders had companions, Sony
    files, names that differ only by case or accents, links, hidden files or no read access.
    In some runs, files appeared or went away during the check before the copies.
  - The [measurement](../results/test-history.md#verified-archive-copies) used small
    generated files on the internal drive of one Mac. A slow or external drive was not
    measured.
- 24 December 2026 · The browser library names the limit of 100 characters and finds a
  saved keyword with a comma, for [#228](https://github.com/kurok/pyvidsort/issues/228).
  Under [0012](0012-creator-library.md), the limit is unchanged and the server still
  decides. Both count Unicode characters: a simple emoji is one, and an accent that is
  stored as its own character counts too. The page removes spaces at the ends first.
  **Rename** asks again after every refusal, in the
  [guided trial](0052-tag-corrections.md) too. In the two keyword filters, quotation
  marks around a keyword keep its comma, as in a CSV file. The page could also look for
  a saved keyword with exactly the typed text first, but then an import could change
  what `harbor, boat` finds. The page sends the same lists as before, so saved searches
  and `find --tag` did not change. One input has a new meaning: `"boat"` in a filter
  now finds `boat`, and a keyword saved with these quotation marks needs `"""boat"""`.
  The **Keywords** field uses the same reading, so the filter finds what the same text
  saved, and `"boat"` there now saves `boat`. It still only adds keywords and refuses a
  new one with a comma. The preview separates keywords with a dot, so a comma or a
  quotation mark in the list is always a part of a keyword.
- 24 December 2026 · [Local suggestions](0018-local-proposals.md) and
  [selective Gemma review](0042-gemma-routing.md) still apply after the fix for
  [#227](https://github.com/kurok/pyvidsort/issues/227). A job with `--apply` begins
  when the model fits. From then on, each stop that leaves clips unfinished adds its
  reason to `errors` and ends with status 1. This replaces the last rule of the entry
  for #202, where a changed model still had status 0. A database error is such a stop
  too, because the results before it are saved. A preview, a job that did not begin and
  a job whose clips are all finished keep status 0. In both modes, a clip without a
  readable catalog entry fails alone, before its pictures are sent and before its
  suggestions are saved. Damaged saved samples cost new pictures, not the clip. Tests
  use the simulated model program. No real model was started.
- 24 December 2026 · The browser pages for cleanup and storage show what they left out
  before, for [#186](https://github.com/kurok/pyvidsort/issues/186) and
  [#158](https://github.com/kurok/pyvidsort/issues/158). The rules of
  [reversible cleanup](0009-reversible-cleanup.md) stay the same. The page takes the
  number of rejected clips from the same function as the batch list, and the figures of
  the quarantine from the cleanup journal. It does not look into the quarantine folder.
  A decision no longer waits if a journal entry has carried it out and was not restored.
  The entry names the clip ID or the key of the mark, and both include the change time of
  the file. A copy from a backup is another clip, even if ext4 gives it the old file
  number. A damaged entry names no decision, so its clip waits until the next scan. The
  batch list now refuses a clip that is missing or changed since the scan before a person
  can select it. The checks before a move are unchanged and still decide. A companion file
  that appeared after the scan is found only there. Marks, decisions or a catalog that
  cannot be read give no number, never 0. If the saved state of a file is damaged, its
  clip ID leads to no decision. Then each choice that was ever saved for its path has no
  number, and the others stay exact. The pages name such clips. The batch list stays
  closed until a scan if a damaged state of a file or its LRF preview stops the volume, as
  in a plan. The storage page gets at most 50 entries of each list, without the folder of
  the volume in error texts.
- 24 December 2026 · A person can end the holds of one earlier clip version, for
  [#199](https://github.com/kurok/pyvidsort/issues/199). The rule is the new record
  [0056](0056-release-earlier-holds.md). The path holds in
  [0012](0012-creator-library.md) and the joins in
  [0055](0055-labels-and-versions.md) still apply. No hold ends by itself, and no
  schema changes. For [#182](https://github.com/kurok/pyvidsort/issues/182),
  `decide` names the choices that it replaces, in the preview and in the result,
  and `--only-undecided` leaves them as they are. A batch still needs `--apply`
  as in 0012, and a repeat needs no further confirmation. The reports gain fields
  and lose none.
- 24 December 2026 · The comment about the protected folder names and the scanning guide
  say that the names come from camera cards and discs, for
  [#166](https://github.com/kurok/pyvidsort/issues/166). Programs that make Blu-ray discs
  also create `BDMV` and `CLIPINF`. The list of names and the protection of these clips in
  the [inventory](0001-local-catalog.md) are unchanged. Generated clips in `BDMV/STREAM`
  and `STREAM` were scanned: the first is protected, the second is not. An archive under
  [0014](0014-verified-archives.md) refuses the first.
- 24 December 2026 · Three checks compare folders by device and file number, no longer by
  text alone, for [#154](https://github.com/kurok/pyvidsort/issues/154). A job under
  [0013](0013-batches-and-exchange.md) with the same folder in two spellings is refused
  before the first scan, also by `batch status`. A folder that is missing has no number,
  so its text still counts. A folder inside another one is still accepted.
  `tools.evaluate_accuracy --prepare` refuses a worksheet inside the checkout, and
  `tools.observe_tags --label` under [0030](0030-tag-trials.md) refuses one next to the
  clips, under any spelling. Two connections of one network share can have different
  device numbers and still count as two folders.
- 24 December 2026 · `organize`, `archive`, quarantine, restore and purge ask the drive
  to store the files, for [#222](https://github.com/kurok/pyvidsort/issues/222).
  Before, an APFS or Mac OS Extended image that was copied directly after the success
  message held none of the reported files. After an archive or a quarantine, the journal
  was then ahead of the drive, and `--resume` and `restore` refused with a missing
  folder.
  - One `F_FULLFSYNC` on any file or folder of the volume covered all earlier files and
    names. `organize` makes one per volume at the end. [Archives](0014-verified-archives.md),
    [cleanup](0009-reversible-cleanup.md) and [purge](0010-permanent-purge.md) need more,
    because each journal state must follow the file step that it describes. The states and
    their order are unchanged.
  - Measured on macOS 27.2.1 with new disk images and the internal drive: the flush took
    5 to 90 ms for each `organize` run, with 500 clips of 200 KB or 4 clips of 400 MB. An
    archive makes two for each file and also stores its transfer log. 100 clips of 200 KB
    took 5 to 7 instead of 0.2 seconds on the internal drive and 14 instead of 0.3 on an APFS
    image. 3 clips of 400 MB took about 2.6 instead of 1.9 seconds.
  - Linux has no such call. A file or folder counts as stored there if its own `os.fsync`
    succeeded, because the manual page says that this includes the cache of the drive. A
    message after every normal run would teach people to ignore it. The tests ran in a
    Linux container, without a lost drive.
  - A file that an earlier run moved gets the same flush before its journal state. Before, a
    second `restore` after an interrupted one said `restored` while the image still had the
    file in quarantine.
  - With the clips and the work folder on two images, both copied at the same moment, the
    file was in quarantine without a journal entry. So each cleanup state, and the record
    of `archive` that a file is verified, is stored before the next file step. One flush of
    the work folder is needed after each commit, because `PRAGMA fullfsync` alone lost the
    last state. Without `fullfsync`, 9 of 12 test databases were damaged after a few writes,
    and with it none.
  - 100 clips of 200 KB on the internal drive: quarantine took 4.5 instead of 2.3 seconds,
    restore 3.6 instead of 1.9 and purge 5.4 instead of 2.5. On a busy Mac, all of these
    can take twice as long.
  - No physical external drive or network drive was tested, and no real power loss.
- 24 December 2026 · A damaged catalog entry affects one clip, for
  [#226](https://github.com/kurok/pyvidsort/issues/226), and Ctrl-C while a folder is
  opened stays Ctrl-C, for [#168](https://github.com/kurok/pyvidsort/issues/168). The
  [scan](0001-local-catalog.md) treats a clip with a damaged saved state like a changed
  clip and replaces the state. One finding is not measured again by an inventory scan:
  that the last probe failed. It stays if the size is the same, until a light or deep scan
  probes the clip. The schema is unchanged. Under
  [0009](0009-reversible-cleanup.md), an entry that pyvidsort cannot read protects its
  clip, and a damaged state of the file or its LRF preview stops cleanup of the volume,
  because any clip could be the same file. Under [0012](0012-creator-library.md), a Reject
  is refused if the only other copies have a damaged entry, also with
  `--acknowledge-unique`. Commands that save, copy or label a selection under
  [0013](0013-batches-and-exchange.md) leave such a clip out, name it and end with
  status 1. They refuse a clip that the user names itself. Damaged evidence under
  [0055](0055-labels-and-versions.md) never proves that two files are the same
  recording. A damaged hold blocks its path until a scan or a backup repairs it. A
  database file that SQLite cannot read stays an error. The functions that open a folder
  step by step keep each open folder in one list until it is closed. For 5,000
  generated clips on the internal drive, a first scan still took 0.12 seconds. A
  repeated scan with probe results took 0.25 seconds instead of 0.22, because it now
  checks these results.
- 24 December 2026 · `compare --audition` says what is known about the playback, for
  [#221](https://github.com/kurok/pyvidsort/issues/221). ffplay 6.1.1 on Linux and
  9.0.2 on macOS end with status 0 if they cannot open the sound device. The status is
  no longer enough. A sample counts as played only if the sound clock in the status
  line of ffplay comes within half a second of its end. In test runs without a
  speaker, the last value was 0.06 to 0.10 seconds before the end. Played does not mean
  heard: pyvidsort does not know the volume, and if the output fails during a sample,
  the clock runs on and ffplay reports nothing. A message that the
  device could not be opened is a failure. With status 0, no such message and no such
  clock, the result is not known, which is not an error. The reason of ffplay is cut
  to 100 printable characters and left out if it can contain a path. A slash counts as
  a path, except in the text `Input/output error`. ffplay runs
  without a window, so only a signal such as Ctrl-C ends it early. Ctrl-C then keeps
  the report. The match, the sound comparison and the limits of
  [pair overlap](0019-pair-overlap.md) are unchanged. A busy device was tested only
  with a stand-in for ffplay, and no test used a speaker.
- 24 December 2026 · Labels move to the new clip ID of the same recording, for
  [#179](https://github.com/kurok/pyvidsort/issues/179) and
  [#180](https://github.com/kurok/pyvidsort/issues/180). The rule is the new
  record [0055](0055-labels-and-versions.md). The strict IDs, the path holds and
  the refusal of a replaced file in [0012](0012-creator-library.md) still apply.
  `review.sqlite` gains one additive table, and the catalog schema is unchanged.
  A restore under [0009](0009-reversible-cleanup.md) still checks the full
  content, and the plan after it needs a new decision, because a Reject does not
  move. For a folder that is mounted twice, the cleanup check now also compares
  the saved folder number and stamp of a hold. The import with a full content match in
  [0013](0013-batches-and-exchange.md) stays the way to bring labels to a copy.
- 24 December 2026 · `organize` and `scan` leave out the helper files of macOS, for
  [#183](https://github.com/kurok/pyvidsort/issues/183) and
  [#208](https://github.com/kurok/pyvidsort/issues/208). A helper file has a name
  that starts with `._` and begins with the AppleDouble number and version 2. A
  file with such a name and other content is a clip. Before, the
  [scan](0001-local-catalog.md) left out every such name without a look at the
  content. It now opens the file in the folder that it holds open, follows no link
  and reads 8 bytes. These bytes are not in `measured_read_bytes`, which covers
  byte comparisons only. For 5,000 clips and 5,000 helper files in one folder of an
  exFAT image, a scan directly after mounting took 1.4 to 1.6 seconds instead of 0.6,
  and a repeated scan 0.24 instead of 0.18. A physical drive was not measured. A
  file that cannot be read makes the scan incomplete, so no clip leaves the list.
  Previews and sidecars with such a name are opened only if the folder has a video
  with such a name. The companion rule is unchanged. It compares whole names, so
  `._clip.xmp` does not belong to `clip.mp4`, and an
  [archive](0014-verified-archives.md) of that clip does not contain it. If a real
  video `._clip.mp4` has a helper file `._clip.xmp` beside it, archive and
  [quarantine](0009-reversible-cleanup.md) see only the name and refuse the video.
- 24 December 2026 · `organize` does not copy a real video `._clip.mp4` together
  with `clip.mp4`. On an exFAT image, macOS replaced the video with a helper file
  when `clip.mp4` got its final name, and moved or deleted it together with
  `clip.mp4`. It did not look at the content. [Quarantine and
  purge](0009-reversible-cleanup.md) refuse such drives already, because they lack
  [a safe move](0011-volume-capabilities.md).
- 24 December 2026 · `organize` sets the file date of a copy before the copy gets
  its final name, for [#214](https://github.com/kurok/pyvidsort/issues/214). On
  exFAT, FAT32, APFS and Mac OS Extended images, the date was right when the source
  was moved away directly after the final name. FAT32 rounded it down by up to two
  seconds, so a smaller difference is not reported. A rerun reports another date of
  a file with the same content and does not change it. It cannot tell an interrupted
  copy of an older version from a date that a person set. `organize` has no decision
  record.
- 24 December 2026 · A missing extra or an unfilled worksheet is reported before
  the work that needs it. The extras stay optional as in [0003](0003-quality.md)
  and [0006](0006-audio.md), and no decision record changes.
  - `tools.benchmark_readonly --rank` looks for the packages of the audio extra
    before the first scan, for
    [#152](https://github.com/kurok/pyvidsort/issues/152). It does not import
    them, because the rank stage measures that cost. A package that is installed
    but cannot be imported still stops the run at the rank stage, without results.
  - `tools.evaluate_accuracy` counts empty `exact` and `picture` labels before it
    scans the folder, also for #152. The message has only the count, because the
    worksheet of [0035](0035-aligned-comparison.md) is private. A flag can stay
    `null` for unknown. Other faults keep the general message.
  - The CI test job imports NumPy after it installs the quality extra and fails if
    it cannot, for [#169](https://github.com/kurok/pyvidsort/issues/169). Before,
    a renamed or empty extra only led to more skipped tests. Tests for parts that
    this job does not install are still skipped.
- 24 December 2026 · [Local suggestions](0018-local-proposals.md) and
  [selective Gemma review](0042-gemma-routing.md) still apply after the fix for
  [#202](https://github.com/kurok/pyvidsort/issues/202). One place now ends a job
  for one model and for `gemma4-auto`. A spent budget keeps the report, adds the
  limit to `errors` and ends with status 1. This includes a model request that the
  deadline ended. A stop for another reason, such as a changed model, still has
  status 0. `unfinished_clips` lists the selected clips that this job did not reach.
  An earlier job can have saved a result for them. A suggestion still needs a
  decision before it becomes a keyword.
- 24 December 2026 · A keyword that a person adds cannot contain a comma, for
  [#153](https://github.com/kurok/pyvidsort/issues/153). The rule of the
  [guided trial](0052-tag-corrections.md) now also covers renamed suggestions,
  merges and `tag add`, in the browser and in the terminal. The check compares the
  search form of the word, so a full-width comma counts too. Records of the
  [library](0012-creator-library.md), imports and undo do not pass through it, so a
  saved keyword with a comma stays and can be replaced.
- 24 December 2026 · The labeling page of the [timed review](0037-timed-review.md)
  says that the counts in a correction message are from the last save, for
  [#167](https://github.com/kurok/pyvidsort/issues/167). The page does not count
  again after each change, because the matching rules exist only in Python. The
  rules of [0053](0053-review-comparisons.md) and the worksheet are unchanged. A
  crashed page and a lost browser now give their own reason, for
  [#170](https://github.com/kurok/pyvidsort/issues/170). A crash still loses all
  labels of the session. Browser tests with generated clips change labels after a
  refused save, crash the page and close the browser.
- 24 December 2026 · Two paths of one file for
  [#178](https://github.com/kurok/pyvidsort/issues/178): a folder that is
  mounted twice below the scan folder shows each file under two paths of one
  volume. The guard in [0009](0009-reversible-cleanup.md) and
  [0010](0010-permanent-purge.md) compared other volumes only. A file with more
  listed paths than links now has two paths. It cannot be a complete set of
  hard links, which keep their own reason and refusal. The scan keeps both
  paths in the catalog, because each can have labels, and gives them a
  protection reason. The guard makes the same comparison with the saved list,
  so a catalog from before needs no new scan. If one path is no longer listed,
  a library hold counts if its clip ID names the exact file, and a mark counts
  if the file has kept its change time. Both also count if the path leads to
  the file now. A renamed folder looks the same as a mount that is gone, so a
  protection from its old name now stops cleanup too. A clip that was moved
  alone still leaves its marks and holds. The scan does not enter other drives,
  so an equal file number there cannot match. A purge counts the path of its
  target too, because a new scan does not list a clip in quarantine, while a
  second mount of that one file still shows it. Checked with real second mounts
  of a folder and of single files in Docker, before and after the change.
- 24 December 2026 · The companion rule in the
  [inventory](0001-local-catalog.md) now connects `C0001R01.BIM` to
  `C0001.MP4` and `C0001M01 2.XML` to `C0001 2.MP4`, for
  [#181](https://github.com/kurok/pyvidsort/issues/181) and
  [#197](https://github.com/kurok/pyvidsort/issues/197). The source for the BIM
  name is the public Adobe XMP Toolkit SDK, because no Sony document with this
  name was found. The comments in `XDCAMEX_Handler.cpp` and `XDCAM_Handler.cpp`
  list `709_001_01R01.BIM` next to `709_001_01.MP4`, and `C0001R01.BIM`. They
  show only the number 01, but the search in the code accepts any two digits
  after `M` and `R`. So only 01 matches, and a file with another number is
  reported by name. The file `LocalizableMerged.strings` of Finder in macOS
  27.2.1 has the English forms `name 2`, `name copy` and `name copy 2`. Other
  languages use other words, before or after the name. A Sony file with the same
  words as its clip, such as `C0001M01 Kopie.XML` next to `C0001 Kopie.MP4`, is
  only reported. The check was run with the words of every Finder language and with
  Windows forms such as `name (2)` and `name - Copy`. No copy was made in Finder or
  Windows. Other files are reported only if their name starts with the whole clip
  name, or with the name before an English ending or a number. `Copia de clip.xmp`
  next to `clip.mp4` is missed, because the same rule would name sound and project
  files of other clips. A file that is only close to a clip name protects nothing.
  [Archives](0014-verified-archives.md) copy the clip and end with a warning,
  because a refusal would also stop clips next to an unrelated file. A
  [plan](0009-reversible-cleanup.md) lists the file, and a new one makes the plan
  stale. The files that `tags export --adjacent` writes for a clip in the folder are
  not reported, because the tool chose their names. The exports of 0013 list no
  sidecar files, so they do not change. The catalog schema and the transfer log are
  unchanged. Rescan a volume to apply the new names.
- 24 December 2026 · `organize` holds the source and the destination folder open
  before it lists the clips, and checks that their paths still lead to them, for
  [#207](https://github.com/kurok/pyvidsort/issues/207). Device and folder
  numbers alone are not enough: on exFAT, FAT32 and APFS images, another card at
  the same path had the same numbers. After a disconnect only the open folder
  fails. `organize` therefore also stops if the same card comes back. The check
  runs for each clip and before and after a copy gets its final name. If the
  destination does not exist, the nearest existing folder above it is held, and
  new folders are created below the open folder. A lost drive therefore leaves no
  folder at its mount point. On exFAT and FAT32, closing the held folder of a lost
  drive also fails. That error is ignored, so that it does not replace the message
  about the drive. `Copied` does not mean that the drive has stored the clip.
  In the review, copies of mounted test images were made after this line. On APFS
  the clip was missing after 6 seconds and present after 12, on Mac OS Extended
  missing after 25 and present after 40. The message and the guide say that the last
  clips can be missing, and the same command copies them again. `organize` has no
  decision record, and the drive checks of
  [0011](0011-volume-capabilities.md) and
  [0014](0014-verified-archives.md) are unchanged. A drive that is mounted on a
  subfolder of the destination, or that is not connected at the start, is not
  noticed.
- 24 December 2026 · [Pair overlap](0019-pair-overlap.md) keeps a finished match
  when an optional later step fails, for
  [#156](https://github.com/kurok/pyvidsort/issues/156) and
  [#159](https://github.com/kurok/pyvidsort/issues/159). If the original pictures at
  a start or end cannot be decoded, only that edge stays as first observed, and the
  error names the clip. A possible shared opening then stays inconclusive. If ffplay
  fails, the sound is still compared. The report is incomplete in both cases. The
  decoder now begins 10 ms before a closing edge,
  because the saved time is rounded and can be later than the last frame. The limit
  of 650 ms and the other matching rules are unchanged. A spent budget, a changed
  file or a lost drive still returns no match.
- 24 December 2026 · Media commands keep saved reference frames, for
  [#200](https://github.com/kurok/pyvidsort/issues/200). The
  [amendment in 0029](0029-preview-eviction.md#amendment--saved-frames-stay)
  replaces the shared eviction order of [0023](0023-offline-reference.md) and
  [0033](0033-shared-samples.md). Managed names, the check before each removal and
  the 128 MiB default are the same. Tests save a frame before a scan, comparisons, a
  plan, an inspection, a review session and a batch job, each with a limit of 0. An
  analysis that finds no room for its samples keeps its fingerprints and counts the
  missing pictures.
- 24 December 2026 · One reader checks each entry of the cleanup journal before
  recovery, purge, a plan or a page uses it, for
  [#195](https://github.com/kurok/pyvidsort/issues/195). It replaces an entry by
  a note if a needed field is absent, has a wrong type or a value that
  pyvidsort never writes, or belongs to another kind of entry. The note has the
  ID, the quarantine folder, what else is readable, and where the file can be
  in that state. Such an entry is never restored, purged or closed, and the
  on-drive manifest of [0009](0009-reversible-cleanup.md) still cannot repair
  it. A scan takes only the recorded name and identity of an edited copy from
  an entry, also from a damaged one, and checks these two fields itself.
  - Undo works for all other entries. `purge --close-missing` works for them
    too. It moves and removes nothing, needs a survivor that is read in full,
    and ends only its own entry.
  - New plans and the purges of [0010](0010-permanent-purge.md) are refused
    while an entry is damaged, unless its state is `restored`, `purged` or
    `missing`. This now also covers an unknown state and a purge of another
    clip, which some kinds of damage did not stop before. No command can end
    this block. `scan --confirm-root` with a new location stays refused too.
  - In these three states a damaged entry blocks only while its paired LRF still
    depends on it. In other cases plans, purges and Apply in the browser go on
    beside it, because a healthy entry in these states protects no file either.
  - Fields that older versions did not write stay optional. New entries split a
    file name in the same way on every Python version. Python 3.14 finds no
    extension in a name like `..mp4`, so older versions could write two forms of
    the recorded names. The reader accepts both on every Python version. The
    journal format is unchanged.
- 24 December 2026 · `docs/wiki/` holds how-to pages with worked examples for
  people who are new to pyvidsort. They link to the guides for the details. The
  pages use wiki names, and `docs/wiki/README.md` says how to copy them to a
  GitHub wiki. No program code and no decision changes.
- 24 December 2026 · Second mounts for
  [#147](https://github.com/kurok/pyvidsort/issues/147): the guard in
  [0009](0009-reversible-cleanup.md) and [0010](0010-permanent-purge.md) looked
  for other volumes among the parents of the target only. A mount point has
  other parents than the original folder. The guard now also compares the clip
  and its LRF with everything that every other volume saved: its recordings,
  segment marks, library holds, and the files that its unfinished operations
  need. An equal file number, size and time blocks. If the saved device number
  differs, this counts only for a path in a subfolder, or if the folder number
  of the volume is among the parents, and not while the other drive is
  connected in its own place. An equal file number and name counts as an edit
  only if both volumes share an unchanged recording or that folder number is
  among the parents, because another drive can have the same number and name.
  A shared unchanged recording also shows which folders are equal. A clip of
  the same name there blocks, even if it was replaced or the folder was
  renamed. For a replaced clip the guard also reads the folders on the same
  drive where the other volume recorded, holds or needs a file of that name.
  A mark or hold does not follow a clip that moves to another folder. A move
  gives a file a new change time on APFS and on Linux drives. If the change time
  is the same, its folder was renamed or mounted elsewhere, and the protection
  counts. HFS+, FAT32 and exFAT keep the time, so the guard also refuses a single
  clip that was moved there. If the time differs,
  the protection ends only if the other volume is still at its path and the old
  folder there is a different one. A purge does not know the change time from
  before the quarantine. Mount tables were not used, because they exist only on
  Linux and do not show a folder that is not mounted. Record 0009 rebuilds the
  guard before staging and before moving. The live folders are still read each
  time. Saved data is read again only after another connection changed its
  database.
- 24 December 2026 · A scan compares its options with the
  [catalog](0001-local-catalog.md) before it changes anything, for
  [#198](https://github.com/kurok/pyvidsort/issues/198). A missing `-r` that
  would drop existing clips is refused, and `--no-recursive` states the choice.
  `--exclude` and `recursive = false` in a [batch job](0013-batches-and-exchange.md)
  are explicit, so they still apply. The report counts the clips that left the
  list by reason. A clip that is probably listed again under another name, and a
  clip that is missing after a confirmed root change, have their own reasons. The holds of
  [0012](0012-creator-library.md) use the review database and do not depend on
  the list. The catalog schema is unchanged.
- 24 December 2026 · `organize --apply` now compares an existing target of the
  same size by content, for
  [#196](https://github.com/kurok/pyvidsort/issues/196). It reuses the full byte
  comparison of [0002](0002-comparison.md) and its checks for changed files. A
  target that differs, cannot be read or is the source file itself is a conflict
  with exit code 1. The preview does not compare content, because that can take
  as long as the copy. No decision record changes. The command still uses no
  catalog or work directory, so a `pause` file does not stop it.
- 24 December 2026 · The documents are rewritten around what a user wants to do.
  The front page is short, each task has one guide, and commands, error messages
  and terms have reference pages. Measurements and detailed procedures moved to
  `docs/results/`, and this log moved out of the decision index. The guides now
  say that the web pages are tested only in Chrome and Chromium, for
  [#155](https://github.com/kurok/pyvidsort/issues/155), and what the camera card
  rule means for an exported Blu-ray folder, for
  [#166](https://github.com/kurok/pyvidsort/issues/166). No program code changes.
  In the decision records only links changed, so all decisions still apply.
- 24 December 2026 · A refused plan names each changed or protected clip and
  each interrupted operation. A protected clip and an operation come with a
  command that fits, for
  [#151](https://github.com/kurok/pyvidsort/issues/151). JSON errors gain
  `cause` and `blocked`. The refusals of [0016](0016-frozen-plans.md) are the
  same, and nothing is left out of a plan. All changed clips, or else all
  protected ones, are now reported at once, before any file is read in full.
  Recovery and purge keep the rules of [0009](0009-reversible-cleanup.md) and
  [0010](0010-permanent-purge.md).
- 24 December 2026 · The companion rule in the
  [inventory](0001-local-catalog.md) now connects `C0001M01.XML` to
  `C0001.MP4`, for [#148](https://github.com/kurok/pyvidsort/issues/148).
  The Sony PDW-HR1 and PDW-F800 manuals list only `C*M01.XML` and `C*M02.KLV`
  as clip metadata, so other numbers and extensions do not match. Both
  manuals describe MXF clips, not MP4. The scan,
  [archives](0014-verified-archives.md) and the live checks in 0009, 0010 and
  0025 share one function. If `C0001M01.MP4` is in the same folder, the file
  protects both clips and the archive refuses both. The catalog schema and
  the transfer log are unchanged. Rescan a volume to apply this. A resumed
  archive then adds the XML file.
- 24 December 2026 · A separate CI job runs the browser and audio tests with the
  Google Chrome of the runner image and fails if one of them is skipped, for
  [#149](https://github.com/kurok/pyvidsort/issues/149). Before, all 27 were
  skipped and CI was green. Without Chrome or the audio extra, which stays
  optional as in [0006](0006-audio.md), a local run still skips them. No
  decision record changes. The documents now list
  [what CI leaves out](../development/testing.md#what-ci-leaves-out).
- 23 December 2026 · Tests now fail if the check for overlapping volumes and
  saved ranges is skipped before the archived edit of a restored trim is
  purged, or if a recording with another size counts as unchanged, for
  [#150](https://github.com/kurok/pyvidsort/issues/150). The checks in
  [0010](0010-permanent-purge.md) already worked. The product code is
  unchanged.
- 23 December 2026 · A picture tour shows the main steps with screens of the
  current web pages. `python -m tools.make_tour` makes it from generated clips
  in a temporary directory. No product behavior or decision changes.
- 23 December 2026 · Issue forms set labels and ask whether a video file
  moved or disappeared. CI cancels outdated pull request runs, never runs on
  `main`. `CHANGELOG.md` records what a user can notice. ADR 0048 still
  applies.
- 23 December 2026 · Tests moved to `tests/`, guides to `docs/guide/`,
  contributor pages to `docs/development/` and measurements to
  `docs/results/`. The package, its commands and the `tools` module names are
  unchanged, so no decision record changes. `tests.test_docs` checks every
  relative link and heading anchor in the Markdown files.
- 23 December 2026 · CI tests Python 3.14 only and caches pinned Python
  packages and the Ubuntu packages of FFmpeg. A slow mirror had stretched
  the FFmpeg step from 20 seconds to as much as 20 minutes. Support for
  Python 3.9 is unchanged, but its check is now a
  [local run](../development/testing.md#verify-the-python-distribution). No decision
  record changes.
- 23 December 2026 · The correction message names each count that differs,
  and sets that no choice of holds can match are refused before labeling,
  for [#141](https://github.com/kurok/pyvidsort/issues/141). Unequal groups
  that holds can make comparable are still accepted, as in
  [0053](0053-review-comparisons.md).
- 23 December 2026 · If the labels of the second study set differ from the
  first, the organizer can now correct them, for
  [#139](https://github.com/kurok/pyvidsort/issues/139). The page kept no
  labels before. The matching rules of
  [0053](0053-review-comparisons.md) are unchanged. The organizer still
  chooses the preferred copy, because its label conflicts need an
  independent choice.
- 23 December 2026 · Ctrl-C during an archive now prints the manifest path
  and records the unfinished file with the status `interrupted`, for
  [#125](https://github.com/kurok/pyvidsort/issues/125). The
  [archive decision](0014-verified-archives.md) keeps its transfer log and
  resume checks. With `--redact` the path is not printed.
- 23 December 2026 · Clips without a duration are still skipped by the
  checks in [0003](0003-quality.md), 0005, 0007, 0017 and 0019. For
  [#124](https://github.com/kurok/pyvidsort/issues/124) the message now
  separates a clip that was never probed from a file that records no
  duration, using the metadata saved under [0001](0001-local-catalog.md).
  Nothing estimates a duration or changes the file.
- 23 December 2026 · Range notes in private tag imports follow the merge
  rules in [0013](0013-batches-and-exchange.md), for
  [#123](https://github.com/kurok/pyvidsort/issues/123). A different note
  was dropped without a conflict. Matching ranges, protection holds and
  imports without `--private` keep the rules of
  [0012](0012-creator-library.md). The exchange schema is unchanged.
- 23 December 2026 · Browser marks at the end of a clip stop at the
  recorded duration, for [#122](https://github.com/kurok/pyvidsort/issues/122).
  The [range checks](0012-creator-library.md) in the local store are
  unchanged and still decide what can be saved. The page now explains a
  range that they would refuse.
- 23 December 2026 · For [#121](https://github.com/kurok/pyvidsort/issues/121)
  [pair overlap](0019-pair-overlap.md) keeps the picture match when the
  optional sound check cannot read two seconds from a side. The report
  stays incomplete and names that side. A spent budget, a changed file or a
  lost drive still returns no match.
- 23 December 2026 · For [#120](https://github.com/kurok/pyvidsort/issues/120)
  the [storage queue](0017-storage-review.md) leaves out only the clips
  named in an error and keeps checking the others. A spent budget, a pause
  or a drive that stays disconnected still ends the later stages. An
  [exact comparison](0002-comparison.md) names the copy that could
  not be read and compares the remaining ones again in full. A copy that
  changes after its comparison still removes its whole group. Only exact
  copies count toward the goal, and [technical flags](0022-technical-flags.md)
  remain review evidence.
- 23 December 2026 · One file without read access no longer ends a metadata
  scan, for [#119](https://github.com/kurok/pyvidsort/issues/119). The
  [catalog](0001-local-catalog.md) now records it as a protected
  clip after it checks that the file is unchanged. A lost or replaced
  drive still leaves the scan incomplete.
- 23 December 2026 · Metadata edits no longer block archive resume, for
  [#118](https://github.com/kurok/pyvidsort/issues/118). The
  [archive decision](0014-verified-archives.md) now excludes the metadata
  revision from the resume check. The transfer log format is unchanged, so
  logs from earlier versions can resume too.
- 23 December 2026 · Undo works after a drive gets a new device number, for
  [#129](https://github.com/kurok/pyvidsort/issues/129). The amendment in
  [0025](0025-paired-recovery.md) explains the evidence that replaces the
  number. Quarantine in 0009 and purge in 0010 still require the saved
  number.
- 23 December 2026 · An interrupted [purge](0010-permanent-purge.md) whose
  file is gone can be closed as `missing` after a local check and a typed
  confirmation, for [#117](https://github.com/kurok/pyvidsort/issues/117).
  Nothing is moved or removed, and the entry never counts as purged.
  Quarantine and Undo in 0009, the paired LRF order in 0025 and the
  capability check in 0011 are unchanged.
- 23 December 2026 · The [inventory](0001-local-catalog.md) now recognizes
  four more card layouts for
  [#116](https://github.com/kurok/pyvidsort/issues/116). These are `M4ROOT` and
  `MP_ROOT` from Sony, `PANA_GRP` from Panasonic and `XFVC` from Canon.
  Their clips get the same protection as other cards, so
  [archives](0014-verified-archives.md) refuse them. Rescan a volume to
  apply this to an existing catalog.
- 23 December 2026 · Reconnected drives for
  [#115](https://github.com/kurok/pyvidsort/issues/115): the guard in 0009
  and 0010 no longer skips a volume whose saved device number differs. It
  looks for the folder by its saved path and by its number, and counts it if
  one of its recordings is unchanged there. Numbers alone prove nothing,
  because cards with the same layout share them. A volume without unchanged
  recordings is not recognized until it is scanned again. A copy with equal
  file numbers and times counts as the same drive, unless the other drive is
  connected in its own place. The change time tells an original from a file
  copy there, but not from an image clone.
- 23 December 2026 · The overlapping-root check for
  [#113](https://github.com/kurok/pyvidsort/issues/113) compares device and
  inode numbers of the parent folders as well as path text. The guard in
  0009 and 0010 and the separation of private files keep their meaning.
  A different spelling of a folder no longer gets past them.
- 23 December 2026 · Accented names for
  [#111](https://github.com/kurok/pyvidsort/issues/111) are compared after
  NFC normalization. The [catalog](0001-local-catalog.md) keeps the exact name
  from the drive, so clip IDs and file operations do not change. Every
  companion name that matched by case still matches in the hold checks of
  0009 and 0010. Patterns also still match the stored form.
- 23 December 2026 · Folder copies for
  [#109](https://github.com/kurok/pyvidsort/issues/109) use a hidden staging
  file, as in [verified archives](0014-verified-archives.md), so an
  interrupted copy never has the final name. They add no journal, resume or
  readback. Use the archive command when a copy needs verification.
- 23 December 2026 · [Review comparisons](0053-review-comparisons.md) extend
  the workload checks in 0037. The export format in 0013 and the storage
  queue in 0017 are unchanged. Reviewers still cannot see the labels.
- 23 December 2026 · [Tag corrections](0052-tag-corrections.md) extend the
  guided passes in 0030 with the frozen preview from 0012. Human review
  under 0018 and the keyword history in 0031 still apply.
- 23 December 2026 · [Trial coverage](0051-trial-coverage.md) reuses the
  comparison in 0002 and the budgets in 0026 without changing them. The
  worksheet check in 0035 now covers hidden folders that the scanner enters.
- 23 December 2026 · [Drive workspace](0050-drive-workspace.md) extends
  [local review](0008-web-review.md) with on-demand analysis and
  [storage goals](0017-storage-review.md). It adds a preview-only route
  to [browser batches](0021-browser-batches.md) and optional date and
  format layouts to [verified archives](0014-verified-archives.md).
  [Separate purge approval](0010-permanent-purge.md) remains unchanged.

- 23 December 2026 · [Creator rehearsals](0049-creator-rehearsals.md)
  extend [library search](0012-creator-library.md) and
  [saved frames](0023-offline-reference.md) with an explicit reconnect.
  The [tag trial](0030-tag-trials.md) records the effective policy,
  including [combined review](0047-gemma-combined.md). No catalog
  migration, cleanup permission or default model change is needed.

- 22 December 2026 · [Community triage](0048-community-triage.md)
  separates new reports from accepted roadmap work. The
  [contributor checks](../../CONTRIBUTING.md#your-first-contribution)
  cover Python compatibility, wheel contents and the offline CLI.
  The source distribution includes the workflow referenced by its
  testing guide.
  The existing media, review and cleanup decisions remain unchanged.

- 22 December 2026 · [Combined review](0047-gemma-combined.md) combines
  [v3 evidence](0045-gemma-evidence.md) and [v4 terrain](0046-gemma-terrain.md)
  under one [final producer](0042-gemma-routing.md). It extends
  [worker setup reuse](0044-mlx-worker-lifecycle.md) and
  [score validation](0030-tag-trials.md) to two prompts.
  [Keyword approval](0018-local-proposals.md) stays unchanged.

- 22 December 2026 · [Terrain tags](0046-gemma-terrain.md) extend the
  [versioned prompts](0045-gemma-evidence.md). Each worker uses the
  same vocabulary and the [coverage rules](0043-gemma-coverage.md)
  stay in force. The [scorers](0030-tag-trials.md) check all four
  policy and prompt pairs. [Approval](0018-local-proposals.md) and
  [worker isolation](0044-mlx-worker-lifecycle.md) remain unchanged.

- 22 December 2026 · [Gemma evidence](0045-gemma-evidence.md) adds a
  prompt for both [selective workers](0042-gemma-routing.md) and
  preserves [coverage checks](0043-gemma-coverage.md). The
  [scorers](0030-tag-trials.md) verify historical prompt pairs.
  [Memory and isolation](0044-mlx-worker-lifecycle.md) and
  [keyword approval](0018-local-proposals.md) remain unchanged.

- 22 December 2026 · [MLX setup and shutdown](0044-mlx-worker-lifecycle.md)
  clarifies [worker isolation](0036-offline-mlx.md) and the
  [two-stage handoff](0042-gemma-routing.md). The [RSS guard](0034-runtime-memory.md),
  [coverage checks](0043-gemma-coverage.md) and model identities stay
  in force. [Tag trials](0030-tag-trials.md) still require independent
  creator observations.

- 22 December 2026 · [Gemma coverage](0043-gemma-coverage.md) extends
  [selective review](0042-gemma-routing.md) and preserves its worker,
  memory and approval boundaries. [Trial scoring](0030-tag-trials.md)
  checks both policy versions and rejects incompatible evidence.

- 22 December 2026 · [Selective Gemma review](0042-gemma-routing.md)
  extends [MLX isolation](0036-offline-mlx.md) and
  [trial evidence](0030-tag-trials.md) to sequential workers.
  [Sample reuse](0033-shared-samples.md), [worker memory limits](0034-runtime-memory.md)
  and [explicit acceptance](0018-local-proposals.md) still apply.
  [Offline results](../results/tagging.md#selective-review-results) use
  isolated test catalogs and an agent reference.

- 22 December 2026 · [Replaying agent decisions](0037-timed-review.md#replaying-agent-decisions)
  measures player and queue cost after reviewers have chosen their
  marks. The [browser replay](../results/walkthrough.md#browser-replay-of-agent-decisions)
  leaves human timing and the earlier physical USB results separate.

- 22 December 2026 · [Agent-selected ranges](0037-timed-review.md#agent-selected-ranges)
  separate partial highlight coverage from loss of a distinct recording.
  The [editorial simulation](../development/creator-trial.md#simulated-editorial-choices)
  leaves creator timing and cleanup authorization unchanged.

- 22 December 2026 · [Agent references](0030-tag-trials.md#agent-references)
  apply the existing tag scoring decision to a frozen three-agent
  reference and offline keyword checks. Independent creator evidence
  remains open.

- 22 December 2026 · [Shareable capability checks](0001-local-catalog.md#shareable-capability-checks)
  report safe counts and flags for the work area, FFmpeg, FFprobe
  and the active Rust extension. Inventory has no new dependencies.

- 22 December 2026 · [Shared preparation costs](0037-timed-review.md#preparation-cost)
  include both scans and the comparison in one timed interval. The
  [USB camera replay](../results/walkthrough.md#camera-previews-on-a-physical-usb-drive)
  separates that work from each playback pass.

- 22 December 2026 · [Scripted playback](0037-timed-review.md#replaying-the-comparison)
  now accepts prepared sets through a dedicated command. A single
  checked inventory supplies the test roles. Reports remain separate
  from creator observations.

- 22 December 2026 · [Inference costs](0030-tag-trials.md#resource-measurements-before-human-review)
  validate the same model and prompt combinations as paired tag
  scoring. Historical MLX reports still require memory and shutdown
  evidence.

- 22 December 2026 · [Matched reviews](0037-timed-review.md#minimum-keeper-count)
  compare the minimum number of required keepers. The [JSON reader](0013-batches-and-exchange.md)
  rejects repeated fields in decision and tag imports and private
  trial reports, including nested objects.

- 22 December 2026 · [Tag trial file identity](0030-tag-trials.md#file-identity-in-exported-tag-trials)
  checks available SHA-256 values across private reports and exposes
  only aggregate counts. Portable export remains optional.

- 22 December 2026 · [Paired visual playback](0037-timed-review.md#paired-visual-playback)
  uses both timestamps from the assisted queue. The manual pass,
  storage credit and first-frame timing rules stay the same.

- 22 December 2026 · [VideoToolbox](0041-videotoolbox.md) extends
  [adaptive screening](0039-adaptive-sampling.md) independently of
  [Rust acceleration](0040-native-visual.md). The [camera measurements](../results/accuracy.md#videotoolbox-on-macos)
  include process CPU, elapsed time, memory and catalog size.

- 22 December 2026 · [Optional Rust acceleration](0040-native-visual.md)
  preserves aligned evidence, fixed-window cache bytes and adaptive
  reports under records 0035, 0038 and 0039. The [camera checks](../results/accuracy.md#rust-comparison-costs)
  distinguish matching speed and retained memory from decoding cost.

- 22 December 2026 · [Tag trial evidence](0030-tag-trials.md#corrections-and-uncertain-saves)
  now follows the vocabulary, category and frame limits of each
  current local runtime. [Human corrections](../results/tagging.md#guided-browser-trial)
  remain unrestricted by the model vocabulary. No inference or storage
  format changed.

- 22 December 2026 · [Offline lookup](0023-offline-reference.md#observing-an-offline-lookup)
  now tests the rendered pictures. A failed APFS remount cannot cause
  automatic removal of a still-attached test image. [Rehearsals](../results/test-history.md#timed-offline-lookup)
  stay separate from creator observations.

- 22 December 2026 · [Inventory exclusions](0001-local-catalog.md#sample-selection-in-large-folders)
  use a temporary set for literal paths. [Sample scan measurements](../results/walkthrough.md#selecting-a-small-sample)
  confirm the same master and preview coverage with no catalog growth.
  Glob patterns and live protection checks retain their existing behavior.

- 22 December 2026 · The [roadmap check](../development/testing.md#verify-the-github-roadmap)
  compares a read-only GitHub export with the issue checklists. It
  neither reads catalogs nor submits observations. [Tag trials](0030-tag-trials.md)
  and [timed reviews](0037-timed-review.md) still require independent
  evidence. This contributor tool changes no storage or runtime decisions.

- 22 December 2026 · [Tag trial corrections and recovery](0030-tag-trials.md#corrections-and-uncertain-saves)
  keep confirmation tied to a refreshed roster. A failed request
  cannot cause an automatic second write. The guided trial still uses
  the [library approval workflow](0018-local-proposals.md) and keeps
  independent answers outside the model context.

- 22 December 2026 · [Timed review](0037-timed-review.md#incomplete-reviews-and-distinct-recordings)
  preserves unfinished ranges across navigation and checks distinct
  recording workloads. The player and exported observations share the
  same stop and timeout rules. [Exact verification](0002-comparison.md)
  remains the only source of byte credit.

- 22 December 2026 · The [private benchmark](../results/walkthrough.md)
  reports incomplete stages even when an individual command completed
  with a warning. A later ranking pass cannot restore a preview rejected
  during visual analysis. This preserves the source checks in
  [0002](0002-comparison.md) and the shared worker in
  [0026](0026-shared-worker.md). Measurement status never authorizes
  a file change.

- 22 December 2026 · [Adaptive screening](0039-adaptive-sampling.md)
  extends [fixed review windows](0038-edit-windows.md) and reuses
  [aligned samples](0035-aligned-comparison.md). The same source checks
  and [catalog refresh rules](0024-catalog-refresh.md) apply. The
  [camera trials](../results/accuracy.md#adaptive-checks-on-long-recordings)
  measure the trade-off. Review and cleanup permissions stay unchanged.

- 22 December 2026 · [Candidate edit checks](0038-edit-windows.md) extend
  [aligned comparison](0035-aligned-comparison.md) without changing the
  default. [Private trials](../results/accuracy.md#bounded-edit-checks) distinguish
  a located edit from a pair that needs more evidence. The storage and
  confirmation boundaries of 0017 and 0016 remain in force.

- [Recovery across USB reconnection](../results/macos-validation.md#recovery-across-a-physical-usb-reconnect)
  verified a fresh restore under [0009](0009-reversible-cleanup.md).
  A separate [paired recovery](0025-paired-recovery.md) verified both
  survivors and the approvals required by [0010](0010-permanent-purge.md).
  Power loss during active writes remains outside this evidence.

- A [physical disconnect](../results/macos-validation.md#physical-usb-disconnect-during-inventory)
  verified the incomplete scan behavior in [0001](0001-local-catalog.md)
  and the offline search rules in [0012](0012-creator-library.md).
  The rescan preserved both IDs and the tag without a schema change.

- The [near-full USB trial](../results/macos-validation.md#nearly-full-physical-usb-volume)
  verified [0011](0011-volume-capabilities.md) on native FAT32 and
  the [0009](0009-reversible-cleanup.md) recovery path on a USB-backed
  APFS image. Neither result changes which drivers can move files.

- The [integration tests at `4aa4678`](../results/release-checks.md#latest-merge-verification)
  exercise the inventory transaction in [0001](0001-local-catalog.md)
  and the paired recovery checks in [0025](0025-paired-recovery.md).
  The metadata container verifies the copy-only export rules in
  [0015](0015-copy-only-keywords.md).
  The study rules in [0030](0030-tag-trials.md) and
  [0037](0037-timed-review.md) still require independent judgments.
  Scripted review results confer no permission to move or purge media.

- [Padded Matroska tag targets](0015-copy-only-keywords.md#padded-matroska-tag-targets)
  clarify how to verify a change in ExifTool's display against unchanged
  numeric targets. The copy-only rules in [0015](0015-copy-only-keywords.md)
  and [exclusive publication](0011-volume-capabilities.md) still apply.

- 2026-12-22. [Agent collaboration](../../AGENTS.md#delegate-work-on-every-task)
  assigns implementation, review and pull request monitoring to separate
  contributors as the task requires. [ADR 0026](0026-shared-worker.md)
  still limits media work to a single worker. [ADR 0009](0009-reversible-cleanup.md)
  and [ADR 0010](0010-permanent-purge.md) still require separate user
  approvals for cleanup and purge. This contribution workflow changes
  neither runtime behavior nor the approval model.

- [Interrupted rescans](0001-local-catalog.md#replacements-during-a-rescan)
  keep the earlier identity searchable while changed files await a
  complete inventory. [Refresh invalidation](0024-catalog-refresh.md)
  still precedes traversal. The [checkpoint tests](../results/test-history.md#changed-recordings-at-a-checkpoint)
  and [macOS trials](../results/macos-validation.md#interrupted-inventory)
  cover the transaction boundary without a schema migration.
- [Confirmed root changes](0001-local-catalog.md#confirmed-root-changes)
  keep the existing root and its recovery identity until the whole
  replacement inventory can be published. [Read-only remap tests](../results/macos-validation.md#interrupted-root-changes)
  cover APFS, exFAT and a FAT32 USB drive. Records 0024 and 0025 still
  require immediate cache invalidation and recovery before reassignment.
- [Post-merge verification](../results/release-checks.md#verification-snapshot) at
  `a388a23`. Records 0009–0011 and 0025 still require separate purge
  approval, survivor verification and filesystem capability checks.
  The [disposable recovery run](../results/macos-validation.md#post-merge-recovery-check)
  exercised those rules. Records 0033–0035 keep sample reuse optional,
  model resource limits explicit and visual matches advisory.
- The [live MLX follow-up](https://github.com/kurok/pyvidsort/blob/c4b6aeefabf685733025cf69523975d643a1504a/TESTING.md#live-mlx-check)
  verified admission, process shutdown and cached picture reuse on
  generated footage. The [matched sample](https://github.com/kurok/pyvidsort/blob/d225d07d288a0866ef0309510da74df784e899ef/docs/walkthrough.md#matching-the-worksheet-to-the-benchmark)
  ties performance measurements to a blank worksheet. Neither trial
  authorizes cleanup or establishes human review accuracy.

- [Recording holds on USB](../results/test-history.md#recording-holds-on-usb).
  Record 0001 now includes filename holds in inventory. Records 0002,
  0009 and 0010 continue to exclude protected recordings from exact
  savings and check for late holds before moving or purging files.
- Initial segment release. The same source identity checks, preview validation,
  CPU accounting and optional dependency boundary apply to all segment runs.
  Segment results use their own cache entries. See `tests/test_segments.py`.
- Redundancy detection. Records 0001–0004 still apply to input identity,
  preview validation, optional NumPy and bounded timeline decoding. Record
  0005 adds separate fingerprints and prevents double counting within a run.
  See `tests/test_redundancy.py`.
- Audio review. Records 0001–0005 continue to govern the catalog, visual
  selection and unmodified sources. Record 0006 narrows only the optional
  audio-aware estimate for low-change holds. See `tests/test_audio.py`.
- Segment ranking. Records 0001–0006 still govern media identity, sparse
  sampling, original audio and the standalone commands. Record 0007 defines
  the joint cache read and ranking policy. See `tests/test_ranking.py`.
- Local review. Records 0001–0007 continue to govern checked media, analysis
  and queue selection. Record 0008 separates mutable review decisions from
  those caches. See `tests/test_web.py` and `tools/check_web.py`.

- Reversible cleanup. Records 0001–0007 govern read-only evidence and
  selection. Record 0009 extends the default review mode in 0008 with an
  explicit write capability and an independent recovery journal. See
  `tests/test_cleanup.py`, `tests/test_ranking.py` and the Docker Desktop checks.
- Permanent purge. Records 0001–0008 still govern read-only analysis and
  review. Record 0010 extends the journal in 0009 with decision snapshots
  and explicit purge states. Apply and Restore keep their existing scope.
  See `tests/test_purge.py`, `tools/check_web.py` and `tools/benchmark_purge.py`.
- Native macOS validation. Record 0011 extends 0009 and 0010 with
  a preflight check and consumption of approvals on offline attempts.
  Read-only evidence under 0001–0008 is unchanged. See `tests/test_cleanup.py`,
  `tests/test_purge.py` and `tools/benchmark_macos.py`.
- Creator library. Record 0012 extends 0008 with searchable metadata and
  adds holds to 0009–0011. The media inspection boundary remains intact.
  See `tests/test_library.py` and `tools/check_web.py`.
- Interrupted inventory. Records 0001 and 0012 now cover directory
  identity during traversal and offline access to incomplete inventories.
  A failed metadata probe must still pass source identity checks before
  the failure is attributed to a clip. Device errors stop the scan.
  Record 0024 still governs refresh. The scan keeps the existing schema
  and cleanup confirmations. [Read-only image trials](../results/macos-validation.md#interrupted-inventory)
  cover a temporary unmount and a partial traversal.
- Batch and exchange. Record 0013 reuses the catalog and review boundaries
  of 0001 and 0012. Reports and metadata cannot grant permissions under
  0009–0011. See `tests/test_batch.py` and `tests/test_exchange.py`.
- Archive. Record 0014 combines the move checks in 0011 with library
  choices in 0012 and select exports in 0013. Source recovery and purge
  remain independent. See `tests/test_archive.py` and `tools/check_web.py`.
- Embedded keyword export. Record 0015 adds derivative-copy validation to
  0013 and reuses 0011 and 0014. It has no authority over the original or
  its cleanup status. See `tests/test_embed.py`.
- Terminal cleanup. Record 0016 extends 0008–0012 with mark context,
  frozen plans and versioned whole-clip rejections. Purge still needs
  separate approval. See `tests/test_plans.py` and `tools/benchmark_macos.py`.
- Saved protections across queues. Records 0009, 0010 and 0016 share
  the latest Keep and reference checks for an identified recording.
  A change of queue or an incomplete journal snapshot cannot grant
  permission. See [regression checks](../results/test-history.md#saved-marks-across-queues)
  and [native measurements](../results/macos-validation.md#saved-marks-across-queues).
- Recovery after a staged purge. Records 0009, 0010 and 0025 require
  an occupied destination to stop cancellation before the staged file
  moves. [Recovery checks](../results/macos-validation.md#late-recovery-collision)
  verify a fresh ticket and byte-identical restoration.
- Independent survivors. The [cross-operation check](0016-frozen-plans.md#survivors-across-operations)
  applies 0009, 0010, 0016 and 0025 to overlapping approvals. One move
  can invalidate another preview. The journal identifies required live
  files and the verifier checks current bytes, including the original
  behind a trim. See [the generated trial](../results/test-history.md#two-previews-for-the-last-live-copy).
- Storage review. Record 0017 extends 0002 with coverage and 0007 with
  whole-clip ordering. Decisions in 0012 and approvals in 0016 remain
  independent. See `tests/test_priority.py` and `tools/benchmark_similarity.py`.
- Local suggestions. Record 0018 uses the library and sample times from
  0012 and 0017. The [runtime check](0018-local-proposals.md) validates
  the installed model, original and sampled LRF before each picture
  and before saving proposals. A completed run requires matching
  catalog stamps for reuse. See [preview replacement tests](../../tests/test_shared_samples.py).
  [0036](0036-offline-mlx.md) shares the same checks and private
  proposal workflow with a dedicated MLX process on macOS.
  The worker constrains each reply to the shared JSON schema. Parent
  validation and the need for explicit human review remain unchanged.
  Approval updates library metadata only. Cleanup and
  embedded export remain separate. See `tests/test_suggestions.py`.
- Group review. Records 0018 and 0030 retain the boundary between pending
  labels and approved keywords. The browser revalidates every selected
  proposal. The scorer checks resolved words on the correct clips. See
  [group tests](../../tests/test_group_suggestions.py) and
  [offline search validation](../../tests/test_tag_workflow.py).
- Private walkthrough. Records 0001, 0002, 0007, 0012 and 0017 still
  govern read-only measurements, path identity and storage accounting.
  The new benchmarks use isolated catalogs. Only generated media enters
  decision and reconnect tests. See [results](../results/walkthrough.md).
- Pair inspection. Record 0019 revises only the reference ordering in
  0005 and uses the checked sample readers from 0003 and 0006. Pair
  observations cannot approve a plan or verify a survivor. See `tests/test_overlap.py`.
- Browser inspection. Record 0020 extends 0008 and 0012 with shared
  playback and decisions. Records 0009–0011 and 0016 still require their
  own approval, identity and survivor checks. See `tests/test_inspection.py`.
- Batch quarantine in the browser. Record 0021 reuses 0016 and extends
  0009. The single-use purge workflow and drive gates in 0010–0011 are
  unchanged. See `tests/test_web_plans.py` and the native measurements.
- [Checks after saving intent](0009-reversible-cleanup.md#after-the-journal-commit).
  Records 0009–0011, 0016 and 0025 require current folders and survivor
  evidence at the time of a move. Only the operation being prepared and
  its optional paired preview are excluded from prior quarantine history.
  [Regression tests](../results/test-history.md#changes-during-a-journal-write)
  cover late holds, missing survivors, low space and folder replacement.
- [Final purge checks](0010-permanent-purge.md#last-checks-before-unlink)
  extend 0010 and 0025 to recheck live paths and paired files after
  content verification. The survivor rule from 0016 also applies to
  exact copies chosen during purge. A fresh approval is required if
  a different candidate is needed.
- Aligned comparison. Record 0035 extends 0002 and 0017. The private
  [accuracy worksheet](../results/accuracy.md) evaluates byte matches, visual
  candidates and 0003 signals separately. Both modes now check sidecar
  stamps and reject changes to files outside the catalog during a trial.
  The [trial input checks](0035-aligned-comparison.md#private-trial-inputs)
  align the sample with the measured workload and guard the source
  against temporary directory probes.
  The [full-folder check](../results/walkthrough.md#full-folder-exact-comparison)
  separates size-based negative controls from eligible byte comparisons.
  [Changed endings](0035-aligned-comparison.md#short-changes-at-the-end)
  show why an additional timestamp cannot certify full equivalence.
  [Technical controls](../results/accuracy.md#technical-controls-and-cost)
  leave unlabeled blur and shake outside false-alarm rates under 0003.
  The default image cache in 0033 and the review and cleanup boundaries
  remain unchanged.
- Different takes on the same background. Record 0017 now checks shared
  and nearby changes on the fingerprints from both modes of 0035.
  Record 0013 requires compatible visual reports for resume. See the
  [generated tests](../results/accuracy.md#similar-backgrounds) and `tests/test_change_regions.py`.
  The Docker test image includes the generator only. Media and
  private worksheets stay outside the build context.
- Technical flags. Record 0022 extends the interpretation of 0003 and
  0017. Dismissals leave raw measurements, clip metadata and authorization
  boundaries intact. See `tests/test_evidence.py`.
- Offline recall. Record 0023 reuses the identity model from 0012 and
  portable transfers from 0013. A saved frame is disposable. Eviction
  cannot remove a label or hold. See `tests/test_references.py` and the
  [offline browser trial](../results/test-history.md#offline-replay-in-a-browser).
  The [timed lookup](../development/creator-trial.md#try-an-offline-lookup-by-itself)
  uses a disposable library and reports user-selected aids separately
  from automatically verified replay. The ordinary UI adds no tracking.
  Replaying a matching range after remount preserves the existing
  separation between library search and cleanup approval. In the first
  [recorded lookup](../development/creator-trial.md#creator-lookup-result), the
  creator chose a different clip. The browser made zero offline media
  requests. The existing design distinguishes these two outcomes.
- Catalog refresh. Record 0024 extends 0001, 0002 and 0013. Version 3
  keeps existing identities and measurements during migration. The
  [scale checks](../results/test-history.md#inventory-and-comparison-at-scale)
  distinguish logical duplicate bytes from physical release under 0010.
  The macOS trial also checks migration with a recoverable operation.
- Paired recovery. Record 0025 extends 0009–0011, 0016 and 0021 with
  two journaled moves and independent approvals. The [paired checks](../results/test-history.md#paired-quarantine-collisions-and-remounts)
  recheck keepers and moved files after the preview reads and leave
  incomplete operations available for recovery. Single-file plans keep
  their existing scope. A checked temporary recovery root never changes
  the mapping maintained by 0001 and 0024. See the
  [native rehearsal](../results/macos-validation.md#paired-lrf-recovery).
- Browser fault coverage. Records 0010, 0021 and 0025 still apply. The
  [browser rehearsal](../results/test-history.md#browser-batch-rehearsal) now reloads
  during a live move and verifies a stopped purge after the approved
  keeper disappears. No additional permissions or state changes are needed.
- Whole-disk reads. [Record 0026](0026-shared-worker.md) applies to
  the first preview in the private benchmark. Optional stage deltas
  stay separate from the read budget and the source checks in 0001.
  The [USB comparison](../results/walkthrough.md#usb-scan-comparison) verifies
  transport and matched metadata coverage. [Read-only image trials](../results/macos-validation.md#read-only-profile-comparison)
  remain separate.
- Read-only measurements. Records 0001, 0017 and 0024 still apply. The
  [storage sampler](../results/test-history.md#private-review-measurements) is
  confined to the temporary work profile. It observes SQLite journals
  without changing commit policy or keeping frames. No catalog fields,
  cleanup rights or runtime workers are added to the application.
- Generated signal validation. Records 0003, 0007, 0017 and 0022 still
  apply. A [separate generated set](../results/walkthrough.md#generated-signal-trial)
  exposed a same-background false positive and extra proxy blur warnings.
  Keep visual matches advisory and inspect the master. This trial changes
  no threshold, storage estimate or permission.
- Matched creator review. The [private study](../development/creator-trial.md)
  connects the full byte comparisons in 0002 to clip IDs and decision
  exports under 0012 and 0013. The scorer withholds the time difference
  and [observed cost changes](../development/creator-trial.md#record-the-cost-of-each-review)
  for mismatched workloads, including unequal counts of labeled moments.
  The [media check](0002-comparison.md#independent-review-sets)
  also compares the two rosters for byte reuse, format and duration
  before applying the [export checks](0013-batches-and-exchange.md#verification).
  Records 0016 and 0017 keep reviewed logical bytes separate
  from authorization and physical free space.
- [Worksheet versions](0037-timed-review.md#worksheet-versions) connect
  independent labels to the clip IDs in the full comparison under
  0002. Version checks cover recordings outside exact groups and leave
  storage credit and cleanup permissions unchanged.
- The [independent organizer](0037-timed-review.md#independent-organizer)
  uses the matched sets from 0002 to create a private worksheet before
  the timed passes. Group membership is visible during labeling, while
  preferred keepers and reference ranges stay out of reviewer sessions.
- [Order and set swaps](0037-timed-review.md#replaying-the-comparison)
  test goal credit and timing across four automated comparisons. Repeated
  copies cannot count as additional savings or human observations.
- [Playback and device timing](0037-timed-review.md) records the first
  main-player frame and separates preparation from each review.
  The [USB rehearsal](../results/walkthrough.md#first-frame-and-usb-reads) uses
  the whole-disk counters from 0026 once per physical device.
- [Optional study evidence](0037-timed-review.md) uses the existing
  queue under 0017. Visual matches and technical warnings can be rated
  separately. They cannot contribute bytes to the verified goal.
- Worker coordination. Record 0026 extends the per-catalog lock in 0001
  and limits outstanding decodes under 0008. Existing identity, journal
  and approval checks in 0009–0011, 0016, 0021 and 0025 remain separate.
- Soundtrack review. Record 0027 extends 0020 and uses the shared slot
  from 0026. Playback changes leave signal scoring in 0006–0007 and the
  edit and purge contracts in 0009–0010 unchanged.
- Named keeper reports. Record 0028 extends 0002 for read-only exact
  comparisons and reuses the checked scan generations from 0024.
  Records 0010, 0016 and 0025 retain local survivor and recovery rules.
- Preview eviction. Record 0029 narrows pruning under 0001 and 0023
  without changing the catalog schema, the 128 MiB default or the
  original-media checks used for saving a frame. Under 0012 and 0023,
  playback offsets use matching select text and keywords. The search
  result survives eviction without any extra index or decision changes.
- Tag trials. Record 0030 extends the report in 0018 using the same
  clip identities and keyword exports as 0012 and 0013. Retrieval counts
  include saved range keywords as in offline search. Label accuracy and
  approval checks still use whole-clip keywords. The cost report checks
  completed inference without requiring or implying human review.
  MLX allocation and shutdown evidence are checked separately from
  group RSS. Frame storage is unchanged.
- [Guided tagging](0030-tag-trials.md#guided-browser-comparison)
  keeps independent labels outside timed review, verifies each reference
  query offline and separates original proposal misses from final
  keyword errors. Undo can reopen an earlier clip without a keyword
  revision, so the trial also verifies pending proposals before finishing.
  [MLX isolation](0036-offline-mlx.md) remains in effect.
  See the [generated browser checks](../results/test-history.md#guided-tagging-checks).
- [Source clip retrieval](0030-tag-trials.md#source-clip-retrieval)
  uses existing proposal times and completed-run IDs. The private
  [camera trial](../results/tagging.md#can-tags-find-the-source-clip) separates
  retrieval, model agreement and human label accuracy.
- Keyword sources. Record 0031 reads local history from 0012 and the
  existing import and confirmation origins from 0013 and 0018. No
  additional persistent state, source reads or approval paths are needed.
- Generated edits. Record 0032 connects inventory under 0001 to a
  read-only view of the 0009 journal. Records 0010 and 0025 continue
  to require independent recovery and survivor checks.
- Local model shutdown. Record 0018 already requires process group
  cleanup. The [regression tests](../../tests/test_model_runtime.py) check
  cancellation and early server exit with a real worker that ignores
  SIGTERM. The proposal and review rules in 0018 and 0030 still apply.
- Shared samples. Record 0033 extends 0013, 0017 and 0029 with
  opt-in JPEG storage and batch availability checks. Records 0018,
  0023, 0024 and 0026 continue to govern human review, offline
  references, stale signatures and media worker limits.
- Local runtime memory. Record 0034 extends 0018 and 0030 with
  group measurements and interruption before clip commit. The
  media slot in 0026, image storage in 0033 and human review
  requirements stay unchanged.
