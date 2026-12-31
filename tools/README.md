# Helper scripts

These scripts test and measure pyvidsort. They are for contributors and are not
part of the installed package. For daily use you need only the `pyvidsort`
command, see the [command reference](../docs/guide/commands.md).

## Before you run one

1. [Set up a checkout](../CONTRIBUTING.md#set-up-a-checkout) and activate its
   virtual environment.
2. Run the script as a module from the top folder of the checkout, for example:

   ```sh
   python -m tools.benchmark_native --clips 1000
   ```

3. Install the extra parts that the script needs:
   [FFmpeg](../docs/development/testing.md#check-local-capabilities) for
   anything that uses clips, and the
   [browser environment](../docs/development/testing.md#local-browser-review)
   for scripts marked "browser".
   For the [Firefox checks](../docs/development/testing.md#try-the-two-firefox-workflows),
   run `python -m tools.observe_lookup --check --browser firefox` and
   `python -m tools.label_accuracy --check --browser firefox`.

Run one media job at a time. Scripts marked "Your recordings" open your files
read-only and print aggregate results. Private worksheets go only where you
point them, so keep them outside the checkout and the footage. The tools refuse
to write one inside the checkout or inside a folder with the clips.

No script here deletes, moves or changes your recordings. Scripts that test
quarantine or purge create their own clips first. Keep a separate backup anyway.

## Scripts

The Media column says which files a script reads and what it writes. "Generated"
means the script creates its own clips in a temporary folder and removes them at
the end.

| Script | Purpose | Media | How to run it |
| --- | --- | --- | --- |
| [fixtures.py](fixtures.py) | Create a small set of test clips | Writes generated clips into a new folder that you name | `python -m tools.fixtures "$HOME/Videos/fixtures"`, with `--labeled` for review examples or `--usb` for 16 recordings with previews |
| [check_web.py](check_web.py) | Test the browser pages from start to finish | Generated | `python -m tools.check_web` (browser) |
| [require_tests.py](require_tests.py) | Run test modules and [fail if a test is skipped](../docs/development/testing.md#browser-and-audio-tests-in-ci). CI uses it for the browser and audio tests | Whatever the named tests use, which is generated | `python -m tools.require_tests tests.test_library tests.test_audio` (browser) |
| [make_tour.py](make_tour.py) | Make the pictures of the [picture tour](../docs/tour.md#make-the-pictures-again) again | Generated. Writes the GIF and nine pictures into the folder that you name | `python -m tools.make_tour --output docs/assets` (browser) |
| [check_roadmap.py](check_roadmap.py) | Compare the GitHub issues with the tracker checklists | None | [Pipe the issue list into it](../docs/development/testing.md#verify-the-github-roadmap) |
| [benchmark_similarity.py](benchmark_similarity.py) | Check similar takes and the storage queue against known answers | Generated | `python -m tools.benchmark_similarity` |
| [benchmark_regions.py](benchmark_regions.py) | Compare re-encodes with different takes on the same background | Generated | `python -m tools.benchmark_regions --samples 3` (NumPy) |
| [benchmark_signals.py](benchmark_signals.py) | Check black, frozen, blurred, shaky and silent clips against labels | Generated | `python -m tools.benchmark_signals`, or with `--aligned` (NumPy) |
| [benchmark_walkthrough.py](benchmark_walkthrough.py) | Run a complete scripted review | Generated | `python -m tools.benchmark_walkthrough` |
| [benchmark_native.py](benchmark_native.py) | Compare Rust and Python matching speed | None, synthetic numbers | `python -m tools.benchmark_native --clips 1000 --repeats 5` |
| [benchmark_inventory.py](benchmark_inventory.py) | Time large exact copies and a catalog of 10,000 clips | Generated sparse files. Needs about 8.5 GiB of free temporary space | `python -m tools.benchmark_inventory` |
| [benchmark_library.py](benchmark_library.py) | Time offline search | None, synthetic catalog | `python -m tools.benchmark_library` |
| [benchmark_samples.py](benchmark_samples.py) | Compare ways to extract sample pictures for a local model | Generated. The model is simulated | `python -m tools.benchmark_samples` |
| [benchmark_mlx.py](benchmark_mlx.py) | Try an installed MLX model on one clip | Generated | `python -m tools.benchmark_mlx` shows the plan, `--apply` sends one picture to the local model |
| [benchmark_model_memory.py](benchmark_model_memory.py) | Test the memory guard for local models | None. Starts two small Python processes and no model | `python -m tools.benchmark_model_memory` |
| [benchmark_purge.py](benchmark_purge.py) | Measure quarantine, restore and permanent removal | Generated in a temporary folder in your home folder. Removes only these clips | `python -m tools.benchmark_purge` |
| [benchmark_macos.py](benchmark_macos.py) | Test recovery on APFS and exFAT | Generated on two new 256 MiB disk images. Removes only these clips | `python -m tools.benchmark_macos` (macOS) |
| [check_flush.py](check_flush.py) | Check that a drive holds the files when a copy or cleanup command reports success | Generated on new disk images. Removes only its own clips | `python -m tools.check_flush` (macOS) |
| [check_labels.py](check_labels.py) | Check that a power loss leaves every saved label, decision, hold and undo readable | Generated on new disk images. Removes only its own clips | `python -m tools.check_labels` (macOS) |
| [check_device_number.py](check_device_number.py) | Check recovery and cleanup after a drive [returns with another device number](../docs/development/testing.md#check-a-changed-device-number) | Generated on two new 256 MiB disk images | `python -m tools.check_device_number` (macOS) |
| [benchmark_scan_disconnect.py](benchmark_scan_disconnect.py) | Disconnect a drive during a scan | Generated on new disk images | `python -m tools.benchmark_scan_disconnect` (macOS) |
| [benchmark_reconnect.py](benchmark_reconnect.py) | Search offline, reconnect and replay in the browser | Generated | `python -m tools.benchmark_reconnect` (browser), with `--images` on macOS to unmount real disk images |
| [benchmark_readonly.py](benchmark_readonly.py) | Measure scan, comparison and review costs, including [a terminal summary](../docs/results/test-history.md#read-the-benchmark-summary), [repeat costs](../docs/results/test-history.md#compare-first-and-repeat-costs), optional [system details](../docs/results/test-history.md#record-the-system-used-for-a-benchmark) and [per-stage RAM](../docs/results/test-history.md#sample-memory-for-each-stage) | Your recordings, read-only. Prints totals only | `python -m tools.benchmark_readonly "$HOME/Videos" --limit 16` |
| [label_accuracy.py](label_accuracy.py) | [Label exact copies, picture sequences and technical conditions](../docs/results/accuracy.md#label-clips-in-the-browser) before scoring | Local originals, read-only. Creates a new private worksheet | `python -m tools.label_accuracy --check` rehearses with generated clips (browser) |
| [evaluate_accuracy.py](evaluate_accuracy.py) | [Check detection](../docs/results/accuracy.md#make-a-private-worksheet) against your own answers and [account for missed visual pairs](../docs/results/accuracy.md#account-for-missed-visual-pairs) | Read-only sources. Use `--prepare` for a worksheet or [`--compare-sources`](../docs/results/accuracy.md#compare-previews-with-originals) to score both passes. Optional `--report` saves scores | `python -m tools.evaluate_accuracy "$HOME/Videos" "$HOME/pyvidsort-private/accuracy.json" --prepare` |
| [prepare_review.py](prepare_review.py) | [Compare two sets](../docs/development/creator-trial.md#check-the-media) before a review trial | Recordings of two scanned volumes, read-only. Writes a private report | `python -m tools.prepare_review SetA SetB --work-dir "$PYVIDSORT_HOME" --output "$trial/sets.json"` |
| [label_review.py](label_review.py) | [Check the folders](../docs/development/creator-trial.md#check-the-folders-before-labeling) or [label both sets](../docs/development/creator-trial.md#label-both-sets-in-the-browser) | Read-only sources. `--preflight` prints counts without a browser. Labeling writes a private worksheet | `python -m tools.label_review --check` rehearses on generated clips (browser) |
| [observe_review.py](observe_review.py) | [Time a manual and an assisted review](../docs/development/creator-trial.md#use-the-timed-player) | Your recordings, read-only. Decisions are discarded at the end. Optional [`--debrief`](../docs/development/creator-trial.md#ask-the-reviewer-about-cost) shows outcomes, [rejection reasons](../docs/development/creator-trial.md#explain-a-rejection-without-credit) and costs before collecting fixed choices | `python -m tools.observe_review --check` rehearses on generated clips (browser) |
| [rehearse_review.py](rehearse_review.py) | [Replay both reviews](../docs/development/creator-trial.md#rehearse-on-two-prepared-folders) with scripted choices | Your recordings, read-only | `python -m tools.rehearse_review "$set_a" "$set_b" --goal-bytes 18000000 --max-byte-difference 180000 --max-duration-difference-ms 100` (browser) |
| [evaluate_review.py](evaluate_review.py) | [Score two reviews](../docs/development/creator-trial.md#interpret-the-comparison) and [compare costs per reviewed GiB](../docs/development/creator-trial.md#compare-costs-per-reviewed-gib) | None, reads private JSON files | `python -m tools.evaluate_review "$trial/labels.json" --sets "$trial/sets.json"` checks the sets |
| [observe_lookup.py](observe_lookup.py) | [Time an offline lookup and the wait for replay](../docs/development/creator-trial.md#read-the-lookup-timings). Add [`--preview-on-select`](../docs/development/creator-trial.md#open-the-picture-when-choosing-a-clip) to show the picture on a clip click or [`--show-progress`](../docs/development/creator-trial.md#keep-track-of-the-frames-you-viewed) to mark viewed frames. `--report` saves the aggregate result | Copies three to eight clips you name to a temporary folder. Originals stay untouched | `python -m tools.observe_lookup --check` rehearses on generated clips (browser) |
| [observe_tags.py](observe_tags.py) | [Collect tag labels and time tagging](../docs/results/tagging.md#guided-browser-trial) | The [label check](../docs/results/tagging.md#verify-the-labels-before-review) reads clips in place and can [count keyword coverage](../docs/results/tagging.md#check-which-keywords-can-narrow-a-search) with `--coverage`. Browser passes use numbered copies. [Manual timing](../docs/results/tagging.md#time-manual-tagging-without-a-model) needs no model. Add [`--summary`](../docs/results/tagging.md#read-the-tagging-summary) to manual or paired trials | `python -m tools.observe_tags --verify-labels "$trial/answers.json" a.LRF b.LRF c.LRF` |
| [evaluate_tags.py](evaluate_tags.py) | [Score a tagging trial](../docs/results/test-history.md#private-tagging-comparison), [count search errors](../docs/results/tagging.md#why-an-offline-search-failed) and [measure what range keywords add](../docs/results/tagging.md#how-range-keywords-change-search-results) | None, reads private JSON files | `python -m tools.evaluate_tags --help` lists the files it needs |
| [evaluate_tag_retrieval.py](evaluate_tag_retrieval.py) | Check whether suggested tags find the same clip again | None, reads two private JSON reports | `python -m tools.evaluate_tag_retrieval run.json proposals.json` |

## Files that other scripts use

You do not run these directly.

| File | Used for |
| --- | --- |
| [accuracy_comparison.py](accuracy_comparison.py) | Counts detections and false alarms common to both passes or unique to one, and compares costs |
| [trial_browser.py](trial_browser.py) | Selects Chromium or [Playwright Firefox](../docs/development/testing.md#try-the-two-firefox-workflows) for offline lookup and accuracy labeling |
| [trial_report.py](trial_report.py) | Saves the organizer worksheet and [private trial results](../docs/development/creator-trial.md#save-a-private-trial-report) using a new filename |
| [trial_memory.py](trial_memory.py) | Samples resident memory for [`--sample-memory`](../docs/results/test-history.md#sample-memory-for-each-stage) in the read-only benchmark and timed review and tagging tools |
| [device_reads.py](device_reads.py) | Reads whole-disk counters for the options `--device-reads` and `--usb-reads`, see [whole-disk reads](../docs/results/test-history.md#whole-disk-read-measurements) |
| [label_accuracy.html](label_accuracy.html) | Independent labels and side-by-side playback for `label_accuracy` |
| [timed_review.html](timed_review.html) | The player page of `label_review`, `observe_review` and `rehearse_review` |
| [lookup.js](lookup.js) | Controls and replay outcome for `observe_lookup`. Use [`--summary`](../docs/development/creator-trial.md#read-the-result-after-closing-the-window) to read the outcome after closing the window |
| [tag_trial.js](tag_trial.js) | The controls that `observe_tags` adds to the library page |
| [manifest.example.json](manifest.example.json) | An example of known answers for the clips that `fixtures --labeled` creates |

The measured results are in the [results index](../docs/results/README.md).
