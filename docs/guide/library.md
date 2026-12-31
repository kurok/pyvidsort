# Organize footage and find it again

Use the library to tag and rate clips, save the good ranges, record what to keep,
and search all of it later, even when the drive is in a drawer. Everything you
write stays in the work directory on this computer. The video files do not
change.

Do not use it in these cases:

- You want to look at passages that pyvidsort ranked for you. Use the
  [browser review](browser-review.md).
- You want to remove files. A reject here moves nothing. Follow the
  [cleanup steps](cleanup.md).
- You need a backup. The library is a catalog, not a copy of your footage. To copy
  clips, use [verified keeper archives](batch-and-exchange.md#verified-keeper-archives).

| What you want to do | Section |
| --- | --- |
| Do everything from one browser page | [Drive workspace](#drive-workspace) |
| Search and tag in the browser | [Offline and browser search](#offline-and-browser-search) |
| Tag and search in the terminal | [Metadata and selects](#metadata-and-selects) |
| Decide clip by clip in the terminal | [Terminal review](#terminal-review) |
| Free a certain amount of space | [Rank a storage review](#rank-a-storage-review) |
| Compare two clips side by side | [Inspect two recordings](#inspect-two-recordings) |
| Open a clip after you reconnect the drive | [Reconnect a selected clip](#reconnect-a-selected-clip) |

## Before you start

Run a light scan first. It stores the durations that playback and ranges need.

```sh
pyvidsort scan /Volumes/SHOOT -r --volume SHOOT --profile light
```

`SHOOT` is the volume name. Use the same name each time. Commands that work on one
clip need its ID, which `pyvidsort find --volume SHOOT` prints. Replace `CLIP_ID`
in the examples with it.

## Drive workspace

The workspace is one browser page for scanning, searching, storage review and
cleanup previews. Try it first with a folder of disposable copies.

```sh
pyvidsort web --workspace --volume SHOOT --scan-folder /Volumes/SHOOT
```

Open the private link that the terminal prints in Chrome or Chromium.
See [browser coverage](getting-started.md#which-browser-to-use).
The terminal stays busy while the page
is open. Press Ctrl-C there to stop. **Workspace** at the top of each
view brings you back. **Refresh** checks the connection and the latest decisions.

1. **Scan drive** reads the folder from `--scan-folder` with all subfolders. After
   the first scan, the button is called **Rescan drive**. A scan starts only when you
   click it. **Light** collects durations and tracks. **Inventory only** is faster, and
   enough for exact copies. **Deep** adds media checks. To exclude folders, or to scan
   without subfolders, use the [scan command](scanning.md) instead. If the list has clips
   in subfolders, a scan without subfolders needs `--no-recursive`. The message also says
   how many clips [left the list](scanning.md#scan-again). Scan again after you move files.
2. **Open library** opens the [search and tag view](#offline-and-browser-search).
3. **Review storage** looks for files that can free space.
   [Rank a storage review](#rank-a-storage-review) explains the evidence. Enter a
   whole number in MiB, GiB or TiB, start with **Exact copies** and choose **Build
   queue**. Only verified copies count toward the goal. The queue covers the whole
   volume, shows up to 500 candidates and analyzes for up to 120 seconds unless you
   start with other limits, such as `--max-seconds`, `--max-bytes` or `--duty`.
4. **Analyze segments** builds the [ranked review](browser-review.md) and opens it.
   This needs FFmpeg and the audio extra. If one is missing, the button is off and the page
   says how to install it. If the message gives a new `PATH`, stop `pyvidsort web`, run the command
   and start `pyvidsort web` again in the same terminal. The library and the storage review still open. If a part fails, return to the workspace, read the
   message and choose **Retry analysis**.
5. **Preview cleanup** shows what your rejects and marks would do, and the recovery
   history. It moves nothing. In a session with
   [`--allow-cleanup`](#enable-only-the-operations-you-need), the button is called
   **Open cleanup**. The page counts rejected clips, clips with cuts and files in
   quarantine. Choose **Review batch and whole-clip rejects** to see
   [the rejected clips](cleanup.md#review-a-batch-in-the-browser).

One clip can count in more than one place, for example under **Held** and
**Keep**. If you already have a catalog, leave out `--scan-folder`. Scanning is
then off.

If a number says **Unknown**, pyvidsort cannot read something that it saved. The cleanup
page gives the reason. If the page names a clip with a damaged entry, scan the drive again
to [repair the entry](troubleshooting.md#scanning). A scan does not repair saved marks or
[damaged labels](troubleshooting.md#decisions-and-tags).

### Enable only the operations you need

Two options add actions to the workspace. You can use one or both.

```sh
pyvidsort web --workspace --volume SHOOT --archive-dest /Volumes/ARCHIVE/Keepers
pyvidsort web --workspace --volume SHOOT --allow-cleanup
```

- `--archive-dest` adds [verified keeper copies](batch-and-exchange.md#verified-keeper-archives)
  to the library. The folder must exist.
- `--allow-cleanup` lets you apply a plan after a typed confirmation. Read the
  [cleanup steps](cleanup.md) first. Cleanup is experimental and frees no space
  until a [separate purge](cleanup.md#separate-permanent-removal), which the
  workspace cannot do.

## Offline and browser search

```sh
pyvidsort web --volume SHOOT --library
```

Open the link in Chrome or Chromium, as for the [drive workspace](#drive-workspace).

Search by name, keyword or note, filter by rating and favorites, and sort by
size, duration, date, rating, path or undecided first. **More filters** adds
excluded keywords, camera, project, dates, dimensions, duration, decisions and
**Offline only**. **All drives** includes other drives in your catalog.
Use [Saved frame](#find-clips-with-or-without-a-saved-frame) to narrow
the list to clips with a picture or to clips that still need one.

- A search reads only the saved catalog. It opens no videos.
- Sorting covers all results, not only the current page. Clips without a date,
  duration or rating come last.
- A comma separates two keywords in both keyword filters. To find one saved keyword
  that contains a comma, put it in quotation marks: `"harbor, boat"`. Curly quotation
  marks work too. For a straight quotation mark inside it, type two:
  `"say ""hi"", loud"` finds the keyword `say "hi", loud`. Do the same for a keyword
  that starts with a straight quotation mark. If the keyword has curly ones inside, put
  straight ones around it and type the curly ones as they are.
- **Save search** stores the filters as a collection. A collection is a saved
  search, so its results change with your tags. The sort order is not stored.
  Use a new name each time. The terminal can
  [list, rename, replace and delete collections](#change-or-delete-a-saved-search).

To play or edit a clip, you need its drive online at the original path, a complete
scan, and a session for that drive. pyvidsort refuses a file that changed since the
scan.

### Browse keywords in search results

If you remember the scene but not the words you used, turn on
**Show keyword counts** and click **Find**. Start with a broad search
such as a project or a drive. The library shows up to 20 of the most
common saved keywords and how many clips use each one.

Click a keyword to add it to the keyword field. The library quotes
it for you, including imported words with commas. Check the field,
choose **All** or **Any**, then click **Find**. Choosing a word by
itself leaves your current results and checked clips in place.

```sh
pyvidsort find --include-offline --keyword-counts --limit 10
pyvidsort find --offline-only --same-range --tag water --keyword-counts --json
```

- Counts cover all matching clips, including later pages and clips
  beyond `--limit`. A word on the clip and three ranges counts once.
- In [same-range search](#find-a-shot-within-one-saved-range), only
  keywords on matching ranges count. If `water` and `trail` describe
  different shots, the second example leaves `trail` out of the count
  for that clip.
- Names, notes, pending suggestions and damaged records contribute
  no words. The counts describe saved tags, so a missing word tells
  you nothing about whether the scene is in the footage.
- JSON includes `keyword_counts.total` for the number of distinct
  words. Each entry in `keyword_counts.items` has `keyword` and `clips`.
  The words can reveal private details. `--redact` omits this summary.

### Find a less common keyword

Suppose you remember typing “falls” but cannot see the tag in
the first 20 words. Turn on **Show keyword counts**, enter `falls`
in **Keyword contains** and click **Find**. A saved word such as
`Waterfalls` can now appear even if only one clip uses it. Click
the word to add it to the keyword field, then click **Find** again
to narrow the clips.

```sh
pyvidsort find --include-offline --keyword-counts-containing falls --limit 10
```

The fragment narrows the list of words. Your clip filters still
control which recordings appear. The library compares literal text
without regard to case. In a same-range search only the matching
shots contribute words. Clear the fragment and run **Find** again
to return to the most common keywords.

In JSON, `keyword_counts.total` counts distinct matching words before
the 20-word limit. A zero means no saved keyword matched the fragment.
Saved searches omit the fragment and `--redact` hides the summary.

### Find clips without keywords

To finish tagging before disconnecting a drive, choose **More filters**
→ **Saved keywords** → **Without keywords** and click **Find**.
Combine this with **Favorites** to start with your best takes.
After adding a keyword, repeat the search to check what remains.
Use **With keywords** to see which clips you can already find by tag.

```sh
pyvidsort find --volume SHOOT --favorite --keyword-status missing
pyvidsort find --include-offline --keyword-status present
```

A keyword on the clip or any of its saved ranges counts. A note,
range name or pending model suggestion alone leaves the clip under
**Without keywords**. Neither filter includes a clip whose catalog
entry or saved labels are damaged. Return to **Any** to see the
unfiltered list and check warnings.

These filters work offline and apply before the page size or `--limit`.
You can narrow a saved collection, but you must clear **Saved keywords**
before saving a new search. Omit `--keyword-status` with `--save-as`.

### Find a shot within one saved range

Suppose a clip shows the sun at 1–2 seconds and the sea at 4–6 seconds.
A normal search for both keywords finds the clip. To find shots you
tagged with both words together, choose **More filters** →
**Match within one saved range**. Enter `sun, sea` under keywords,
leave **All** selected and click **Find**. Those two separate ranges
no longer qualify.

The same search works from the terminal, including on offline drives.

```sh
pyvidsort find --include-offline --same-range --tag sun --tag sea
```

- **Any** (`--any-tag`) accepts either keyword within the range.
  Search text (`--search`) must also occur in that range's name, notes
  or keywords. A filename or whole-clip keyword alone cannot match.
- Leave both fields empty to find clips with at least one saved range.
  Excluded keywords still rule out the entire clip, even when they
  occur in another range. Camera, project and rating still filter clips.
- Each clip appears once. **Match** in the browser and `seek` in the
  terminal point to the earliest qualifying range. You can still
  [choose another start after reconnect](#reconnect-a-selected-clip).
- This filter works with saved collections and saved frames. Clear it
  before saving a search. It applies only to the current query.

### Find shots without keywords

Suppose you tagged a recording `coast` and its first shot `waves`.
The second shot has a name and a note, but no keywords of its own.
[Without keywords](#find-clips-without-keywords) under **Saved keywords**
would hide the whole recording. To find just the second shot, leave
**Saved keywords** at **Any**.

1. Open **More filters** and check **Match within one saved range**.
2. Set **Range keywords** to **Without keywords**. Clear the positive
   keyword field and click **Find**.
3. Look for **Match** beside each untagged shot. Offline, you can
   [choose where to start after reconnect](#choose-a-later-matching-shot).
   Once online, [edit the shot’s labels](#edit-the-labels-on-one-shot)
   and run the search again to check what remains.

```sh
pyvidsort find --include-offline --same-range --range-keyword-status missing
pyvidsort find --volume SHOOT --same-range --range-keyword-status present --json
```

Choose **With keywords** for shots with at least one saved keyword.
A clip can appear in both searches when different shots qualify.
Clips with no saved ranges appear in neither. **Any** removes this
condition. All other range filters still apply to the same shot.
A required keyword and **Without keywords** cannot match together.
Excluded keywords still apply to the entire clip.

The filter is temporary. You can narrow an existing collection or
[export just the matching ranges](#export-just-the-matching-shots).
No new media scan is needed.

### Find shots by duration

You need three seconds of water for an edit. A ten-minute clip may
contain a one-second splash and a four-second wave, both tagged `water`.

1. Open **More filters** and check **Match within one saved range**.
2. Enter `water` under keywords. Set **Min saved-shot length (s)**
   to `3` and click **Find**. Only the wave gets a **Match** label.
3. Use **Max saved-shot length (s)** to exclude longer takes. Either
   limit can stand alone. Use **Min clip seconds** and **Max clip
   seconds** to limit the length of the entire recording.

The search works offline. The following command finds shots between
three and five seconds long, including both limits.

```sh
pyvidsort find --include-offline --same-range --tag water --min-range-seconds 3 --max-range-seconds 5
```

You can use fractions of a second. Leave the keyword and text fields
empty to search by range length alone. Each qualifying shot must
satisfy every active range filter. [Export matching ranges](#export-just-the-matching-shots)
uses those same matches. You can still choose another saved start
when reconnecting without changing which shots qualify for export.
Length filters are temporary and cannot be saved in a collection.

### Choose a later matching shot

If you tagged two waves at 1–2 and 4–5 seconds with `water`,
enable **Match within one saved range** and search for `water`.
The result counts both matches and lists the clip once. In the
selected clip, look for **Match** beside each qualifying range.

- Online, click the range at 4–5 seconds to play the second wave.
- Offline, choose the 4-second match under **Start after reconnect**.
  Connect the drive and [reconnect the clip](#reconnect-a-selected-clip).
  The player opens paused. Other saved starts remain available too.

To see the same hits in a script, run the following command.

```sh
pyvidsort find --include-offline --same-range --tag water --json
```

Each result includes `matching_ranges`, a list of zero-based indexes
into its `data.ranges`. If you saved the second wave first, the list
is `[1, 0]`. Playback order follows start time, then saved order for
ties. `seek` stays at 1 second. Use the indexes with the result that
supplied them, since edits can change the list.

### Show only matching shots

A long clip might have dozens of saved shots and only two that
match `water`. To step through just those shots, open **More filters**,
enable **Match within one saved range**, enter `water` as a keyword
and click **Find**. Select the clip and turn on **Show matching shots
only**. The buttons now follow the start times, even if you saved
the later shot first.

- **Offline**, click a matching shot to set **Start after reconnect**.
  The first hit uses **Search position**. If it is the only start,
  it is already the default. Connect the drive and click **Reconnect
  selected clip**. The player opens paused. Choosing a start uses
  the catalog alone. The buttons follow the same [availability
  rules](#reconnect-a-selected-clip) as the reconnect menu.
- **Online**, click a shot to play from its start. Turn on
  [Pause at range end](#pause-after-a-saved-shot) if you want
  playback to stop after that shot.

The view stays on as you move between clips with matches. It resets
when there are no matches or you return to ordinary search. To see
every shot again, clear **Show matching shots only**. The search
results and checked clips stay the same. [Export matching ranges](#export-just-the-matching-shots)
still uses the submitted search. **Export saved ranges** still includes
every saved range on the selected clips.

### Export just the matching shots

Suppose a clip has two ranges tagged `water` and another tagged
`trail`. To send only the water shots to an editor, choose **Match
within one saved range**, enter `water` under keywords and click
**Find**. Review the ranges marked **Match**.

Open a result or check the clips you want on the current page.
Choose **Export matching ranges** to download a CSV with the two
water shots. **Export saved ranges** still includes all three.
If the drive is offline, [reconnect](#reconnect-a-selected-clip)
before exporting.

The export uses the displayed results. If you change the filters,
click **Find** again before choosing clips. A later edit can invalidate
a selection. Refresh the search if that happens. See the [terminal
examples](batch-and-exchange.md#export-only-matching-ranges) for
JSON and extra time around each shot.

### Play a clip and save a range

1. Choose a clip. If the player cannot show its format, choose **Inspect
   clip**, then **Compatible**. You can also select another audio track there.
2. Return to the main player. Press I at the start and O at the end of the good
   part.
3. Add a name and keywords, choose **Preview changes**, then **Save changes**.
   **Undo last edit** takes back the last change in this session.

A mark at the end of playback uses the exact end of the clip. If the player runs
longer than the catalog says, the mark moves to the recorded end and the page
tells you. It also explains a range that is empty, reversed or too long.

To edit several clips at once, check their rows. **Select page** checks up to 100
clips on the current drive. Look at the selected size before you save. A new search
clears the selection. **Merge keyword spellings** replaces one spelling with
another in the clip and its ranges. If a later edit changed one of these clips,
**Undo last edit** refuses and says what to do first. An edit that changes nothing opens no
preview and saves nothing, so the last edit can still be undone.

A keyword can have up to 100 characters. If one is longer, the page names the limit
and keeps your text. A comma separates two keywords in the **Keywords** field, for one
clip and for several. This field reads quotation marks like the filters, but a new
keyword cannot contain a comma, so `"harbor, boat"` is refused.

Three fields take a single keyword: the old spelling, the new spelling and the question
of **Rename**. There, quotation marks are a part of the keyword, and a new keyword with
a comma is refused. A saved or imported keyword that contains a comma stays as it is.
You can enter it as the old spelling, without quotation marks around it, to replace it.

### Edit the labels on one shot

Suppose a clip has two ranges tagged `water` and only the second
shows a waterfall. Give that shot its own keyword so you can find
it later, even with the drive disconnected.

1. Connect the drive, open the clip and clear any checked rows.
   Save any other edits you want to keep first.
2. Choose **Edit range labels**. Select the shot by its start and end
   times. Check the existing labels before typing.
3. Change the name, keywords or notes. Enter one keyword per line.
   To keep `water` and add `waterfall`, leave the first line in place
   and type `waterfall` on the next line.
4. Choose **Preview range labels**. Check the clip path, times and
   label changes.
   Choose **Save changes** or **Cancel**. **Undo last edit** reverses
   the most recent save in this session.

A new keyword cannot contain a comma. An imported keyword with a
comma can stay on its own line. Changing the selected range reloads
its saved labels, so finish editing one shot at a time.

Clearing the labels leaves the shot in place. Its timing and cleanup
protection stay the same. Other shots, whole-clip keywords and model
suggestions stay as they were. A search can lose a result if you
remove the word that matched it. Run a [same-range search](#find-a-shot-within-one-saved-range)
for the new keyword to check your work.

### Pause after a saved shot

To check a short shot without playing the rest of a long recording,
open an online clip with saved ranges. Turn on **Pause at range end**
and click a range, for example **4–5 s · water**. The library plays
from 4 seconds and pauses at the end of that range. Press Play to
continue or click the range again to replay it.

The option starts off each time you load the page. It stays as you
set it when you switch clips. Turning it on does not start the player
or interrupt ordinary playback. If you [chose a shot offline](#choose-a-later-matching-shot),
reconnect first, then click its range button to play just that shot.
Choosing a different range replaces the stop. Seeking outside the
range, pausing manually or clearing the option cancels it.

Browser timing can let a little extra sound or video through before
the pause. Use this to review a shot. It does not trim the recording,
change the saved boundaries or make a cleanup decision.

### What a match shows

If your search matches a saved range, the result shows it before you open the
clip, for example **Match · 4–6 s · sea**. This also works offline.

A text match in a range name, note or keyword comes first. Next the library
prefers the range with the most requested keywords. With **Any**, one matching
keyword is enough and extra hits carry no weight. The earliest range wins a
tie. If no range matches a keyword search, the clip opens at the start.
Without a filter, a clip opens at its earliest saved range.

### Correct a saved keyword

Suppose you accepted `boat` yesterday and later realized the clip
shows a kayak. You can fix that word without undoing later edits.

1. Open the clip on its connected drive. Finish any edits you want
   to keep and clear checked clips.
2. Choose **Correct** beside the whole-clip keyword. Enter `kayak`
   and choose **Preview correction**. To drop the word instead,
   choose **Preview removal**.
3. Check the clip path and the keywords that will remain. Choose
   **Save changes** or **Cancel**. **Undo last edit** in the same
   session reverses the most recent save.

The change affects one clip. A saved range can still carry `boat`,
so the clip may still appear in a search for it. Use [same-range
search](#find-a-shot-within-one-saved-range) to check. For a change
across clips and ranges, use **Merge keyword spellings**.

A replacement can have up to 100 characters and no comma. An imported
keyword that already contains a comma can be removed or replaced.
If a reviewed suggestion supplied the word, its decision changes
with the correction. Pending suggestions stay as they are.

### Review suggested keywords

If you use [local keyword suggestions](local-tags.md#review-before-adding-keywords),
**Pending suggestions** shows the clips that wait for you. Check clips on the page
and choose a suggested word. You see how many checked clips share it. Inspect the
changes before you save. Search finds approved words only. Clear this filter before
you save a search.

## Reconnect a selected clip

1. While the drive is away, choose a clip from that drive. If you
   [saved a frame](#save-a-private-reference-frame) of it, **View saved frame** shows it.
2. Clear checked rows. If a saved range starts at a different time, you can
   choose it under **Start after reconnect**. For example, leave **Search
   position** selected to see the sea at 4 seconds, or choose **1–2 s · sun**
   to see the earlier shot. This uses only the catalog. The choice survives
   a failed reconnect and resets when you select a clip or refresh the results.
3. Connect the drive at its original path and choose
   **Reconnect selected clip**. The library repeats the last search without
   **Offline only** and finds the clip, even on another page. Filters that you
   changed but did not submit wait until you choose **Find**.
4. Check the paused picture before you play. If the drive, scan, file, metadata or
   range changed, the library stops. Search again, or restart the session after a
   new scan.

The button works for complete scans on the drive of this session. If a saved
collection contains **Offline only**, clear the collection and search again. The
collection itself never changes. If the drive has a new path, see
[Reconnect at a changed mount point](#reconnect-at-a-changed-mount-point).

## Save a private reference frame

A reference frame is one small picture of a clip that you can see without the
drive.

```sh
pyvidsort reference CLIP_ID --at 12.5 --cache-mib 32
pyvidsort find --include-offline --tag sunset --references
```

Without `--at`, it uses the start of the earliest saved range, or 0. In the library,
pause the player and choose **Save offline frame**. **View saved frame** works with
the drive unplugged. The button appears only for a clip with a saved frame. The second
command adds the picture paths to the result.

The frame belongs to the clip ID. If a later scan gives the clip
[a new ID](scanning.md#when-a-clip-gets-a-new-id), the labels move but the frame does
not. Connect the drive and save the frame again.

A frame can show private content. It stays in the work directory until you replace
or delete it. It proves nothing about the source file and allows no cleanup.

- `--cache-mib` is the size limit for frames and
  [temporary samples](local-tags.md#reuse-visual-samples) together. The default is
  128 MiB. Above it, the samples you used least recently are deleted. No scan,
  comparison or plan deletes a saved frame.
- If the saved frames alone fill the limit, a new frame is refused. The message names
  a `--cache-mib` that is high enough. In a library session, `--cache-mib 0` turns off
  saving frames.
- `pyvidsort catalog stats` shows how many frames you saved and their size. With `--json`
  these are `saved_frames` and `saved_frame_bytes`. `unused_frames` and
  `unused_frame_bytes` count the frames that [no listed clip uses](#delete-frames-that-no-clip-uses).
- `pyvidsort cache prune` is the only command that deletes saved frames. It keeps 128
  MiB, or the space you set with `--max-mib`. Samples go first, then the frames you
  viewed least recently. It says how many of each it deleted. `--max-mib 0` deletes
  all of them. Tags, ranges and times stay. You can save a deleted frame again only
  with the drive connected.
- The picture file also holds the volume name, the path, the file numbers, the size
  and the times of the clip. Remember this if you give the file to someone.
- An older pyvidsort still deletes saved frames above its own limit. Do not run it on
  the same work directory.
- Do not put your own files into the `previews` folder. The limit covers only
  regular files with reserved names: `reference-<id>.preview`,
  `<token>.partial.preview` and `sample-<checksum>.preview`. The ID and token have
  32 hexadecimal digits and the checksum has 64. Other names and links are ignored.
- If a preview changes while it is being pruned, the command stops. Look at the
  work directory before you try again.

### Find clips with or without a saved frame

Before you leave the drive behind, open **More filters**, choose
**Without saved frame** under **Saved frame**, then click **Find**.
For example, combine it with **Favorites** to see which favorites
still need a picture. Select a clip, pause at the shot you want and
choose **Save offline frame**. Click **Find** again to refresh the list.

With the drive away, choose **With saved frame** and **Offline only**.
Use **View saved frame** to check the picture or [compare two takes](#compare-two-saved-frames-offline).
You can run the same searches in a terminal.

```sh
pyvidsort find --volume SHOOT --favorite --saved-frame missing
pyvidsort find --volume SHOOT --offline-only --saved-frame present --tag coast
```

The filter checks the local cache entry for each matching clip before
applying the page size or `--limit`. The check opens no pictures or recordings.
A damaged picture can still appear in the list. Add `--references` to
include the paths of pictures that pass the cache read check.

You can narrow a saved collection this way. To enable **Save search**,
return the filter to **Any** and clear **Pending suggestions**. In the
terminal, omit `--saved-frame` when using `--save-as`. This filter is
temporary because the pictures can change independently of your labels.

### Preview on offline selection

If you want to compare several offline clips, turn on **Preview on
offline selection** below the results. The option appears when the
page includes an offline clip with a saved picture. Click a clip name
or choose its tile in [Browse saved frames](#browse-saved-frames-together).
Its saved picture opens beside any [pinned frame](#compare-two-saved-frames-offline).

The setting starts off each time you open the page. Turning it on
does not load a picture. Searching, paging and selecting an online clip
do not trigger this preview. If you click several offline clips quickly,
the library skips waiting pictures and shows the latest selection.
Clear the checkbox to return to **View saved frame** for future choices.

The library reads the private picture from the local cache. Viewing it
can affect which picture is pruned first. It never creates a replacement
if one is missing. [Reconnect the clip](#reconnect-a-selected-clip)
to check the actual shot and sound.

### Browse saved frames together

When several clips have similar names, look for the shot by sight.

1. Search in the library. Choose **With saved frame** to see only
   clips with a saved picture, or keep the rest of the results too.
2. Click **Browse saved frames**. The button appears when at least
   one result on this page has a saved picture. Use **Next group**
   and **Previous group** to browse up to nine at a time. To change
   result pages, close the pictures first.
3. Check the volume and path under each picture. If the search
   matched a saved range, the label shows that range. The picture
   may show a different moment in the same clip.
4. Choose a picture to select its clip. You can still choose a clip
   marked **Frame unavailable** if the picture disappeared or cannot
   be read. Use **Close** or Escape to return without choosing.

Browsing uses only pictures you already saved. It leaves checked clips
and a [pinned picture](#compare-two-saved-frames-offline) in place.
Opening a group counts as viewing its pictures for cache pruning.
Selecting an online clip can load the player. For an offline clip,
[reconnect](#reconnect-a-selected-clip) before playing it.

### Compare two saved frames offline

Use this when two takes have similar names or share the same keywords.
Before disconnecting the drive, [save a frame](#save-a-private-reference-frame)
from each take.

1. In the library, look for **Saved frame** in the results. Select a
   clip and choose **View saved frame**.
2. Choose **Pin saved frame**. The picture stays visible as you browse
   other clips or run another search.
3. Select another result and choose **View saved frame**. Compare the
   two pictures and check each drive name and clip path before
   [reconnecting the selected clip](#reconnect-a-selected-clip).
4. Choose **Replace pinned frame** to use the current picture as the
   new reference, or **Unpin frame** to clear the pin. Both saved frames
   remain available for another search.

Only one picture can be pinned. The pin is a private snapshot in this
tab. It can remain visible even if you replace or prune the saved frame.
Clear it before sharing your screen. Reloading the page also clears the
pin. There is no need to reconnect either drive to compare the pictures.

### Delete frames that no clip uses

If a clip changes, gets a new ID or leaves the list, you can no longer view its saved
frame. The file stays and still counts toward the limit. No scan or other media command
deletes it.

1. Look at these frames. This deletes nothing.

   ```sh
   pyvidsort cache prune --unused-frames
   ```

   You see the clip, the date, the size and the file of each frame.
2. Read the warning. **pyvidsort cannot always tell a deleted clip from a clip on another
   card.** See [clips that can still exist](#clips-that-can-still-exist).
3. If the list has a clip at this path, the preview shows the command for a new frame.
   Save it first if you want one. The drive must be connected.
4. Copy the last command of the preview:

   ```sh
   pyvidsort cache prune --unused-frames --apply --approved-revision REVISION
   ```

To delete only frames without a warning, add `--same-recording` to the first command.

It deletes exactly the frames that you saw. If a frame or a warning changed, if one more is unused or
if a clip came back, it deletes nothing and asks you to look again. It does not touch
recordings, labels, marks, plans or the frames of listed clips.

**You cannot undo this.** The files do not go to the Trash. A backup or a snapshot of the
work directory can still contain them.

- **A drive that is not connected** changes nothing. Its clips stay in the list, and so
  do their frames.
- **A frame from an earlier version of pyvidsort** does not say which clip it shows. It
  stays, unless the labels of the clip prove it. The clip can be on a drive that the list
  does not know, for example after you lost the catalog. `unnamed_frames` in `catalog
  stats` counts these frames. To remove them, you can only delete all saved pictures with
  `pyvidsort cache prune --max-mib 0`. This also deletes the frames of listed clips. While
  a clip is in the list and its drive is connected, you can save its frame again. The new
  frame names its clip.
- **In doubt a frame stays.** The command says why, and `unclear_frames` counts these
  files. If the last scan of the volume did not finish, a catalog entry is damaged or the
  catalog does not know the volume, scan the drive again. The frames of a
  [retired volume](cleanup.md#retire-a-volume) stay too. If its drive comes back, scan it under
  the same name. If the folder or the drive now
  has another number, the frames of missing and of changed clips stay too. A file that is
  not a picture from pyvidsort also stays.

#### Clips that can still exist

A frame has no warning in two cases only:

- The file that is now in the list at this path has the same file number, size and
  modification time as the file of the frame. pyvidsort does not compare the content here.
  A different recording with the same three values gets no warning.
- A scan [moved the labels](scanning.md#when-a-clip-gets-a-new-id) of the clip to the version
  that is now in the list. That scan compared the same three values, and the change time or
  a sample of the content.

For all other frames, the clip can be deleted, or it can come back with the same ID. Then
its frame works again. **Keep
the frame if one of these cases is possible:**

- **You use one volume name for several cards.** macOS can give two cards the same numbers.
  After you scan the second card, the clips of the first one look deleted or changed. Give
  each card its own volume name.
- **You scanned the same drive at another path,** for example `/Volumes/SHOOT-1`. Each clip
  gets a new ID, so all its frames are listed. Files with the same three values get no
  warning. A scan at the old path brings back the old IDs, and the old frames work again.
- **A scan left the clip out,** for example with a wrong `--exclude` or with
  `--no-recursive`. Repeat the correct scan first.

## Metadata and selects

A **select** is a saved range of a clip with its own name and keywords.

```sh
pyvidsort tag add CLIP_ID --project Travel --camera Osmo --rating 5 --tag wide
pyvidsort tag add CLIP_ID --in 12.4 --out 22.7 --name Coast --tag sunset --notes "clean horizon"
```

The first command describes the whole clip. The second saves a range from 12.4 to
22.7 seconds. Ranges can overlap. Your rating has no effect on technical scores.

Search and save the search as a collection:

```sh
pyvidsort find --tag sunset --tag wide --rating-min 4 --include-offline --save-as coast
pyvidsort find --collection coast
```

`find` requires all keywords. Use `--any-tag` if one is enough, and `--exclude-tag`
to leave some out. Other filters are dates (`--since`, `--until`), duration,
minimum size of the picture, decision, project, client, subject, shot type, camera,
location and text. Dates come from the recording metadata. The
[command reference](commands.md) lists every option. JSON output is private. Use
`--redact` for totals without names.

Change many clips, or fix a spelling:

```sh
pyvidsort tag add --collection coast --tag reel --preview
pyvidsort tag add --collection coast --tag reel --apply
pyvidsort tag merge CLIP_ID --rename sunsets sunset
pyvidsort tag undo BATCH_ID --apply
```

- An edit of one clip is saved at once. Add `--preview` to look first.
- Edits of several clips, `tag release` and `tag undo` need `--apply`. Check the
  matched clips before you apply, because a collection can change.
- An edit that changes nothing prints `Nothing to change` and saves nothing. See
  [Undo a change](#undo-a-change).
- `tag undo` needs the batch ID that the saved change printed. It refuses if a later
  change of one of the clips still counts.
- `--revision N` makes an edit of one clip fail if the clip changed since you
  looked at it.
- Upper and lower case do not matter for matching. The first spelling is kept.

### Change or delete a saved search

```sh
pyvidsort collection list
pyvidsort find --tag sunset --rating-min 5 --save-as coast --replace
pyvidsort collection rename coast "west coast" --preview
pyvidsort collection delete coast --preview
```

The list shows each saved search as the `find` command with the same filters. It also has
the searches that you saved in the browser:

```text
2 collections
'best'
  pyvidsort find --volume SHOOT --include-offline --rating-min 4
'coast'
  pyvidsort find --include-offline --tag sunset --tag wide --rating-min 4
```

- A name that is in use is refused, and the saved search does not change. `--replace`
  changes its filters at once. It works only with a name that exists.
- `rename` and `delete` show a preview. Add `--apply` to save the change.
- Deleting a saved search changes no clip, tag or choice.
- `tag undo` does not work for saved searches. Instead, each of these changes prints the
  command that takes it back. Copy it if you may need the old search. If you used
  `--work-dir`, the command names that folder. If no command can do this, for example for
  damaged filters, you see all of the saved text instead.
- Upper and lower case do not matter in a name. Put a name with spaces in quotation marks.
  The list shows a character that is not safe to print as a code such as `\x7f`, and you can
  enter the name with this code. A name that is exactly what you enter comes first. If a
  name starts with a dash, write `--collection=-b`, `--save-as=-b` or
  `pyvidsort collection delete --apply -- -b`.
- In `archive`, the name `favorites` also means the clips that you marked as favorites. If you
  save a search under this name, `archive` asks which one you mean. See
  [verified keeper archives](batch-and-exchange.md#verified-keeper-archives).
- An open library page uses the changed filters from the next search on. If the collection
  is gone, the page says so and names the others.
- `Cannot be used` in the list means that the saved filters are damaged, or that this version
  does not know them. No command uses such a search, because it could find too many clips.
  Save it again with `--replace`, or delete it.
- `A filter of 'best' has no value` below the list means that an earlier version saved an
  option without a value, for example `--project ""`. No command uses this search either, for
  the same reason. Save it again with `--replace`, or delete it.

### Undo a change

`pyvidsort tag undo BATCH_ID --apply` takes back one batch, for all its clips or for
none. Without the batch ID, look it up with `pyvidsort history CLIP_ID`.

**Undo the newest change first.** If a clip changed again after the batch, the refusal
prints the command that takes the later change back. It is on a line of its own, and it
works now. Before pyvidsort prints it, it tries all steps up to your undo on a copy of the
labels in memory. So you can repeat this until your undo works, unless a file, a drive or
the labels change in between. The later changes that you take back on the way stay undone,
also a Keep. So look at them first with `pyvidsort history CLIP_ID`. A later change that is
already undone does not count. An undo is a batch too, so you can undo it as long as it is
the newest change.

**The way can change other clips.** An undo that rejects a clip again needs an exact copy that
is not rejected. If you rejected the only other copy in the meantime, the command takes back this
Reject. A later batch can also have clips that your batch does not have. Before the command, the
refusal names the other clips and what they lose, for example Protected, a rating or a Reject.
It names up to three clips and the number of all. pyvidsort takes the way that changes the
fewest other clips, also if it has more steps. If another clip would lose Protected, Keep, Later,
a favorite or a hold, the refusal asks you to decide first. Do not run the command if you want to
keep these labels.

**The check ends after 3 seconds, and it does not compare files over 64 MiB.** The refusal then
says that pyvidsort has not tested all steps, and prints the next one. A step after it can still
be refused.

Some later changes cannot be undone, for example a Keep on a clip that you rejected before:
the undo would reject a clip that has a hold. The same can be true for your batch itself after
all later changes are undone. Then the first refusal prints no command and gives the reason,
so you do not take back good changes for nothing. Change the labels by hand instead, with
`tag`, `decide` or the browser library.

"pyvidsort found no way to undo this batch" is less certain. The search tried several ways, and
none of them reached your undo. The refusal names what blocked them.
There can still be a way that it did not try.

If an undo rejects a clip again, pyvidsort compares the whole file with a copy. It does this
for the refusal and again for the command, so both can take long for large files.

| Refusal | What to do |
| --- | --- |
| No change has the batch ID | Copy the ID again, or find it with `pyvidsort history CLIP_ID`. |
| The drive is not connected in the folder of the last scan | Connect it and repeat the undo. |
| The folder has another device number than in the last scan | If it is the same drive, scan it with `--confirm-root`. The labels move to new clip IDs, so change them there with `tag` or `decide`. |
| The last scan did not finish, or the volume is not in the catalog | Scan the volume and repeat the undo. |
| The file was changed or replaced | The labels belong to the earlier file. Change the clip that is there now by hand. If a hold of the earlier file is left, the message can print the command that ends it. |
| A scan gave the clip a new ID | The recording is the same, for example after the drive got another device number or folder, or the file other permissions. Its labels moved to the new ID, so change them there by hand. If they did not move yet, scan the volume again first. |
| A scan joined the clip with an earlier version | Change the labels by hand. |
| A clip was changed after this batch | Run the command in the message first. Without a command, change the labels by hand. |
| pyvidsort cannot tell yet whether this undo can work | Something stops the check only for now, such as a drive that is not connected or does not answer, a clip that no scan could read, or a pause file. Do the step in the message, then repeat the undo. |
| `NAME` stands for your work directory | The path has a character that is not safe to print. Put the real path in place of `NAME`. |
| Decide first whether you want that | The command takes labels from the clips that the message names. Run it only if you accept this. |
| pyvidsort found no way to undo this batch | Look at the changes with `pyvidsort history CLIP_ID`, or change the labels by hand. |
| An undo would reject the clip again | The clip has a hold, or no other copy of it would stay. If the message prints a command, it takes back the Reject of the copy. Otherwise change the choice with `decide`. |
| The batch is already undone | Nothing. |
| The history entry or the labels are damaged | See [Decisions and tags](troubleshooting.md#decisions-and-tags). |

**A command that changes nothing saves nothing.** If you repeat `tag add`, `decide` or
`tags import`, the first batch stays the newest one and can still be undone. If only some
clips of a batch change, only those get a new revision, and the list marks the others as
`unchanged`. pyvidsort still checks every clip, so a clip that is offline or changed on
the drive stops the command as before.

A repeated command is saved if it has an effect of its own:

- The clip has another version, for example because the file changed, and you did not
  confirm the labels since then. The next scan follows your newest command.
- A decision ends the reminder of an earlier Reject.
- You accept a suggestion for a keyword that the clip already has.

With `--json`, `changed` counts the clips that get a new revision, or would get one in a
preview. Each clip in `items` has `changed` as well, and `files` still counts all matched
clips. If nothing changes, `changed` is 0, `batch` is `null`, `applied` is `false` and the
exit status is 0, also with `--apply`. So read `batch` before you use it for an undo.

An earlier pyvidsort saved a revision for every repeated command. You do not have to undo
these batches. If they changed nothing, `tag undo` passes over them and takes back the
batch before them. Only if the clip has another version, such a batch still counts, and
the refusal names it.

### What blocks cleanup

Keep, Protected and Later decisions, favorites, project holds and saved ranges
hold a clip. Cleanup and purge cannot touch it, and you cannot reject it. To take back
one hold and leave the others:

| Hold | How to remove it |
| --- | --- |
| Keep, Protected or Later decision | `pyvidsort decide CLIP_ID --undecided` |
| Saved ranges | `pyvidsort tag release CLIP_ID --apply`. The times stay saved. |
| Favorite | `pyvidsort tag add CLIP_ID --no-favorite` |
| Project hold | `pyvidsort tag add CLIP_ID --no-project-hold` |

Before ending a saved-range hold, run `pyvidsort tag release CLIP_ID` without
`--apply`. Check the quarantine entries it names. A replacement can have a range
at a path that still protects an earlier original. The same file can also appear
under a second mount. If the preview cannot check every dependency, inspect
recovery history before proceeding. Releasing a hold does not
change the files or approve a purge.

The browser can only undo the last choice, so use these commands for older ones.
All ranges of a clip share one hold, so a range that you released is held again when the
clip gets another range with a hold, from you or from an earlier version of the clip.

**A protection from the scan is not a hold.** A sidecar file, a `.keep` file or a camera card
folder also keeps a clip out of cleanup, and the commands in this table do not change that.
If you rejected the clip before the scan found the file, the reject stays and stops the next
plan. The message names the clip and prints the command that takes back the reject. See
[why a plan is blocked](cleanup.md#why-a-plan-is-blocked).

**A hold belongs to the path of the file.** This matters when files change places:

- **You rename or move a clip.** After the next scan, the clip has a new ID without
  labels, choice or hold. [Check it and mark it again](scanning.md#clips-with-another-name).
  If you rename a whole folder or move it to another registered folder, the old hold still
  stops plan, quarantine and purge there. See
  [a renamed folder](cleanup.md#a-folder-mounted-twice-in-one-volume) and
  [overlapping folders](cleanup.md#overlapping-folders-and-copied-drives).
- **You change only upper and lower case of a name.** If the drive ignores case, as most Mac
  drives do, the old hold still blocks cleanup of this clip.
- **Another file takes the place of a clip.** The new file shows `undecided`, but the old
  hold still blocks cleanup at that path. [End the hold of the earlier
  file](#end-a-hold-of-an-earlier-file) if you no longer need it.
- **The same recording gets a new clip ID,** for example after a restore. The scan
  [moves the hold with the labels](scanning.md#when-a-clip-gets-a-new-id), and you can take
  it back as before. A hold that you took back does not return. If an earlier version had
  another hold, that one stays until you take it back too.

### End a hold of an earlier file

If the hold belongs to a file that is no longer in the list, the refusal says so. It names
the earlier file, the hold and the command that ends it:

```text
Error: 'C0001.MP4' is on hold. A creator decision, favorite, project hold or saved range protects this path. This is not a decision on the clip that is in the list now:
  Earlier file at 'C0001.MP4' · Later, set 2026-12-24 11:46:23 UTC
    pyvidsort tag release dbc781d9900ede42b7e9e996ba97ca1c --earlier
The command shows the hold and changes nothing. With --apply, it ends the hold.
To list all such holds: pyvidsort history --volume SHOOT
```

1. Run the command from the message. It saves nothing. It shows each hold that ends, what is
   at the path now, and where else the recording with this hold can be.
2. If you need a clip that the preview names, give it its own hold first. The preview prints
   the command.
3. Run the command after `To end this hold:`. It ends with `--revision N --apply`.

```sh
pyvidsort history --volume SHOOT
pyvidsort tag release OLD_CLIP_ID --earlier
pyvidsort tag release OLD_CLIP_ID --earlier --revision 2 --apply
```

The command ends all holds of this one clip version. Its tags, ranges and notes stay, and so
do the clip in the list and every other version. `pyvidsort history OLD_CLIP_ID` still shows
the earlier choice. To set the hold again, use the undo command that the result prints. If a
scan moved the remaining labels in the meantime, the undo stops. Then set the hold on the
clip in the list.

**No hold of an earlier file ends by itself,** also not after a new scan, a restore or
`scan --confirm-root`. The command refuses in these cases, and the hold stays:

- The clip is in the list. Use the commands in the table above.
- The drive is not connected, or its last scan did not finish.
- The file changed after the last scan, or pyvidsort cannot read it.
- The file is still the same recording. Scan again. The hold then moves to the clip in the
  list, and you can take it back there.
- The list has a damaged entry. It could be the file with this hold. Scan again.
- The labels with this hold are [damaged](troubleshooting.md#decisions-and-tags).
- Another program uses the recovery journal. Try again.

**The recording with this hold can come back,** from quarantine, with another card or with a
folder that was not connected. After you end the hold, it no longer protects this recording.
The preview says so, and it names each clip in quarantine whose purge this hold blocks. This
can also be a clip from another path, for example if you renamed its folder. It does not name a
clip in quarantine on another volume. If the hold blocks that purge, the refusal names only the
volume of the hold. After you [retired a volume](cleanup.md#retire-a-volume), the preview does name
the clips on other volumes that a hold of this name protects, also if the name has a new list.

The preview also helps you to find the recording:

| What the preview says | What it means |
| --- | --- |
| `The same file is in the list as 'B.MP4'.` | You renamed the clip or its folder, or the folder was mounted twice. A hold stays with its path, so it does not reliably protect the clip there. |
| `It can be this recording or a copy of it.` | The file has the same size and content sample, but another file number or time. This happens if you copy a clip back from a backup. |
| `The clip in the list is the same recording.` | An earlier version of this clip still has a hold. You also see this if only upper and lower case of the name changed, on a drive that ignores case. |
| `pyvidsort cannot tell whether …` | A saved state is missing or damaged. Look at the file yourself. |

## Keyword sources

You can see where each keyword of a clip came from. In the library, open **Keyword
sources** below the keywords. In the terminal:

```sh
pyvidsort find --tag boat --include-offline --origins
pyvidsort history CLIP_ID
```

`history` shows the edits behind it. Both work with the drive offline.

| Source in JSON | How the keyword entered this catalog |
| --- | --- |
| `manual` | You typed it in the terminal or browser |
| `embedded` | You accepted it from the metadata of the file |
| `xmp` | You accepted it from an XMP sidecar file |
| `imported` | It came from a JSON or CSV tag file |
| `confirmed suggestion` | You accepted or edited a model suggestion |
| `earlier version` | It moved here with the labels of an [earlier version of this clip](scanning.md#when-a-clip-gets-a-new-id) |
| `unknown` | The local history cannot tell |

If you type “CAFÉ” and later import “café”, the first spelling and its source stay.
A rename to a new word is a manual edit. A merge into an existing word keeps the
source of that word. Undo brings back the earlier source.

This list is about keywords of the whole clip. Each saved range has its own
`origin`. Keywords that you import into a new catalog start there as `imported`.

## Terminal review

Decide clip by clip without a browser:

```sh
pyvidsort review --volume SHOOT --interactive --resume
```

The terminal shows the path and the time to look at. Type one letter and press Enter:

| Key | What it does |
| --- | --- |
| K, P, L | Saves Keep, Protect or Later. You can add a reason. Without one, the same choice keeps its reason, and a new choice clears the old one. |
| R | Asks you to type `REJECT`, then for an optional reason. **It also rejects a clip that has no copy.** |
| Enter | Skips the clip |
| Q | Stops the review |

`--resume` continues with the clips that have no decision. Without a
[storage goal](#rank-a-storage-review), the review does not say whether a clip has a copy.
Check the [exact copies](duplicates.md#find-exact-copies) first.

You can also decide one clip by its ID:

```sh
pyvidsort decide CLIP_ID --keep --favorite --reason "cleanest sound"
pyvidsort decide CLIP_ID --later --remind 2027-01-20
pyvidsort review --due
```

The other decisions are `--protect`, `--undecided` and `--reject`. The last command
shows clips whose reminder date has come.

A reject only records your choice. pyvidsort first reads every file of the same
size to find another exact copy, which takes time for large files. It refuses to
reject the last copy of a group. For a clip without a copy, add
`--acknowledge-unique`.

### Protect files that an editor uses

Write the paths into a UTF-8 text file, one per line. Use full paths, or paths
relative to the scanned folder. A file name alone must be unique.

```sh
pyvidsort decide --volume SHOOT --paths-from project.txt --protect --preview
pyvidsort decide --volume SHOOT --paths-from project.txt --protect --apply
```

One line without a match, or with several matches, stops the whole batch. A clip
that is not in your list can still be in use somewhere else.

**A clip has one choice, so Protected replaces Keep, Later and Reject.** An
[archive](batch-and-exchange.md#verified-keeper-archives) needs Keep and refuses a clip that is
Protected. So make the archive first, or add `--only-undecided` to leave every clip that has
a choice as it is. The preview and the result show the earlier choice of each clip that
changes, and count the choices that are replaced:

```text
  keep → protected
  later → protected
  undecided → protected
2 existing choices will be replaced: 1 keep, 1 later
After you save it, you can undo it: pyvidsort tag undo BATCH_ID --apply
```

If the list has more than 10 clips, up to 20 replaced choices follow after the count,
Protected and Keep first. With `--json`, each clip has `earlier_choice`, `replaced_choices`
has the counts, and `replaced` has the same short list. To take back the whole batch, use the
undo command that the result prints.

## Rank a storage review

Tell pyvidsort how much space you want. It lists the files that are worth checking
first.

```sh
pyvidsort review --volume SHOOT --goal 20GiB --list
pyvidsort review --volume SHOOT --goal 20GiB --interactive --resume
```

`--goal` is the extra space you want, as a number of bytes or a whole number with
KiB, MiB, GiB or TiB. Only fully compared copies count toward it. The review size is
footage to look at, not a promise. If most of your footage is unique, the goal stays
out of reach. Quarantine, compression and shared storage also reduce the gain.

1. Look at identical files first. Locked files, marked backups, failed files and
   clips with a hold are left out. Keep one file of each group. The review does not
   compare the clips that are left out. It gives their number and the
   [`duplicates` command](duplicates.md#copies-of-a-clip-that-you-keep) that looks for
   copies of them.
2. Compare probable versions at the shown times. Watch and listen if resolution,
   duration, frame rate, language or sound differ. The proposed reference can have
   the lower resolution.
3. Look at other large clips with a technical concern. A dark or soft shot can be
   intentional.

Both files of a comparison are reserved, and each candidate counts once. A rejected
file is never the one to keep. The best file to keep is chosen in this order: marked
audio, marked camera originals, preferred paths, rating, path. Size decides only the
order within a category.

Mark those paths with patterns. They are case-sensitive, relative to the scanned
folder, and you can repeat them.

```sh
pyvidsort review --volume SHOOT --goal 20GiB --evidence all \
  --camera-original 'Camera/*' --prefer 'Master/*' --valuable-audio 'Sound/*' \
  --backup 'Safety/*' --output queue.csv
```

`--valuable-audio` keeps a path out of this report only. For a lasting hold, save a
Keep or Protect decision.

| `--evidence` | What it checks |
| --- | --- |
| `auto` (default) | Exact copies. If they do not reach the goal, also versions and technical concerns. |
| `exact` | Exact copies only |
| `visual` | Exact copies and probable versions |
| `all` | Also technical quality of the remaining clips |

Everything beyond `exact` needs a light scan and FFmpeg. Only the technical concerns also
need the quality extra. Without it, `auto` and `all` skip that part, print how to install it and
end with status 1. `visual` works without the extra.

Limit the work with `--max-bytes`, `--max-seconds` or `--duty`. `--limit` shortens the
list and its totals. `--output` writes a new CSV or JSON file outside the scanned folders.
In a CSV, the columns for both files, reasons and evidence contain JSON.

A clip that cannot be read is listed under `errors` and skipped in later checks. The
command then ends with status 1. With `--interactive`, failed clips are shown before
the first question. A reached limit, a pause or a missing drive ends the later checks
for all clips. The browser page also names the failed clips and the recordings that were
left out, and shows the warnings. Each list has a total and at most 50 entries.

The report permits no cleanup. After your review, make a [cleanup plan](cleanup.md).

### How many copies could cover the goal?

Suppose the first three exact copies in your queue are 6, 4 and
3 GiB. With an 8 GiB goal, the first two add up to 10 GiB. The
second row is the first point where the queue covers the goal,
with 2 GiB to spare. The third row remains available for review.

In **Storage review**, build the queue and choose **Jump to goal
threshold** to see the row where the running total reaches the goal.
Check each candidate against its reference. Jumping does not select,
reject or remove a file. After changing choices or reopening Storage
review, rebuild the queue to see a fresh estimate.

```sh
pyvidsort review --volume SHOOT --goal 8GiB --evidence exact --list --json
```

Read `goal_coverage` in the JSON report or saved JSON export.

| Field | Meaning |
| --- | --- |
| `rows` | Number of leading candidates needed, also the rank of the last one |
| `verified_bytes` | Verified logical bytes up to and including that row |
| `excess_bytes` | How many bytes that subtotal exceeds the goal by |

The top-level `verified_bytes` still counts the entire displayed queue.
With no positive goal or too few verified bytes, `goal_coverage` is
`null`. For example, `--limit 1` in the example above leaves a 2 GiB
shortfall. Older reports may omit the field. In a CSV, look at the
first row with zero `remaining_bytes` for a positive goal.

The estimate assumes you could give up each candidate and retain its
reference. A creator may choose to keep both copies. Versions and
technical concerns contribute no verified bytes. Check errors and
exclusions before making any decisions. Only a separate cleanup
followed by a free-space measurement can show the actual gain.

## Inspect two recordings

Check two clips in the library and choose **Compare two**. In the storage review,
choose **Compare clips**. In the ranked review, press I. The ranked review starts
with both timelines linked at the detected time shift. The library starts with
independent timelines.

- **Line up the clips.** Choose **Independent** and move each timeline. **Align here**
  stores the time difference between B and A. You can also type it or reset it.
- **Look outside the match.** Click an unchecked start or end of a timeline. A long
  clip can match at other places too. Find them with the
  [terminal comparison](duplicates.md#check-which-passages-two-recordings-share).
- **Play one side.** Choose **Play A · hold B** or the reverse. The sound menu selects
  what you hear. The frame buttons move by the average frame time, so they are
  approximate.
- **Play a difficult format.** **Compatible** converts pieces of up to 12 seconds at
  24 frames per second, with the first audio track. A numbered menu selects another
  track, pauses playback and keeps the position. The format line shows what is
  playing. **Use original** goes back.
- **Compare the facts.** You see path, project, location, tags, size, dimensions,
  codec, frame rate, duration and audio tracks. **Verify bytes** compares two files of
  the same length in full, up to 16 GiB in total and 60 seconds. If the time runs out,
  the question stays open. The result allows no removal.
- **Decide.** Each clip has its own decision. Keeping A never rejects B, and you can
  keep both. From the ranked review you see **Keep A** and **Keep B** only. In the
  library and the storage review you can also choose Later, Protect and Reject.
  Protect and Reject ask for a confirmation. The question before Reject says `It may be
  the only copy.` If a full byte comparison in this tab found the other clip to be an
  exact copy, the question names that clip instead. After any error, the page forgets the
  comparison and shows the warning again. The answer names the clip and the
  saved choice. Rebuild the storage queue after a change to update its numbers.
- **Change your mind.** In the library and the storage review, **Undo clip choice**
  takes back the last choice until you close the comparison. Otherwise, the browser
  cannot reject a clip that is on Keep, Later or Protect, and it cannot change Protect
  at all. Use the terminal, see [what blocks cleanup](#what-blocks-cleanup).

See decision records [0020](../decisions/0020-browser-inspection.md) and
[0027](../decisions/0027-original-soundtracks.md).

## Interrupted scans

If a scan stops early, some clips keep their old catalog entry. The library shows
them as **Scan incomplete**, and you find them with the offline filter. The normal
terminal search leaves them out until a scan completes.

```sh
pyvidsort catalog stats
pyvidsort find --volume SHOOT --offline-only --tag coast
pyvidsort find --volume SHOOT --include-offline --json
```

You can read saved tags and ranges, but playback and edits need the drive and a
complete scan. Connect the drive and repeat the same scan with the same options.
Then restart any open library or cleanup session, and check a new cleanup preview
before you confirm anything. If you try to apply an older browser preview while the
scan is incomplete, the browser discards the approval and leaves the files in place.

Suppose you tagged `clip.mp4`, and then a different recording appeared at that path.
After an interrupted scan, the old ID, tags and ranges stay available offline. The
partial `scan --details` report describes the new file, so its size can differ. After
a complete scan, the new file gets its own ID and no tags. The old tags return only if
the same untouched file is there again, for example after you connect the right drive. A
copy of the file gets a new ID.

In JSON, `online` and `complete` are both false after an incomplete scan. A drive that
is only disconnected can still have `complete` set to true. If a volume did not answer,
`online` is `null`. Never use a partial list to decide which recordings are missing.

If the drive looks different, check that it is the right one before you change
anything. For a pending quarantine, use the
[recovery runbook](../results/macos-validation.md#recovery-runbook).

## A volume that does not answer

A network share can stop to react while your computer still lists it as connected. A command
then does not touch it if none of its clips fit, for example with `--volume SHOOT`. Otherwise
the command waits for about 10 seconds, also for several shares together, and names the volume.
Nothing that pyvidsort saved about the volume changes.

| What you do | What happens |
| --- | --- |
| `find` | The list leaves out the clips of the volume, and a warning names it. With `--include-offline` you see them with the state `did not answer`. |
| `tags export`, `export selects` | The file leaves out the clips of the volume, and a warning names it. |
| `archive` | It copies nothing, because the archive would lack clips. To copy only the clips of another volume, use `--volume`. This does not work with a saved search that has its own volume. |
| `decide`, `tag`, `suggestions accept`, `tags import` | The command stops if it needs a clip there, also with `--collection`, and changes nothing. To change only the clips of another volume, use `--volume`, but not with a saved search that has its own volume. `tags import --match-by-content` asks a volume only if it has a clip with the size of a row that matches nothing else. |
| `suggest-tags` | It makes no suggestions for the clips of the volume, and a warning names it. No label changes. |
| `history --marks`, `tag release` for a mark | They work, because a mark is saved in the work folder. The text says what pyvidsort cannot tell without the volume. In JSON, `unanswered` names it. |
| Library page | You see the clips as **Did not answer** and cannot play or edit them. The clips of other volumes work as usual. Only the first search waits. After you connect the share again, the next search shows the clips. |

A [retired volume](cleanup.md#retire-a-volume) is not in this table, because no command asks for its
folder again.

A command with a warning ends with exit code 1, and one that stopped with 2. If you see this,
connect the share again and repeat the command. "Did not answer" does not mean that a clip is
missing.

Before opening recordings, `duplicates`, `analyze`, `compare`, `quality`,
`redundancy` and `rank` check whether each requested volume answers. The check
includes drives named by `--keeper-volume`. It can take about ten seconds per
separate drive. An unanswered check stops the command. Connect the drive again
and retry.

The check cannot limit an operating system read that stalls after the drive
responds. A scan, playback, cleanup or archive copy can still wait for a drive.
The list view of `review --volume NAME --list` stops after about ten seconds.

## Reconnect at a changed mount point

If the drive returns at its original path, search again and open the clip. The drive can
also come back at another path, or with another device number at the same path. Then the
next scan stops and says how many clips have labels or a choice.

Check that it is the same drive. If it has files in quarantine,
[restore them first](cleanup.md#resolve-a-mount-change-or-name-conflict). Then scan
**under the same volume name** with `--confirm-root`:

```sh
pyvidsort scan /Volumes/SHOOT-1 -r --volume SHOOT --profile light --confirm-root
```

Every clip gets a new ID. The scan moves tags, ratings, ranges, notes, choices and holds
to it if the recording has not changed, and says how many moved. You do not have to
prepare this before you disconnect the drive. See
[when a clip gets a new ID](scanning.md#when-a-clip-gets-a-new-id) for the checks and for
what to do with labels that stay behind.

**Do not scan the same drive under a second volume name.** Cleanup then refuses the
recordings under both names until you [retire one of them](cleanup.md#retire-a-volume). The
same applies to a folder of the drive that is mounted at a second place.

### Copy labels to another drive

A copy of a recording is another file, so labels do not move to it by themselves. Write a
transfer file for each clip **while the first drive is connected**, then import it for the
copy:

```sh
pyvidsort tags export --clip CLIP_ID --portable --output labels.json
pyvidsort tags import labels.json --volume BACKUP --clip NEW_CLIP_ID --match-by-content --preview
pyvidsort tags import labels.json --volume BACKUP --clip NEW_CLIP_ID --match-by-content --apply
```

Export and import read the complete recording to compare its content. A matching name or
picture is not enough. With two exact matches, name one clip, or follow the next section.
Check the paths and ranges before you apply. Add `--private` to all three `tags` commands
if you need client, location and notes, and keep the file private.

The import copies metadata only. Imported ranges hold the clip against cleanup. Keep,
Protected, Later and Reject decisions, favorites, project holds, approvals and quarantine
history do not move.

### Import labels for a drive with identical copies

One file can hold the labels of a whole drive. It has one row for each clip:

```sh
pyvidsort tags export --volume SHOOT --portable --output labels.json
pyvidsort tags import labels.json --volume BACKUP --match-by-content --preview
```

pyvidsort never guesses which copy gets the labels. The preview shows the clips with
exactly one match first. Then it lists each row that needs you: several clips have the same
content, another row with labels matches the same clip, or no clip matches. For each clip
that fits, it prints its path, its ID and a command. If there is such a row, the preview
ends with status 1, and `--apply` alone saves nothing and ends with status 2.
If a command shows `NAME`, the name of your file has a character that is not safe to print.
Rename the file, or let the terminal complete its name. A clip ID works for every name.

1. Import the rows with exactly one match:

   ```sh
   pyvidsort tags import labels.json --volume BACKUP --match-by-content --skip-unclear --apply
   ```

   This counts and lists the rows that it left out, and then ends with status 1. If no row
   has exactly one match, it saves nothing and ends with status 2.
2. For each row in the list, choose a clip and copy its command. It is a preview and looks
   like this:

   ```sh
   pyvidsort tags import labels.json --match-by-content --row ROW_ID --clip CLIP_ID
   ```

3. Run it again with `--apply`. If another copy needs the same labels, run its command too.
4. Repeat step 1. It changes no clip that already has its labels. It lists the rows that
   are done, each with its clip and the other copies that do not have the labels, and then
   the rows that are left. If there are none left, it ends with status 0.

A row is done if a clip has all its labels and, for saved ranges, still has their hold. One
clip counts for one row only. If two clips had the same labels on the old drive, two clips
need them on the new one. Rows are also done if every clip with their content has their
labels, for example if the new drive has only one copy. With `--merge keep-local`, a row
with several copies stays in the list if your clip keeps another value, because the clip
does not have the labels of the file.

**A row that was left out protects no clip.** If it has saved ranges, they hold a clip
against cleanup only after you import them. The report counts these rows.

**An import does not bring back a hold that you released.** If a clip has the ranges but not
their hold, the report names it. You released the hold yourself, so this does not change the
exit status. If the row has several copies, it stays in the list. To hold the clip again, add
a range with `pyvidsort tag add CLIP_ID --in START --out END`. If the release was the last
change of the clip, you can undo it instead.

**A rejected clip cannot get the hold of saved ranges.** If it is the only match, its row stays
in the list. Take back the reject with `pyvidsort decide CLIP_ID --undecided`, or leave the
row out.

**A clip with [damaged labels](troubleshooting.md#decisions-and-tags) gets nothing.** It is in
the list with the choice `unknown` and without a command. If it is the only match, its row stays
in the list. The other rows are imported as usual.

**A clip that cannot be read is named.** It can be a copy of a clip with labels, so nothing is
imported without `--skip-unclear`. With it, the rows of the same size stay in the list with the path
of that clip, and the others are imported. If a clip was changed, moved or deleted, scan the
volume again. If a whole volume is not connected, the message says so.

- Each import has its own batch ID, and `pyvidsort tag undo BATCH_ID --apply` takes back
  that import only. To import a row again after an undo, or for a clip that was changed
  before, add [`--merge`](batch-and-exchange.md#import). The command for such a clip has
  `--merge keep-local`, which replaces none of its values.
- The text shows up to 20 rows, and up to 5 clips for a row. It says how many more there
  are and prints the command with `--json` that lists all of them.
- Rows without labels do not stop an import. The report counts the ones that it left out.

## Back up and upgrade the catalog

The work directory holds your tags, ratings, ranges and decisions. `catalog.sqlite`
is the list of clips and `review.sqlite` holds what you wrote. Back up the whole
directory, together with any quarantine folder on the drive.

Before you put a file such as `review.sqlite` back from a backup, stop all jobs. Move the
current file out of the work directory, and `review.sqlite-journal` too if it exists. The
second file belongs to an interrupted change and would damage the file from the backup.

### If your labels are missing

If `review.sqlite` is missing, empty or from another work directory, pyvidsort cannot tell
which clips you keep or protect. The library, `duplicates`, plans, quarantine, purge,
exports, `archive` and the browser pages then refuse, and the message names the file. `scan`
works but warns you, and `restore` works as before.

1. Stop all jobs and put `review.sqlite` back from your backup, as described above. Leave
   `label-record.sqlite` where it is. It holds the ID of the right file.
2. Check your holds before a cleanup. pyvidsort accepts an older backup of the same file if it
   has any labels, and does not tell you which changes it lacks.

Without a backup, all choices, holds, favorites, ratings, keywords, ranges, segment marks
and saved searches are lost. No scan can bring them back. To go on without them, first look
at the preview:

```sh
pyvidsort tag accept-loss
```

It changes nothing and prints a command with a code. That command goes on with what the file
has now, and records this in the work directory. Then protect your clips again before a
cleanup.

A backup that an earlier version of pyvidsort made has no ID. pyvidsort refuses it at
first too. The preview says how many clips with labels it has, and the printed command
accepts it with these labels.

> **An earlier version of pyvidsort left no record.** The first command that reads your labels
> makes it, for example `pyvidsort find`. If `review.sqlite` was lost before that,
> pyvidsort notices it only if there is a cleanup plan or a quarantine. It cannot notice a file
> that got new labels after the loss, or the loss of `label-record.sqlite` together with
> `review.sqlite`. In these cases, do not run a cleanup before you protected your clips again.

### Power loss and new versions

pyvidsort asks the drive to store each change of your labels and decisions before it
reports success. A power loss should then take back only a change that was not reported
yet. This was checked with disk images and not with a real power loss, and some drives
ignore the request. So it does not replace a backup.

Before you install a new version of pyvidsort, stop all jobs and make that backup.
The first command that opens an older catalog upgrades it to schema 3. To go back to
an older version, you need the matching backup. Never replace a current recovery
journal with an older one. See the
[upgrade checks](../results/macos-validation.md#catalog-upgrade-and-recovery) and
[decision record 0024](../decisions/0024-catalog-refresh.md).
