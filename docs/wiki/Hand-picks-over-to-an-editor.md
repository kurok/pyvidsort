# Hand picks over to an editor

**Your situation.** You chose clips and passages with pyvidsort. Somebody else edits the film, or you open an editing program yourself. You want to pass on the file names, the times and the keywords.

The tool writes lists. It does not write a project file for an editing program, and no import into a particular program has been tested here. A person can always read the list and go to the times.

| You want to pass on | Use |
| --- | --- |
| Passages with start and end | [A list of passages](#a-list-of-passages) |
| Keywords and ratings of all clips | [A list of keywords](#a-list-of-keywords) |
| Keywords next to one video file | [An XMP file for one clip](#an-xmp-file-for-one-clip) |
| Keep, Reject and your reasons | [A list of decisions](#a-list-of-decisions) |

Connect the drive first. Exports skip clips on unplugged drives.

## A list of passages

You need saved passages. [Find the useful parts of a long recording](Find-the-useful-parts-of-a-long-recording.md) shows how to save them.

```sh
pyvidsort export selects --volume SHOOT --handles 1.5 --output ~/ranges.csv
```

```text
3 rows saved to '~/ranges.csv'
```

Open the file in Numbers, Excel or LibreOffice. These are the main columns:

| path | name | in | out | with_handle_in | with_handle_out | fps |
| --- | --- | --- | --- | --- | --- | --- |
| Camera/boat.mp4 | Boat turns | 4.0 | 9.5 | 2.5 | 11.0 | 25/1 |
| Long/clip.mp4 | Leaving the harbour | 91.0 | 101.5 | 89.5 | 103.0 | 25/1 |
| Long/clip.mp4 | Market walk | 158.0 | 175.0 | 156.5 | 176.5 | 25/1 |

All times are **seconds from the start of the file**. They are not the timecode of the camera. `--handles 1.5` adds 1.5 seconds before and after each passage, so that the editor has room for a transition. `path` is relative to the drive.

In the browser library, **Export saved ranges** gives you the same kind of list.

## A list of keywords

```sh
pyvidsort tags export --volume SHOOT --format csv --output ~/tags.csv
```

```text
8 rows saved to '~/tags.csv'
```

The file has one row per clip with keywords, rating, project and passages. Notes, location and client are left out. Add `--private` only if the other person may see them.

## An XMP file for one clip

XMP is a small text file that some programs read next to a video. It works for one clip at a time:

```sh
pyvidsort find --volume SHOOT --path Camera/boat.mp4
pyvidsort tags export --clip CLIP_ID --format xmp --output ~/boat.xmp
```

```text
1 row saved to '~/boat.xmp'
Clip keywords and rating only. Ranges and private fields omitted.
```

Whether an editing program reads this file depends on the program. Try one clip before you do many.

There is also a command that writes keywords into a **copy** of a video file. It needs the program ExifTool. See [embedded keywords](../embedded-keywords.md).

## A list of decisions

```sh
pyvidsort decisions export --volume SHOOT --format csv --output ~/decisions.csv
```

**Look at this file before you send it.** It contains your reasons and notes for each clip.

## Send the video files too

The lists contain names, not video. Copy the clips to a drive for the editor. [Archive a finished project with verified copies](Archive-a-finished-project-with-verified-copies.md) makes checked copies in the same folders, so the paths in the lists still fit below the folder `SHOOT`.

If the editor sends back a list of files that the project uses, protect them from cleanup.

**This replaces the current decision of each listed clip.** A clip that was Keep becomes Protected, and then the archive command no longer accepts it. So make your archive first, or add `--only-undecided` to leave clips with a decision as they are. The preview shows each decision that is replaced. Tags and ratings stay.

Put one path per line in a text file:

```sh
pyvidsort decide --volume SHOOT --paths-from ~/project.txt --protect --preview
pyvidsort decide --volume SHOOT --paths-from ~/project.txt --protect --apply
```

The guide has more on [files that an editor uses](../guide/library.md#protect-files-that-an-editor-uses).

If one line does not match a clip, you see for example `nothere.mp4 unmatched`, and nothing is saved. Correct the line and try again.

## If it looks different

- **`… already exists, and pyvidsort does not replace it`**: the tool does not overwrite a list. Choose a new name.
- **`Error: Nothing matched the selection.`**: the drive is not connected, or no clip has a saved passage.
- **`Error: XMP export needs one clip.`**: use `--clip` with one ID, not `--volume`.
- **`Error: Use a separate output directory …`**: the output is on the source drive. Save it in your home folder.
- **Square brackets in the keywords column**: the column holds a list, such as `["boat", "harbour"]`. This is normal.

## How to undo

Exports only create new files. Delete the list if you do not need it. To take back the protection, use the batch ID from the line `Saved batch …`: `pyvidsort tag undo BATCH_ID --apply`. This also brings back the earlier decision, such as Keep.

## What the tool does not do

It does not cut video, write a timeline, upload anything or keep the lists up to date. Export again after a change.
