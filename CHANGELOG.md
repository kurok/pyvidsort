# Changelog

This file lists the changes that a user can notice. The newest version comes
first. The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and version numbers follow [Semantic Versioning](https://semver.org/). Before
version 1.0.0, any version can change commands, reports or the catalog.

## [Unreleased]

No version has been released yet. The package on `main` has version 0.1.0.
Cleanup is experimental, and power loss during a write is untested. Keep a
separate backup.

### Added

- [Read an offline lookup result after the window closes](docs/development/creator-trial.md#read-the-result-after-closing-the-window)
  with `tools.observe_lookup --summary`. See which aids helped and
  whether the selected clip replayed inside the intended shot.

- [Look up a keyword by part of its name](docs/guide/library.md#find-a-less-common-keyword)
  in the browser or with `find --keyword-counts-containing`. Even an
  offline tag used on a single clip can appear in the list.

- [See how many exact copies could cover a storage goal](docs/guide/library.md#how-many-copies-could-cover-the-goal).
  The terminal and browser show the total through that row. In
  Storage review you can jump straight to it without selecting files.

- [Find saved shots without keywords](docs/guide/library.md#find-shots-without-keywords)
  even on clips that already have tags. Filter offline in the library
  or terminal and export just the ranges that need labeling.

- [See why a rejected clip earned no credit](docs/development/creator-trial.md#explain-a-rejection-without-credit)
  in a timed review. The report separates protected clips, clips
  outside exact groups and copies whose keeper was not retained.

- [Show only the matching shots in a clip](docs/guide/library.md#show-only-matching-shots).
  Browse them in playback order and choose a start while the drive
  is away. Reconnect when you are ready to check the picture.

- [Compare review costs per GiB](docs/development/creator-trial.md#compare-costs-per-reviewed-gib).
  The scorer and optional debrief show CPU seconds and catalog bytes
  relative to the size of eligible copies you reviewed for removal.

- [See which visual matches were missed](docs/results/accuracy.md#account-for-missed-visual-pairs)
  and how many additional false alarms a reviewer would see by
  considering weak candidates too.

- [Track saved frames during an offline lookup](docs/development/creator-trial.md#keep-track-of-the-frames-you-viewed).
  Add `--show-progress` to the guided trial to see which frames
  you have already viewed and open the next unseen one.

- [Read first and repeat scan costs in the terminal](docs/results/test-history.md#read-the-benchmark-summary).
  Add `--summary` to the read-only benchmark. With `--sample-storage`
  the report also compares peak cache and temporary file sizes.

- [Find shots by duration](docs/guide/library.md#find-shots-by-duration)
  in the library and terminal. Apply the same limits to a range export
  before adding extra time for editing.

- [See how range keywords affect offline searches](docs/results/tagging.md#how-range-keywords-change-search-results).
  Tagging reports show which counts improved and how many unexpected
  matches came from saved ranges.

- [Export only matching shots](docs/guide/library.md#export-just-the-matching-shots)
  from a library search. The terminal can filter `export selects` by
  range keywords and text for CSV and JSON.

- [Pause at the end of a saved range](docs/guide/library.md#pause-after-a-saved-shot)
  in the library. Replay a short shot or press Play to continue.

- [Find every matching shot in a clip](docs/guide/library.md#choose-a-later-matching-shot)
  with **Match within one saved range**. Pick a later match for replay
  after reconnecting. `find --same-range --json` lists the same hits.

- [Check two review folders before labeling](docs/development/creator-trial.md#check-the-folders-before-labeling)
  with `tools.label_review --preflight`. See whether the proposed
  storage goal can work for both sets without opening a browser.

- [Preview an offline clip when you select it](docs/guide/library.md#preview-on-offline-selection).
  Opt in to opening the saved picture with one click. The guided
  lookup offers the same choice with `--preview-on-select`.

- [Match text and keywords in one saved range](docs/guide/library.md#find-a-shot-within-one-saved-range)
  with `find --same-range` or **More filters** in the library. Jump to
  the earliest matching range, even after reconnecting the drive.

- [Edit the labels on a single saved range](docs/guide/library.md#edit-the-labels-on-one-shot).
  Preview a new name, keywords and notes without moving either endpoint.
  Undo the edit from the same library session.

- [Replace or remove one saved keyword](docs/guide/library.md#correct-a-saved-keyword)
  in the library. Preview the change and undo it together with the
  associated suggestion decision.

- [Browse saved keywords across search results](docs/guide/library.md#browse-keywords-in-search-results)
  in the library or with `find --keyword-counts`. Click a word to
  add it to your next browser search.

- [Find clips without keywords](docs/guide/library.md#find-clips-without-keywords)
  in the library or with `find --keyword-status missing`. A keyword
  saved on a range counts even when the clip has no whole-clip tags.

- [Check how well the reference keywords distinguish clips](docs/results/tagging.md#check-which-keywords-can-narrow-a-search)
  by adding `--coverage` to the `--verify-labels` command.

- [Compare whole-clip tagging accuracy](docs/results/tagging.md#compare-tagging-accuracy)
  for manual tags, original suggestions and the reviewed result.
  Reports and the optional summary show precision, recall and F1.

- [Browse saved frames together](docs/guide/library.md#browse-saved-frames-together)
  in the web library. Pick a take from up to nine pictures at a time
  while the drive is offline.

- [Find clips with or without a saved frame](docs/guide/library.md#find-clips-with-or-without-a-saved-frame)
  in the web library or with `find --saved-frame present` and
  `find --saved-frame missing`.

- [Compare two saved frames offline](docs/guide/library.md#compare-two-saved-frames-offline).
  Pin one picture in the library while you search for a similar take.
  Clip rows show which recordings have a saved frame.

- The timed review [counts labeled moments in rescued clips](docs/development/creator-trial.md#check-what-a-rescued-clip-contains)
  and shows how much of each moment the reviewer marked.

- The [review debrief](docs/development/creator-trial.md#ask-the-reviewer-about-cost)
  explains incomplete storage goals and shows rescues, reviewer ratings
  and coverage of important moments alongside time and resource costs.

- [Tagging reports](docs/results/tagging.md#why-an-offline-search-failed)
  show how often offline searches miss clips, return extras or do both.
  Each pass also counts the missing and extra matches.

- [Compare the cost of a repeat scan](docs/results/test-history.md#compare-first-and-repeat-costs)
  in the read-only benchmark. The report shows signed differences for
  each comparable stage using measurements already collected.

- [Read a tagging summary](docs/results/tagging.md#read-the-tagging-summary)
  with `tools.observe_tags --summary`. Compare exact offline searches,
  tag errors and costs in the terminal while keeping the JSON output.

- [Paired tagging reports](docs/results/tagging.md#compare-search-errors-across-passes)
  show how many missing and extra matches the two methods have in
  common and how many occur with only one method.

- [Time a manual tagging pass](docs/results/tagging.md#time-manual-tagging-without-a-model)
  with `tools.observe_tags --manual-only`. Check how well the keywords
  find clips offline without installing or starting a vision model.

- [Offline lookup and accuracy labeling](docs/development/testing.md#try-the-two-firefox-workflows)
  accept `--browser firefox` with Playwright's Firefox build. Both
  checkout tools still use Chromium by default.

- The [guided offline lookup](docs/development/creator-trial.md#read-the-lookup-timings)
  shows the delay to the first observed replay frame separately from the time
  spent finding the shot.

- [Accuracy scoring](docs/results/accuracy.md#sample-memory-during-accuracy-checks)
  accepts `--sample-memory` to measure each stage separately. A paired
  report also shows how observed peaks differ between the two passes.

- [Review reports](docs/development/creator-trial.md#check-coverage-of-important-moments)
  show when several marks cover a moment together, when a gap remains
  and when the reviewer left the moment unmarked.

- [Tag review outcomes](docs/results/tagging.md#check-which-tag-errors-remain)
  show which model errors survived review, which missed keywords were
  recovered and whether the final export introduced other errors.

- [Compare automatic preview selection with originals](docs/results/accuracy.md#compare-previews-with-originals)
  on the same labeled clips with `--compare-sources`. See which matches
  and false alarms changed and what each pass cost. Use `--report` to
  keep an aggregate score in a new private file.

- Recovery is now [tested directly on a USB drive](docs/results/macos-validation.md#direct-usb-recovery-trials)
  with Mac OS Extended (Journaled). FAT32 and exFAT drives are still refused
  for cleanup.

- [Label a small video sample in a local browser](docs/results/accuracy.md#label-clips-in-the-browser)
  before testing detection accuracy. Pin a reference, assign byte and
  picture groups, mark technical conditions and skip uncertain clips.

- The [read-only benchmark](docs/results/test-history.md#record-the-system-used-for-a-benchmark)
  can include OS family, CPU architecture, logical CPU count and physical
  memory with `--system-info`.

- [Timed review and tagging comparisons](docs/development/creator-trial.md#save-a-private-trial-report)
  now accept `--report PATH`. A new report keeps the aggregate results and
  any review feedback without overwriting an earlier trial. The local
  server sends request interruption messages to stderr so they cannot
  mix with JSON on stdout.

- The [timed review](docs/development/creator-trial.md#use-existing-exact-reports)
  checks how many individual copies and exact groups can meet the storage
  goal alone. If those counts differ, you can still read each completed
  review separately.

- In the [offline library](docs/guide/library.md#reconnect-a-selected-clip),
  choose a saved range before reconnecting the drive. The clip opens paused
  at that time and the search still shows why the clip matched.

- The [local trial tools](docs/results/test-history.md#sample-memory-for-each-stage)
  can sample memory separately for each scan, review and tagging pass.
  [Paired tag reports](docs/results/tagging.md#compare-the-same-searches)
  now count exact searches gained and lost between the two methods.

- The [creator trial tools](docs/development/roadmap.md#creator-trials-without-usb)
  can verify an ordered tag worksheet before loading a model, save a private
  offline lookup result and collect the reviewer's feedback after both timers stop.

- A [developer tool](docs/development/testing.md#prepare-an-interrupted-purge-on-usb)
  prepares the two interrupted purge trials on a disposable Mac USB drive.
  Its [read-only check](docs/development/testing.md#check-a-usb-drive-before-recovery-trials)
  reports exclusive rename support before you prepare any copies. The Finder
  instructions identify the hidden staged file and the recovery record to keep.

- **Scanning.** `scan` indexes a folder or a drive without changing it, with an
  `inventory`, `light` or `deep` profile. The catalog stays on your computer and
  stays searchable when the drive is away. `doctor` shows what your computer
  supports.
- **Duplicates and similar takes.** `duplicates` compares every byte to find
  exact copies. With `--similar` it lists clips that look alike, and `--aligned`,
  `--check-edits` and `--adaptive` look closer for re-encodes, short edits and
  different endings. `compare` shows which parts two recordings share.
- **Ranking for review.** `quality`, `redundancy` and `rank` score sampled
  pictures and explain each result. `rank` also uses the original sound, and
  `redundancy` does with `--audio`. `review --list` orders clips against a
  storage goal. These results are experimental and never move or remove a file.
- **Browser review.** `web` opens a private page on your own computer to play,
  compare and mark clips. `web --workspace` puts scan, library, storage review,
  segments and a cleanup preview in one tab.
- **Library.** Rate and tag clips, save time ranges, and search with `find` while
  a drive is offline. Save a small offline picture with `reference`.
- **Reversible cleanup.** Preview a plan, move files to a quarantine folder on the
  same drive and restore them. Every write needs a separate option and your
  confirmation. `purge` removes quarantined files for good after a separate check
  and confirmation. For a whole clip, another exact copy must stay on the drive.
  For a trimmed clip, only the shorter, re-encoded edit stays, so `purge` asks you
  to accept that loss for each original.
- **Copies and exchange.** `archive` copies reviewed clips, checks them and can
  resume. `batch` runs analysis jobs that can resume. Tags, decisions and time
  ranges can be exported, and tags and decisions can be imported again.
  `tags embed` writes keywords to a new copy of a video.
- **Optional local tag suggestions.** `suggest-tags` asks a model that is already
  installed on your computer. You review each suggestion before it becomes a
  keyword.
- **Optional speed-ups.** A Rust extension makes visual matching faster, and
  `PYVIDSORT_VIDEOTOOLBOX=1` uses the video hardware of a Mac for `--adaptive`.
- **License.** The project uses the Apache License 2.0
  ([#100](https://github.com/kurok/pyvidsort/pull/100)).
- **Version.** `pyvidsort --version` prints the version
  ([#189](https://github.com/kurok/pyvidsort/issues/189)).

- **A way out of a damaged journal entry.** `purge --retire` ends the block of an entry that
  pyvidsort cannot read. It shows a preview, asks for a note and a typed phrase, keeps the old
  entry and moves no file. It refuses while a file is still in quarantine for that entry, and if
  its own quarantine folder does not show that this is the right drive. After
  that, scan and review the clips again before a cleanup. See
  [a damaged journal entry](docs/guide/cleanup.md#a-damaged-journal-entry)
  ([#216](https://github.com/kurok/pyvidsort/issues/216)).
- **A way to retire a volume.** `catalog retire --volume NAME` takes a volume whose drive is gone
  out of the catalog, so it no longer blocks the cleanup of other drives. It shows a preview and
  asks for a typed phrase. It moves no file. Labels stay, and holds and Keep marks still protect the
  same files on other volumes. It refuses while the drive is connected or has open work. See
  [retire a volume](docs/guide/cleanup.md#retire-a-volume)
  ([#160](https://github.com/kurok/pyvidsort/issues/160)).
- **Help for every option.** `--help` of each command says what every option and argument does,
  with its unit and default. An option that deletes saved pictures, leaves clips out or writes files
  says so. Some earlier texts were wrong and are corrected, for example `--samples` of `duplicates`
  and `--at` of `reference` ([#205](https://github.com/kurok/pyvidsort/issues/205)).

### Changed

- **A saved search keeps its volume.** `decide`, `tag`, `tags`, `decisions`, `export` and
  `archive` refuse `--volume` if the saved search has another one. Before, the option replaced
  the saved volume, so `decide --reject --apply` could reject clips that the search does not
  find. `find` and `review` still replace it, because they change and copy no clips. See the
  [`decide` and `tag` options](docs/guide/commands.md#decide-tag-and-history)
- On supported Macs, the [disk image checks](docs/development/testing.md#use-disposable-disk-images)
  use `diskutil` to create ordinary APFS and exFAT images, attach them and
  eject the verified disk. The flush and label checks now also create
  journaled HFS+ and FAT32 images and preserve the required GPT or MBR
  partition layout. See [ADR 0062](docs/decisions/0062-generated-image-layouts.md).
- When you interrupt a disposable macOS rehearsal, the image helpers finish
  the active disk command before handling Ctrl-C. They verify the backing
  image before detaching and keep it if release is uncertain.
- `doctor` names each missing program and extra, and what needs it. It ends with
  status 1 if FFmpeg or ffprobe is missing or cannot read an open file. Before, it
  reported `ok` ([#189](https://github.com/kurok/pyvidsort/issues/189)).
- `suggest-tags` prints the reason and ends with status 1 if the model or its
  program is missing or does not fit in the memory limit. Before, it ended with
  status 0, so a script could take it for a finished job. If no clip fits, for example
  because none is marked Keep, the status stays 0, and the command now prints the reason
  and the next step
  ([#189](https://github.com/kurok/pyvidsort/issues/189)).
- Opening an older catalog upgrades it to schema 3. Stop running jobs and back up
  the private work directory first.
- The guides are in `docs/guide/`, the contributor pages in `docs/development/`
  and the measurements in `docs/results/`. Old links to documents on `main` no
  longer work ([#145](https://github.com/kurok/pyvidsort/pull/145)).
- `purge --close-missing` says what the missing file is, for example the archived edit with
  its name, and what each survivor is, for example the restored original. `--json` has the
  same in the new fields `missing_role`, `missing_name` and `survivor_roles`. If a role is not
  known, the text says so and the fields hold `null`
  ([#163](https://github.com/kurok/pyvidsort/issues/163)).

- **Scripts need `--json` for more commands.** `doctor`, `catalog stats`, `quarantine`,
  `restore` and `suggestions` print readable text in the terminal. Before, they printed JSON
  also without `--json`. With `--json` they give the same data as before
  ([#192](https://github.com/kurok/pyvidsort/issues/192)).
- `duplicates --similar` prints the matching moments, the details of both clips and their
  differences as text. The JSON report does not change
  ([#192](https://github.com/kurok/pyvidsort/issues/192)).
- A new choice clears the reason of the earlier one and says so, so a cleanup plan does not give
  the reason of a Keep for a Reject. This applies to `decide`, the terminal review, the pages,
  `tag release --earlier` and `decisions import`. `history` keeps the reason, and `tag undo`
  brings it back. A new reason is saved, and the same choice again keeps its reason. JSON has
  the new field `cleared_reasons` ([#192](https://github.com/kurok/pyvidsort/issues/192)).
- `tags export` and `tags import` say how many private fields they left out without
  `--private`. `tags import --merge` names each value that it did not take. JSON has the new
  fields `private_left_out` and `not_taken`
  ([#192](https://github.com/kurok/pyvidsort/issues/192)).
- Messages about missing or full drives, folders, files, access rights and output files that
  exist say in plain words what is wrong and what to do next. The text of the system comes last.
  This changes the `error` texts in JSON too
  ([#192](https://github.com/kurok/pyvidsort/issues/192)).

### Fixed

- [Local suggestions](docs/guide/local-tags.md) can be listed and retried
  when a damaged record is nested too deeply for Python to display.

- A light scan keeps a failed recording protected even if the catalog lists
  zero bytes alongside stale video details for a nonempty file. A successful
  probe clears the protection. See [#293](https://github.com/kurok/pyvidsort/issues/293).

- [#293](https://github.com/kurok/pyvidsort/issues/293) · Cleanup names rejected
  replacements at reserved paths. The browser identifies more blockers before
  selection. Keep decisions now exclude a clip from redundancy savings.
- A saved-range release preview reports quarantine entries protected through
  another mount or a reused file name.
- The terminal waits briefly for a busy catalog. Analysis checks a separate drive
  for a response before opening its files. A rescan can recognize a rename that
  the interrupted scan already saw.
- Decision imports show the reason they will replace. Tag commands accept IDs
  after options on older Python parsers. Search errors name an overlong field.
  A first label that fails for lack of space now tells you why.
- The workspace can still open with damaged size data. Archive and cleanup
  refuse damaged transfer records or mark evidence before changing files.

- The macOS reconnect check now stops a stalled pyvidsort command after 60 seconds.
  It identifies a command that returns an unreadable report. The remount check
  now verifies that tags follow the same recording after a successful rescan. See the
  [device number check](docs/development/testing.md#check-a-changed-device-number)
  for [#162](https://github.com/kurok/pyvidsort/issues/162).

Cleanup and protection:

- A folder marker such as `.keep` holds the clips directly in that folder. A marker on a
  sidecar name such as `clip.xmp.keep` protects its clip. Cleanup and archives check for new
  markers after the scan. Purge checks Keep ranges saved through another path even when
  the file was edited in place and the other path still shows it.
- A damaged journal entry cannot be retired using a folder another entry claims.
  Recovery messages explain how to keep both files if the original path is occupied.
- On macOS, archive copies now ask the drive to store their contents before the final
  rename. A failed write leaves the temporary copy available for `--resume`
  ([#293](https://github.com/kurok/pyvidsort/issues/293)).
- If you use `--work-dir`, every command that pyvidsort prints or shows on a page now names this
  folder, so you can copy it as it is. Before, many of them used your normal catalog and failed
  with `Unknown, offline, replaced or superseded batch.`, or pages and reports asked you to add
  the option yourself. Without `--work-dir`, the commands stay as short as before. A volume or
  clip name that starts with `=` now also works in zsh in all of them. Pages, reports in the
  terminal and the commands in `--json` now show the path of this folder. Check a screenshot
  before you share it, and use `--redact` for a report that you share
  ([#255](https://github.com/kurok/pyvidsort/issues/255)).
- A wrong purge phrase says that it did not match and that nothing was removed. Before, the
  message was the one for an expired approval. Each phrase still works only once
  ([#192](https://github.com/kurok/pyvidsort/issues/192)).
- A wrong phrase for `quarantine`, `restore` or `purge --close-missing` says that it did not
  match and that nothing was changed. Before, the message was only `Cancelled.`
  ([#192](https://github.com/kurok/pyvidsort/issues/192)).
- `quarantine` says that the volume needs a new scan. If the original folder of a clip is gone,
  `restore` names the folder and says how to go on
  ([#192](https://github.com/kurok/pyvidsort/issues/192)).
- `quarantine` and `purge` stop when the same folder is also registered through
  another volume, so protections there are not missed. This now includes a path
  that is spelled differently and most drives that return with a new device number
  ([#114](https://github.com/kurok/pyvidsort/pull/114),
  [#126](https://github.com/kurok/pyvidsort/pull/126)). It is not complete: if you
  changed or removed every recording in a nested folder, or connected an image
  clone at the old path, protections can still be missed. Scan every registered
  folder of the drive again before cleanup. After a change of the device number,
  use `pyvidsort scan … --confirm-root`. See
  [Overlapping folders and copied drives](docs/guide/cleanup.md#overlapping-folders-and-copied-drives).
- Cleanup also recognizes a folder that is mounted at a second place, such as a
  Linux bind mount or a second mount of a container. Before, a clip protected in
  the outer volume could be planned, quarantined and purged through the second
  mount. The protection also counts if the last scan of the outer volume no
  longer lists the clip. Some cases can still be missed. The same guide section
  lists them ([#147](https://github.com/kurok/pyvidsort/issues/147)).
- A folder that is mounted twice inside one scanned folder no longer weakens the
  protection of its clips. Before, each clip was in the list twice, counted as its
  own duplicate, and a clip protected under one path could be purged through the
  other. The scan now names such paths and protects them, and plan, quarantine
  and purge stop, also without a new scan. The same applies to a single clip that is
  mounted at a second place. The total size in `scan` and `catalog stats` counts such
  a file once. If you protected a clip and then renamed its folder, cleanup of the
  clip now stops too. Some cases can still be missed.
  [A folder mounted twice in one volume](docs/guide/cleanup.md#a-folder-mounted-twice-in-one-volume)
  lists them ([#178](https://github.com/kurok/pyvidsort/issues/178)).
- A protected clip could be purged after you followed the advice for a damaged file state in
  the cleanup journal: restore it, reject it again and purge it. The message now names each
  protection that it still finds, and tells you to protect the clip before you reject it. A hold
  under another path now also counts after the restore. The purge preview names a Keep range
  under another path, which does not stop the purge
  ([#269](https://github.com/kurok/pyvidsort/issues/269)).
- Other refusals of a plan, a quarantine and a restore now also name the clip and the file that
  causes them, with a next step that works. This covers a new sidecar, lock or LRF file, a
  changed or missing copy, a survivor that must stay, an unknown `--clip` and a file at the old
  path. Before, some of them asked for a new scan that changed nothing. A changed file of a mark
  still stops every plan of the volume, and the message now says why. A scan reports a file such
  as `clip.mp4.LRF`, which stops a cleanup of `clip.mp4`. What is refused stays the same
  ([#188](https://github.com/kurok/pyvidsort/issues/188)).
- The commands in a refused plan or purge name your work folder if it is not the usual one.
  Before, a copied command changed another catalog or failed
  ([#269](https://github.com/kurok/pyvidsort/issues/269)).
- Messages about a damaged catalog entry name the clip and its volume, and a next step that
  works. `tag add` with the same time range, name, tags and notes adds it only once. A
  damaged clip on another volume that cannot belong to your selection no longer ends a command
  with status 1. An ordinary scan repairs a clip whose saved list of streams is empty
  ([#242](https://github.com/kurok/pyvidsort/issues/242)).
- `purge` finds the protection of a clip under its other path also when that path is
  not mounted any more and the volume was scanned again. Before, it removed such a
  clip for good. While the other path is still mounted, `purge` compares the file
  itself, so a changed clip is found too. The message names the command that ends the
  hold, and this command names the clip in quarantine. A hold also counts after you
  restore the clip and reject it again, even if you purged its edited copy in between.
  A mark on a passage does not, and the message warns about this. An interrupted purge
  checks the holds again before it continues, also if an earlier version began it. For
  a clip that an earlier version moved to quarantine, mount the other path again
  before you purge. If someone moved a clip out of quarantine by hand, purge and
  restore now say where it must go. A new clip with the file number of a removed one
  no longer stops the purge of an LRF file, and no longer hides the advice to use
  `--close-missing` ([#225](https://github.com/kurok/pyvidsort/issues/225)).
- An interrupted `purge` stops if its journal entry names the state of another file, and
  the message names the clip. Before, such a damaged entry could hide a protection, and
  the purge removed the clip for good. You can still restore the clip
  ([#267](https://github.com/kurok/pyvidsort/issues/267)).
- A Keep mark, or the reference of a match, can be ended after the clip or its match
  changed, for example after new permissions. Before, the mark still blocked cleanup,
  but the review did not show it and **Clear** changed nothing. A refusal names the mark
  and the command that ends it. `history --marks` lists all marks, `tag release MARK_ID`
  shows one and ends it with `--apply`, and `tag undo` sets it again. A scan names the
  marks that no longer fit, and those that protect nothing any more. The
  commands that a scan prints now include `--work-dir` if you used it. Marks still do not
  move to a changed clip ([#239](https://github.com/kurok/pyvidsort/issues/239)). See
  [End a mark of an earlier version](docs/guide/browser-review.md#end-a-mark-of-an-earlier-version).
- A clip that a scan could not read stays protected until a scan with `--profile light` or
  `--profile deep` reads it. Before, a change of its access rights, its time, its name or
  its content ended the protection at the next scan without a profile, and the clip could
  be moved to quarantine as a possible last copy. The same happened after an interrupted
  scan, or if the clip left the list and came back. The scan and the refusal now name the
  option to use. Clips that no scan has tried to read are not affected
  ([#241](https://github.com/kurok/pyvidsort/issues/241)). See
  [A clip that could not be read](docs/guide/scanning.md#a-clip-that-could-not-be-read).
- If a damaged journal entry no longer names the copy that must stay, plans and
  purges on other volumes stop for each clip that can be that copy. Before, a second
  mount or a second volume name of the same folder could remove it. See
  [A damaged journal entry](docs/guide/cleanup.md#a-damaged-journal-entry)
  ([#223](https://github.com/kurok/pyvidsort/issues/223)).
- Cleanup of a local drive no longer waits without end for another registered volume, such as
  a network share that does not answer. It does not read a volume on another drive if nothing
  that pyvidsort saved about it points to this drive or the clip. If it has to look there, it
  waits for about 10 seconds, names the volume while it waits, and stops without an answer. See
  [Other drives and network shares](docs/guide/cleanup.md#other-drives-and-network-shares)
  ([#161](https://github.com/kurok/pyvidsort/issues/161)). The error now also names the way out if
  you can never connect the volume again, and what it costs.
- `catalog stats`, `find`, `decide`, `tag`, `tags export`, `export selects`, `suggestions`,
  `archive`, `review`, `web --archive-dest` and the library page no longer wait without end for a
  volume that does not answer. They leave it alone if they do not need it. Otherwise they wait for
  about 10 seconds and name it. This includes `tag undo`, `tag release`, `history --marks` and
  `tags import --match-by-content`. `archive` then copies nothing. In JSON, `online` is `null` for
  such a volume, and `catalog stats` has the new state `did not answer`. See
  [A volume that does not answer](docs/guide/library.md#a-volume-that-does-not-answer)
  ([#274](https://github.com/kurok/pyvidsort/issues/274)).
- If the other volume of overlapping folders has a damaged catalog entry, the refusal of a cleanup
  still names its folder, its marks and the commands
  ([#274](https://github.com/kurok/pyvidsort/issues/274)).
- When overlapping folders stop a cleanup, the message also names the folder of the other
  volume and prints the commands to look there and to scan it again. With `--json`, a refused
  plan or quarantine has both names as fields
  ([#157](https://github.com/kurok/pyvidsort/issues/157)).
- Clips in Sony, Panasonic and Canon card folders are protected like clips in
  `DCIM` and AVCHD folders. Scan an existing volume again to get this protection.
  A card clip that is already in quarantine can still be purged, so restore it
  first ([#127](https://github.com/kurok/pyvidsort/pull/127)).
- The Sony metadata file `C0001M01.XML` counts as a companion of `C0001.MP4` in
  the same folder, also outside a card folder. Such a clip is protected and
  does not count as a duplicate.
  `archive` copies and verifies the file with the clip. Before, it copied only
  the clip and did not mention the file. Scan an existing volume again to get
  this. If you already archived such clips, repeat the archive command with
  `--resume` after the scan. If you rejected such a clip before, a plan for the
  whole volume stops after the new scan. Set that clip to Undecided, or plan the
  other clips with `--clip`. A clip that is already in quarantine cannot be
  purged while its XML file is at the old path, so restore it
  ([#148](https://github.com/kurok/pyvidsort/issues/148)).
- The Sony file `C0001R01.BIM` counts as a companion of `C0001.MP4` in the same
  way, and `archive` now copies `.bim` files. Renamed copies stay together too:
  `C0001M01 2.XML` belongs to `C0001 2.MP4`. Before, such files were left behind
  without a message. Scan an existing volume again to get this
  ([#181](https://github.com/kurok/pyvidsort/issues/181),
  [#197](https://github.com/kurok/pyvidsort/issues/197)).
- The Sony files `C0001I01.PPN` and `C0001M02.KLV` count as companions of `C0001.MP4`
  and `C0001.MXF` in the same way. `archive` copies and verifies them with an MP4 clip.
  Before, it left them behind without a message. Scan an existing volume again to get
  this. If you already archived such clips, repeat the archive command with `--resume`
  after the scan. If you copied such a file into the archive yourself, or if two clips
  share one, see
  [Continue an interrupted copy](docs/guide/batch-and-exchange.md#continue-an-interrupted-copy).
  If you rejected such a clip before, set it to Undecided, or plan the
  other clips with `--clip`. Without a new scan, a cleanup stops at such a clip before it
  moves a file. If the clip is already in quarantine and the file is still at the old
  path, the clip cannot be purged, so restore it
  ([#218](https://github.com/kurok/pyvidsort/issues/218)).
- `scan`, a cleanup plan and `archive` name sidecar files that look like part of a
  clip but do not match one, such as `C0001M01 2.XML` next to `C0001.MP4`, or
  `C0001M01 Kopie.XML` next to `C0001 Kopie.MP4`.
  They do not move or copy them. `archive` then ends with status 1, also if every
  clip was copied. `--json` lists the files under `unmatched`
  ([#197](https://github.com/kurok/pyvidsort/issues/197)). See
  [Files that look like part of a clip](docs/guide/scanning.md#files-that-look-like-part-of-a-clip).
- A refusal names the hold of an earlier file that blocks a path, with its kind and
  date, and the command that ends it. `tag release CLIP_ID --earlier` shows this hold
  and ends it with `--apply`. The preview warns that the recording can come back
  without this hold, and prints how to protect a clip that you renamed. A hold also
  counts if only upper and lower case of the path changed, unless the drive treats
  these as two names. Before, no command could end the hold, and you had to rename
  the new file ([#199](https://github.com/kurok/pyvidsort/issues/199)). See
  [End a hold of an earlier file](docs/guide/library.md#end-a-hold-of-an-earlier-file).
- `decide` shows which choices it replaces, in the preview and in the result. Before,
  `--protect` for a list of clips replaced Keep and Later without a word. With
  `--only-undecided`, clips that have a choice stay as they are
  ([#182](https://github.com/kurok/pyvidsort/issues/182)).
- Accented file names match on exFAT, FAT32 and HFS+ drives. Before, a backup
  excluded by such a name could count as reclaimable space
  ([#112](https://github.com/kurok/pyvidsort/pull/112)).
- Quarantined files can be restored after a drive gets a new device number
  ([#130](https://github.com/kurok/pyvidsort/pull/130)).
- `purge --close-missing` closes a purge that stopped after the file was removed.
  Before, it blocked every later cleanup on that volume
  ([#128](https://github.com/kurok/pyvidsort/pull/128)).
- A cleanup plan that is refused names the protected clips, the changed clips or
  the interrupted operations that block it, and says what to do next. `--json`
  lists all of them. Before, one protected clip stopped the plan with advice to
  rescan, which could not help
  ([#151](https://github.com/kurok/pyvidsort/issues/151)). See
  [Why a plan is blocked](docs/guide/cleanup.md#why-a-plan-is-blocked).
- One damaged entry in the cleanup journal no longer stops `restore`, its list, the
  history or the recovery page for the whole volume. All other clips can be
  restored. pyvidsort names the damaged entry, says where its file can be, and never
  restores, purges or closes it. The list from `restore` then ends with exit
  code 1. If the file can still be in quarantine, the damaged entry blocks new plans
  and purges on that volume, and some damage blocks them on other volumes too. No
  command can end that yet
  ([#195](https://github.com/kurok/pyvidsort/issues/195)). See
  [A damaged journal entry](docs/guide/cleanup.md#a-damaged-journal-entry).
- Damaged labels of one clip no longer stop `find`, `history`, the library page, the
  exports, archives and tag suggestions with a Python error. These commands go on with
  the other clips, name this one and end with status 1. The clip counts as protected in
  plans, quarantine and purge, because its labels could contain a hold, and it does not
  count as the copy that remains. `duplicates` names it and does not compare it. Before,
  a clip whose damaged labels had no hold was not protected. No command changes damaged
  labels, and a scan leaves them as they are. Before, one clip with damaged labels kept
  the scan from moving the labels of all other clips. A damaged entry in the history
  blocks the undo of its own change and of earlier ones, not of later ones or of other
  clips. After such an entry, a scan keeps a hold and asks for a new decision on a
  rejected clip. An import by content names a clip with damaged labels and imports the
  rows of other clips. A plan for a volume names each clip that it leaves out because of
  damaged labels, and ends with status 1. If a clip is the last copy because the labels
  of another copy are damaged, the plan and the cleanup page name that copy. To repair
  labels, put back `review.sqlite` from your backup. A `--remind` date in a form such as
  `20261224` is now saved as `2026-12-24`, and a date that an earlier version saved in
  such a form is read on each Python version. See
  [Decisions and tags](docs/guide/troubleshooting.md#decisions-and-tags)
  ([#237](https://github.com/kurok/pyvidsort/issues/237)).

Cleanup and storage pages:

- The cleanup page in the browser counts rejected clips, clips with cuts and files in
  quarantine, with their size. Before, it said "0 pending" and "0 B" while clips were
  rejected or in quarantine. It names up to five rejected clips that cannot move now,
  with the reason and the next step, and says that quarantined files still use the drive
  and that a possible last copy cannot be purged. The workspace shows the same three
  numbers ([#186](https://github.com/kurok/pyvidsort/issues/186)).
- A number that cannot be read is shown as "Unknown" and never as 0. This includes the
  numbers of decisions in the workspace if a catalog entry is damaged. The workspace, the
  cleanup page and the storage page name the clips with a damaged entry and say that a new
  scan repairs them.
- The batch list in the browser no longer offers a rejected clip that is missing or
  changed since the scan, a clip that was purged, or a clip that a hold of an earlier
  file or of its other path protects. It names the command that ends such a hold. After
  an incomplete scan it says so. Before, it was empty.
- The storage page names each clip that could not be checked and each recording that
  was left out, with the reason, and shows the text of each warning. Before, it showed
  only their numbers. It shows at most 50 entries of a list, the total and the command
  that lists all of them ([#158](https://github.com/kurok/pyvidsort/issues/158)).
- Both pages show control characters and marks that reverse text in a file name as
  codes, such as `\u000a`.
- The browser pages say what really happened. The answer to Keep, Later, Protect and
  Reject names the clip and the saved choice. Before, Keep and Later both said "Whole
  recording protected". If a full byte comparison in the same tab found an exact copy,
  the question before Reject names that copy, and the comparison no longer says "Whole
  timeline unchecked". In all other cases, and after any error, the warning "It may be the
  only copy." stays. The review shows a saved choice even if its list does not load again.
  The purge page gives the exact bytes of each size as a tooltip and to a
  screen reader. A refusal with a command to copy keeps its lines on every page, and a line
  break in a file name never adds one. A clip with
  damaged labels shows Unknown. **View saved frame** appears only for a clip with a saved frame.
  **Verify selected** and **Quarantine selected** look like the other main buttons. The
  recovery history says "In quarantine" instead of `applied`. A list in the
  [cleanup guide](docs/guide/cleanup.md#cut-or-quarantine-one-recording) shows the words
  of the page and of the terminal. All pages show file sizes in KiB, MiB, GiB or TiB with
  the same precision, and say "1 clip" instead of "1 clips". On a narrow screen, the
  messages of the library and of the review stay in view. A playback problem in the
  library appears below the player and no longer replaces another message ([#191](https://github.com/kurok/pyvidsort/issues/191)).

Saved pictures:

- Commands that only read clips no longer delete saved reference frames. Before,
  any scan, comparison or plan deleted frames above its own `--cache-mib`, 128 MiB
  by default, and the terminal did not say so. Now this limit deletes only temporary
  samples. If saved frames alone exceed it, a message says so, and a new frame is
  refused instead of deleting an old one. `analyze --cache-samples` and the batch
  stage `cache-samples` skip pictures without room, keep all results and count the
  missing pictures (`missing_samples`). Only `cache prune` deletes frames. It takes
  samples first and counts both kinds, and `catalog stats` shows the number and size
  of saved frames. Save a lost frame again with the drive connected. An older
  pyvidsort on the same work directory still deletes frames
  ([#200](https://github.com/kurok/pyvidsort/issues/200)).
- `cache prune --unused-frames` lists the saved reference frames that no listed clip
  uses, because the clip changed, got a new ID or left the list. With `--apply` and
  the revision from this preview, it deletes exactly these. The preview warns if the
  clip can still exist, for example on another card that was scanned under the same
  volume name. There is no warning if the listed file has the same file number, size and
  modification time, or if a scan moved the labels to it. The content is not compared.
  `--same-recording` shows only frames without a warning. A new frame holds the volume name, the path, the file numbers, the size and the
  times of its clip. **A frame from an earlier version does not,** so it stays unless the
  labels of its clip say which clip it shows. `catalog stats` counts the frames in
  `unused_frames`, `unnamed_frames` and `unclear_frames`
  ([#217](https://github.com/kurok/pyvidsort/issues/217)).

Copies and imports:

- `organize` gives a copy its final name only when the copy is complete
  ([#110](https://github.com/kurok/pyvidsort/pull/110)).
- `organize --apply` compares an existing file of the same size byte by byte
  before it skips a clip. Before, a different clip with the same name, month and
  size was skipped as if it were already copied. The wrong clip has the expected
  name and size, so after such a run open the clips in the target folder and
  compare them with the originals before you erase a card. A target that is the
  source file itself, for example through a linked folder, is now reported and
  not counted as a copy. The preview says that it does not compare content. A
  rerun over large clips takes longer
  ([#196](https://github.com/kurok/pyvidsort/issues/196)).
- `organize` stops with an error if the source or the destination is disconnected
  or replaced during the run, also if another card appears at the same path. The
  message names the folder. Before, the remaining clips were skipped without a
  message and the exit status was 0, or the next clips came from the other card or
  went to the startup disk. After a disconnect, the last clips with a line
  "Copied" can be missing on the drive. Run the same command again, also for an
  earlier run, and compare all clips before you erase a card. A single clip that
  disappears or cannot be checked is named, and the exit status is 1. A folder
  without clips now gives the message "Nothing to copy"
  ([#207](https://github.com/kurok/pyvidsort/issues/207)).
- `organize` leaves out the small `._` files that macOS adds on exFAT and FAT32
  drives, and says how many. Before, it copied them as videos, and those copies stay
  in your sorted folders. A complete copy ends with a count, and "Nothing to copy"
  says how many subfolders were not read
  ([#183](https://github.com/kurok/pyvidsort/issues/183),
  [#208](https://github.com/kurok/pyvidsort/issues/208)).
- A real video whose name starts with `._` appears in the list after the next scan.
  Before, `scan` ignored it without a message. If such a file cannot be read, the scan
  names it and ends with status 1. `organize` copies such a video, but not `._clip.mp4`
  together with `clip.mp4`, because macOS can replace the first one on exFAT drives.
  Give it another name. See
  [Choose what to include](docs/guide/scanning.md#choose-what-to-include)
  ([#183](https://github.com/kurok/pyvidsort/issues/183)).
- A copy made by `organize` has the file date of its source before it gets its
  final name. Before, it could keep the date of the copy if the card was lost at
  that moment. A later run now says if a file date differs, but does not change it.
  A drive that cannot store dates or access rights no longer stops the copy. See
  [When a file already exists](docs/guide/organize-copies.md#when-a-file-already-exists)
  ([#214](https://github.com/kurok/pyvidsort/issues/214)).
- `organize` and `archive` ask the drive to store all clips before they report success.
  Before, the last clips could be missing on an APFS or Mac OS Extended drive that was
  unplugged up to 40 seconds after a run without errors. If a drive or system refuses
  the request, a message says so and the exit status stays the same. In JSON, look for
  `drive_confirmed` and `unconfirmed`. An error of the drive at this moment ends
  `organize` with status 2. On Linux, `organize` now also syncs the folders of the copies.
  Still eject a drive before you unplug it. Some drives ignore the request.
  Quarantine, restore and purge ask the drive too, before the journal says that a step
  is done, also if an earlier run was interrupted after that step. The journal itself is
  stored on its own drive before the next file is moved or removed. On the internal drive
  of a Mac, this takes about 20 to 30 ms more for each clip, and 50 ms in `archive`
  ([#222](https://github.com/kurok/pyvidsort/issues/222)).
- `archive`, purge, and the quarantine of a recording with its LRF or of a trim ask the drive
  to store files less often. The order of the steps and what a power loss can do stay the
  same. Archives and history of earlier versions still work
  ([#243](https://github.com/kurok/pyvidsort/issues/243)).
- A power loss on a Mac can no longer damage the saved labels and decisions, as far as
  the drive follows the requests of macOS. Before, most copies of a disk image that were
  made during or directly after a change had a damaged or older `review.sqlite`. Each
  label, decision, hold, range, saved search and undo is now stored on the drive before
  pyvidsort reports success. If the drive reports an error at this moment, a message
  says that the change was saved but not confirmed. `scan` then ends with status 1 and
  still reports the labels that it moved. `batch` and `suggest-tags` end with status 1
  too, and other commands with status 2. The catalog, the plans and the batch queue stay
  readable too, but can lack their last change. One label takes about 10 to 20 ms more on
  the internal drive of a Mac. A power loss was not tested on a real drive, so keep a
  backup ([#238](https://github.com/kurok/pyvidsort/issues/238)).
- A missing or empty `review.sqlite` no longer looks like a work directory without holds.
  Before, a protected clip could then be rejected, quarantined and purged, and no message
  said that your labels were gone. Now the library, `duplicates`, plans, quarantine,
  purge, exports, `archive` and the browser pages refuse. The message names the file and
  says how to put a backup back. `scan` still works and warns with status 1, and `restore`
  works. To go on without the lost labels, `pyvidsort tag accept-loss` shows a preview
  and a command with a code, and the work directory records your choice. The same is true
  for a `review.sqlite` of another work directory. pyvidsort keeps the ID of the file
  in the new `label-record.sqlite`. In a work directory of an earlier version, it notices
  the loss only if there is a cleanup plan or a quarantine, until the first command that
  reads the labels has made the record. An older backup of the same file is accepted if it
  has any labels, so newer holds can be missing ([#271](https://github.com/kurok/pyvidsort/issues/271)).
- `batch` in the terminal says if a change of labels was saved but not confirmed. The
  browser pages name a damaged database ([#271](https://github.com/kurok/pyvidsort/issues/271)).
- `restore` and `web --restore-only` work if `review.sqlite` is damaged or cannot be
  opened. Plans, quarantine, purge and `duplicates` still refuse then, because they must
  know your holds. After a killed command or a power loss, commands that only read, such
  as `duplicates`, no longer fail with `attempt to write a readonly database`. If a
  database is damaged, the message names the file
  ([#238](https://github.com/kurok/pyvidsort/issues/238)).
- `archive --resume` works after you edit tags or notes, and an interrupted
  archive names its manifest and the unfinished file
  ([#131](https://github.com/kurok/pyvidsort/pull/131),
  [#138](https://github.com/kurok/pyvidsort/pull/138)).
- `archive` names each scanned folder that overlaps the destination, with its volume,
  and says to choose a new folder. `web --archive-dest` and `tags embed` do the same.
  Before, the message named no folder. If you repeat an archive without `--resume`, the
  message now names this option. With it, you can also add clips to a finished archive.
  Do not scan an archive folder with your usual work directory, because no later archive
  can use it. See
  [If you scanned the archive folder](docs/guide/batch-and-exchange.md#if-you-scanned-the-archive-folder)
  ([#187](https://github.com/kurok/pyvidsort/issues/187)).
- The preview of an archive is much faster for a folder with many clips. For 3,000 clips
  in one folder, it took 0.6 instead of 16 seconds on the test computer
  ([#194](https://github.com/kurok/pyvidsort/issues/194)).
- `tags import --match-by-content` names each clip that has several identical copies on
  the drive, or none, with the paths and a command for each copy. Before, one such clip
  stopped the whole import, and the message named nothing. With `--skip-unclear`, the
  other rows are imported, the rest is counted, and the exit status is 1. `--row ID`
  then imports one row for the clip that you choose. Without these options, `--apply`
  is still refused, and labels never go to one of several copies by themselves. The report
  also names the clips that already have their labels, the ones whose range hold you
  released, a rejected clip, a clip that cannot be read, and a volume that is not
  connected. Its commands name the work folder if you gave one, and also work in zsh for a
  name that starts with `=`. Rows without labels no longer stop an import
  ([#184](https://github.com/kurok/pyvidsort/issues/184)). See
  [Import labels for a drive with identical copies](docs/guide/library.md#import-labels-for-a-drive-with-identical-copies).
- A private tag import no longer drops notes on time ranges without a message
  ([#136](https://github.com/kurok/pyvidsort/pull/136)).

Installation:

- A command that needs a missing program or extra says so and gives a command that
  installs it for the Python and the system that you use. Before, the advice was
  `pip install -e`, which fails with the pip of the macOS system Python, or a bare
  error such as "No module named 'numpy'". pyvidsort still installs nothing itself
  ([#189](https://github.com/kurok/pyvidsort/issues/189)).
- Without the audio extra or FFmpeg, the workspace offers the library and the storage
  review as the next step, and says what **Analyze segments** needs
  ([#189](https://github.com/kurok/pyvidsort/issues/189)).

Scans and comparisons:

- A file, folder or volume name can no longer change what the terminal shows. A name with a line
  break, an escape sequence or a mark that reverses text now appears in quotes with codes such as
  `\x1b`. Before, `scan`, `duplicates`, `quality`, `redundancy`, `rank`, `organize`, `history` and
  some errors printed it as it was, so it could change colors, clear the screen or add a line that
  looked like a message of pyvidsort. Other names, also with accents, spaces and emoji, stay as they
  are. Only the invisible parts of some names, such as a no-break space or the joiner in a family
  emoji, appear as codes too, as `find` already did. `--json` does not change
  ([#201](https://github.com/kurok/pyvidsort/issues/201)).
- A scan names what will cause trouble later. No exit status has changed
  ([#203](https://github.com/kurok/pyvidsort/issues/203)).
  - A light or deep scan names clips without a duration and the commands that skip them. It
    still ends with status 0. The warning of `analyze` and `quality` names the clips too.
  - If a volume cannot be used, `duplicates` and the visual checks say whether it is unknown,
    offline or incomplete. For an incomplete one, the message names the folder without access or
    the reason of the stop, and prints the scan command that helps. An incomplete volume is
    still refused. A printed command never has `--confirm-root`, so it still checks the drive.
  - A paused or stopped scan says that it is incomplete and how many clips the catalog lists.
    Before, its text looked like an empty drive.
  - A folder that cannot be read is named with its path in the scanned folder. Before, `errors`
    had only the last part of the path.
  - If you renamed a clip with labels and another recording now has the earlier name, the scan
    names the renamed clip, so that you can mark it again.
- A scan without `-r` no longer drops the clips in subfolders from the catalog
  without a message. If such clips are listed, still exist and are not covered by
  `--exclude`, the scan stops with status 2 and changes nothing. Add `-r`, or add
  `--no-recursive` to list only the top folder. A script that needs this has to
  add the option. Batch jobs and the browser are not stopped. Every complete scan
  now says how many clips left the list, why, and how many of them have labels or
  a choice. A clip that is probably listed under another name is counted
  separately. Check it and mark it again, because labels, choices and holds stay
  with the old path. In JSON, look for `unlisted` and `remapped`
  ([#198](https://github.com/kurok/pyvidsort/issues/198)).
- Tags, ratings, ranges, notes, choices and holds now follow a recording to its
  new clip ID after a restore, a Finder tag, a changed permission or a new device
  number or folder of the drive. Before, the next scan removed them from search
  without a message. The scan checks the file first and says how many moved, how
  many did not and why. If an earlier version of the clip had other labels, the
  clip gets those of both. The newest rating, choice and text counts, and a hold
  stays until you take it back. A Reject moves only if nothing about the file
  changed. `pyvidsort history --volume NAME` lists labels that stayed with an
  earlier version. Labels that you saved with an earlier version of pyvidsort
  need one light or deep scan first if the drive has no exact file times (FAT32,
  exFAT, HFS+). See
  [when a clip gets a new ID](docs/guide/scanning.md#when-a-clip-gets-a-new-id)
  ([#179](https://github.com/kurok/pyvidsort/issues/179),
  [#180](https://github.com/kurok/pyvidsort/issues/180)).
- `scan`, `find` and `plan` no longer stop with a Python error if the catalog entry of
  one clip is damaged. The scan reads this clip again and repairs the entry, and its
  labels are back if the file is unchanged. Otherwise the scan says how many clips have
  labels that did not move. Until the scan, `find` names the clip and ends with status 1,
  and a plan does not touch the clip. Exports, changes to a collection, archives and tag
  suggestions leave the clip out, name it and end with status 1. A reject is refused if
  the only other copies have a damaged entry. A damaged list of protections or
  companion files now counts as protected. Before, some damage counted as unprotected.
  A clip that ffprobe could not read stays protected after the repair, until a light or
  deep scan can read it. A probe result that is damaged or lacks its streams is replaced
  by the next light or deep scan. Before, it stayed until you used `--force`. See
  [Scanning](docs/guide/troubleshooting.md#scanning)
  ([#226](https://github.com/kurok/pyvidsort/issues/226)).
- `duplicates` says how many clips it excludes for each reason. A clip that you marked
  Keep, or a clip in a camera folder, is shown with its identical copies. Before, the
  report said "0 verified groups", as if no copy existed. Excluded clips still never
  count as a saving, and the report never permits cleanup. This reads excluded clips if
  another file has the same size, within `--max-bytes` and `--max-seconds`. **An excluded
  clip that disappeared, changed since the scan or cannot be read, or a limit during this
  reading, now ends the command with status 1.** The report names the clip. In a script,
  `--skip-excluded` keeps the earlier reading and status, and batch jobs use it. The
  storage review and its browser page read no more than before. They give the number of
  excluded clips that they did not compare, and the command that does it. In JSON, look
  for `exclusions`, `excluded_copies` and `excluded_check` ([#185](https://github.com/kurok/pyvidsort/issues/185)). See
  [Copies of a clip that you keep](docs/guide/duplicates.md#copies-of-a-clip-that-you-keep).
- `duplicates --keeper-volume` counts the videos of the checked volume that have an
  identical copy on the other one, for example of a camera card. It names the videos
  without a copy, and separately those that it could not compare. This covers every
  video in the scan, also in `DCIM`. At the end, the command opens a video again before
  it counts it as copied or as without a copy, and also opens the copy. If such a video
  or its only copy disappeared or changed by then, the video does not count, and the
  status is 1. Videos that are never compared, which are empty ones, possible active
  recordings, paths of `--backup` and damaged catalog entries, are listed as not
  compared without an error. With `--skip-excluded`, this also applies to excluded clips
  that have a file of the same size on the other volume.
  In JSON, look for `keeper_check`
  ([#185](https://github.com/kurok/pyvidsort/issues/185)). See
  [Check the clips of a camera card](docs/guide/duplicates.md#check-the-clips-of-a-camera-card).
- `duplicates` and the storage review keep a marked clip out of the savings if only upper
  and lower case of its path changed, unless the drive treats these as two names. Before,
  such a clip could be listed as a copy to remove. Cleanup already refused it. A resumed
  `batch` job repeats its `exact` stage once, because an earlier result can still list such
  a clip.
- If a limit stops the check for similar or repeated footage, the message names the clips,
  says what was not tested and that the matches shown are still valid. It gives a command,
  for example for one clip alone, only if that tests more. The exit status stays 1.
  Clips with too few usable pictures are named with the cause, and `--aligned` is suggested
  if it can help. The limits are unchanged
  ([#190](https://github.com/kurok/pyvidsort/issues/190)). See
  [The search reached its limit](docs/guide/troubleshooting.md#the-search-reached-its-limit).
- A damaged saved result costs only a new analysis of this clip, without `--force`. This
  includes `analyze`, `duplicates --similar`, `compare`, `quality`, `redundancy` and
  `rank`, and the saved stages of a `batch` job. Before, such a result could end the
  command with a Python error or fail the clip each time. In `suggest-tags`, damaged
  saved pictures cost only new pictures, not the clip or the job. It also looks again at
  a clip if the saved details of a suggestion are damaged. `suggestions list` names the
  clip, and such a suggestion can be dismissed but not accepted
  ([#247](https://github.com/kurok/pyvidsort/issues/247)).
- A `batch` job that names the same folder twice in different spellings, such as
  `Case` and `CASE` on a Mac, is refused before the first scan. Before, it scanned the
  folder under two volume names, and every cleanup plan for these clips was refused. If
  you already ran such a job, both names stay in the catalog and keep blocking cleanup
  ([#154](https://github.com/kurok/pyvidsort/issues/154)). You can
  [retire one of them](docs/guide/cleanup.md#retire-a-volume).
- Ctrl-C while pyvidsort opens a subfolder ends the command with status 130. Before,
  the message could be "Bad file descriptor", and `analyze` could go on with the next
  clip ([#168](https://github.com/kurok/pyvidsort/issues/168)).
- One file without read access no longer stops a scan, and one damaged clip no
  longer empties the storage review
  ([#132](https://github.com/kurok/pyvidsort/pull/132),
  [#133](https://github.com/kurok/pyvidsort/pull/133)).
- `compare --overlap --audio` keeps the picture match when one soundtrack ends
  early ([#134](https://github.com/kurok/pyvidsort/pull/134)).
- `compare --overlap` keeps the match when the extra check of its start or end
  fails, and names the clip. A match that ends at the last frame of a clip with a
  longer soundtrack no longer fails this check. With `--audition`, a missing or
  failing ffplay no longer drops the report, and the sound is still compared. In
  both cases the command exits with status 1. If a limit, a changed file or a lost
  drive stops the comparison, the text says that it did not finish. Before, it
  blamed the pictures ([#156](https://github.com/kurok/pyvidsort/issues/156),
  [#159](https://github.com/kurok/pyvidsort/issues/159)).
- `compare --overlap --audition` reports an error and exits with status 1 if ffplay
  cannot open the sound device, and gives the reason of ffplay. Before, the report
  looked complete although nothing was heard. A new line, `playback` in JSON, says
  what is known about each sample. Ctrl-C during playback now ends only the
  listening and keeps the report ([#221](https://github.com/kurok/pyvidsort/issues/221)).
- `python -m tools.benchmark_readonly FOLDER --rank` checks for the audio extra
  before the first scan and names the install command. Before, it ran all scans
  first and then printed no results. `python -m tools.evaluate_accuracy`
  gives the number of unfilled labels in a worksheet. Before, it showed only a
  general message ([#152](https://github.com/kurok/pyvidsort/issues/152)).
- A file that records no duration gets advice that can help, instead of another
  scan ([#137](https://github.com/kurok/pyvidsort/pull/137)).
- An end mark in the browser stays inside the clip, so the range can be saved
  ([#135](https://github.com/kurok/pyvidsort/pull/135)).

Creator trial tools:

- If two label sets do not match, the labeling page says that the counts in its
  message are from your last save. Before, it still called them current after you
  changed a hold or a range ([#167](https://github.com/kurok/pyvidsort/issues/167)).
- If the labeling page crashes, or the browser stops, the tool says so and that
  nothing was saved. Before, a crash gave only general advice to look for a saved
  worksheet ([#170](https://github.com/kurok/pyvidsort/issues/170)).
- `python -m tools.observe_tags --label` refuses to save the private answers inside the
  source checkout, and at any depth inside a folder with the clips. Before, it refused
  only the folder of a clip itself. It and the other tools that write a private worksheet
  or comparison now say which place is wrong and what to choose
  ([#249](https://github.com/kurok/pyvidsort/issues/249)).

Saved searches:

- You can list, rename and delete saved searches with `pyvidsort collection list`,
  `rename` and `delete`, and change one with `find --save-as NAME --replace`. `rename` and
  `delete` need `--apply`. Each change prints the command that takes it back, and none of
  them changes a clip, a tag or a choice. Before, a saved search stayed as it was forever
  ([#204](https://github.com/kurok/pyvidsort/issues/204)).
- A name that is in use gets a clear message in the terminal and in the browser library.
  Before, the terminal showed `UNIQUE constraint failed: collections.name`. A wrong name
  after `--collection` now names the saved searches. `find --save-as` says that it saved
  the search, and its JSON report has a new field `collection`
  ([#204](https://github.com/kurok/pyvidsort/issues/204)).
- A saved search with damaged or unknown filters is refused by every command. Before, an
  unknown filter was ignored, so an edit or a copy could include too many clips. One
  damaged name no longer closes the browser library
  ([#204](https://github.com/kurok/pyvidsort/issues/204)).
- An option that selects clips no longer means all clips if its value is empty or has only
  spaces, as in `--collection "$NAME"` with a variable that is not set. The command does
  nothing, ends with status 2 and says which option it is. Before, `archive`, `tags export`
  or `suggest-tags` could use every clip without a message. This applies to `--collection`,
  `--volume`, `--clip`, the filters of `find` and `review`, the clip ID of `history`,
  `restore --batch` and the import file of `tags` and `decisions`, which an export ignored
  ([#254](https://github.com/kurok/pyvidsort/issues/254)).
- The same applies to patterns, folders and files. An empty `--backup` protected nothing, and
  an empty `--exclude` or `--prefer` had no effect, all without a message. An empty folder
  meant the current folder, so `archive --dest "$FOLDER"` and `organize` could copy there, and
  `scan` could list it. An empty `PYVIDSORT_HOME` put the catalog there. A dot still means the
  current folder. In a batch job, an empty `path` or `exclude` pattern stops the job before it
  starts ([#254](https://github.com/kurok/pyvidsort/issues/254)).
- A scan refuses a new volume with a name of only spaces. A volume that already has such a
  name works as before ([#254](https://github.com/kurok/pyvidsort/issues/254)).
- A saved search with an empty filter from an earlier version is refused, because it can find
  too many clips. `collection list` names it, and you can replace or delete it. The library page
  no longer saves a field with only spaces
  ([#254](https://github.com/kurok/pyvidsort/issues/254)).
- `archive` has the new options `--favorite`, for the clips that you marked as favorites, and
  `--saved-search NAME`. `--collection favorites` still means the marked clips. If you have a
  saved search with this name, it stops and says how to choose one of the two. Before, it
  ignored the saved search without a message. Another case, such as `--collection Favorites`,
  used the saved search before. It stops now too, and means the marked clips if you have no
  such search
  ([#254](https://github.com/kurok/pyvidsort/issues/254)).

Keywords and suggestions:

- `suggest-tags` with one model gives no suggestions to a clip that becomes protected,
  loses its Keep mark or gets other tags or notes while the job runs. Before, only
  `gemma4-auto` checked this. A clip whose labels become damaged gets none either. The
  other clips are finished. The report names the clip
  in `errors`, and `left_out` counts such clips for each reason
  ([#248](https://github.com/kurok/pyvidsort/issues/248)).
- `suggest-tags` with one model prints its report when it reaches `--max-bytes` or
  `--max-seconds`. Before, the job could end with only an error, and you could not
  see which clips were finished. With one model and with `gemma4-auto`, such a job now
  ends with exit status 1 and names the limit under `errors`. Before, this was 2 or
  0, so check scripts that read it. After `--apply`, the report also lists
  `reused_clips` and `unfinished_clips`
  ([#202](https://github.com/kurok/pyvidsort/issues/202)).
- `suggest-tags --apply` ends with exit status 1 if it stops before all selected clips
  are finished, also if the model changed, the model program ended or the memory limit
  was reached. `errors` names the reason. Before, the status was 0, and a script could
  take the job for complete. If a clip leaves the catalog or its entry is damaged
  during the job, only this clip fails. Before, the job could end without a report. If
  the time runs out while the last clip is read, the report names the limit
  ([#227](https://github.com/kurok/pyvidsort/issues/227)).
- A comma can no longer hide two words in one new keyword. **Rename** on a
  suggestion asks again and keeps your text. **Merge keyword spellings**,
  `suggestions rename --as`, `tag merge --rename` and `tag add --tag` refuse a comma
  in the new word. Repeat `--tag` for each keyword. Before, "harbor, boat" was saved
  as one keyword, and the keyword filter did not find the clip for either word. Saved
  and imported keywords with a comma do not change
  ([#153](https://github.com/kurok/pyvidsort/issues/153)).
- A keyword with more than 100 characters gets a message with the limit in the browser
  library. **Rename** on a suggestion asks again and keeps your text, for one clip and
  for a group, also if the server refuses the change for another reason. Before, the
  page showed "Invalid request or unavailable preview", and **Rename** lost the text
  ([#228](https://github.com/kurok/pyvidsort/issues/228)).
- Both keyword filters of the browser library find a saved keyword that contains a
  comma if you put it in quotation marks, such as `"harbor, boat"`. Without quotation
  marks, a comma still separates two keywords. If two keywords give no result, the
  page explains this. The **Keywords** field reads quotation marks in the same way and
  refuses a new keyword with a comma
  ([#228](https://github.com/kurok/pyvidsort/issues/228)).
- A repeated `tag`, `decide` or import that changes nothing says so and saves nothing, so
  the first batch can still be undone. In a batch, only the clips that change get a new
  revision. Before, the repeat was saved, `tag undo` of the first batch was refused, and
  the undo of the repeat changed nothing. In JSON, `changed` counts the clips that change.
  If it is 0, `batch` is `null`, `applied` is `false` and the exit status is 0. The browser
  library then keeps the undo of the last real edit. A repeat with an effect of its own, such
  as a Keep that you confirm after the file changed, is still saved
  ([#251](https://github.com/kurok/pyvidsort/issues/251)).
- `tag undo` can take back several batches of a clip, the newest one first. Before, it
  refused every batch but the last one. A refusal names its reason, such as an offline
  drive, a replaced file or labels that a scan moved to a new clip ID. For a later change,
  it prints the command that takes that one back, with your `--work-dir`. If no undo can
  take it back, the refusal says why and what to do instead. Batches of an earlier version
  that changed nothing no longer block an undo. See
  [Undo a change](docs/guide/library.md#undo-a-change)
  ([#251](https://github.com/kurok/pyvidsort/issues/251)).
- A refused `tag undo` first tries all steps, and prints a command only if they lead to your undo.
  Before, you could take back a good rating or a Keep, and then read that the undo is not
  possible. Now the first refusal says this, with the reason. A cause that can end, such as
  an offline drive or a pause file, is named with the step that solves it. If you rejected the
  only other copy in the meantime, the refusal prints the command that takes back this Reject.
  If a step changes other clips, the message names them and what they lose, and asks you to
  decide first if one loses a hold. The check ends after 3 seconds and does not compare large
  files. The message then says that not all steps are tested. It also
  says if a step compares whole files, which can take long, and explains `NAME` in a command
  if the path of your work directory cannot be printed
  ([#263](https://github.com/kurok/pyvidsort/issues/263)).
- A clip with only dots before the extension, such as `..mp4`, is handled in the same way on
  every Python version. Before, Python 3.14 found no extension in such a name. A scan left
  the clip out, and a `..keep` file did not protect it if an older Python had scanned it.
  Existing catalogs need no change. If you scanned with Python 3.14, scan again to list
  such clips. The browser review now also gets the right media type for them
  ([#220](https://github.com/kurok/pyvidsort/issues/220)).

[Unreleased]: https://github.com/kurok/pyvidsort/commits/main
