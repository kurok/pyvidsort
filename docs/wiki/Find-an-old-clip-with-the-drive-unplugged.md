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

### 4. Save the labels in a file (optional)

```sh
pyvidsort tags export --volume SHOOT --portable --private --output ~/SHOOT-labels.json
```

If the drive gets a new number later, a scan moves the labels by itself. This file is a second copy, for example for labels that cannot move. `--private` adds your notes, the client and the location. The command reads every video in full, so it takes a while on a large drive. Keep the file private, because it contains your notes. You must make it while the drive is connected.

**Does the drive hold exact copies of any clip, or do you plan to remove copies?** One file is still enough, but the tool cannot tell copies apart. When you load the file, you choose the clip for each of them. See [a drive with identical copies](../guide/library.md#import-labels-for-a-drive-with-identical-copies).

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

`--search` looks in names, projects and notes. If you use the same search often, save it with `--save-as boats` and call it with `pyvidsort find --collection boats`. `pyvidsort collection list` shows all saved searches.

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
Error: 'SHOOT' changed location or identity. Check the drive, then use --confirm-root or choose a new --volume name. A scan with --confirm-root gives every clip a new ID. Labels and choices of 12 clips move to the new ID if the recording has not changed. The scan reports the others. A Reject can need a new decision.
```

Searching with `--include-offline` still works, and you can open the file in Finder. If that is all you need, stop here.

To use the drive with the tool again:

1. If files from this drive are in quarantine, restore them first. This needs a special option. See [restore after the device number changed](../guide/cleanup.md#restore-after-the-device-number-changed).
2. Check that this is the right drive. Then scan it under the same volume name:

   ```sh
   pyvidsort scan /Volumes/SHOOT -r --volume SHOOT --profile light --confirm-root
   ```

Every clip gets a new ID. The scan moves your tags, ratings, notes, saved passages and decisions to it if the recording has not changed, and says how many moved. A Reject can need a new decision.

**The saved pictures do not move.** Save them again with step 3 before you unplug the drive. `pyvidsort cache prune --unused-frames` then lists old ones and shows the command that deletes only these. It keeps a picture if it cannot tell which clip it shows, for example one from an earlier version of pyvidsort. If you scanned several cards under one volume name, pictures of another card can be in this list. Read the [warning](../guide/library.md#clips-that-can-still-exist) first. A picture has no warning if the file in the list has the same file number, size and modification time. The content is not compared.

If labels stay behind, the scan says so. To see them, run `pyvidsort history --volume SHOOT`. [When a clip gets a new ID](../guide/scanning.md#when-a-clip-gets-a-new-id) explains the reasons. You can then label the clip again, or load the labels from the file that you saved in step 4:

```sh
pyvidsort tags import ~/SHOOT-labels.json --volume SHOOT --match-by-content --private --preview
pyvidsort tags import ~/SHOOT-labels.json --volume SHOOT --match-by-content --private --apply
```

**Do not scan the same drive under a second volume name.** The tool then refuses to clean it up, and no command removes a name.

If the drive now has another path, such as `/Volumes/SHOOT-1`, read [reconnect at a changed mount point](../guide/library.md#reconnect-at-a-changed-mount-point) first.

## How to undo

Reverse a tag with the batch ID from `Saved batch …`: `pyvidsort tag undo BATCH_ID --apply`. Remove all saved frames with `pyvidsort cache prune --max-mib 0`. You cannot undo that. No video file changes on this page.

## What the tool does not do

It cannot play a video from an unplugged drive. It does not recognize what is in the picture, so it finds only the words that you saved and the names of files and folders. It does not notice changes that somebody makes to the drive on another computer until you scan again.
