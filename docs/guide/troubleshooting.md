# Troubleshooting

Find the message that you see, then follow the remedy. The messages are the real
texts of pyvidsort. Names such as `SHOOT` and `/Volumes/SHOOT` stand for your own.

| Where it happens | Section |
| --- | --- |
| The command is not found, or an extra is missing | [Installation](#installation) |
| `scan` stops or reports a problem | [Scanning](#scanning) |
| Copies or similar takes are missing | [Finding copies and similar takes](#finding-copies-and-similar-takes) |
| A command refuses to start, or stops early | [Busy, paused and limited jobs](#busy-paused-and-limited-jobs) |
| The page does not open or a video does not play | [Browser](#browser) |
| A decision, a tag or a clip ID is refused | [Decisions and tags](#decisions-and-tags) |
| A plan, quarantine, restore or purge is refused | [Cleanup](#cleanup) |

If a message is about cleanup or recovery, stop first. Do not move, rename or delete
files in the `.pyvidsort-quarantine` folder, and do not delete the work directory.

## How a command ends

| Exit status | Meaning |
| --- | --- |
| 0 | Success. |
| 1 | A partial result. For example, one clip could not be read. The other results are usable. |
| 2 | The command did not run, or it stopped with an error. The text after `Error:` says why. |
| 130 | You stopped it with Ctrl-C. If you do this while `compare --audition` plays a sample, only the playback ends. The report follows, with status 0 or 1. |

`Cancelled.` or `The phrase did not match` at a cleanup prompt means that nothing was changed.
After `Cancelled.`, `purge` ends with status 1, and `quarantine` and `restore` with status 2.

To see the status of the last command, run `echo $?`.

## Installation

| What you see | Cause | What to do |
| --- | --- | --- |
| `command not found: pyvidsort` | The Python environment is not active in this terminal window. | Go to the `pyvidsort` folder and run `source .venv/bin/activate`. |
| `"setup.py" or "setup.cfg" not found. Directory cannot be installed in editable mode` | The pip of the macOS system Python 3.9 is too old for the option `-e`. | Install without `-e`, for example `python -m pip install .`. The option `-e` is only for people who change the code. |
| `This needs the quality extra.` | The command checks pictures and needs NumPy. | Copy the command after `Run:` in the message. It installs NumPy in the Python environment that pyvidsort uses. |
| `This needs the audio extra.` or `Analyze segments needs the audio extra.` | `rank`, the ranked browser review, **Analyze segments** and the sound checks need this extra. | Copy the command after `Run:` in the message. If the message has no command, your Python does not fit. The extra needs standard CPython 3.10 to 3.14. [Install pyvidsort again](getting-started.md#install-on-macos) with such a Python. |
| `This Python accepts no packages, so use a virtual environment.` | You started pyvidsort without installing it, and the Python of Homebrew or of your Linux system refuses packages. | Run the commands at the end of the message. Then start pyvidsort as the message says. |
| `FFmpeg is missing or does not start.` or `ffprobe is missing or does not start.` | FFmpeg is not installed, is damaged, or is in a folder that `PATH` does not name. | Do what the rest of the message says. Then repeat the command. After a change of `PATH`, start `pyvidsort web` again in the same terminal. |
| `ffprobe with fd protocol unavailable. Only file statistics were collected.` | ffprobe is missing, or this build cannot read a file that is already open. | See [FFmpeg with the fd protocol](getting-started.md#ffmpeg-with-the-fd-protocol). Then scan again with `--profile light`. |
| `This FFmpeg cannot read a file that is already open, because it has no fd input protocol.` | This FFmpeg build is too old or not complete. | See [FFmpeg with the fd protocol](getting-started.md#ffmpeg-with-the-fd-protocol). |
| `Technical sampling unavailable.` | The storage review cannot check picture quality without NumPy or FFmpeg. The message says which one is missing. The other results are usable. | Do what the message says. To compare copies and versions without it, use `--evidence visual`. |

## Scanning

| What you see | Cause | What to do |
| --- | --- | --- |
| Fewer clips than you expect, and no error | The scan reads only the top folder without `-r`. An `--exclude` pattern can also hide clips. | Repeat the scan with `-r`. See [what a scan includes](scanning.md#choose-what-to-include). |
| `This scan has no -r, so 2 clips in subfolders would leave the list of 'SHOOT'` | An earlier scan listed clips in subfolders, and they still exist. Nothing was changed. | Add `-r`. To list only the top folder, add `--no-recursive`. See [scan again](scanning.md#scan-again). |
| `Could not read the labels of the clips that left the list.` | The scan is complete, but `review.sqlite` in the work directory cannot be read. Another program can hold the file, your account can lack access, or the file is damaged. | Do not run a cleanup. Close other pyvidsort windows, check the access rights and scan again. Only if the message stays, move the file to a safe place, then put back `review.sqlite` from your [backup of the work directory](library.md#back-up-and-upgrade-the-catalog). An older backup lacks your latest labels. Until the file is back, cleanup and the library refuse. `restore` works without this file. |
| `review.sqlite is missing, but this work directory had labels.` The message can also say that the file `has no labels`, `belongs to another work directory or was made later` or `is not the file that was used last`. | pyvidsort cannot tell which clips you keep or protect. A scan is complete, but it moved no labels. | Put back `review.sqlite` from your backup. Without a backup, `pyvidsort tag accept-loss` shows what is lost and how to go on. See [if your labels are missing](library.md#if-your-labels-are-missing). |
| `Could not read the labels, so none moved to the new clip IDs.` | The same. | The same. Then scan again. The scan then [moves the labels](scanning.md#when-a-clip-gets-a-new-id). Labels that an earlier version of pyvidsort saved can stay behind. The scan reports them, and `pyvidsort history --volume SHOOT` lists them. |
| `database disk image is malformed` or `file is not a database` | A file in the work directory is damaged. Earlier versions of pyvidsort could cause this on a Mac that lost power. The message names the file after `Damaged in the work directory:`. | Move no file that the message does not name. First copy the whole work directory. Move a damaged `catalog.sqlite` out of the work directory, with `catalog.sqlite-journal` if it exists, and scan each drive again. Your labels and decisions are in other files and stay. For `review.sqlite`, follow the row for `Could not read the labels of the clips that left the list.` Move a damaged `label-record.sqlite` away only if `review.sqlite` is there and has your labels. The next command that reads them makes it again. Do not move or replace the recovery journal `cleanup.sqlite`, because an older one can lose clips in quarantine. |
| `The change was saved, but the drive with the work directory did not confirm that it stored it.` | pyvidsort saved the change, but the drive reported an error directly after it. The drive can be disconnected or failing. | Do not put back an older file. Check the drive. Then look whether the change is there, for example with `pyvidsort find`. |
| `1 clip has a damaged catalog entry: 'clip.mp4'.` | pyvidsort cannot read what it saved about this clip. `find` lists the clip without its labels, or not at all. Exports, archives, tag suggestions and changes to a collection leave it out. The command ends with status 1. In the browser, a number that depends on this clip can be `Unknown`. Your files and your saved labels are not affected. | Scan the named volume again with the same options as before. The scan reads the clip again and repairs the entry. If the file has not changed, its labels are back. Then do what the message says. You can repeat the command, and a saved passage is not added twice. Add `--resume` to an archive. Give an export another file name, because it never replaces a file. |
| `1 clip has damaged labels: 'clip.mp4'.` | pyvidsort cannot read the tags, the choice and the holds that you saved for this clip. The scan is complete, and it leaves these labels as they are. | See [Decisions and tags](#decisions-and-tags). A new scan does not repair labels. |
| `… does not exist. Check the path.` | The drive is not connected, or the path is different. | Check the path. On macOS run `ls /Volumes`. |
| `Choose a real folder, not a symlink` | The path is a link to another folder. | Use the path of the real folder. |
| `Choose separate, non-overlapping work and source folders` | The [work directory](glossary.md#files-and-drives) is inside the folder you scan, or the other way round. | Scan a more specific folder, or choose another work directory with `--work-dir`. |
| `'SHOOT' changed location or identity.` | The name `SHOOT` belongs to another folder or drive in your catalog. | Check that it is the right drive. Then follow [when a drive moves or looks different](scanning.md#when-a-drive-moves-or-looks-different). |
| `Recover pending quarantines before changing this volume mapping.` | Files of this volume are still in quarantine. | [Restore them first](cleanup.md#restore-after-the-device-number-changed). For another drive, use a new `--volume` name. |
| `Unreadable or unsupported video` | ffprobe cannot read the file. It can be damaged or incomplete, or FFmpeg does not know the format. | Play the file. Copy it again from the card if you can. The other clips are not affected. |
| `Thumbnail only` or `No recognized video stream` | The file holds only a small picture, or no video track that FFmpeg knows. The scan ends with status 1, but its list is usable. | The same. |
| `Probe timed out` | ffprobe took longer than 5 seconds with `light` or 20 seconds with `deep`. | Scan again. For a slow drive, use `--profile deep`. |
| `Permission denied. Check the file's access rights and rescan.` | Your account cannot read this file. | Change its access rights and scan again with `--profile light`. The other clips are not affected. |
| `Not checked since a scan could not read it. Scan with --profile light` | An earlier scan could not read this clip. The file has changed since, but no scan has read it. | Repeat your scan command with `--profile light`. If the message names ffprobe, install FFmpeg first. If it names a `.lock`, `.tmp` or `.part` file, wait until the recording is finished and this file is gone. See [a clip that could not be read](scanning.md#a-clip-that-could-not-be-read). |
| `This account has no access to …` with a folder name | Your account cannot open a folder, so the scan is incomplete. | Change the access rights, or leave the folder out with `--exclude 'folder'`. The scan prints both commands. |
| `File changed since inventory` or `File changed during read` | Something wrote to the file during the scan. | Wait until the recording or copy is finished. Then scan again. |
| `Drive identity changed during scan`, `Directory identity changed during inventory.` or `Inventory ended before all selected folders were visited.` | The drive was disconnected, or folders changed. | Reconnect the drive and repeat the same scan. Your earlier list is still there, see [when a scan stops early](scanning.md#when-a-scan-stops-early). |

`Protected` and `Recording issue` are not errors. They explain why pyvidsort leaves a
clip out of the savings. See [why a recording is
protected](scanning.md#why-a-recording-is-protected).

## Finding copies and similar takes

| What you see | Cause | What to do |
| --- | --- | --- |
| `Unknown volume 'SHOOT'.` | The catalog has no volume with this name. Upper and lower case matter. | Run `pyvidsort catalog stats` to see the names. Scan a new folder first. |
| `Volume 'SHOOT' is offline.` | The drive is not connected, or another folder or drive is at its path. | Connect the drive and repeat the command. If the folder has another place now, see [when a drive moves or looks different](scanning.md#when-a-drive-moves-or-looks-different). |
| `The last scan of volume 'SHOOT' is incomplete.` | A folder could not be read, or the scan stopped early. The message says which. | Run one of the commands that the message prints, see [when a scan stops early](scanning.md#when-a-scan-stops-early). |
| `Missing duration. Run scan --profile light` | The clip was only listed. | Scan again with `--profile light`. |
| `The file records no usable duration.` | The file is a stream or an unfinished recording. Another scan does not help. | [Write a repaired copy](duplicates.md#a-clip-without-a-duration) to a new file and scan that copy. |
| `Compare at least two distinct --clip paths.` | You named one clip. | Name two clips or more, or leave out `--clip`. |
| `Unknown catalog path. Use --clip with an exact relative path.` | The path is not in the catalog. | Use the path as `pyvidsort find --volume SHOOT` prints it, relative to the scanned folder. |
| `--originals, --samples, --clip, --aligned and --force require --similar` | These options are not for exact copies. | Add `--similar`. |
| `Choose distinct, non-overlapping scan roots for exact comparison.` | The two volume names stand for the same folder, or one folder is inside the other. | Compare two separate folders. |
| `Could not refine the start of the match at 4.500 s.` or `Could not refine the end of the match at 12.000 s.` | `compare --overlap` found a match but could not read the extra pictures next to it. | If the report shows the match, you can use it. That start or end is less exact, so watch the clip there. |
| `Local audio playback failed. Check ffplay and audio output.` | `--audition` could not play the sound. A reason can follow, for example that ffplay could not open the sound output. The rest of the report is complete. | Install FFmpeg with ffplay and check the sound output. Close another program that may hold the sound device. Or leave out `--audition` and play both clips yourself. |
| `Volume 'SHOOT' disconnected. Rescan before comparing.` | The drive went away during the comparison. The report is empty on purpose. | Reconnect, scan and compare again. |

### A copy is missing from the exact report

No error, but the list is empty or too short? Check these causes:

- **The copy is protected.** Files in camera card folders such as `DCIM`, files with
  sidecar files and raw formats form no group and count for nothing. The report shows how
  many clips are `excluded` for each reason, and how many of them have an identical copy.
  Add `--json` to see all names.
- **You put a clip on hold.** A clip that you marked as Keep, Protected, Later or
  favorite is excluded too, with the reason `creator hold`. The report shows it as the
  file to keep, with [its copies](duplicates.md#copies-of-a-clip-that-you-keep).
- **An excluded clip was not compared.** The report gives the number and the cause, for
  example a limit, `--backup`, `--skip-excluded` or
  [damaged labels](#decisions-and-tags). Such a clip can have a copy.
- **The files are not identical.** A re-export, or a copy with changed metadata, has
  other bytes. Try [`duplicates --similar`](duplicates.md#dji-previews-and-visual-comparison).
- **The copy is on another volume.** Use
  [`--keeper-volume`](duplicates.md#prefer-a-keeper-on-another-volume).

### Similar takes are missing or wrong

`with insufficient frames` counts clips that are too short, too dark or too even for
a comparison, or that have few complete pictures (keyframes). The report names them. If it
suggests `--aligned`, run that command. Otherwise compare these clips by eye. Other causes
are in [what the comparison can miss or
confuse](duplicates.md#what-the-comparison-can-miss-or-confuse).

### The search reached its limit

| What you see | Cause | What to do |
| --- | --- | --- |
| `Candidate cap reached.` in `redundancy` or `rank` | A clip has very many similar passages, for example a loop or a repeated movement. For each clip, only the 128 time shifts with the most similar pictures are tested. The message names the clips and how many time shifts were not tested. | The matches shown are valid. Other clips in the same check take room below the limit. If fewer clips test more, the message names the clips and gives a command for one clip or two. Run it, and do the same for the other named clips. Not every pair is tried, so another pair can test more. No option raises the limit for a clip that reaches it alone. Shorter parts do not help either: in a test, more time shifts went untested. Watch such a clip for repeats. |
| `Candidate window exceeded 64.` in `duplicates --similar` | More than 64 clips have a similar length. | The pairs shown are valid. Compare two of the named clips directly with the command in the message. |

Both end with [status 1](commands.md#exit-status), because the result is not complete. The
limits keep the time and the memory small, and no option raises them.

## Busy, paused and limited jobs

| What you see | Cause | What to do |
| --- | --- | --- |
| `Another media job is running. Wait and retry.` | Only one pyvidsort command can read media at a time. | Wait for the other command, or stop it with Ctrl-C in its window. |
| `This catalog is busy.` | A command or an open browser page is using this work directory. | The terminal waits up to one second. Let the current job finish, then try again. |
| `The work directory's drive is full.` | The catalog could not prepare its first label. | Free space on the drive holding the work directory, then save the label again. |
| `Paused. Remove the work directory's pause file and rerun.` | There is a file named `pause` in the work directory. | Run `rm ~/.pyvidsort/pause`, then repeat the command. |
| `The limit of --max-seconds is reached` or `The limit of --max-bytes is reached` | The job hit this limit. The result is incomplete. In JSON the text is `Time budget reached` or `Media byte budget reached`. | Repeat the command with a higher limit. |
| `Work disk free-space floor reached` | The disk with the work directory has less free space than `--min-free-mib`. | Free up space on that disk, or use a lower value. |
| `Saved reference frames leave no room for another one.` | The frames you saved fill the limit. No saved frame was deleted. | Use the higher `--cache-mib` from the message. If you no longer need some frames, you can [delete frames](library.md#save-a-private-reference-frame) instead. |
| `Saved reference frames use 135,266,304 bytes, more than the limit for saved pictures.` | Only a note. The job runs and the frames are kept. | Nothing to do. To free the space, [delete frames](library.md#save-a-private-reference-frame). |
| `3 of 12 pictures were not kept` | `--cache-samples` found no room for some pictures. The results do not change. | Nothing to do, unless you want to reuse the pictures. Then run the command again with the `--cache-mib` from the message. In a batch job, set `cache_mib` in the job file. You do not need to delete saved frames. |
| `Unsupported catalog version` | A newer pyvidsort wrote this catalog. | [Update pyvidsort](getting-started.md#update-pyvidsort). To go back, you need a [backup of the catalog](library.md#back-up-and-upgrade-the-catalog). |
| `Unsafe local media worker lock.` | The empty file `/tmp/.pyvidsort-worker-...` was changed. | Stop all pyvidsort commands. Look at the file before you remove it. It must be empty and belong to you. |

## Browser

| What you see | Cause | What to do |
| --- | --- | --- |
| `Open the private workspace link.` or `Open the private link printed by pyvidsort.` | The address has no access key. | Copy the full link from the terminal, including the part after `#`. |
| `Local session only` | You typed `localhost`, or opened the page through another address. | Use the link as printed. It starts with `http://127.0.0.1`. |
| A button, a dialog, a key or playback does not work in Safari or Firefox | Only Chrome and Chromium have full workflow checks. | Open the same link in Chrome or Chromium. See [which browser to use](getting-started.md#which-browser-to-use). |
| The page does not open on another computer or phone | The page is only for the computer that runs pyvidsort. | Open it on that computer. |
| `Address already in use` | Another program uses the port that you set with `--port`. | Leave out `--port`, or choose another number. |
| `Session expired. Restart review.` | A session ends after eight hours. | Run the `web` command again and open the new link. Your marks are saved. |
| `New volume. Supply --scan-folder with the video folder to scan.` | The catalog has no volume with this name. | Check the name, or add `--scan-folder /Volumes/SHOOT`. |
| `Unknown volume. Check the name and work directory.` | The same. You can also have another work directory than before. | Check the name with `pyvidsort catalog stats`, and check `PYVIDSORT_HOME`. |
| `The catalog points to another drive. Restart the workspace.` | The folder after `--scan-folder` is not the folder that belongs to this name. | Use the right folder, or a new `--volume` name. |
| `Use --scan-folder with --workspace.` | The option works only in the workspace. | Add `--workspace`. |
| `Drive offline or replaced. Reconnect and restart review.` | The drive is not connected at the same place. | Reconnect it and start the command again. |
| `The catalog was rescanned. Restart review.` or `Queue changed. Rebuild the ranking.` | A scan ran after you opened the page. | Start the `web` command again. |
| `Media unavailable or changed. Rescan and restart.` | A file was moved, changed or disconnected. | Reconnect the drive, scan again and restart. |
| `The workspace is busy. Close active playback or wait and retry.` | A scan or analysis is running, or a video is still loading. | Wait, or stop playback in other tabs. |
| `This decision changed in another tab. Reload to review it.` | The page shows an old state. | Reload the page. |

### A video does not play

Many camera formats do not play in a browser. The file is not broken.

- In the comparison window, choose **Compatible**.
- In the ranked review, choose **Compatible preview** above the players.

pyvidsort then makes a short preview with FFmpeg, so expect a pause. If you see
`Preview queue is full. Retry in a moment.`, wait and try again. The preview needs
FFmpeg with the `fd` protocol. If no preview works, play the original in your usual
video player.

## Decisions and tags

| What you see | Cause | What to do |
| --- | --- | --- |
| `Unknown, repeated, changed or offline clip. Search again.` | The clip ID is wrong or old. A clip gets a new ID when the file changes. | Run `pyvidsort find --volume SHOOT` and use the new ID. If the old ID still has a hold, the message names the command that ends it. |
| `… is still the recording with this hold.` | You want to end a hold of an earlier version, but the file has not changed. | Scan the volume again. Then take back the hold on [the clip in the list](library.md#what-blocks-cleanup). |
| `The list has a damaged entry for 'clip.mp4'` | A hold blocks cleanup, or you want to change it, but pyvidsort cannot tell which file has it. | Scan the named volume again. |
| `1 of 12 rows does not match exactly one clip` | You import labels by content, and a clip of the file has several identical copies on the drive, or none. pyvidsort does not guess which copy gets the labels and the hold of saved ranges. | Import the clear rows and choose a clip for the others. See [a drive with identical copies](library.md#import-labels-for-a-drive-with-identical-copies). |
| `1 of 12 rows is for a rejected clip` | The clip of this row has a Reject, so it cannot get the hold of saved ranges. | Copy the command from the message that takes back the reject, or import the other rows with `--skip-unclear`. |
| `1 clip has damaged labels: 'clip.mp4'.`, `Damaged labels of 'clip.mp4'.` or `1 of 12 rows is for a clip with damaged labels` | pyvidsort cannot read the tags, the choice and the holds of this clip in `review.sqlite`. One of them can be a hold, so the clip counts as protected, and no command changes its labels. `find` shows its choice as `unknown`. Exports, archives, tag suggestions and changes to a collection leave it out. The command ends with status 1. All other clips work as before. | Stop all jobs and copy `review.sqlite` to a safe place. Then put back `review.sqlite` from your [backup of the work directory](library.md#back-up-and-upgrade-the-catalog). An older backup lacks your latest labels for all clips. `pyvidsort history CLIP_ID` lists the earlier entries of this clip that can still be read. |
| `Damaged history entry of 'clip.mp4', so this change cannot be undone.` | pyvidsort cannot read the labels from before this change. If the clip was changed again later, it also needs those from after this change. You can still undo later changes, but no earlier ones. | Change the labels with `tag` or `decide`, or put back `review.sqlite` from your [backup of the work directory](library.md#back-up-and-upgrade-the-catalog). |
| `1 clip has a damaged suggestion: 'clip.mp4'.` or `Damaged suggestion of 'clip.mp4'.` | pyvidsort cannot read which model made this suggestion, and from which moments. Your labels are not affected. | Run `suggest-tags` again for this clip. It replaces the suggestion if you have not reviewed it yet. You can also dismiss it. |
| `Reconnect the same volume and finish a scan first.` | You can search while the drive is away, but not change a clip. | Connect the drive and finish a scan. |
| `Metadata changed. Refresh before editing.` | The clip was changed in another window. | Search again or reload the page, then repeat the edit. |
| `The collection 'best' already exists. It did not change.` | You save a search under a name that is in use. | Use another name. To replace the filters under this name with the ones you just gave, run the command from the message. |
| `Unknown collection 'bset'.` | No saved search has this name. The name has a typing mistake, or the search was renamed or deleted. | Use one of the names in the message, or run `pyvidsort collection list`. |
| `--collection is empty, so the command did nothing.`, also with another option or with `has only spaces` | The option has no value. In a script, the variable is probably not set. Without this check, the command could use all clips. | Give the option a value. To search or export all clips, leave the option out. See [options without a value](commands.md#options-without-a-value). |
| `argument --dest: the path is empty, so the command did nothing.`, also with another option | A folder or a file has no name. In a script, the variable is probably not set. | Give the path. For the current folder, write a dot. |
| `PYVIDSORT_HOME is empty, so the command did nothing.` | The variable for the work directory is set, but to an empty text. | Set it to your work directory. To use `~/.pyvidsort`, run `unset PYVIDSORT_HOME`. |
| `The name of a new volume needs more than spaces, so nothing was scanned.` | You scan a folder for the first time, and its name or the text after `--volume` has only spaces. | Add `--volume NAME` with a name that you can read. |
| `The collection 'best' has no value for --project, so nothing used it.` | An earlier version saved this search with an empty option. It could find more clips than you want. | [Replace or delete this saved search](library.md#change-or-delete-a-saved-search). |
| `The name favorites has two meanings here, so nothing was copied.` | You have a saved search with the name `favorites`, and `archive` also uses this name for the clips that you marked as favorites. | Use `--favorite` for the clips that you marked, or `--saved-search favorites` for the saved search. |
| `The collection 'best' is saved for the volume 'A', not for 'B', so nothing used it.` | The saved search has a volume, and `--volume` names another one. The command would use clips that the search does not find. | Leave out `--volume`, or save the search again [without a volume](library.md#change-or-delete-a-saved-search). To look at the other volume first, use `pyvidsort find --collection best --volume B`. |
| `The filters of the collection 'best' are damaged or unknown` | pyvidsort cannot read the saved filters, or another version saved them. Nothing used them. | [Replace or delete this saved search](library.md#change-or-delete-a-saved-search). |
| `Keep an exact survivor. A unique rejection needs explicit acknowledgment.` | You reject a clip that has no other exact copy, or you already rejected the other copies. | Keep one copy. For a clip that exists only once, read [quarantine a last copy](cleanup.md#quarantine-a-last-copy) first. |
| `A creator decision, favorite, project hold or saved range protects this path.` or `Release the favorite, project hold or saved ranges before rejecting.` | You put this clip, or an earlier file at the same path, on hold. | Check why. To take back the hold, see [what blocks cleanup](library.md#what-blocks-cleanup). If the message names an earlier file, see [a hold of an earlier file](library.md#end-a-hold-of-an-earlier-file). |
| `A protected or retained recording cannot be rejected.` | The scan [protects](scanning.md#why-a-recording-is-protected) this clip, for example because it is in a camera card folder or has a sidecar file. Or the clip is on hold, or a scan could not read it. | Leave the clip in place. If the message names `--profile light`, [scan it again](scanning.md#a-clip-that-could-not-be-read). To take back a hold, see [what blocks cleanup](library.md#what-blocks-cleanup). |
| `This recording has no duration.` | You cannot save a time range without a duration. | Scan with `--profile light`. If that does not help, [repair the file](duplicates.md#a-clip-without-a-duration). |

## Cleanup

A refusal means that pyvidsort could not prove that a step is safe. Do not repeat the
step by hand with Finder or `mv`. Cleanup is experimental, power loss during a write
is untested, and you need a separate backup.

| What you see | Cause | What to do |
| --- | --- | --- |
| `This volume lacks verified exclusive rename support. Review only.` | The drive cannot move a file safely. The tested FAT32 drive and exFAT disk image on macOS do this. | Use this drive for review only. See [supported drives](cleanup.md#supported-drives). |
| `The volume is read-only.` or `The recording folder or volume is read-only.` | The drive or folder does not allow changes. | Check the write protection of the card or drive. |
| `No pending reviewed rejects or segment cuts on this volume.` | You have not rejected or marked anything for the plan. | [Review first](cleanup.md#step-1-review). |
| `Preview only. Start a write-enabled session to apply or undo.` or `Cleanup is in preview mode.` | You started the page without permission to move files. | Check the plan. Then see [the same steps in the browser](cleanup.md#do-the-same-steps-in-the-browser). |
| `Protected since the review: 1 of 2 recordings in this plan.` or `'clip.mp4' is protected (companion). Change its decision before cleanup.` | A scan protected a clip after you rejected or marked it, for example because of a `.keep` file or a [Sony metadata file](scanning.md#sony-metadata-files). | Run the command that the message prints, or plan the other clips with `--clip`. A new scan alone does not help. See [why a plan is blocked](cleanup.md#why-a-plan-is-blocked). |
| `Changed on disk since the scan: 1 of 2 recordings in this plan.` or `'clip.mp4' changed since its review. Rescan, then review it again.` | The file was changed, moved or deleted after the scan, or you cannot open it. | Scan again and review the clip again. The old decision does not count for the new version. |
| `Source is missing, linked or on another drive.` | A clip of the plan is no longer at its place, or it is a link or on another drive. | Scan again, then make a new plan. |
| `Companion file or recording lock present: 'C0001M01.XML'.` | This sidecar or lock file was added next to a clip after the last scan. | Leave both files in place and take back your decision on the clip, or plan the other clips with `--clip`. The file protects the clip. If you move it to a new empty folder, this protection ends and the next plan can take the clip. `Hold marker present` means the same for a `.keep` or `.protect` file. |
| `1 file looks like part of a clip, but its name does not match any clip.` | A sidecar file has a name that is close to a clip, for example `C0001M01 2.XML` next to `C0001.MP4`. pyvidsort cannot tell if it belongs to the clip and does not touch it. | Check the file. See [files that look like part of a clip](scanning.md#files-that-look-like-part-of-a-clip). |
| `Companion or hold present at the former path.` | A sidecar or marker file of a quarantined clip is still at the old place, for example `C0001M01.XML` for `C0001.MP4`. | [Restore the clip](cleanup.md#step-4-restore) to keep the files together. |
| `A cut overlaps a Keep mark or a reference range.` | You want to cut a part that you marked as Keep, or that is the reference of a match. | The message names the mark and the command that ends it. See [end a mark](browser-review.md#end-a-mark-of-an-earlier-version). |
| `'clip.mp4' must stay. A saved Keep range protects this recording.` | A Keep mark or the reference of a match protects the clip. The review does not show the mark if the clip changed after it. | Run the command from the message. It shows the mark, and with `--apply` it ends it. See [end a mark](browser-review.md#end-a-mark-of-an-earlier-version). |
| `Reviewed source, LRF or reference changed. End these marks, then review again.` | The clip of a mark is the same, but its LRF file or its match changed. No plan of this volume works. | Run the command from the message for each mark. Then review the passage again. |
| `Volume 'INBOX' has a damaged review mark.` or `Unmapped older segment decision.` | pyvidsort cannot tell what this mark protects, so it stops every cleanup. | Go back to a [backup of the work directory](library.md#back-up-and-upgrade-the-catalog), or end the mark with the command from the message. After that, nothing protects its passage. |
| `This recording is a survivor for an earlier quarantine: 'clip.mp4'.` or `No independent live survivor would remain for 'clip.mp4'.` | This file is the last live copy, or the plan has every copy. | The message names the other copies and prints a command for each. See [keep a live original](cleanup.md#keep-a-live-original). |
| `Recording belongs to ambiguous volume roots. Volume 'INBOX' can hold or protect it too.` | The same file is in your catalog under two volume names, or you moved it from one registered folder to another. | The message names the other volume and its folder, and prints the commands. Check the clip there. If you moved the clip, scan the old folder again. If the other drive is gone for good, [retire its volume](cleanup.md#retire-a-volume). If a purge stopped, restore the clip first. See [overlapping folders and copied drives](cleanup.md#overlapping-folders-and-copied-drives). |
| `'clip.mp4' must stay. Volume 'OLD' was retired, and a creator decision, favorite, project hold or saved range on 'clip.mp4' there still protects this file.` | You [retired a volume](cleanup.md#retire-a-volume), but its holds still count for the same file. | If you no longer need the protection, run the command from the message. It shows the hold, and with `--apply` it ends it. |
| `Volume 'NAS' can hold or protect this recording too. Its folder '/Volumes/NAS/footage' cannot be checked: no answer within 10 seconds.` | The other volume can have this clip or a protection of it, but its drive or network share does not answer. | Connect it again and repeat the step. If you never can, [other drives and network shares](cleanup.md#other-drives-and-network-shares) shows the way out and its cost. |
| `Volume 'NAS' at '/Volumes/NAS/footage' did not answer: no answer within 10 seconds.` | The drive or network share is listed as connected, but does not react. The result leaves out its clips or shows them as in the last scan. | Connect it again and repeat the command, or name another volume with `--volume`. See [a volume that does not answer](library.md#a-volume-that-does-not-answer). |
| `This needs volume 'NAS'. Its folder '/Volumes/NAS/footage' cannot be checked: no answer within 10 seconds.` | The command needs clips on a drive or network share that does not react. It changed and copied nothing. | The same. |
| `'v/clip.mp4' and 'w/clip.mp4' are two paths of the same file.` or `'v/clip.mp4' is the same file as 'w/clip.mp4', and a creator decision, favorite, project hold or saved range protects it there.` | A folder is mounted twice below the folder that you scan, or you renamed a folder with a protected clip. | If a purge stopped, restore the clip first. Leave one of the two folders out of the scan. See [a folder mounted twice in one volume](cleanup.md#a-folder-mounted-twice-in-one-volume). |
| `Volume 'INBOX' has a damaged catalog entry. Scan it again before cleanup.`, also with the name of a clip, or `Damaged catalog entry of 'clip.mp4' on volume 'INBOX'.` | pyvidsort cannot read what it saved about this volume or clip, so it cannot check its protections. | Scan the named volume again. If the message names a recovery journal entry, also one that `no longer names the copy that must stay`, follow [a damaged journal entry](cleanup.md#a-damaged-journal-entry), because an older backup can lose clips in quarantine. |
| `Damaged labels of 'clip.mp4'. Such a clip counts as protected.` | pyvidsort cannot read the labels of this clip, so it cannot tell whether you put it on hold. The clip stays where it is, and it does not count as the copy that remains. | See [Decisions and tags](#decisions-and-tags). To clean up other clips now, leave this one out of the plan. |
| `The saved state of the hold on 'clip.mp4' is damaged` | The clip has a favorite, a hold, a saved range or a Keep, Protect or Later choice in `review.sqlite`, but pyvidsort cannot tell for which version of the file. | Scan the named volume again. If the message comes back, put back `review.sqlite` from your [backup of the work directory](library.md#back-up-and-upgrade-the-catalog). |
| `Plan, volume, decisions or survivor changed. Review again.` | Something changed after you made the plan. | Make a new plan with a new file name. |
| `Plan consumed. Inspect restore history and rescan.` | Every plan works once. | Look at `pyvidsort restore --volume SHOOT --history`, scan and make a new plan. |
| `Unknown or modified plan. Generate a fresh plan in this catalog.` | The file was changed, or it comes from another work directory. | Make a new plan. |
| `Insufficient free space for this edit and safety reserve.` or `Insufficient staging space and reserve.` | A new edit needs space on the drive, plus a reserve of 64 MiB. | Make room in another way first. |
| `Approval requires a local interactive terminal.` | The command waits for a typed phrase and cannot ask you. | Run it in a normal terminal window, without `--json` and not in a script. |
| `Confirmation invalid, used or expired. Refresh the preview.` | The preview is too old, or you used it already. | Open the preview again and read it again. |
| `Recover interrupted operations first. This volume has 1.` | An earlier quarantine, restore or purge did not finish. | Run the command that the message prints. It only shows a preview or the history. Then follow [finish an interrupted operation](cleanup.md#finish-an-interrupted-operation). |
| `Journal entry … is damaged.` or `New plans and purges on this volume stay blocked` | pyvidsort cannot read an entry in the cleanup journal. | Restore other clips as usual. To find the file of this entry and end the block, follow [a damaged journal entry](cleanup.md#a-damaged-journal-entry). |
| `The journal entry of 'clip.mp4' has a damaged file state, so its protections cannot be checked.` | An entry in the cleanup journal has lost the state of the clip, or names that of another file. A purge could miss a protection of the clip. The message names each one that pyvidsort still finds, but there can be more. | [Restore the clip](cleanup.md#step-4-restore) and scan the volume. **Before you reject the clip again, decide whether you want to keep it,** because a protection can be lost without another warning. To keep it, find its ID with `pyvidsort find --volume SHOOT --path clip.mp4` and run `pyvidsort decide CLIP_ID --protect`. |
| `A damaged journal entry was retired after the last scan, or review.sqlite is older than that.` or `Their decisions are too old for a cleanup.` | You [retired a damaged entry](cleanup.md#retire-the-entry). It could have protected any clip on this volume, so older decisions do not count. | Scan the volume. Then clear each named decision with the printed command, look at the clip and decide again. |
| `The device number at this path changed.` | The system gave the drive a new number, or it is another drive. | Follow [restore after the device number changed](cleanup.md#restore-after-the-device-number-changed). |
| `The original folder of 'day/clip.mp4' is missing.` | The folder of the clip was deleted after the quarantine. | Create the folder that the message names, then repeat the restore. |
| `The phrase did not match, so nothing was removed.` | You typed another phrase than the one that the purge showed. Each phrase works only once. | Start the purge again and type the new phrase. |
| `Original path occupied or missing. Resolve the conflict before Undo.` | Another file has the old name. | Follow [resolve a name conflict](cleanup.md#resolve-a-name-conflict). Never overwrite a file that you do not know. |
| `'v/clip.mp4' is not in its quarantine folder` | Someone moved the clip out of quarantine by hand. | Move the file back to its old path and [restore it](cleanup.md#if-a-file-is-not-in-its-quarantine-folder-any-more). |
| `The file is missing after an interrupted purge.` | A purge stopped after it removed the file, or someone moved the file. | Follow [close a purge whose file is missing](cleanup.md#close-a-purge-whose-file-is-missing). |

If files are missing or you lost the work directory, stop writing to the drive. Then
follow the [recovery runbook](../results/macos-validation.md#recovery-runbook).

## Ask for help

Read [how to get help](../../.github/SUPPORT.md). Include these details:

```sh
pyvidsort doctor --redact
pyvidsort --version
git rev-parse --short HEAD
```

Run the last command in the `pyvidsort` folder. Many commands also accept `--redact`
and then print only counts and totals. Read the output before you share it. Never share
footage, catalog files, plan files or the private browser link.

For messages about copying files, see [organize
copies](organize-copies.md#if-the-copy-stops). For keyword suggestions, see [local
tags](local-tags.md).
