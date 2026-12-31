# Compare two reviews privately

Use this protocol to find out whether assisted review helps a person: does it
save time, and does the reviewer keep the moments that matter? You compare
manual scrubbing on one set of clips with assisted review on a second, matched
set.

**No creator has completed this comparison.** Nobody has shown that assisted
review saves time. The issues below are closed
[without that evidence](../decisions/0054-unverified-closure.md). Reopen them
if you run it. Use [issue #2](https://github.com/kurok/pyvidsort/issues/2) and
[issue #31](https://github.com/kurok/pyvidsort/issues/31) to record aggregate
outcomes only.

The trial tools never move, change or delete your footage, and no cleanup
operation is available in them. Use disposable copies all the same, and keep a
separate backup.

## Choose what to run

| You want to | Section | People |
| --- | --- | --- |
| Check only whether someone can find a clip offline | [Offline lookup](#try-an-offline-lookup-by-itself) | One |
| Check the software on your folders, with scripted choices | [Rehearsal](#rehearse-on-two-prepared-folders) | One |
| Run the full comparison in the browser | [Label both sets](#label-both-sets-in-the-browser), then the [timed player](#use-the-timed-player) | An organizer and a different reviewer |
| Run it with your own player, a stopwatch and exports | [Before either review](#before-either-review), [check both sets](#check-both-sets-before-timing), [run the two methods](#run-the-two-methods), then [interpret the comparison](#interpret-the-comparison) | An organizer and a different reviewer |

Run every command from a checkout with the
[browser test environment](testing.md#local-browser-review) active. The examples
use these variables. Keep the private directory outside the checkout and the
footage.

```sh
trial="$HOME/pyvidsort-private"
manual_folder="$HOME/Videos/SetA"
assisted_folder="$HOME/Videos/SetB"
mkdir -p "$trial"
```

The [scorer](../../tools/evaluate_review.py) compares the study worksheet and
local exports. It can check exact members against their reviewed clip IDs. It
never opens footage or the catalog. It cannot authenticate a report, measure free
space or authorize a file operation. The [tools index](../../tools/README.md)
lists every script on this page.

## Save a private trial report

Use `--report` to keep a completed trial. Pick a new name in an existing
private folder outside the checkout and all folders containing the input
clips. The filesystem must support hard links. Try this example with
generated clips to check the destination before inviting a reviewer.

```sh
python -m tools.observe_review --check --report "$trial/rehearsal.json"
```

The same option works with the [timed player](#use-the-timed-player),
[offline lookup](#try-an-offline-lookup-by-itself) and
[tag comparison](../results/tagging.md#time-both-methods). Keep the
independent label worksheet separate. Choose a new name for each run.

The tool checks the destination before the trial. It saves the aggregate
JSON printed on stdout after cleanup and any optional feedback. It asks
for owner-only permissions. Completed misses and shortfalls count.
Cancellation saves nothing. If another file takes the name or an input
folder changes before publication, the tool preserves the finished JSON
on stdout and exits with an error. Keep that output privately.
A report marked `scripted: true` is a software rehearsal.
Keep stderr separate from stdout. An interrupted browser request can
write a diagnostic to stderr while the command prints JSON.

## Try an offline lookup by itself

To try [#2](https://github.com/kurok/pyvidsort/issues/2) without running
both reviews, use the [browser test environment](testing.md#local-browser-review)
with a browser that supports the recordings. Choose three to eight
distinct local MP4 or DJI LRF clips of at least four seconds, totaling
at most 96 MiB. Use private media you can show on this computer.
Run this from the checkout with a new report name in the private directory
[prepared above](#choose-what-to-run). No external drive is needed.

```sh
python -m tools.observe_lookup --report "$trial/lookup.json" clip1.LRF clip2.LRF clip3.LRF
```

On macOS, add `--apfs` before the clip names for a disposable image.
For [Playwright Firefox](testing.md#try-the-two-firefox-workflows), add
`--browser firefox` before the clip names. Rehearse with `--check` first.
Use the same browser across comparable sessions.

The tool makes numbered copies and an isolated catalog, saves a
midpoint reference for each clip and labels a range from halfway to
three quarters through the recording. It assigns the keyword
`shorter` or `longer` by duration rank. This controlled task measures
finding a particular shot from a visual cue. It cannot measure the
quality of a creator's own tags.

With `--apfs` it unmounts only its own temporary APFS image, leaving
the virtual device attached. Without the flag, it simulates absence by
moving its temporary folder. Neither mode unmounts the source drive.

1. Click **Start lookup**. The picture labeled **Frame to find** is the target.
   The timer starts now. Leave your drives connected.
2. Click a clip's **name**. The checkboxes are disabled while offline.
   Click **View saved frame** and compare the pictures side by side.
   Repeat for other clips. To narrow the list, enter the
   displayed keyword in **Keywords, comma separated** and click **Find**.
3. **Choose this clip** becomes available after a successful preview
   of the selected clip. A new search or failed refresh clears the
   preview. When the pictures match, click **Choose this clip**. If you
   cannot tell, click **Can't find it**. Both choices stop the timer.
4. Tick only the aids that helped. Leave them blank if none helped.
   Click **Reconnect and check** or **Finish lookup**. The tool brings
   the copies online and checks the selected clip against the target range.
5. A successful replay shows the player with the result. Click
   **Close trial** once within two minutes to record the result and let the
   window close itself. Closing the browser early cancels the run. The lookup and
   survey together have a ten-minute timeout.

The terminal prints aggregate JSON. Use
[`--report`](#save-a-private-trial-report) to keep a private copy.

### Read the result after closing the window

Add `--summary` to see the result in the terminal after you click
**Close trial**. To keep a private record too, choose a new filename.

```sh
python -m tools.observe_lookup --summary --report "$trial/lookup-result.json" clip1.LRF clip2.LRF clip3.LRF
```

Read the outcome first. A match requires both the right recording
and a replay inside the target range. If the right clip opened,
check whether playback showed a frame outside the range or the
replay check saw no frame. Choosing another clip and ending without
a choice are separate outcomes.

The summary lists the aids the reviewer reported. Compare the
[lookup and replay times](#read-the-lookup-timings) separately.
A missing replay time is different from a measured zero. The
summary goes to standard error, so redirecting standard output
still gives you JSON. Closing the browser early cancels the trial.

### Open the picture when choosing a clip

If the separate **View saved frame** step is confusing, the organizer
can start a lookup with `--preview-on-select`. Use the same setting for
everyone whose times you intend to compare.

```sh
python -m tools.observe_lookup --preview-on-select --report "$trial/lookup-one-click.json" \
  clip1.LRF clip2.LRF clip3.LRF
```

In step 2, click the clip name to open its saved frame. Compare the two
pictures. You still have to click **Choose this clip** to stop the timer
and confirm your choice. Filtering alone cannot choose a clip. A missing
or failed preview leaves confirmation disabled. The survey and replay
steps are unchanged.

The aggregate field `preview_on_select` records the setting. Earlier
reports without the field used the separate button. To rehearse with
generated clips, run `python -m tools.observe_lookup --check --preview-on-select`.
A scripted result cannot answer the creator question.

### Keep track of the frames you viewed

When similar clips are hard to tell apart, start the guided lookup
with `--show-progress`. You can combine it with `--preview-on-select`.

```sh
python -m tools.observe_lookup --show-progress --report "$trial/lookup-progress.json" clip1.LRF clip2.LRF clip3.LRF
```

1. Click **Start lookup**. Choose **Next unseen frame** to open a
   saved picture from the current results. This button opens the
   picture even if you usually click **View saved frame** yourself.
2. Compare it with **Frame to find**. If it is the wrong shot, use
   **Next unseen frame** again. A mark beside a clip means its
   picture appeared on screen. It says nothing about whether the
   shot matches.
3. When the pictures match, click **Choose this clip**. You can
   revisit a marked clip by clicking its name and opening its picture
   again. If none matches, use **Can't find it**.

The count covers the current results. For example, **1 of 4 saved
frames viewed** becomes **1 of 1** if you filter down to the clip
you just checked. Clear the filters to see earlier marks again.
A failed preview adds
no mark. Seeing the same picture twice counts once. When all matching
clips have been viewed, you can still change the filters or revisit
a clip. The timer keeps running until you choose or give up.

The marks live only in the trial tab. The report records the setting
in `show_progress`. It contains no viewing history. Older trials
ran without this aid. Use the same settings when comparing times.

### Read the lookup timings

- `offline_seconds` measures the search from **Start lookup** to the
  choice or **Can't find it**. The survey and playback happen later.
- `replay_first_frame_seconds` runs from the start of library reconnect
  on the restored folder to the first frame observed by the replay check.
  The check listens for frames once playback starts, so an earlier frame
  may already have appeared. The delay excludes the wait for a drive to
  mount. With no selection or no frame, the value is `null`. Older reports
  omit the field.

Check `correct_clip` and `replayed_in_range` before comparing delays.
A different clip can start quickly. Its playback time still counts as
a measurement, but the requested shot remains unverified. Keep the
two timers separate and record which aids the reviewer selected in
`helped`.

A failed lookup counts too. Only completed trials produce a report.
It contains no source names, search text, images, session links, clip
IDs or keyword values. Temporary
copies and the catalog are removed at exit. If macOS cannot verify
detachment, the tool retains the temporary directory even when the
volume is offline. Check the image in Disk Utility before removing
any retained files.

Use `python -m tools.observe_lookup --check` to rehearse on four generated
clips in a headless browser. On macOS append `--apfs` to exercise an
actual filesystem unmount. This mode refuses input files. The script
filters by the hint and compares rendered frames. It needs exactly
one match and rechecks the frame before confirming. Reports with
`scripted: true` cannot be used as human observations. Keep this exercise
separate from the matched review timers below.

### Creator lookup result

In one guided attempt on six temporary camera preview copies, the
creator selected a different clip after 30.261 seconds. The survey
recorded no helpful aids. The creator also reported uncertainty about
what to do. The guide now identifies the clickable clip name and
explains how to compare a saved frame. An earlier attempt produced
no report and is excluded.

The APFS test volume was unmounted during the search. Chrome made
zero media requests while offline. The wrong selection left replay
of the requested range unverified. This observation answers the
[lookup question in #2](https://github.com/kurok/pyvidsort/issues/2).
It gives no estimate of typical creator performance.

A separate [automated check](../results/test-history.md#timed-offline-lookup)
found and replayed all six ranges. Keep these scripted results out of
creator timings and usability assessments.

## Check the folders before labeling

Before asking an organizer to watch the clips, check whether two
folders can support a comparison at your chosen storage goal. Use
two separate local folders with 2–20 clips each. Include exact copies
within each set and different recordings across sets. Pick the goal
and tolerances in advance. Both tolerances default to zero.

```sh
python -m tools.label_review --preflight "$manual_folder" "$assisted_folder" \
  --goal-bytes 18000000 --max-byte-difference 180000 \
  --max-duration-difference-ms 100
```

This command needs the scan tools but no browser, Playwright or USB
drive. It builds a temporary catalog, compares potential copies byte
for byte and checks the source versions again. It writes no worksheet.
Leave off `--output` and `--check`.

- Exit 0 with `suitable: true` means the technical checks passed and
  at least one combination of holds can match the two workloads.
  [Label both sets](#label-both-sets-in-the-browser) with the same
  goal and tolerances. The labeler repeats its checks.
- Exit 1 with `suitable: false` means the check completed and found a
  mismatch. Read the `mismatches` list before choosing other clips.
- If there is no JSON, the check could not finish. Check the arguments,
  folder separation, input limits and source stability before retrying.

| Mismatch | What to check |
| --- | --- |
| `shared_recordings` | A byte-identical recording occurs in both sets. Replace it in one set. |
| `clip_count`, `exact_groups` | Match the number of clips and groups of exact copies. |
| `formats` | Compare stream profiles inside and outside exact groups. Duration differences require matching profiles. |
| `duration` | The largest gap between corresponding clip durations exceeds the limit. |
| `goal_bytes` | At least one set lacks enough duplicate bytes to meet the goal. |
| `copy_workload` | The sets cannot match the required copy and group counts at this goal. |
| `max_byte_difference` | The possible matching workloads differ too much in total eligible bytes. |

The `manual` and `assisted` sections count clips, exact groups and
extra copies. `logical_potential_bytes` is the combined size of extra
copies before human holds. No space is freed. `shared_groups` counts
recordings found in both sets. `largest_duration_difference_ms` is
`null` when the format profiles cannot be paired.

A passing check cannot tell whether two edits show the same scene or
whether the sets are equally difficult to review. Keep real holds in
place even if they prevent a match. The organizer and reviewer still
make their own decisions.

## Label both sets in the browser

Use this route to prepare the [timed player](#use-the-timed-player)
without editing a worksheet by hand. Two people participate. The
organizer labels both sets privately. A different person reviews them
without seeing those answers.

Choose two folders of 2–20 playable clips each. Include exact copies
and distinct takes. Keep the number of clips, duplicate groups, formats,
durations and difficulty comparable. Check for shared scenes yourself.
Use an existing private output directory outside both sets and the
checkout. In the [browser environment](testing.md#local-browser-review),
the organizer can rehearse on generated clips, then label the real sets.

```sh
python -m tools.label_review --check
python -m tools.label_review "$manual_folder" "$assisted_folder" \
  --goal-bytes 18000000 --max-byte-difference 180000 \
  --max-duration-difference-ms 100 --output "$trial/labels.json"
```

These example limits allow a difference of 180,000 eligible bytes and
100 ms per matched duration. Both tolerances default to zero. Choose
them before reviewing the footage. Before labeling, the tool checks
formats, durations, clip and group counts, and whether enough duplicate
bytes exist. It compares candidate copies byte for byte and rejects
recordings shared between sets. Once both sets are labeled, it checks
which copies remain eligible in each group, compares their byte totals
and counts important moments. It also checks how many
[copies and groups can meet the goal alone](#use-existing-exact-reports). If the labels of set 2
differ from set 1, the page stays open with every label, names the counts
that differ and lets you correct set 2. The tool refuses the sets before
labeling if no choice of holds can make them match. If set 2 cannot match
the holds of set 1, the page of set 1 stays open and gives an example that
works. In both messages, the counts of the open set are from your last save.
They stay the same while you correct the set. Save again to check the change.

1. Watch every recording with audio. Pin a reference if needed.
   The copies in a numbered group are identical. Choose **Preferred
   keeper** on the one whose name or folder you would keep, or on either
   one if you don't mind, and **Reviewed** on the others. The tool leaves
   this choice to you because the study counts how often a suggestion
   disagrees with it. For clips outside the groups choose **Protect** if
   they must be kept or **Reviewed** if they need no special hold.
2. Mark important moments with **Mark In** and **Mark Out**. A completed
   interval protects its recording. **Undo mark** can remove a mark.
   Check the clip's hold separately. Finish or undo pending In points.
3. Choose **Save labels** for each set. Allow at least one important
   interval per set. Before set 2 the page shows how many intervals and
   removable copies per group set 1 has. The two sets must have equal numbers of marked
   intervals, sufficient eligible bytes and comparable workloads.
   If the material is unsuitable, cancel and replace the sets.

Each player allows ten minutes to start and about thirty minutes to
label one set. The tool writes one private [schema 2 worksheet](#check-labels-against-the-recordings)
after both passes validate. Use a new filename each time in a private
folder on a local filesystem that supports hard links, such as APFS.
Keep the worksheet off a FAT32 or exFAT source drive. Existing files
remain untouched. Closing the browser cancels the study and discards
both sets. **Cancel** does the same after a second click. If the page or
the browser crashes, both sets are lost too. In each case the tool
gives the reason and says that nothing was saved. If it reports another
error, inspect the private folder before retrying. A cleanup failure can
leave a complete worksheet and a private temporary file.
Use the same folders and worksheet for the [reviewer](#use-the-timed-player).
The labeler does not measure creator performance or change catalog holds.

## Before either review

For the manual worksheet and decision-export workflow, follow these steps.

1. Prepare two separate sets, matched for clip count, duration, format,
   number of duplicate groups, available duplicate bytes and difficulty.
   Include useful sound, different takes and bad openings. Use different
   material to minimize recall. The [media check](#check-the-media)
   compares formats and durations and detects byte copies across sets.
   Check for recurring subjects, alternate edits and similar difficulty
   yourself.
2. Set the same achievable byte target for both sets. Choose the first
   method at random. Reverse the order on the next matched pair.
3. Make a private directory outside the repository and the source folders.
   Store the labels, measurements and private exports there. Generate
   the [media comparison](#check-the-media) **before labeling**.
   Have someone other than the reviewer watch the checked recordings and
   privately label important clips, intervals and preferred originals.
   Keep the answers hidden from the reviewer.

Here is a small **fictional** legacy `labels.json`. Use exact catalog
volume names and relative paths. IDs such as `a` belong to this worksheet
only. For new labels, include [each recording's version](#check-labels-against-the-recordings).

```json
{
  "schema": 1,
  "goal_bytes": 10000000,
  "manual": {
    "volume": "SetA",
    "clips": {
      "a": {"path": "a.mp4", "protected": true},
      "b": {"path": "b.mp4", "protected": false},
      "c": {"path": "c.mp4", "protected": true, "good_seconds": [[2, 5]]}
    },
    "expected_exact": [{"members": ["a", "b"], "preferred": "a", "bytes": 11000000}],
    "target": ["c", 0]
  },
  "assisted": {
    "volume": "SetB",
    "clips": {
      "d": {"path": "d.mp4", "protected": true},
      "e": {"path": "e.mp4", "protected": false},
      "f": {"path": "f.mp4", "protected": true, "good_seconds": [[6, 9]]}
    },
    "expected_exact": [{"members": ["d", "e"], "preferred": "d", "bytes": 11000000}],
    "target": ["f", 0]
  }
}
```

Each group gives the logical length of **one** member. Each target identifies
one clip and a zero-based index into its good ranges. Seconds use an
exclusive end. A preferred survivor and any clip with good ranges count
as protected even without an explicit hold in the catalog.

## Check both sets before timing

Set `trial` to your private report directory outside the checkout and the
footage. Before recording decisions, have the organizer run the following
from the checkout with the virtual environment active. Use a new work
directory. Keep the answers and comparison files hidden from the reviewer.

### Check the media

Point `manual_folder` and `assisted_folder` at separate folders. Keep
`PYVIDSORT_HOME` set for both reviews and their exports.

```sh
export PYVIDSORT_HOME="$trial/catalog"
pyvidsort scan "$manual_folder" -r --volume SetA --profile light
pyvidsort scan "$assisted_folder" -r --volume SetB --profile light
python -m tools.prepare_review SetA SetB --work-dir "$PYVIDSORT_HOME" \
  --output "$trial/sets.json"
```

The first volume is always the manual set, even when the reviewer
starts with assistance. Preparation requires complete, online scans with
usable stream metadata and no exclusions or prior holds. Choose small,
stable sets. It reads both volumes' entries from the same local database,
checks exact groups and compares equal-length candidates across sets.
It checks every selected file against its scan stamp before finishing.
The default limits are 90 seconds and 128 GiB of reads across both sets.
Adjust with `--max-seconds` and `--max-bytes`. A pause or budget stop
invalidates preparation. The new, private file contains relative paths,
versions and exact comparisons. Its maximum size is 16 MiB.

Before either review, set `max_duration_difference_ms` alongside
`goal_bytes` in the worksheet if you allow a nonzero gap. Use a whole
number of milliseconds. The default is zero. For example, 100 allows
each matched duration to differ by at most a tenth of a second. Setting
this field requires `--sets` both now and when scoring the exports.

Verify exact group memberships and byte lengths. Leave both sets
unchanged during labeling and review.

### Check labels against the recordings

Use worksheet schema 2 for new comparisons. Start from the example
above and set the top-level `schema` to 2. In every clip entry, include
`version` with the exact `id` from the matching path in the private
comparison file. For example, the version for the first manual clip
comes from `sets["manual"]["clips"]["a.mp4"]["id"]`. This applies to
distinct shots as well as copies. Rewatch each recording if you are
matching older answers to new versions. Then check the completed labels.

```sh
python -m tools.evaluate_review "$trial/labels.json" --sets "$trial/sets.json"
```

Check that `media_checked` is true and `mismatches` is empty.

Use `--sets` for both preparation and scoring. The timed player makes
its own fresh comparison. Look for `labels_version_checked: true`.
If a recording was replaced or its catalog identity changed, recheck
the media and redo the affected labels before timing. A new path or
mount identity can require a new worksheet even for unchanged footage.
Two identical catalog stamps cannot establish that every byte is intact.

Older schema 1 worksheets without version fields still work. They
report `labels_version_checked: false`. Exact-only reports lack the
versions of distinct clips and cannot validate schema 2.

| Mismatch | What to change before timing |
| --- | --- |
| `shared_recordings` | Replace repeated material across sets. Renaming a file leaves its bytes unchanged. |
| `formats` | Match counts by container, video codec, frame size, average frame rate and audio codec, channels and sample rate. Match exact group members and other clips separately. |
| `duration` | Check `largest_observed_difference_ms`. The scorer sorts durations within each format and group membership class, then pairs shortest with shortest and so on. Similar total playback time alone can hide a long outlier. |

Changing a recording requires new scans, a new comparison file and
rechecked labels. Matching technical properties cannot establish
independent subject matter or human difficulty. Re-encodes, partial
overlaps and alternate soundtracks can still share familiar pictures.

### Use existing exact reports

When only older single-volume reports are available, the following
workflow checks duplicate opportunities. It leaves `media_checked`
false. Verify independence, formats and durations separately.

```sh
pyvidsort duplicates --volume SetA --exact --json > "$trial/manual-exact.json"
pyvidsort duplicates --volume SetB --exact --json > "$trial/assisted-exact.json"
python -m tools.evaluate_review "$trial/labels.json" \
  --exact "$trial/manual-exact.json" "$trial/assisted-exact.json"
```

Check that `mismatches` is empty. Both sets need the same number of clips,
labeled moments, exact groups and eligible copies.
`eligible_copies_per_group` lists the eligible copies in each exact group,
largest first. Preferred keepers, protected clips and clips with marked
moments are not eligible. The lists must be equal. For example, groups of
two and four copies give `[3, 1]` and do not match two groups of three,
which give `[2, 2]`. Compare four more counts before starting the timer.

- `minimum_copies_to_goal` counts the fewest eligible rejections that
  could reach the target, taking the largest copies first.
- `minimum_keepers_to_goal` counts the fewest preferred originals a
  reviewer would have to keep. Group the eligible bytes by preferred
  original and start with the largest group.
- `copies_reaching_goal_alone` counts eligible copies at least as large
  as the goal.
- `groups_reaching_goal_alone` counts groups whose eligible copies together
  reach the goal, even when no individual copy does.

The first two counts are lower bounds. One review order might not achieve
both. The other two counts distinguish sets that look equally easy at first.
For example, suppose each of three groups has one eligible copy. At a goal
of 100 MiB, only one of the copies sized 180, 60 and 60 MiB reaches the
goal alone. Two of the copies sized 110, 100 and 90 MiB do. Each set
totals 300 MiB.

A mismatch in the lists or any count blocks the timed trial. Choose more
comparable sets and keep genuine holds in place. When scoring existing
exports you can still see each pass separately, but the paired time and
resource differences stay null. A set with too few eligible bytes cannot
be scored.

By default the two eligible totals must match exactly. For different
camera recordings, the organizer can set a nonnegative integer
`max_byte_difference` beside `goal_bytes` in the worksheet. Choose this
tolerance **before** collecting results. It applies only to the difference
between the two sets' eligible totals. Each exact member must still agree
with its stated byte length. A 4,096-byte tolerance would allow totals of
69,970 and 69,408 bytes for a 50,000-byte goal if both require one copy.
Use each field name only once per JSON object in the worksheet, reports,
observations and decision exports. The player rejects ambiguous
worksheets before opening a browser.

The check compares all reported exact groups with the worksheet,
independent of which path the CLI listed first. It rejects missing and
extra groups, partial reports and multi-volume comparisons. Each
`exact_check` gives CPU seconds and bytes read by the exact command.
Those reads can come from the OS cache. Record this preparation cost
separately and keep the cache conditions the same for both reviews.

## Rehearse on two prepared folders

Use this headless check to verify playback, matching and resource
measurements before inviting a reviewer. It takes two separate folders
with 2–20 playable recordings each. In each folder include at least one
exact copy and enough redundant bytes to meet the goal. Use different
recordings in the two folders. Match the stream formats, durations,
eligible copies per group and counts of distinct clips. The [browser setup](testing.md#local-browser-review)
is the same as for the timed player.

```sh
python -m tools.rehearse_review "$set_a" "$set_b" \
  --goal-bytes 18000000 --max-byte-difference 180000 \
  --max-duration-difference-ms 100 --first manual --evidence auto
```

Set the target and both tolerances before testing. The example permits
a 180,000-byte difference in eligible totals and a 100 ms duration
gap. Use `--usb-reads` only for folders on verified USB devices.
For the reverse assignment swap the two folders. Change `--first` to
`assisted` to change the playback order. Use `--evidence all` to
include deeper analysis even when exact copies cover the goal.

The script plays every clip in the displayed order. Within an exact
group it keeps the first relative path in lexical order. It protects
and marks a short test interval in every clip outside those groups.
These choices live only in memory. No worksheet or cleanup plan is
saved. The report identifies the run as `scripted`. Use
`scripted_seconds` for elapsed time. Suggestions stay unrated.
Zero scripted mistakes or rescues cannot establish creator accuracy.
Time to a human decision and paired savings stay null.

### Compare both assignments and orders

Use the same prepared folders to measure the cost of loading extra
evidence. Choose tolerances for your own recordings in advance.

```sh
python -m tools.rehearse_review "$set_a" "$set_b" \
  --goal-bytes 1500000 --max-byte-difference 4096 \
  --max-duration-difference-ms 0 --counterbalance
```

This runs eight pairs in fresh work folders. Each folder takes a turn
as the manual set, each method goes first, and assisted review uses
both `auto` and `all`. Omit `--first` and `--evidence`. Add `--usb-reads`
for the [USB procedure](../results/walkthrough.md#whole-disk-reads). Changed
source rosters or inconsistent duplicate credit stop the run.

Compare playback medians in `summary`. Preparation is reported separately
in `preflight`. The rates divide the totals over repeated passes.
Count each set only once in `reviewed_logical_bytes_by_set` when estimating
duplicate space. Unavailable read counters produce null totals. See the
[measured example](../results/walkthrough.md#eight-pairs-on-usb).

## Simulated editorial choices

On 22 December 2026 we used local copies of the two matched
[camera preview sets](../results/walkthrough.md#camera-previews-on-a-physical-usb-drive).
Each set had four 720p H.264/AAC previews, with one exact pair and two
other recordings. An independent Astra organizer received the exact
groups and chose one highlight per unpaired recording for a trip reel.
The organizer saw nine evenly spaced visual samples per clip in
row-major order without seeing the reviewer answers.
Each reference was a two-second range centered on the nominal sample
time the organizer chose.

Four fresh Sol reviewers each saw one set in one condition. Each had
four contact sheets, file sizes, clip durations and the same brief.
They kept the lower-numbered duplicate and picked the best four seconds
around one sample in each unpaired recording. Manual reviewers saw the
sheets in sequence. Assisted reviewers first saw the actual exact-copy
suggestion and its comparison target. The choices used still pictures
without audio or human scrubbing.

| Set | Review | Agent wall time, s | Reference moments fully covered | Logical byte credit |
| --- | --- | ---: | ---: | ---: |
| A | Manual | 8.2432 | 2/2 | 20,744,806 |
| A | Assisted | 10.6392 | 1/2 | 20,744,806 |
| B | Manual | 9.3662 | 1/2 | 20,635,462 |
| B | Assisted | 9.5589 | 1/2 | 20,635,462 |

All four reviewers identified the exact pair and kept the preferred
copy. Both assisted suggestions were rated useful, with zero wrong
suggestions. No rescues or rejections of distinct recordings occurred.
All three partial marks overlapped their reference ranges. Partial
coverage records a difference in mark placement. Both sets met the
18,000,000-byte goal. The two redundant copies total 41,380,268 logical
bytes when counted once each. The simulation reclaimed no disk space.

Agent wall time runs from the first marker to the saved answer. It
includes agent tool latency and excludes contact-sheet preparation,
queue construction and browser replay. The [Chrome replay](../results/walkthrough.md#browser-replay-of-agent-decisions)
applied these choices in temporary catalogs without cleanup authority. Each cell
has one reviewer, and the organizer and reviewers used related models.
These results do not replace creator review, ratings and timing.

## Use the timed player

For [#31](https://github.com/kurok/pyvidsort/issues/31), an organizer
can run both passes using the [browser test environment](testing.md#local-browser-review).
Have an independent organizer [label the sets](#label-both-sets-in-the-browser)
or [prepare the worksheet manually](#before-either-review).
Use distinct volume names and two separate folders of 2–20 playable
clips each. Include the complete relative paths, exact byte lengths
and preferred originals. Choose browser-compatible video and audio
such as H.264/AAC in MP4. Avoid names that give away the answers.
Leave independent labels and study results outside the source folders.

Try the generated rehearsal first. Then run the second command only for
the actual reviewer. Set `manual_folder` and `assisted_folder` to the
corresponding test roots and `trial` to your private worksheet directory.

```sh
python -m tools.observe_review --check
python -m tools.observe_review "$trial/labels.json" "$manual_folder" "$assisted_folder" --seconds 600
```

The player creates fresh light scans, checks both workloads and refuses
mismatches before showing any clips. It chooses the first method at
random. For a second matched pair, pass `--first manual` or
`--first assisted` to reverse the order. The limit applies separately
to each pass. Add `--usb-reads` only if both roots are on verified USB
storage with working whole-disk counters. Keep the temporary directory
on the computer. A failed counter stops the trial.

Add `--evidence all` to study visual version and technical picture
suggestions on material outside the exact-copy groups, even when the exact
copies already cover the storage goal. Include distinct recordings in the
matched sets so the assisted queue has material to analyze. The default
`--evidence auto` stops queue analysis at exact copies when they cover the
goal. The assisted timer includes any extra analysis. The manual pass
always uses the blind playlist.

Use `preflight_totals.elapsed_seconds` and
`preflight_totals.cpu_seconds` for the shared preparation cost. They
include both light scans, comparison and checks of the matched workload.
CPU time includes child processes that finished during preparation.
The `comparison_preflight` metrics cover only the comparison within
that interval. Adding them again would double count it.

The top-level `preflight_usb` field covers the two light scans and the
shared comparison before timing. With `--usb-reads`, `disks` counts the
physical USB disks and `usb_read_bytes` sums their whole-disk deltas.
Two folders or partitions on the same disk contribute one delta.
Each pass reports its own `resources.usb_read_bytes`. Preparation can
warm the OS cache, so a measured zero during review can follow a large
preflight read. Keep preparation separate from the difference between
passes. Without counters, `preflight_usb` and both read deltas are null.
Each pass's `device_reads` reports the two counter samples that bracket
its timer. The sample count and observer elapsed and CPU seconds exclude
the initial device probe and both preflight samples.

Add [`--sample-memory`](../results/test-history.md#sample-memory-for-each-stage)
to measure resident memory separately for the two passes, including the
browser and decoder processes visible to the observer. The assisted pass
includes queue construction. The optional debrief shows the sampled peak
or reports it as unavailable. The earlier `process_high_water_bytes` can
include peaks from a previous pass. Keep the two measurements separate.

For each pass, `first_preview_seconds` measures the time to the first
main-player video frame submitted to the browser compositor. This includes
building the assisted queue. The clock adds the observer's setup time
through queue creation to the browser's elapsed time since player setup.
It excludes the handoff between those clocks. A pinned reference,
metadata event or extracted JPEG cannot satisfy this check. The field
stays null when frame callbacks are unavailable or no valid frame was
observed before the pass ended.

1. Start the review when ready. The manual list follows filename order.
   The assisted list includes the cost of generating the storage queue.
   Read the reason, inspect both recordings and listen to the audio.
   A visual version suggestion opens both clips at the first pair of
   matching sample times. These times can differ. Scrub before and after
   the match to check for unique material, especially near the ends.
   **Pin for comparison** keeps a reference beside the next clip.
2. Mark Keep, Protect, Later or Reject. Use **Mark In** and **Mark Out**
   to retain a range. A complete range also keeps the clip. **Undo mark**
   cancels an unfinished In point first, then removes the last complete
   range on a subsequent click. Switching clips preserves each
   **Pending In mark**. Complete or undo all pending marks before
   claiming the goal. **Stop short** and the time limit remain available.
   Revising a rejection to a final
   Keep or Protect counts as one rescue.
3. In assisted review, rate each suggestion you inspect as Useful or
   Wrong. Leave uninspected suggestions Unrated. These are reviewer
   observations. Compare them with the independent labels separately.
4. The rejected total is provisional. Choose **Finish at goal** when
   you believe you have enough confirmed copies, or **Stop short**.
   Repeat on the second set. Keep the terminal output private.

The report records the selected `evidence` mode. Each pass reports
`suggestions_by_kind` for `exact`, `version` and `technical` with counts of
available, rated and wrong suggestions. `analysis_warnings` counts queue
warnings, including notices that analysis was unavailable. Warning text
and clip identifiers stay out of the report.

`exact_label_conflicts` counts exact suggestions that propose a clip the
organizer wants kept. That is a preferred keeper, a protected clip or a clip
with a marked moment. The reviewer cannot see these labels and may rate such
a suggestion Useful. The rating stays in `suggestions_by_kind`. Read both
numbers together.

Credit applies only to verified exact copies whose independently
labeled original is kept or protected. A timeout, early stop, missing keeper, shortfall or uncredited
rejection withholds the time and resource differences. The report also
counts missed intervals and risky rejections. A loaded clip does not
prove the reviewer watched the full recording. The tool discards
individual decisions and temporary catalogs when it exits. No cleanup
operation is available. Use the [separate lookup](#try-an-offline-lookup-by-itself)
to test retrieval, or the export workflow below for a study requiring
private per-clip records.

Compare `labeled_unique_moments` across both sets. This counts intervals
on recordings outside every labeled exact-copy group. A difference
means the two reviews involved different workloads. The scorer withholds
paired time and cost differences even if the total number of moments
agrees. `unique_moments_without_full_mark` counts intervals without one
covering mark, even if several marks cover the whole interval together.
`unique_moments_in_rejected_clips` counts those on rejected recordings.
Both are `null` if there were no such intervals to test.
A distinct recording can still show content seen elsewhere.

### Check coverage of important moments

For each pass, read `moment_coverage` for all labeled intervals and
`unique_moment_coverage` for the subset on clips outside exact-copy groups.
A breakdown is `null` when there are no labels in that set. Each labeled
interval counts once, using only marks on the same clip.

For a labeled moment from 10 to 15 seconds, the results look like this.

| Report field | Example marks in seconds | What the marks cover |
| --- | --- | --- |
| `single_mark` | 9–16 | One mark covers the entire moment. |
| `combined_marks` | 9–12 and 12–16 | Together the marks cover the moment without a gap. |
| `partial` | 9–12 and 13–16 | One second remains uncovered. |
| `no_overlap` | 8–10 and 15–17 | Touching either endpoint alone covers none of the moment. |

The last three rows still count toward `moments_without_full_mark`.
The same rule applies to the unique subset. A kept clip can have no
mark. Check `moments_in_rejected_clips` separately to see how many
moments were on rejected clips. The breakdown cannot establish whether
the reviewer saw the footage or meant to keep it.

### Check what a rescued clip contains

A rescue means a reviewer chose **Reject** and finished with **Keep**
or **Protected** on that clip. A rescued clip can contain several
moments the organizer labeled, even if the reviewer marked none of them.

For example, suppose a reviewer rescues one clip outside every exact
copy group. The organizer labeled two moments on it. One mark covers
the first moment and no mark touches the second. The report counts one
rescue and two labeled moments in rescued clips. Both coverage tables
show one `single_mark` and one `no_overlap` for this example.

| Scope | Count | Coverage by marks |
| --- | --- | --- |
| All labeled moments on rescued clips | `moments_in_rescued_clips` | `rescued_moment_coverage` |
| Only those outside exact groups | `unique_moments_in_rescued_clips` | `rescued_unique_moment_coverage` |

The second row is part of the first. Never add the two rows. Each uses
the [same four coverage categories](#check-coverage-of-important-moments).
When the organizer labeled no moments in a scope, both fields are
`null`. Zero means there were labels in that scope but none on rescued
clips. Older reports may lack these fields.

Use the [debrief](#ask-the-reviewer-about-cost) to ask what prompted
a change of mind. The counts alone cannot show whether a reviewer
noticed an unmarked moment. They add no credit toward the storage goal.

### Explain a rejection without credit

A reviewer might reject both copies of a recording and expect the
trial to count one. In a labeled pair, rejecting the preferred
original breaks the keeper requirement. Even if neither clip has
an explicit hold, both rejections receive zero credit.

Each scored pass includes `uncredited_reasons`. Start with the first
applicable row for each rejection that earned no credit.

| Reason | What to check |
| --- | --- |
| `protected` | The organizer protected this clip, labeled a moment on it or chose it as a preferred original. |
| `outside_exact_group` | The remaining clip belongs to no labeled exact group. Similar appearance alone earns no credit. |
| `keeper_not_retained` | The copy qualified, but its preferred original lacked a final keep or protect decision. |

In the pair above, the original counts under `protected` and the other
copy under `keeper_not_retained`. The three counts add up to
`uncredited_rejections`. The existing `protected_rejections` is already
included. Any uncredited rejection prevents a time to goal, even when
the reviewed bytes cover the target.

Use `--debrief` to discuss the reasons after both passes. Older reports
may have only the totals. Keep the original labels and decisions intact.
These counts explain the score and grant no permission to remove files.

### Ask the reviewer about cost

For a human comparison, add `--debrief` when you start the timed player.

```sh
python -m tools.observe_review "$trial/labels.json" "$manual_folder" "$assisted_folder" --debrief
```

After both passes, return to the terminal. Compare the reviewed bytes with
the goal, the elapsed time, CPU seconds, catalog bytes and USB reads for
each pass. An incomplete goal has no time to goal. A local run leaves USB
reads unmeasured. A measured zero means the counter did not advance.
The reviewed bytes are potential savings. The trial frees no space.

Read the outcome of each pass before answering. A reviewer who reaches
the byte target can still have an incomplete goal. For example, rejecting
a protected clip disqualifies the pass even if other eligible copies cover
the target. The protected count is part of the uncredited count. A timeout
or an early stop also prevents a time comparison.

Use the summary to weigh the trade-offs.

- A rescue means the reviewer rejected a clip and finally kept or protected
  it. Wrong suggestions count only the ones the reviewer rated.
- For [moments outside exact groups](#check-coverage-of-important-moments),
  distinguish partial marks from no overlap. Without labels there is no
  coverage result. A gap in the marks does not prove the reviewer missed
  the shot. A rejected clip can also appear in the no-overlap count.
- Compare the [time and cost differences](#record-the-cost-of-each-review)
  only when the scorer can compare both passes. A faster review may use
  more CPU. Without two measured USB counters the read difference is
  unknown even when the time comparison is valid.

Use the numbered choices to say whether the assistance was worth the cost,
what surprised you and which method you would start with next time.
Press Enter to skip a question. Only answered choices appear under
`creator_feedback` as `worth_cost`, `surprise` and `recommended_default`.
Skipping every question leaves the original report unchanged. The answers
cannot change a score, a default or a cleanup decision.

Keep stdin and stderr connected to an interactive terminal. You can
save the answers with [`--report "$trial/review.json"`](#save-a-private-trial-report).
Scripted `--check` runs refuse `--debrief`.

## Run the two methods

Use identical [light scans](../guide/scanning.md#scan-a-usb-drive) and the same
timer boundaries. For each set start the timer before opening the player
or generating the review queue. Include time to inspect sound, compare
versions and record decisions. Use a stopwatch. Stop on the first claimed
target or at the agreed time limit. Freeze the corresponding export
immediately. If a review stops early, retain the measured time and report
the shortfall. Never clean up media during this trial.

- For the manual set, scrub the recordings in a player without queue
  suggestions. Record choices with [clip decisions](../guide/library.md#terminal-review)
  and [range marks](../guide/library.md#metadata-and-selects).
- For the assisted set, use the [storage queue](../guide/library.md#rank-a-storage-review)
  and browser or terminal comparison tools. Record the same types of
  decisions. Count inspected suggestions once. Count wrong suggestions
  against the labels, including cases where different action on the
  same background appeared to match. A rescue means the reviewer
  reconsidered a rejection and finally chose Keep or Protect.
- After each export, test retrieval separately. Give the reviewer a
  description of the desired moment. With the volume safely offline,
  measure time to a selected clip or the time limit. Record which
  aids helped. Reconnect and record the timestamp actually replayed.
  Exclude this search from the review timer.

From the private directory, export each volume at its stopping point.

```sh
pyvidsort decisions export --volume SetA --format json --output "$trial/manual.json"
pyvidsort decisions export --volume SetB --format json --output "$trial/assisted.json"
```

Use a separate `observations.json`. The values below demonstrate the fields
only. Replace all times and answers with actual observations. Record the
first method, elapsed seconds, rescued worksheet IDs and inspected and
wrong suggestion counts. Manual scrubbing must use zero suggestions.
Record `end` as `claimed`, `stopped` or `timeout` for each pass.
An early stop or timeout retains the raw observations but cannot earn
time or resource savings. Older logs without this field assume a claim.
The scorer still checks byte credit and survivor decisions.
Omit `lookup` when untested. For a failed search use `null` for both
`selected` and `replayed_at`. For a failed replay use `null` for the
timestamp. Allowed aids are `keyword`, `filter`, `thumbnail`, `notes`
and `other`.

```json
{
  "schema": 1,
  "first": "assisted",
  "manual": {
    "end": "claimed",
    "elapsed_seconds": 110,
    "rescued": [],
    "suggestions": 0,
    "wrong": 0,
    "lookup": {"selected": null, "replayed_at": null, "offline_seconds": 60, "helped": []}
  },
  "assisted": {
    "end": "claimed",
    "elapsed_seconds": 95,
    "rescued": ["f"],
    "suggestions": 3,
    "wrong": 1,
    "lookup": {"selected": "f", "replayed_at": 6.3, "offline_seconds": 12, "helped": ["keyword"]}
  }
}
```

## Record the cost of each review

For [#2](https://github.com/kurok/pyvidsort/issues/2), add an optional
`resources` object inside each method in `observations.json`. The example
numbers illustrate the fields.

```json
{
  "cpu_seconds": 19.4,
  "catalog_bytes": 425984,
  "usb_read_bytes": null
}
```

Use the same timer boundaries and process scope on both passes. Record
user and system CPU seconds including completed child processes, the
final catalog size in bytes and a whole-disk USB read delta for that
review. Use `null` when the drive counter is unavailable. A measured
zero is valid. Keep exact preflight costs separate. Do not substitute
logical input bytes, cache hits or an internal disk counter for USB
traffic. A shared disk counter may include unrelated reads.

For each method, `usb_bytes_per_reviewed_byte` divides the observed read
delta by the logical bytes credited to eligible reviewed copies. No
credit or an unavailable counter leaves this ratio undefined. It does
not measure reclaimed space. When both resource observations are present
and the timing comparison is valid, `resource_change` gives **assisted
minus manual** for each cost. A negative change means lower cost with
assistance. If either USB measurement is unavailable, the USB difference
stays null. Unlike costs, `seconds_saved` uses manual minus assisted.

### Compare costs per reviewed GiB

Suppose an assisted review used 12 CPU seconds and identified 512 MiB of
eligible copies for removal. That works out to **24 CPU seconds per
reviewed GiB**. With a final catalog of 425,984 bytes the same pass
reports **851,968 catalog bytes per reviewed GiB**. The trial leaves
all files in place.

The scorer adds two fields to each pass with `resources`. You can
also read them in the [debrief](#ask-the-reviewer-about-cost).

| Field | Calculation |
| --- | --- |
| `cpu_seconds_per_reviewed_gib` | CPU seconds divided by credited GiB |
| `catalog_bytes_per_reviewed_gib` | Final catalog bytes divided by credited GiB |

One GiB is 1,073,741,824 bytes. Use `reviewed_logical_bytes` for
the denominator after converting it to GiB. Only rejected eligible
exact copies with a preferred survivor marked Keep or Protect count.
Both rates are `null` without credit. A rate too large to represent
also returns `null`. The debrief omits unavailable rates. Missing
fields in older reports mean the rates are unknown.

Read the raw totals and goal status alongside the rates. In a timed
trial each catalog starts with both sets. Its final size includes
that shared starting cost. A tiny sample can produce a large ratio
even when the catalog barely grew. A partial review can earn credit
without reaching its goal. Neither rate predicts the cost of a larger
library or the amount of space a cleanup would free.

#### Scripted rate check

On 31 December 2026, `python -m tools.observe_review --check --first manual`
rehearsed both passes in Chrome with generated clips. Both catalogs
ended at 36,864 bytes. Recalculating from the credited bytes
below reproduced each reported rate.

| Scripted pass | Credited bytes | CPU seconds | CPU seconds per reviewed GiB |
| --- | ---: | ---: | ---: |
| Manual | 148,860 | 0.0243 | 175.278290 |
| Assisted | 145,739 | 0.0393 | 289.545377 |

USB counters were unavailable and no source stamps changed. These
small samples illustrate the effect of the denominator. No creator
rated the assistance or made a cleanup decision.

## Interpret the comparison

The [scripted camera comparison](../results/walkthrough.md#matched-playback-in-both-orders)
swaps the two sets and the starting order to check playback, byte credit
and repeatability. Keep its answer key away from a human reviewer. Use
fresh, unseen footage for a creator trial if anyone has learned the answers.
Count each rejected copy once, even if a rehearsal visits it repeatedly.

From the checkout with the virtual environment active, set `trial` to the
private report directory and run the following.

```sh
python -m tools.evaluate_review "$trial/labels.json" "$trial/observations.json" \
  "$trial/manual.json" "$trial/assisted.json" --sets "$trial/sets.json"
```

Use the same `sets.json` file you
checked before timing. This binds **every** exported clip ID to the
preparation, including unique shots, and checks that labeled and saved
ranges fit the recording. Keep preparation CPU and reads outside both
timers. The [rehearsal](../results/test-history.md#matching-the-two-media-sets)
illustrates the distinction between file reads and USB traffic.

For the older workflow, replace `--sets "$trial/sets.json"` with
`--exact "$trial/manual-exact.json" "$trial/assisted-exact.json"`.
Use the same reports as before review. The scorer checks each exact
member's clip ID against its decision export. A fresh comparison of a
replacement file can preserve its name and length while changing that ID.
Older exact reports without `member_ids` cannot support this check.
The four-file form without `--exact` accepts manually verified worksheets
and reports `exact_reports_checked: false`. Identify those results as
worksheet-only observations.

A rejected copy earns credit only in a labeled exact group whose preferred
survivor was marked Keep or Protect. Near matches, unlabeled files,
protected members and saved moments earn zero credit. Each copy counts
at most once. `seconds_saved` subtracts assisted time from manual time.
It is null for a workload mismatch, a shortfall or an uncredited rejection.
Negative time indicates slower assisted review. No free space is claimed.

`moments_in_rejected_clips` is a count of risky decisions.
`moments_without_full_mark` counts labeled ranges lacking one complete
covering mark, even when the clip was kept. A successful lookup requires
the target clip and a replay time inside the requested interval. Treat
self-reported times, suggestions and rescues as observations. Cross-check
against the private exports. Withhold comparisons for mismatched sets or
inconsistent stopwatch boundaries. Report human observations separately
from [automated trials](../results/walkthrough.md). Keep all inputs private.
