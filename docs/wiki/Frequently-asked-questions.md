# Frequently asked questions

## Safety

### Can the tool delete my videos by accident?

Searching, scanning and tagging never change a video. Files move only after you type a phrase for `quarantine`, and they are deleted only after you type another phrase for `purge`. For a whole clip, purge also needs an exact copy that stays on the same drive. One exception needs its own confirmation: the original of a clip that you trimmed in the browser.

This is not a reason to work without a backup. Cleanup is experimental, and power loss during a write has not been tested.

### Is quarantine a backup?

No. The files are in a hidden folder on the same drive. If the drive fails, they are lost too.

### Why is the drive still full after quarantine?

Quarantine only moves files on the same drive. The space comes back after `purge`, which cannot be undone. See [Free space on a USB drive](Free-space-on-a-USB-drive.md).

### Can I delete the folder `.pyvidsort-quarantine`?

No. It can hold the last copy. Use `restore` or `purge` instead of deleting by hand.

### Do my videos leave my computer?

The tool has no account and no upload. The browser pages run on your own computer, and the link works only there. Do not share the link while the session is open.

## Drives and files

### Which drives can I clean up?

APFS on macOS. Mac OS Extended worked in one small test. On exFAT and FAT32 you can scan, compare, tag and search, but the tool refuses to move files: `This volume lacks verified exclusive rename support. Review only.` Leave all files in place then, and do not reformat the drive. See [supported drives](../guide/cleanup.md#supported-drives).

### Does it work on Windows?

No. It runs on macOS and Linux.

### Which video files does it read?

Common files such as `.mp4`, `.mov`, `.mkv` and `.mts`. It also lists some raw camera formats such as `.braw` and `.r3d`, but cannot look into all of them. Such files can appear as unreadable. They stay untouched.

### What happens if a file with the same name already exists?

The tool never overwrites it.

- `organize` compares files of the same size byte by byte when you use `--apply`. It skips an exact copy with the words `(same content)`. Anything else gives the message `Not copied`. A preview does not compare the content.
- `restore` stops until you choose [Keep both files](Undo-a-cleanup-or-get-files-back.md#keep-both-files).
- An export or a plan stops with `… already exists, and pyvidsort does not replace it`. Choose a new name.

### When can I erase my camera card?

Only when every video on it is in two copies on two different drives, and you compared both copies in full with the card. A command that prints nothing proves nothing, and `Copied` alone is not enough. `organize` leaves out some files, such as raw formats and photos. They need a second full copy of the card. Follow [Copy a camera card into dated folders](Copy-a-camera-card-into-dated-folders.md#7-before-you-erase-the-card).

### Why does the scan end with a warning?

One unreadable file is enough. The tool names the file, protects it from cleanup and scans the rest. Open the file in a player to see if it is damaged. The protection ends when a scan with `--profile light` or `--profile deep` can read the file.

### What does `Another media job is running` mean?

The tool runs one job that reads video at a time. Wait until the other command ends, or stop it with Ctrl-C in its own window, and try again.

### Do I have to scan again?

Yes, after you add, move, rename or remove files, and after every quarantine or restore. A repeated scan is faster, because unchanged files are not examined again. Use the same folder and the same options each time.

### Why does a scan without `-r` stop?

`-r` includes the subfolders. If you forget it, the clips in subfolders would leave the list. So the scan stops and changes nothing:

```text
Error: This scan has no -r, so 3 clips in subfolders would leave the list of 'SHOOT' (0 with labels or a choice). Nothing was changed. Add -r to scan the subfolders too, or --no-recursive to list only the top folder.
```

Repeat the command with `-r`.

### What does "clips left the list" mean?

The scan no longer found these clips under their old names. This is normal after a quarantine, and after you moved, renamed or deleted files. If you did none of this, check the drive and your backup before you go on.

The labels stay saved, but `find` no longer shows them. A clip that you restore from quarantine gets them back at the next scan. A moved or renamed clip has to be marked again. [Scan again](../guide/scanning.md#scan-again) in the guide explains every reason that the scan can name.

### What does "changed location or identity" mean?

macOS gave the drive a new internal number, or the drive is at another path. Check that it is the right drive, and restore files in quarantine first. Then a scan with `--confirm-root` moves your labels to the new clip IDs. Read [When the connected drive is not recognized](Find-an-old-clip-with-the-drive-unplugged.md#when-the-connected-drive-is-not-recognized).

## Copies and decisions

### Why does the tool not find a copy that I can see?

Usually for one of these reasons:

- You marked one of the files Keep, Protected, Later or favorite, or saved a passage in it. Such clips never count as a saving. The report shows them first in their group, as `Keep … (excluded: creator hold)`.
- The clip is in a camera folder such as `DCIM`. The report says how many of these clips have an identical copy.
- The files look the same but have different content. An exported or resized version is a different file.
- The copies are on two different drives. A normal search compares files on one drive. The guide shows how to [compare two drives](../guide/duplicates.md#prefer-a-keeper-on-another-volume).

### What is the difference between an exact copy and a similar clip?

In an exact copy, every byte is the same. Similar means that a few still pictures look alike. Two different takes can reach a very high similarity, and takes of the same scene can be missed. A whole clip can only be purged if an exact copy stays.

### What do Keep, Protected, Later and Reject do?

| Decision | Meaning |
| --- | --- |
| Keep | You want this clip. It can be archived, and cleanup leaves it alone. |
| Protected | Something needs this clip, for example an editing project. Cleanup leaves it alone. |
| Later | You decide another time. Cleanup leaves it alone. |
| Reject | You do not need this file. It can go into a cleanup plan. Nothing moves yet. |

`pyvidsort decide CLIP_ID --undecided` removes the decision.

### Where are my tags?

In the work directory, which is the folder `.pyvidsort` in your home folder. They are not in the video files. Include this folder in your backup. To write your tags to a file, see [Hand picks over to an editor](Hand-picks-over-to-an-editor.md).

### Why did a restored file lose its tags?

Scan the drive again. The scan moves the labels to the restored file, except a Reject. If it could not check that this is the same recording, it says so, and `pyvidsort history --volume SHOOT` shows the old labels. See [Keep labels across a cleanup](Undo-a-cleanup-or-get-files-back.md#keep-labels-across-a-cleanup).

## Using the tool

### How do I install or update it?

Follow [getting started](../guide/getting-started.md). The guide also shows how to [update](../guide/getting-started.md#update-pyvidsort) and what to back up before.

### Which browser can I use?

Use Chrome or Chromium. [Firefox coverage](../guide/getting-started.md#which-browser-to-use) is limited to two guided trials. Safari is untested.

### Why does the terminal say `command not found: pyvidsort`?

The environment is not active in this window. Go to the `pyvidsort` folder and activate it:

```sh
cd pyvidsort
source .venv/bin/activate
```

### Do I need the terminal?

To start, yes. After `pyvidsort web --volume SHOOT --library`, you can search, tag, compare and decide in the browser. The terminal stays busy until you press Ctrl-C. The [library guide](../guide/library.md) describes the page.

### Where are my rejected clips on the cleanup page in the browser?

The page shows their number and size under **Rejected clips**. The clips are behind the button **Review batch and whole-clip rejects** on the same page. Select them there and choose **Verify selected**. The next steps are in [review a batch in the browser](../guide/cleanup.md#review-a-batch-in-the-browser).

### What is a clip ID and where do I find it?

It is the long code at the start of each line of `pyvidsort find`. Copy it completely.

### Does it save time?

Nobody has measured this yet with real creators. The tool shows hints and keeps records. You still watch and decide.

### Does it need artificial intelligence?

No. Suggestions from a local model are an optional extra. See [Get keyword suggestions from a local model](Get-keyword-suggestions-from-a-local-model.md).

### Where can I get help?

Look at [troubleshooting](../guide/troubleshooting.md) first. When you report a problem, use sample clips and `pyvidsort doctor --redact`. Do not attach your own videos, plan files, the private browser link or the folder `.pyvidsort`. See [ask for help](../guide/troubleshooting.md#ask-for-help).
