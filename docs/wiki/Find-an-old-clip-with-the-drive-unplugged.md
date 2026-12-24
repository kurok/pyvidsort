# Find an old clip with the drive unplugged

**Your situation.** You remember a shot of a pilot boat at sunset, but not which drive it is on. The drives are in a drawer. You want to know which one to connect and where to look.

This works for drives that you scanned **before** you unplugged them. The tool keeps the file list, your tags and your notes in its catalog on your computer.

## While the drive is connected

### 1. Scan it under its own name

Give each drive a different volume name. Use the same name, and always `-r`, every time you scan this drive.

```sh
pyvidsort scan /Volumes/SHOOT -r --volume SHOOT --profile light
```

Write the same name on a label on the drive.

### 2. Tag the clips you may look for

Get the clip ID, which is the long code at the start of the line:

```sh
pyvidsort find --volume SHOOT --path Camera/boat.mp4
```

Then add keywords for the clip:

```sh
pyvidsort tag add CLIP_ID --tag boat --tag harbour --tag sunset --project Harbour --notes "pilot boat leaving"
```

If only one passage matters, save its start and end in seconds. A saved passage blocks cleanup of the whole clip and hides it from the lists of copies. If you also want to remove copies, do [Free space on a USB drive](Free-space-on-a-USB-drive.md) first.

```sh
pyvidsort tag add CLIP_ID --in 4 --out 9.5 --name "Boat turns" --tag wide
```

You can do the same in the browser with `pyvidsort web --volume SHOOT --library`.

### 3. Save a reference frame (optional)

```sh
pyvidsort reference CLIP_ID --at 6
```

This saves a small picture of the clip at second 6. It stays on your computer. A scan or comparison never deletes it. Only `pyvidsort cache prune` does. If your saved pictures fill the limit of 128 MiB, the command refuses a new one and names a limit that is high enough. Save the pictures before you unplug the drive.

### 4. Save the labels in a file

```sh
pyvidsort tags export --volume SHOOT --portable --private --output ~/SHOOT-labels.json
```

You need this file only if the drive is not recognized later. `--private` adds your notes, the client and the location. The command reads every video in full, so it takes a while on a large drive. Keep the file private, because it contains your notes. You must make it while the drive is connected.

**Does the drive hold exact copies of any clip, or do you plan to remove copies?** Then also save every tagged clip in its own file now, as in [Keep labels across a cleanup](Undo-a-cleanup-or-get-files-back.md#keep-labels-across-a-cleanup). If the clips get new IDs later, the tool cannot tell copies apart. It then refuses the file for the whole drive, also for clips without copies.

## With the drive unplugged

### 5. Search

```sh
pyvidsort find --tag boat --include-offline
```

```text
1 matches
af40dbc5b627fdfd8b6f657f3a25a818 'SHOOT' 'Camera/boat.mp4' offline revision 2 seek 0 s
  undecided 0 stars 'Harbour' ['boat', 'harbour', 'sunset'] ''
  4.0 – 9.5 'Boat turns' ['wide']
```

The answer names the drive, the folder and the saved passage. **Without `--include-offline` you get `0 matches`**, because a normal search shows connected drives only.

Other ways to search:

```sh
pyvidsort find --search harbour --include-offline
pyvidsort find --project Harbour --rating-min 4 --include-offline
pyvidsort find --since 2026-08-01 --until 2026-08-31 --include-offline
```

`--search` looks in names, projects and notes. If you use the same search often, save it with `--save-as boats` and call it with `pyvidsort find --collection boats`.

### 6. Look at the saved frame

```sh
pyvidsort web --volume SHOOT --library
```

Open the whole private link in [Chrome or Chromium](../guide/getting-started.md#which-browser-to-use) on the same computer. Under **More filters**, check **Offline only**. Type `boat` in the keywords box and choose **Find**. Select the clip and then **View saved frame**.

Press Ctrl-C in the terminal to stop the page. Until then, the terminal is busy.

### 7. Connect the drive and open the file

Connect the drive and open `Camera/boat.mp4` in Finder. If the library page is still open, choose **Reconnect selected clip** to jump to the clip there.

## If it looks different

- **`0 matches` with `--include-offline`**: the clip has no such tag. Try `--search` with a part of the file or folder name. Clips that were never scanned cannot be found.
- **`Unknown, repeated, changed or offline clip`** when you add a tag: you can only change tags while the drive is connected.
- **The drive is connected, but the clip still says `offline`** and a scan answers `'SHOOT' changed location or identity`: read the next section before you do anything else.

## When the connected drive is not recognized

macOS can give the same drive a new internal number when you connect it again. The tool then cannot be sure that it is the same drive, and a scan stops:

```text
Error: 'SHOOT' changed location or identity. Check the drive, then use --confirm-root or choose a new --volume name.
```

Searching with `--include-offline` still works, and you can open the file in Finder. If that is all you need, stop here.

> **`--confirm-root` gives every clip a new ID. The command does not warn you about this.**
>
> - Your tags, ratings, saved passages and decisions no longer show up in searches.
> - Old Keep marks still block cleanup. You cannot remove them later. The same is true for Protected, Later, favorites and saved passages.

To use the drive with the tool again:

1. If files from this drive are in quarantine, restore them first. This needs a special option. See [restore after the device number changed](../guide/cleanup.md#restore-after-the-device-number-changed).
2. Check that you have the labels file from step 4. If you do not, or if old holds would be a problem, eject the drive, connect it again and retry the normal scan. Sometimes the old number returns. Then export the labels and [take back the holds](../guide/library.md#what-blocks-cleanup) that you no longer need.
3. Check that this is the right drive. Then scan and load the labels. Use `--private` in both import commands. Without it, your notes, client and location stay behind and no message tells you:

   ```sh
   pyvidsort scan /Volumes/SHOOT -r --volume SHOOT --profile light --confirm-root
   pyvidsort tags import ~/SHOOT-labels.json --volume SHOOT --match-by-content --private --preview
   pyvidsort tags import ~/SHOOT-labels.json --volume SHOOT --match-by-content --private --apply
   ```

Decisions such as Keep, Reject and Later are not in the labels file. Set them again.

**If the import stops with `No unique exact content match` or `Select distinct matching clip IDs`,** the drive holds exact copies, or it did when you saved the file. Load the labels one clip at a time from the files that you saved with `--clip`. The commands are in [Keep labels across a cleanup](Undo-a-cleanup-or-get-files-back.md#keep-labels-across-a-cleanup).

**Do not scan the same drive under a second volume name.** The tool then refuses to clean it up, and no command removes a name.

If the drive now has another path, such as `/Volumes/SHOOT-1`, read [reconnect at a changed mount point](../guide/library.md#reconnect-at-a-changed-mount-point) first.

## How to undo

Reverse a tag with the batch ID from `Saved batch …`: `pyvidsort tag undo BATCH_ID --apply`. Remove all saved frames with `pyvidsort cache prune --max-mib 0`. No video file changes on this page.

## What the tool does not do

It cannot play a video from an unplugged drive. It does not recognize what is in the picture, so it finds only the words that you saved and the names of files and folders. It does not notice changes that somebody makes to the drive on another computer until you scan again.
