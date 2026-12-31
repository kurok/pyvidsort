# Test pyvidsort

This page is for contributors. It shows how to set up the tests, which checks to run for your
change, and how to test drives without risk.

Looking for a recorded result, a measurement or a longer procedure? They are in the
[test history](../results/test-history.md), under the headings they had on this page before. See
also the results for [macOS drives](../results/macos-validation.md),
[accuracy](../results/accuracy.md), [review costs](../results/walkthrough.md) and
[local tags](../results/tagging.md).

## Set up a checkout

You need Python 3.9 or newer on macOS or Linux, plus FFmpeg and ffprobe with the `fd` input
protocol. The sound tests need the `audio` extra, which works with standard CPython 3.10 to 3.14.

```sh
git clone https://github.com/kurok/pyvidsort.git
cd pyvidsort
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -e '.[audio]' ruff
```

Use `.[quality]` instead of `.[audio]` for the visual checks alone. With neither extra, the core
still runs and the tests that need NumPy are skipped.

### Check local capabilities

```sh
python -m pyvidsort doctor --redact
```

`ffmpeg_fd_input` and `ffprobe_fd_input` must be `true`. An FFmpeg build that lists `fd` only for
output does not count. `native_visual` is `true` only with the
[Rust extension](#optional-rust-checks). The check opens no footage. Its redacted output includes
the free space of the work disk.

## Run the tests

```sh
python -m unittest                                             # everything
python -m unittest tests.test_inventory                        # one module
python -m unittest tests.test_docs.DocumentationTests          # one class
python -m unittest -k close_missing                            # tests with this text in the name
ruff check pyvidsort tools tests && ruff format --check pyvidsort tools tests
```

The tests generate their own clips in temporary folders. They need no footage, network, model or
drive.

**Read the skips.** A skipped test proves nothing about your change. List them with the reason:

```sh
python -m unittest -v 2>&1 | grep skipped
```

| Skipped tests ask for | How to run them |
| --- | --- |
| FFmpeg, ffprobe or an encoder such as libx264, libx265 or AAC | Install a full FFmpeg build. |
| The quality or audio extra | Install `.[audio]`. The sound tests use synthetic sounds and do not measure how well real speech is found. |
| Chrome and Playwright | See [local browser review](#local-browser-review). |
| The optional Rust extension | See [Rust checks](#optional-rust-checks). |
| The optional metadata test image | Use the `metadata` target in [Docker Desktop](#docker-desktop). |
| A normal user account | Do not run the suite as root. |

**Run one suite at a time.** All commands of one user account share one media worker. A second suite
or a scan in another terminal can fail with "Another media job is running". Separate Docker
containers do not share it.

### Reproducible check

To try the commands by hand, generate six small clips. Use a new folder outside the checkout.

```sh
base="$HOME/Videos/pyvidsort-test"
mkdir -p "$base/scratch"
export PYVIDSORT_HOME="$base/work/fixtures"
python -m tools.fixtures "$base/scratch/sample"
python -m pyvidsort scan "$base/scratch/sample" -r --volume Sample --profile light --details
python -m pyvidsort duplicates --volume Sample --prefer 'a/*'
python -m pyvidsort scan "$base/scratch/sample" -r --volume Sample --profile light --redact
```

Both scans exit with status 1, because one generated clip is broken on purpose. The comparison keeps
`a/001.mp4` and lists two identical copies. The second scan reports zero probes.

`--labeled` generates 18 clips with known relationships that match the
[example manifest](../../tools/manifest.example.json). `--usb` generates 16 clips with LRF previews
for [drive tests](#test-a-usb-drive).

## Choose the checks for your change

Run the listed modules while you work and the full suite before you open a pull request. All names
in the second column start with `tests.`.

| You changed | Modules | Also run |
| --- | --- | --- |
| Documentation | `test_docs` | |
| Scanning, volumes, protected clips | `test_inventory`, `test_scan_scope`, `test_scan_disconnect`, `test_incomplete`, `test_damaged_state`, `test_damaged_labels`, `test_interrupts`, `test_workers` | `tools.benchmark_scan_disconnect` and `tools.check_device_number` on a Mac |
| Exact copies and keepers | `test_inventory`, `test_live_survivors`, `test_priority`, `test_report_reasons` | `tools.benchmark_inventory`, with 8.5 GiB free |
| Visual comparison | `test_change_regions`, `test_overlap`, `test_edit_windows`, `test_edit_cli`, `test_visual_edits`, `test_visual_adaptive`, `test_adaptive_cli`, `test_adaptive_generated`, `test_damaged_results` | `tools.benchmark_similarity`, `tools.benchmark_signals`, `tools.benchmark_regions`. On a Mac, the [VideoToolbox checks](#videotoolbox-checks). |
| Quality, sound, ranking | `test_quality`, `test_evidence`, `test_segments`, `test_redundancy`, `test_audio`, `test_ranking`, `test_priority`, `test_damaged_results`, `test_report_reasons` | |
| Web pages or server | `test_web`, `test_web_plans`, `test_web_sort`, `test_workspace`, `test_inspection`, `test_library`, `test_searches`, `test_cleanup_page`, `test_storage_page`, `test_page_labels` | `tools.check_web` |
| Cleanup, restore, purge | `test_cleanup`, `test_plans`, `test_plan_refusals`, `test_purge`, `test_purge_other_path`, `test_damaged_journal`, `test_damaged_state`, `test_damaged_advice`, `test_retire`, `test_retire_volume`, `test_retired_history`, `test_damaged_labels`, `test_interrupts`, `test_saved_holds`, `test_second_mount`, `test_other_volumes`, `test_same_file`, `test_live_survivors`, `test_web_plans`, `test_flush`, `test_power_loss`, `test_stored_labels`, `test_lost_labels` | `tools.check_web`, the [purge benchmark](../results/test-history.md#measuring-recovery-and-purge) in Docker, `tools.benchmark_macos`, `tools.check_flush` and `tools.check_device_number` on a Mac |
| Library, keywords, offline frames | `test_library`, `test_searches`, `test_options`, `test_commands`, `test_versions`, `test_damaged_labels`, `test_exchange`, `test_import_copies`, `test_references`, `test_unused_frames`, `test_reconnect_selection`, `test_stored_labels`, `test_lost_labels` | `tools.benchmark_library`, `tools.benchmark_reconnect`, `tools.check_labels` on a Mac |
| Batch jobs, archives, `organize` | `test_batch`, `test_damaged_results`, `test_archive`, `test_pyvidsort`, `test_flush`, `test_power_loss` | `tools.check_flush` on a Mac |
| Command options and their help | `test_help`, `test_options` | |
| Text that a command prints | `test_safe_names`, `test_plain_messages`, `test_commands`, `test_work_dir` | |
| Embedded keywords | `test_embed` | The `metadata` Docker target |
| Local tag suggestions | `test_suggestions`, `test_damaged_results`, `test_group_suggestions`, `test_shared_samples`, `test_tag_routing`, `test_tag_workflow`, `test_tag_retrieval`, `test_auto_runtime`, `test_auto_scores`, `test_model_runtime`, `test_model_memory`, `test_mlx_runtime`, `test_mlx_worker`, `test_mlx_inventory` | [Local vision model](#optional-local-vision-model) checks |
| Creator trial tools | `test_accuracy`, `test_accuracy_comparison`, `test_label_accuracy`, `test_lookup`, `test_observe_lookup`, `test_trial_report`, `test_observe_review`, `test_observe_tags`, `test_label_review`, `test_label_player`, `test_review_sets`, `test_review_trial`, `test_rehearse_review` | The `--check` mode of the tool |
| Read measurements | `test_device_reads`, `test_benchmark_readonly`, `test_benchmark_coverage` | |
| Rust code or fingerprints | `test_native`, `test_change_regions`, `test_visual_adaptive`, `test_visual_edits` | [Both modes](#optional-rust-checks) |
| Imports, syntax, packaging | The full suite on Python 3.9 | [Build the wheel](#verify-the-python-distribution) |
| CI jobs or the list of browser tests | `test_require_tests` | [`tools.require_tests`](#browser-and-audio-tests-in-ci) |
| Web pages that the picture tour shows | | [`tools.make_tour`](../tour.md#make-the-pictures-again) makes the pictures again |
| The device number check | `test_check_device_number` | [`tools.check_device_number`](#check-a-changed-device-number) on a Mac |
| Roadmap checker | `test_roadmap` | [Roadmap check](#verify-the-github-roadmap) |

Start a tool with `python -m`, for example `python -m tools.check_web`. The
[tools overview](../../tools/README.md) describes each one. The
[test history](../results/test-history.md#on-this-page) lists by topic what each check must show.

To check file protection with generated files, run the following from the repository root.
These tests add markers after scanning, change a recording through a second path, interrupt
an archive copy and give two journal entries the same quarantine folder.

```sh
python -m unittest -v tests.test_late_markers tests.test_purge_other_path \
    tests.test_archive tests.test_flush.ArchiveTests tests.test_retire
```

For the rules that a new test must follow, see [Contributing](../../CONTRIBUTING.md).

Run `python -m unittest -k preflight tests.test_label_review` for
the [review folder check](creator-trial.md#check-the-folders-before-labeling).
Check that mismatches return aggregate reasons, a changed source
withholds the report and no Playwright installation is needed.

On 31 December 2026, the command ran without Playwright against
two folders from `tools.observe_review.example`. Each had three
generated clips and one exact pair. The folders shared no recordings.
The largest duration difference was 0 ms. With a goal of 100,000 bytes
and a tolerance of 25,000 bytes, the check reported `suitable`.
The potential duplicate sizes were 148,860 and 145,739 bytes. The
source file list and version stamps stayed unchanged. This was a
preparation check. No review took place and no space was freed.

Run `python -m unittest tests.test_review_trial` for the
[moment coverage checks](creator-trial.md#check-coverage-of-important-moments).
These use synthetic labels and decision exports.

For [rejections without credit](creator-trial.md#explain-a-rejection-without-credit),
use `tests.test_review_trial` and `tests.test_observe_review.DebriefTests`.
Reject both members of an exact pair. Check that the preferred original
counts once as protected and the other copy lacks its keeper. Verify
that the reasons sum to the total even when protections overlap.

For [rescued clips](creator-trial.md#check-what-a-rescued-clip-contains),
run `python -m unittest -k moment tests.test_review_trial tests.test_observe_review.DebriefTests`.
Use synthetic marks to check which moments belonged to rescued clips.
Keep counts outside exact groups separate and distinguish zero from
missing labels.

Check [costs per reviewed GiB](creator-trial.md#compare-costs-per-reviewed-gib)
in `tests.test_review_trial` and `tests.test_observe_review.DebriefTests`.
With positive credit a measured zero should stay zero. Without credit
both rates should be unavailable, even when the pass used CPU time.

Run `python -m unittest tests.test_observe_review.DebriefTests` for the
[review debrief](creator-trial.md#ask-the-reviewer-about-cost). The
tests use synthetic reports and terminal input. No browser, model or
external drive is needed.

Run `python -m unittest tests.test_tag_workflow.TagTrialTests` for
[whole-clip accuracy](../results/tagging.md#compare-tagging-accuracy).
Check equivalent spellings, unequal clip sizes by tag count, a range-only
match and the difference between no predictions and all wrong predictions.

Run `python -m unittest -k summary -k manual_only_scores tests.test_observe_tags` to check
the [terminal summary](../results/tagging.md#read-the-tagging-summary)
with synthetic results. Check that gains and losses stay separate,
costs keep their signs and missing memory readings stay distinct.
The summary must leave JSON output intact and omit clip names and keywords.

Run `python -m unittest tests.test_tag_workflow.TagWorkflowTests` to
[check offline search errors](../results/tagging.md#why-an-offline-search-failed).
The fixture uses two generated clips with the same filename in different
folders, a simulated model and two temporary catalogs. It compares the
exports with actual offline searches after renaming the temporary folder.

For [the range contribution](../results/tagging.md#how-range-keywords-change-search-results),
check the same two catalogs. In the manual pass only saved ranges
supply the two expected matches for `boat`. The assisted pass adds
an unexpected match for `coast` on one range. Expect one exact
search gained in the first pass and one lost in the second.

For [paired error counts](../results/tagging.md#compare-search-errors-across-passes),
run `python -m unittest tests.test_tag_workflow.TagTrialTests`.
Check that equal totals can hide different errors, repeated range
hits count once and neither paths nor keywords appear in the report.

For the [benchmark summary](../results/test-history.md#read-the-benchmark-summary)
run `python -m unittest tests.test_benchmark_coverage`. Compare stdout
with and without `--summary` on identical input records. Check the
signs of peak differences, absent counters and the incomplete exit
status. Paths and raw warnings must stay out of the summary.

Run `python -m unittest tests.test_accuracy.ScoreTests` to check
[missed visual pairs](../results/accuracy.md#account-for-missed-visual-pairs).
The three categories must add up to the primary miss count. Check
that a pair with two insufficient clips counts once and that a
labeled byte copy contributes to neither visual list.

The [accuracy memory tests](../results/accuracy.md#sample-memory-during-accuracy-checks)
in `tests.test_accuracy` and `tests.test_accuracy_comparison` use simulated
readings. For real samples, install psutil and enable `--sample-memory`.

For [storage goal coverage](../guide/library.md#how-many-copies-could-cover-the-goal),
check `tests.test_priority` and `tests.test_storage_page`. Compare
a target met exactly, a target passed partway through a queue
and a shortfall after limiting the list. In Chrome, jump to a row
on a later page and verify that the queue still contains every
candidate.

On 31 December 2026 the [Chrome test](../../tests/test_storage_page.py)
used 15 identical generated files of 84 KiB each. The queue retained
one reference and listed 14 candidates. For a 1 MiB goal, the jump
landed on row 13, with 68 KiB above the goal. Marking that candidate
Keep hid the estimate. Rebuilding returned 13 candidates and the
source snapshot was unchanged.

## Optional parts

### Local browser review

The browser checks need the audio extra, Playwright and a browser that plays H.264 and AAC.

```sh
python -m pip install -e '.[audio]' playwright
python -m playwright install chromium
python -m tools.check_web
```

`check_web` generates its own clips and runs without a window. It covers review, marks, Undo,
cleanup, recovery and purge, and it ends with "Browser review, recovery and purge checks passed."

The reconnect check hides a folder of generated copies and searches for
`sea`. It checks that no video is requested while offline, including after
a failed reconnect. Once the folder returns, the player must pause at the
4-second match or the chosen 1-second range. Both runs keep the same match label.
The default run also [pins a saved frame](../guide/library.md#compare-two-saved-frames-offline)
before changing clips. The pinned pixels must stay the same while
the selected frame changes. Unpinning must clear the snapshot and
its label while leaving the current frame visible.

On 30 December 2026 both reconnect variants passed in headless Chrome
on macOS with generated copies. The browser requested no video while
offline. The pinned picture matched the selected frame pixel for pixel
and stayed unchanged while viewing the other clip. This check measures
neither creator accuracy nor the time needed to identify a shot.

Run `python -m unittest -k same_range tests.test_library tests.test_reconnect_selection`
to check [search within one saved range](../guide/library.md#find-a-shot-within-one-saved-range).
Check separate ranges, tag combinations, text, excluded keywords and
the earliest match. The browser reconnect case with a chosen start
searches for `sun` and `sea` on separate ranges while offline. Both
clips match the ordinary search and neither matches the stricter one.
Searching for `sea` alone finds the 4-second match. The reviewer can
still select the 1-second start.

Run `python -m unittest tests.test_range_keywords` for
[range keyword status](../guide/library.md#find-shots-without-keywords).
Use a tagged clip with two saved shots and leave one without keywords.
Confirm that the untagged shot supplies the seek position and is the
only shot in the filtered export. A name or note alone must leave
the shot in the results.

In the [Chrome check](../../tests/test_library.py) on 31 December 2026,
two generated clips had tagged shots at 1–2 seconds. The first also
had an untagged shot at 3–4 seconds. **Without keywords** sought
to 3 seconds and exported just that shot. **With keywords** matched
the earlier shot. Turning off same-range search left the status
out of the next request.

Run `python -m unittest tests.test_range_duration` to check
[shot duration](../guide/library.md#find-shots-by-duration). Give two
ranges the same tag but different lengths. Filter down to one while
offline. Reconnect and compare the selected range with a filtered
CSV export. Check that handles cannot make the shorter shot qualify.

On 31 December 2026 Chrome on macOS and the CLI found the same
two-second water shot at 3–5 seconds on generated clips. Both
excluded a shorter water shot and a two-second shot tagged only
`coast`. The offline browser requested no video. Reconnect opened
paused at 3 seconds. The filtered CSV contained one row.

Run `python -m unittest -k selects tests.test_exchange` to check
[filtered exports](../guide/batch-and-exchange.md#export-only-matching-ranges).
In Chrome, search within one range and compare both export buttons.
Type a different keyword without submitting and verify the filtered
file still lists only the matches shown. Edit a label in another
session and verify the stale request is refused.

A generated three-clip Chrome check returned the same two shots as
the CLI in saved order (4–5 s, then 1–2 s). The full CSV also listed
the unrelated 2–3 s range. Editing the search without submitting it
did not change either download. Offline search made no media requests.

For [multiple hits](../guide/library.md#choose-a-later-matching-shot),
save `water` at 4–5 seconds and then 1–2 seconds, with another tag
at 2–3 seconds. Hide the disposable folder. Expect one clip with two
matches and `matching_ranges` equal to `[1, 0]`. Choose the 4-second
match, restore the folder and check playback in that range.

On 31 December 2026, a combined check in headless Chrome on macOS
found both hits on one generated clip. With the folder hidden there
were zero media requests. After the folder returned, the first frame
played at 4.083 seconds. Source stamps were unchanged.

For [Show matching shots only](../guide/library.md#show-only-matching-shots),
save two hits in reverse time order with an unrelated range between
them. Check that only the hits appear in playback order. Choosing
the later shot offline must change the reconnect start without any
video request. After reconnect, check the paused position before
trying playback.

On 31 December 2026 the [Chrome test](../../tests/test_library.py)
showed the matching 1–2 and 4–5 second shots in that order and hid
the unrelated 3–4 second shot. Choosing the later shot offline made
no request. Reconnect opened at 4 seconds. Playing the first shot
with the end pause enabled stopped at 2 seconds.

For [Pause at range end](../guide/library.md#pause-after-a-saved-shot),
run `python -m unittest -k pauses_once tests.test_library` with
Chrome configured. On a generated clip longer than five seconds,
reconnect at 4 seconds and check that the player stays paused.
Enable the option and click a 4–5 second range. Check for a pause
at 5 seconds and confirm that Play continues beyond that point.

On 31 December 2026, headless Chrome on macOS requested no media
while the three generated clips were offline. Reconnect opened
paused. Playing the 4–5 second range stopped at 5 seconds. Pressing
Play continued beyond 5.5 seconds. Source stamps stayed unchanged.

Run `python -m unittest -k reference_sheet tests.test_reconnect_selection`
to check the [saved frame grid](../guide/library.md#browse-saved-frames-together).
The server rejects repeated or malformed IDs and oversized groups.
A stale ID cannot expose a picture left in the cache.

The browser reconnect check opens the grid with two generated clips
offline. Verify that opening the grid requests one group, Escape clears
its pictures and a missing picture leaves the other one visible.
Selecting the unavailable tile must keep the pin and request no video.
With ten entries and a delayed reply, navigate between groups and reopen
the grid. Only one group request may run at once. Check that the final
group displays the requested picture.

To check [range label edits](../guide/library.md#edit-the-labels-on-one-shot),
give two shots the same keyword on a disposable clip. Edit only
one shot, then undo. Check both timestamps, the other shot, the
clip’s keywords and protection before and after. Try an old preview
after changing the labels in a second session. It must fail.

On 31 December 2026 a three-clip Chrome check on macOS changed
the name, keywords and private note of the 3–5 second shot. The
filtered CSV included the new keyword and omitted the note. Undo
restored all saved clip and range data. Source stamps stayed unchanged.

To check [keyword correction](../guide/library.md#correct-a-saved-keyword),
use `python -m unittest -k correct tests.test_group_suggestions`
and the library and guided tagging browser checks. Replace a word,
remove the replacement and undo the removal. Verify that unrelated
range keywords, checked clips and pending suggestions stay unchanged.

In a generated three-clip Chrome check, the library hid correction
while disconnected. After reconnect, replacing a word, removing it
and undoing the removal kept both matching ranges and left source
file sizes and modification times unchanged.

When adding a text option, run
`python -m unittest tests.test_options.OptionTests.test_every_option_with_text_is_known_here`.
Record whether the option selects or protects recordings. For
example, `--keyword-counts-containing` affects only the word list.

For [fragment lookup](../guide/library.md#find-a-less-common-keyword),
choose a word beyond the first 20. Check the vocabulary total and
clip list separately. Repeat with a different case, a fragment with
no matches and redacted output. In the browser, selecting a returned
word should prepare the next search without submitting it.

Run `python -m unittest tests.test_keyword_counts` for the
[search result vocabulary](../guide/library.md#browse-keywords-in-search-results).
Compare a limited CLI result with the full search. In the offline
library, choose an imported keyword containing a comma and a quote.
Check that it remains one word and the results wait for **Find**.
In same-range mode, check that unrelated ranges add no words.

On 31 December 2026 the CLI with `--limit 1` and headless Chrome on
macOS agreed on all three keywords across three generated clips.
`coast` appeared on two clips and `water` on two ranges of one clip.
The imported keyword `pier, "dawn"` found just the intended clip.
At 1280 × 720, **More filters** remained usable with the counts visible.

Run `python -m unittest tests.test_keyword_status` for the
[saved keyword filter](../guide/library.md#find-clips-without-keywords).
In the browser, use three disposable clips with one whole-clip tag,
one range-only tag and one untagged clip. Hide the folder and confirm
two results with keywords and one without. Check that **Save search**
is disabled until the filter returns to **Any**.

On 31 December 2026, headless Chrome on macOS returned the expected
two clips with keywords and one without in a combined check. The
browser requested no video while the generated clips were offline.
The search control restored **Save search** when set back to **Any**.

To check the [saved frame filter](../guide/library.md#find-clips-with-or-without-a-saved-frame)
with Chrome configured, run these focused checks.

```sh
python -m unittest -k saved_frame tests.test_page_labels.ClipLabels tests.test_reconnect_selection
```

The library checks cover both filters, a removed picture, a linked
directory and a damaged file. The pagination fixture starts with 103
clips. After filtering it has 102 with saved frames, 101 of which
have pending suggestions. Check the selected clip after reconnect
as well as the result count.

For [one-click previews](../guide/library.md#preview-on-offline-selection),
check that enabling the preference and submitting a search cause no
picture read. The reconnect check selects a result while offline,
compares its pixels with a pinned picture, then disables the preference.

For the [lookup summary](creator-trial.md#read-the-result-after-closing-the-window),
run `python -m tools.observe_lookup --check --summary` with Chrome
configured. Expect a scripted result on standard error and only JSON
on standard output. In `tests.test_lookup` check a missed clip, no
choice, a missing frame and a frame exactly at the end of the range.

On 31 December 2026, Chrome on macOS displayed the matching shot
from four generated clips after a folder rename. The scripted search
took 0.399 s and the first observed frame followed reconnect by
0.125 s. The saved frame, keyword and filter aids appeared in the
summary. The offline media request count was zero. These times
describe the script only.

Run `python -m tools.observe_lookup --check --preview-on-select` for
the corresponding [guided lookup](creator-trial.md#open-the-picture-when-choosing-a-clip).
Expect `preview_on_select` and `scripted` to be true, zero offline media
requests and a verified replay in range. Keep the separate-button
protocol for comparisons with older results.

For [guided lookup progress](creator-trial.md#keep-track-of-the-frames-you-viewed),
run `python -m unittest tests.test_observe_lookup` with Chrome configured.
Show a picture twice, narrow and clear the search, and check that
the clip counts once. An unsuccessful preview must leave the clip
available for another attempt. Verify that the lookup still requires
an explicit choice and an in-range replay.

On 31 December 2026 the three guided checks passed in Chrome on
macOS. On four generated clips a delayed preview of a previous
selection and a failed read both left the count at zero. Reopening
a viewed frame kept the count at one. The trial reached four of
four, requested no video offline and replayed the chosen shot
in range after the temporary folder returned.

Run `python -m tools.observe_lookup --check` for a generated
[offline lookup](creator-trial.md#read-the-lookup-timings). Check for
zero offline media requests, an in-range replay and a nonnegative
`replay_first_frame_seconds`. The value depends on the browser and
machine. No speed threshold applies.
On 30 December 2026 a headless Chrome run on macOS used four generated
clips and a temporary folder rename. The result dialog and report showed
a 0.124-second delay. The frame was in range and the browser requested
no offline media. This single run checks the measurement path only.

To exercise only the [accuracy worksheet editor](../results/accuracy.md#label-clips-in-the-browser),
run `python -m tools.label_accuracy --check`. The generated check uses
four clips and saves no worksheet. The browser job runs it through
`tests.test_label_player`.

To use an installed Chrome, set `CHROME_PATH` to its program file. The browser tests in the unit
suite run **only** if `CHROME_PATH` is set, even with Playwright's own Chromium.

```sh
export CHROME_PATH="/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
python -m unittest tests.test_library tests.test_observe_tags tests.test_label_player
```

For a check by hand and for CPU measurements, follow the
[longer procedure](../results/test-history.md#local-browser-review). Never share the private link,
screenshots of private clips or browser logs.

### Try the two Firefox workflows

In the [browser environment](#local-browser-review), install Playwright's
Firefox build once. This does not change your default browser. Run
these two short checks in sequence.

```sh
python -m playwright install firefox
python -m tools.observe_lookup --check --browser firefox
python -m tools.label_accuracy --check --browser firefox
```

Each command uses a fresh browser profile and generated clips. No external
drive or personal media is required. The lookup compares saved frames
offline, reconnects a temporary folder and checks playback in the selected
range. The labeling check pins a frame, compares clips and exercises
confirmation, correction and skipping without saving a worksheet.

Omit `--browser` to keep the Chromium default. Only Chromium uses
`CHROME_PATH`. The commands do not download a browser during a run or
switch engines after a failure. If an original will not play, check
the codec and browser locally before starting a timed trial.

On 30 December 2026, both checks passed on Ubuntu 24.04 arm64 in
Docker Desktop with networking disabled and the checkout mounted
read-only. Playwright 1.66.1 ran Firefox 162.0.1 headlessly. Lookup
selected the correct clip from four, made zero offline media requests
and replayed the chosen range after a folder rename. Labeling pinned
a reference at two seconds, corrected a label, confirmed three clips
and skipped one. These scripted results provide no creator measurements.

On the macOS host, Firefox stopped before either page opened because it
could not find its temporary profile. If you see this message, check
temporary directory access or choose `--browser chromium`. The Firefox
checks do not cover the full workspace, cleanup or arbitrary codecs.

### Docker Desktop

The containers use generated clips only. They get no network, no host folder and no Docker socket.
Building an image needs the network. The images use Python 3.13 on Debian. CI uses Python 3.14 on
Ubuntu, so a result in one does not replace the other.

| Target | What it adds | Platform |
| --- | --- | --- |
| `core` | FFmpeg and NumPy. Runs the unit suite. | Native, including ARM64 |
| `full` | The audio extra and Chromium. Runs the unit suite and the browser checks. | `linux/amd64`, emulated on Apple silicon |
| `metadata` | ExifTool, MKVToolNix and MediaInfo. Runs `tests.test_embed`. | Native |

```sh
docker build --target core -f tests/Dockerfile -t pyvidsort:review-core .
docker run --rm --network none --read-only --tmpfs /tmp:rw,nosuid,size=512m \
  --cpus=2 --memory=3g --shm-size=512m pyvidsort:review-core

docker build --platform linux/amd64 --target full -f tests/Dockerfile -t pyvidsort:review-tests .
docker run --rm --platform linux/amd64 --network none --cpus=2 --memory=3g \
  --shm-size=512m pyvidsort:review-tests

docker build --target metadata -f tests/Dockerfile -t pyvidsort:metadata .
docker run --rm --network none --read-only --cpus=2 --memory=1g \
  --tmpfs /tmp:rw,nosuid,size=256m pyvidsort:metadata
```

Never mount a folder with your own clips. The images are for tests only, so keep the review server
on your computer.

### Optional Rust checks

With a current stable Rust toolchain, install the extension into the same virtual environment and
test the crate.

```sh
python -m pip install ./native
python -c 'from pyvidsort import native; assert native.backend is not None'
export PYO3_PYTHON="$(python -c 'import sys; print(sys.executable)')"
cargo fmt --manifest-path native/Cargo.toml -- --check
cargo test --locked --manifest-path native/Cargo.toml
cargo clippy --locked --manifest-path native/Cargo.toml --all-targets -- -D warnings
```

Then run the four modules with and without the extension. The results must be the same.

```sh
python -m unittest tests.test_native tests.test_change_regions tests.test_visual_adaptive tests.test_visual_edits
PYVIDSORT_NATIVE=0 python -m unittest tests.test_native tests.test_change_regions tests.test_visual_adaptive tests.test_visual_edits
python -m tools.benchmark_native --clips 1000 --repeats 7
```

Remove the extension with `python -m pip uninstall pyvidsort-native`.

### VideoToolbox checks

On a Mac, run `python -m unittest -v tests.test_adaptive_generated` twice, with
`PYVIDSORT_VIDEOTOOLBOX=0` and with `PYVIDSORT_VIDEOTOOLBOX=1` in front. Neither run may be skipped.
The [full procedure](../results/test-history.md#videotoolbox-checks) covers the fallback and a
private comparison.

### Optional local vision model

Run `python -m unittest tests.test_tag_workflow.TagTrialTests` to check
[review outcomes](../results/tagging.md#check-which-tag-errors-remain)
with in-memory exports, including corrections at equal error totals.

Run `python -m unittest -k verify_labels -k coverage tests.test_observe_tags.ReferenceTests`
to check [reference coverage](../results/tagging.md#check-which-keywords-can-narrow-a-search).
Check normalization, empty clips, identical sets, unchanged default
output and refusal of invalid inputs. This needs no model or browser.

On 31 December 2026, a check of four generated LRF clips with
synthetic labels counted nine clip and keyword pairs. Two terms each
identified one clip, one matched three clips and one matched all four.
Two clips had identical keyword sets. The command reported zero
source changes. This describes the worksheet only.

For the [guided manual baseline](../results/tagging.md#time-manual-tagging-without-a-model),
check that the supplied worksheet matches the ordered copies and that
offline queries agree with the manual export. The report must contain no
assisted score, model details or time saving. The `--check` command below
exercises a separate paired rehearsal that requires an installed model.

The unit tests use simulated replies and need no model. To test an installed MLX model on one
generated clip, use a Mac with Apple silicon and the setup in
[Gemma 4 with MLX](../guide/local-tags.md#gemma-4-with-mlx). The first command loads no model.

```sh
python -m tools.benchmark_mlx --model gemma4-fast --max-mib 8192
python -m tools.benchmark_mlx --model gemma4-fast --max-mib 8192 --apply
python -m tools.observe_tags --check --model gemma4-fast --first manual
```

Check `runtime_released` and `source_changes`. The last command also needs the browser setup. These
checks say nothing about the quality of the keywords. For the comparisons between policies, see the
[selective checks](../results/test-history.md#selective-gemma-checks).

## Test disk images and drives safely

Cleanup is experimental, and power loss during a write is untested. Do every write test on generated
files that you can lose.

### Use disposable disk images

On a Mac, these tools create their own 256 MiB APFS and exFAT images, test them and delete them.
They accept no disk and no folder, so they cannot touch your files.

```sh
python -m tools.benchmark_macos
python -m tools.benchmark_scan_disconnect
python -m tools.benchmark_reconnect --images
```

The first one covers low space, interrupted moves, recovery and purge. The second one interrupts
scans. The third one needs the browser setup. If an image cannot be detached, its folder stays under
`/private/tmp`. Find the mount with `hdiutil info` and detach that exact path before you delete the
folder. Compare your run with the [recorded results](../results/macos-validation.md).

The helpers check the available commands before creating an image. On supported
Macs they use `diskutil image create blank` for ordinary APFS and exFAT images,
`diskutil image attach` to mount them and `diskutil eject` to release them.
They look up the exact image path with `hdiutil info` before ejection. After
Ctrl-C, allow the active disk command to finish and the helper to check the mount.
Formatting can also attach an image temporarily. If creation fails and the
tool cannot confirm detachment, keep the folder until you verify the image.

For a rehearsal of writes, run `python -m tools.check_flush` or
`python -m tools.check_labels`. Both create their own images. The flush
check covers APFS and journaled HFS+ on GPT, plus exFAT and FAT32 on MBR.
The label check uses the two GPT layouts. macOS may briefly mount an empty
volume during formatting. Let the helper eject it. It uses the generated
partition UUID after checking the image identity. Only detached image files
receive a new partition map. See [ADR 0062](../decisions/0062-generated-image-layouts.md).

Older systems use `hdiutil`. A failed operation never triggers a retry with
a different utility. For a quick check without mounting any images, run
`python -m unittest tests.test_fixture_images tests.test_fixture_maps`.

### Check a changed device number

macOS can give a drive another device number when it is connected again. On a Mac, this command
checks with generated clips what pyvidsort does then:

```sh
python -m tools.check_device_number
```

Each pyvidsort command has 60 seconds to finish. On timeout the tool stops that
command and its helpers before detaching its images. An unreadable response names
the command that failed. Stop other media jobs before retrying. See the
[separate hardware trials](../results/macos-validation.md#direct-usb-recovery-trials).

It creates two 256 MiB APFS images, A and B, and mounts them only inside its own new folder under
`/private/tmp`. It needs FFmpeg, accepts no folder, drive or image, and does not use
`~/.pyvidsort`. It prints one line for each step:

1. Scan A, move a rejected copy to quarantine, and scan a subfolder of A as a second volume.
2. Detach A, attach B, then attach A again at the same path. Compare the device numbers.
3. Check that a plain scan, `scan --confirm-root` and a plain `restore` are refused.
4. Return the file with `restore --at-root`, compare it with the original bytes, then run
   `scan --confirm-root`.
5. Check that a plan for a clip in the subfolder is refused. A plan for another clip works.

| Exit status | Meaning |
| --- | --- |
| 0 | All five steps gave the expected result. |
| 1 | A step failed, or an image or the folder could not be removed. |
| 2 | The computer is not a Mac, or the command got an argument. Nothing was created. |
| 3 | The check was not possible, because A returned with the same number. This is not a success. Run it again. |
| 120 | The terminal was closed, so the result could not be printed. |
| 130 | You stopped it. |

At the end, also after an error or Ctrl-C, the command detaches its images and deletes its folder.
Ctrl-C ends the current pyvidsort command at once, but the cleanup can take some seconds. The
command detaches only its own images and never uses force.

If macOS does not release an image, for example because another program reads it, the command ends
with status 1 and keeps the folder. The last lines name the image file, its current device and the
folder. Check the exact image path again in `hdiutil info` before running the
suggested `diskutil eject` or `hdiutil detach` command. Device numbers can change.
If the listing is ambiguous, leave the folder and device alone.

Nothing is cleaned up after `kill -9` or a crash of the Mac. Then look for a folder
`/private/tmp/pyvidsort-device-*`, and detach its images before you delete it.

A pass says nothing about a physical USB drive. `tests.test_check_device_number` tests the command
itself without an image, also on Linux.

### Test a USB drive

The benchmark only reads the drive. Its catalog stays in a temporary folder on the computer.

1. Generate the sample on the computer. You need about 40 MiB.

   ```sh
   mkdir -p "$HOME/Videos"
   python -m tools.fixtures --usb "$HOME/Videos/pyvidsort-usb-sample"
   ```

2. Copy that folder to a **new** folder on the drive. Mount the drive read-only if you can, and stop
   other transfers.
3. Measure the scans. Then measure comparison and ranking, which need the audio extra. Without it,
   `--rank` stops before the first scan and names the install command.

   ```sh
   python -m tools.benchmark_readonly /Volumes/SHOOT/pyvidsort-usb-sample --usb-trial --sample-storage
   python -m tools.benchmark_readonly /Volumes/SHOOT/pyvidsort-usb-sample --rank --device-reads --sample-storage
   ```

   `--usb-trial` works only on a real USB disk and refuses every other folder.

4. Check that `complete` is `true`. The second report must show eight exact groups.

Eject the drive in the normal way. Never pull the cable or cut the power during a write, and do not
test cleanup on a drive that holds your only copy of anything. Leave serial numbers and drive names
out of reports. The [USB procedure](../results/test-history.md#repeat-the-usb-workload) and the
[meaning of the counters](../results/test-history.md#whole-disk-read-measurements) are in the test
history.

### Check a USB drive before recovery trials

On macOS, replace `/Volumes/SPARE` with the direct mount point of the candidate
drive. Quote the path if it contains spaces.

```sh
python -m tools.prepare_usb_purge "/Volumes/SPARE" --check
```

This read-only check needs no interactive terminal. It verifies a physical
USB mount, checks that the mount is writable and asks macOS about
[exclusive rename support](../guide/cleanup.md#supported-drives). It creates
no trial folder, catalog or media.
A pass does not test an actual move, available space or Finder Trash.
Always verify the selected drive before preparing a trial.

Stop if the check refuses the drive. Use a different disposable volume for
recovery, or use the current one for [read-only scans](#test-a-usb-drive).
The tested FAT32 driver refused exclusive moves. An APFS image can rehearse
recovery but cannot establish that its host filesystem supports the operation.

### Check a returned drive and scan errors

Run these [hardware checks](../results/macos-validation.md#direct-usb-recovery-trials)
one at a time on a disposable Mac USB drive with no unique files. For quarantine and restore,
[check the USB drive first](#check-a-usb-drive-before-recovery-trials). Verify the
mount in Disk Utility before copying or scanning. Start each case with fresh
[generated clips](#reproducible-check) in a new folder on that mount. Set `root` to the absolute path
of this folder. Set and export `PYVIDSORT_HOME` to a new work directory on the Mac's internal disk.
Keep the local fixtures for byte comparison. Stop if you cannot verify the mount, the work directory
or the selected files.

**Return with a new device number.** Make two independent copies of one generated clip, named
`keeper.mp4` and `working.mp4`. Follow [review through quarantine](../guide/cleanup.md#step-1-review)
using the volume name `USB-A` and a recursive light scan. Select only `working.mp4` and confirm only
if the preview names `keeper.mp4` as its verified survivor. Save the operation ID as `op` and wait
for quarantine to finish. Record the device number of the scanned folder.

```sh
python -c 'import os, sys; print(os.stat(sys.argv[1]).st_dev)' "$root"
```

Eject normally, unplug the drive, connect a second device first and reconnect the original at the
same path. Verify the mount again and repeat the device-number check. If the number stayed the same,
record that this case was skipped and [restore normally](../guide/cleanup.md#step-4-restore). If it
changed, check that a plain restore and a scan with `--confirm-root` refuse while the quarantine is
pending. Preview the restore at the verified folder.

```sh
python -m pyvidsort restore "$op" --volume USB-A --at-root "$root" --preview
```

If it verifies the original, repeat with `--apply` and confirm. Compare both files byte for byte
with the local fixture, save the restore history if needed, then repeat the original scan with
`--confirm-root` as in [the recovery guide](../guide/cleanup.md#restore-after-the-device-number-changed).

**Protect a nested volume.** Repeat the first case with a second generated pair under `nested/`.
Before ejecting, scan `"$root/nested"` separately with `--volume USB-NESTED --profile light`, find
the ID of its `working.mp4` and run `pyvidsort decide CLIP_ID --protect`. If the drive returns with a new
number, restore and confirm the parent rescan as above. Reject the parent listing for
`nested/working.mp4` and try to plan it through `USB-A`.

```sh
python -m pyvidsort plan --volume USB-A --clip nested/working.mp4 --out "$PYVIDSORT_HOME/nested.json"
```

The plan must refuse and name `USB-NESTED` as another volume that can protect the clip. Verify the
nested pair against the local fixture. An unrelated refusal does not exercise this case.

**Distinguish a file read error from removal.** Save the original mode of one generated clip.
As a normal user, run `chmod 000` on that copy only. Verify that reading it fails while its folder
and the other copy stay readable. If the file is still readable, restore its mode and skip this
step or use a [verified process restriction](../results/macos-validation.md#one-denied-read-and-a-disconnected-drive).
Use a fresh catalog and the light profile to check read access during the scan.

```sh
python -m pyvidsort scan "$root" -r --volume USB-READ --profile light --json
```

Check the JSON even when the command exits with status 1. Expect `complete: true`, an error
for the file and an entry in `protected`. Restore its original mode after the scan.

For the separate [physical removal trial](../results/macos-validation.md#one-denied-read-and-a-disconnected-drive),
use a fresh local catalog with two readable copies in separate subfolders. Stop other transfers
and verify that every mounted partition on the device is read-only. Skip the pull if unsure.
Run the scan above and record both IDs with `pyvidsort find --volume USB-READ`.

To pause a short scan reliably, use the Python debugger from the checkout. Find the line
containing `yield path.as_posix()` in `inventory` in [scan.py](../../pyvidsort/scan.py).

```sh
python -m pdb -m pyvidsort scan "$root" -r --volume USB-READ --profile light --json
```

1. At the debugger prompt, enter `tbreak pyvidsort/scan.py:LINE` with that line number,
   then `continue`. Check that execution stops inside `inventory` on the first generated
   clip with the second subfolder still to visit. If unsure, quit and leave the drive attached.
2. Recheck the read-only mounts. Unplug only while paused. Wait for both the mount and disk
   to disappear, then enter `continue`. Expect `complete: false` and errors. Enter `quit` if
   the debugger offers to restart.
3. Check both IDs with `pyvidsort find --volume USB-READ --offline-only` before reconnecting.
   Verify the returned volume and compare both copies with the originals before rescanning.

Record the macOS version, filesystem, whether the device number changed and what each scan or
recovery reported. Keep paths and identifiers private. On an unexpected refusal or a byte mismatch,
stop and keep the generated folders and local journal. After verifying the results and resolving any
pending restore, remove only the generated trial folders and eject normally.

### Prepare an interrupted purge on USB

These two [physical trials](../results/macos-validation.md#direct-usb-recovery-trials)
need an interactive Mac terminal, FFmpeg, ffprobe and a disposable USB volume
that [passes the drive check](#check-a-usb-drive-before-recovery-trials).
Use its direct mount path in place of `/Volumes/SPARE`. Do not use a drive
with unique files. Leave it connected while the helper runs.

Run one case at a time. Each run creates a new USB folder with two generated
copies and a separate local work folder. It quarantines one copy and asks
for the normal interactive purge confirmation. Check that the preview names
`working.mp4` and the exact survivor `keeper.mp4`. Press Enter to cancel if
anything differs. Cancellation leaves the copy in quarantine. Keep the work
folder and the operation ID for restore. The printed paths are private.

**Missing after removal**

```sh
python -m tools.prepare_usb_purge /Volumes/SPARE --prepare missing
```

1. Confirmation removes the generated working copy. The helper stops after
   the directory sync and before the journal can record `purged`.
2. Once the tool exits, eject normally and reconnect the drive at the same
   identity. Run the printed `--close-missing --preview` command. A changed
   device number leaves this check incomplete. Do not override the refusal.
3. Check that the file really is gone and the preview verifies the keeper.
   Follow the [closure procedure](../guide/cleanup.md#close-a-purge-whose-file-is-missing)
   with the same ID and work folder. Confirm separately. Check for `missing`
   and zero credited savings.

**Finder Trash**

```sh
python -m tools.prepare_usb_purge /Volumes/SPARE --prepare trash
```

1. Confirmation stops just before removal. If Finder shows only
   `recovery.json`, press Command-Shift-Period to show hidden files.
   Leave `recovery.json` in place. Select only the file whose name matches
   the printed `.purge-…` name exactly and choose **Move to Trash**.
   Stop if you cannot identify it or Finder offers only permanent deletion.
   Never empty the Trash.
2. Run the printed closure preview. It must refuse because the file still
   exists. A successful preview or an unrelated refusal does not pass.
   **Never apply closure in this case.**
3. Use Put Back to return the same file to its original empty location.
   Never overwrite a file. Run the printed restore preview. If it verifies
   the original, repeat with `--apply` and confirm. Compare the restored bytes
   with the keeper. If verification fails, preserve both trial folders.

Record the macOS version, filesystem, whether device identity changed and
the outcome. Omit private paths and identifiers. The helper leaves the trial
folders in place for inspection. Remove only those generated folders once
the case is resolved.

### Keep your own footage private

Automated tests never need real clips. For a private measurement, use copies in a folder outside the
checkout:

| Folder under `~/Videos/pyvidsort-test` | Contents |
| --- | --- |
| `input/` | Copies of 12 to 20 clips. Scan them, but do not write to them. |
| `work/` | The catalog, labels and reports |
| `scratch/` | Generated clips and all write tests |

Choose clips that differ: a renamed copy, a re-encode, a trim, the same scene with other action or
sound, a night shot, a tripod shot, a shaky shot, a useful moment in a poor take, a portrait clip, a
long-GOP camera recording, and equal file names from two cards. Only byte-identical copies may be
reported as exact matches. Write what you expect into a copy of the
[manifest template](../../tools/manifest.example.json) in `work/` before you run anything. The
manifest never changes what the tool protects.

Never commit footage, manifests, catalogs or reports. Share only the output of `--redact`, and read
it first. The
[private measurement procedure](../results/test-history.md#private-review-measurements) and the
[accuracy worksheet](../results/accuracy.md#make-a-private-worksheet) give the next steps.

## Verify the Python distribution

In a clean checkout, build the source archive and the wheel. Install the wheel in a second
environment and start it outside the checkout.

```sh
python -m pip install build
python -m build
python3 -m venv /tmp/pyvidsort-wheel
/tmp/pyvidsort-wheel/bin/python -m pip install dist/pyvidsort-*.whl
cd /tmp
/tmp/pyvidsort-wheel/bin/pyvidsort --version
/tmp/pyvidsort-wheel/bin/pyvidsort --help
/tmp/pyvidsort-wheel/bin/python -I -m pyvidsort doctor --redact
```

The core install must stay free of other packages. CI does not test old Python versions, so run the
suite with Python 3.9 before a release and after a change to syntax, imports or file handling. On
macOS this is the system Python. NumPy is needed, or the visual tests are skipped. Run this from the
checkout:

```sh
/usr/bin/python3 -m venv /tmp/pyvidsort-3.9
/tmp/pyvidsort-3.9/bin/python -m pip install '.[quality]'
/tmp/pyvidsort-3.9/bin/python -m unittest
```

### Before a release

No version has been released yet, so nobody has gone through these steps. They follow from the files
in this repository.

1. Run the checks that [CI leaves out](#what-ci-leaves-out), and the suite with Python 3.9 as above.
   [Record](#record-a-result) what you did not test.
2. Set the new `version` in `pyproject.toml`. In the [changelog](../../CHANGELOG.md), move the entries
   under **Unreleased** to a heading with that version and the date.
3. Build the source archive and the wheel, and check the installed wheel outside the checkout.
4. For a first release on PyPI, remove the classifier `Private :: Do Not Upload` from
   `pyproject.toml`. PyPI refuses an upload while it is there.

## Verify the GitHub roadmap

Run this after you change the status, the milestone or the checklist of an issue. You need the
GitHub CLI with read access. The checker itself uses no network and changes nothing.

```sh
gh issue list --repo kurok/pyvidsort --state all --limit 1000 \
  --json number,state,stateReason,body,milestone |
  python3 -m tools.check_roadmap
```

| Exit status | Meaning |
| --- | --- |
| 0 | The checklists agree. Open work can remain. |
| 1 | Something disagrees, for example a completed issue with an unchecked criterion, a missing reference or a different milestone. |
| 2 | The export or the tracker cannot be read. This includes an export without `stateReason` or with 1,000 issues. |

- Each roadmap issue needs one checkbox under its milestone in
  [#1](https://github.com/kurok/pyvidsort/issues/1), written as `- [ ] #2`, and one section named
  `Acceptance criteria` or `Questions for a real-footage trial`. Tasks outside these sections and
  tasks in fenced examples do not count.
- Check the box when the issue is completed. If it is closed as not planned, leave the box and the
  unmet criteria unchecked. The report then says "Closed without verification". See
  [ADR 0054](../decisions/0054-unverified-closure.md).
- Give the checker all issues, open and closed. It cannot notice an issue that is missing from both
  the export and the tracker. Bug reports without a milestone are only counted.
- The checker cannot tell whether the evidence behind a checked box is valid.

## What CI does

The [workflow](../../.github/workflows/ci.yml) runs for each pull request and each push to `main`,
on Ubuntu 24.04 with Python 3.14. When Actions is enabled, maintainers can run the
same jobs on `main` without a new commit. In Actions, choose **CI**, then **Run
workflow** and select `main`. You can also use the GitHub CLI.

```sh
gh workflow run ci.yml --repo kurok/pyvidsort --ref main
```

Open that run and compare its commit with the intended revision of `main`.
Record the exact commit, run URL and conclusion of each job. For example,
the [push run after #311](https://github.com/kurok/pyvidsort/actions/runs/52730823606)
passed all three jobs at `e0cc3bb` and completed the
[hosted check for #293](roadmap.md#hosted-verification). Each later revision
has its own run.

The three jobs run in parallel. A new push to a pull request cancels the older run of that pull
request. A new push does not cancel a run on `main`. The Python suite has
a 35-minute limit. Its previous 20-minute limit stopped the
[run after #310](https://github.com/kurok/pyvidsort/actions/runs/52720735993)
during the synthetic tests, before lint. The browser and audio job has
20 minutes and the wheel job has 10.

| Job | What it does |
| --- | --- |
| Tests (Python 3.14) | Installs FFmpeg and the quality extra, fails if NumPy cannot be imported, runs the unit suite, then `ruff check` and `ruff format --check`. It has no Playwright, `CHROME_PATH` or audio extra, so it shows the browser and audio tests as skipped. |
| Browser and audio tests | Runs every test module that needs a browser or the audio extra, and fails if one of their tests is [skipped](#browser-and-audio-tests-in-ci). |
| Install and check wheel | Builds the source archive and the wheel, installs the wheel without other packages, starts it, checks that `doctor` names the missing extras, and compares the license and all web files with the source. |

Downloads are cached. The Python packages are pinned in `.github/requirements-tests.txt`,
`.github/requirements-browser.txt` and `.github/requirements-wheel.txt`, and a changed file starts a
new cache. The FFmpeg packages of Ubuntu are stored per version of the runner image. A new image, a
week without runs or a failed first run means another download.

### Browser and audio tests in CI

This job uses the Google Chrome of the
[runner image](https://github.com/actions/runner-images/blob/main/images/ubuntu/Ubuntu2404-Readme.md).
It plays H.264 and AAC, so CI downloads no browser. The Chrome version changes with the image, and
the job prints it.

Closing a tab can leave a request running. Stopping the test server's
accept loop alone does not stop those handlers. The [review fixture](../../tests/test_web.py)
waits for them before closing the database and removing its temporary
directory. Keep teardown errors visible. A delay or a second attempt
to remove the directory can hide a write after the test ends.

The job starts the modules through [`tools.require_tests`](../../tools/require_tests.py). That script
fails when a test is skipped or marked as an expected failure, or when a module has no tests. It
names the test and the reason. To check your own computer in the same way, install the
[browser environment](#local-browser-review), set `CHROME_PATH` and name the modules:

```sh
python -m tools.require_tests tests.test_library tests.test_audio
```

`python -m unittest` still skips these tests when a part is missing.

When you add a test module that needs a browser or the audio extra, add it to the list in the
workflow. `tests.test_require_tests` fails until you do, if the module itself names `CHROME_PATH`,
`google-chrome` or `silero_vad_lite`, or imports Playwright or `pyvidsort.audio`. It cannot find a
module that gets these only through a helper in another file.

For example, `tests.test_lookup` sets a temporary `CHROME_PATH` to
check the Chromium override. The workflow runs this module without
skips even though the launch tests use a stand-in for Playwright.
`tests.test_observe_lookup` runs the generated lookup in Chrome.
The [Firefox checks](#try-the-two-firefox-workflows) remain local.

### What CI leaves out

Run these yourself when your change affects them, and name in the pull request what you did not test.

| Left out | How to run it |
| --- | --- |
| The longer browser check `tools.check_web` | [Local browser review](#local-browser-review) |
| The browser rehearsals `tools.observe_lookup --check`, `tools.observe_review --check`, `tools.observe_tags --check` and `tools.label_review --check` | [Offline lookup](../results/test-history.md#timed-offline-lookup), [timed review](../results/test-history.md#timed-browser-review), [guided tagging](../results/test-history.md#guided-tagging-checks), [review labels](../results/test-history.md#independent-review-labels) |
| The browser check of offline replay `tools.benchmark_reconnect` | [Offline replay](../results/test-history.md#offline-replay-in-a-browser) |
| Firefox, Safari and other browsers | Run the [two Firefox trials](#try-the-two-firefox-workflows) locally. The full Firefox workflow and Safari remain untested. |
| The test suite without the extras | Install only `.` in a clean virtual environment, then run `python -m unittest` |
| The Docker images | [Docker Desktop](#docker-desktop) |
| Metadata tests that need ExifTool, MKVToolNix and MediaInfo | The `metadata` target in [Docker Desktop](#docker-desktop), [what it checks](../results/test-history.md#embedded-keyword-compatibility) |
| The Rust extension: its own checks and the tests that compare it with Python | [Optional Rust checks](#optional-rust-checks) |
| Tests that need macOS file flags, a macOS data volume or a file system that ignores case | The test suite on a Mac |
| Native disk images, VideoToolbox and MLX | [Disk images](#use-disposable-disk-images), [VideoToolbox](#videotoolbox-checks), [MLX](#optional-local-vision-model) |
| A real drive | [Test a USB drive](#test-a-usb-drive) |
| Python 3.9 | [Verify the Python distribution](#verify-the-python-distribution) |

## Record a result

If a run is worth keeping, add it to the [test history](../results/test-history.md) or the matching
results page. Give the date, commit, computer, command, input and what you did not test. For a speed
change, report elapsed time, CPU time, peak memory and catalog size, for a first and a repeated run.
Do not change old figures, and do not present a scripted run as a creator's result.
