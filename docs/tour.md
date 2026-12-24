# Picture tour

This page shows pyvidsort in nine still pictures. It tells the same story as the
animation on the front page, at your own speed.

The pictures come from the real tool. The clips are simple generated scenes, so
that you can recognize a copy at once. The orange outlines and the text around
the pictures are not part of the tool.

In the commands, `/Volumes/SHOOT` is the drive with your clips. `--volume SHOOT` is
the name that pyvidsort remembers it by. Replace both with your own. Do
[step 9](#9-try-it-on-a-few-copies-first) first if pyvidsort is not installed yet.

## 1. Too many clips? Some may be copies

![Slide 1. Eight small pictures of clips with their file names. The beach and the city in the folder old-copies are marked Copy. Two mountain clips with a balloon in different places are marked Similar.](assets/tour-1.png)

A drive collects copies, and several takes of the same scene. This demo drive has
eight clips. Two of them are copies. Two others show the same scene and look alike.
This step needs no command.

## 2. Scan the drive. Nothing on it changes

![Slide 2. Two parts of the workspace page. Part 1, Click: the button Scan drive is outlined. Part 2, Done: the message says Scanned 8 clips, 0 errors and 0 warnings.](assets/tour-2.png)

Start the workspace, open the private link that it prints in
[Chrome or Chromium](guide/getting-started.md#which-browser-to-use) and click **Scan drive**.
The scan only reads your clips. The list of clips stays on your computer.

```sh
pyvidsort web --workspace --volume SHOOT --scan-folder /Volumes/SHOOT
```

The terminal stays busy while the workspace is open. Press Ctrl-C there to stop it. To
run another command on this page, stop the workspace first, or open a second terminal,
go to the `pyvidsort` folder and run `source .venv/bin/activate` again.

## 3. It finds exact copies for you

![Slide 3. Two equal beach pictures with the words same as between them. Below, a row of the storage review says Exact copy, lists day1/beach.mp4 and old-copies/beach.mp4, and says Full byte comparison matched.](assets/tour-3.png)

An exact copy has the same content from the first byte to the last. In the workspace,
click **Review storage**, then **Build queue**. In a terminal, use this command:

```sh
pyvidsort duplicates --volume SHOOT --exact
```

## 4. Compare similar takes side by side

![Slide 4. Two players next to each other. The left one shows take 1 of the mountains, the right one take 2 with the balloon in another place. The Play button below them is outlined.](assets/tour-4.png)

Under **Evidence**, choose **Exact + visual** and build the queue again. Similar clips
appear as **Possible version**. Click **Compare recordings**, then watch and listen to
both. The tool compares only a few pictures of each clip, so the decision is yours.

This search misses many similar takes: it only compares clips of almost the same length,
and a different framing can hide a match.

```sh
pyvidsort duplicates --volume SHOOT --similar
```

## 5. Mark what to keep. No file moves

![Slide 5. The two beach clips with their buttons Keep, Later, Protect and Reject. The left clip has the status keep, held. The right clip has the status reject.](assets/tour-5.png)

Click **Keep**, **Later**, **Protect** or **Reject** below a clip. A mark is only a note
in the catalog on your computer. You can also answer in a terminal, clip by clip:

```sh
pyvidsort review --volume SHOOT --interactive --resume
```

## 6. Find a shot with the drive unplugged

![Slide 6. The library with the keyword sea in the search form. It finds day1/beach.mp4 with the status Offline. A saved picture of the beach is on the right.](assets/tour-6.png)

Add keywords to your clips in the [library](guide/library.md). You can search them later
without the drive. If you save a picture of a clip, you can look at that too.
You need the drive again to play the clip.

```sh
pyvidsort find --volume SHOOT --tag sea --include-offline
```

## 7. Cleanup moves files aside. You can undo it

![Slide 7. Two cards. Card 1, Move: old-copies/beach.mp4 goes to the quarantine folder, and the verified exact survivor is day1/beach.mp4. Card 2, Undo: the button Undo cleanup is outlined.](assets/tour-7.png)

Cleanup moves the rejected clips into a quarantine, a hidden folder on the same drive.
This frees no space yet. **Undo cleanup** moves a clip back to its place.

> **Cleanup is experimental.** Power loss during a write is untested. Keep a separate
> backup, and try it on copies first. Some drives do not support it. See
> [Clean up a drive in five steps](guide/cleanup.md).

```sh
pyvidsort web --workspace --volume SHOOT --allow-cleanup
```

1. Click **Open cleanup**. The page can say "0 pending", because that number does not
   count rejected clips.
2. Click **Review batch and whole-clip rejects**, select the clips and click
   **Verify selected**.
3. Check which copy stays. Type the `QUARANTINE` code that the page shows and click
   **Quarantine selected**. A clip that may be the last copy also needs an `ISOLATE` code.
4. To move a clip back, find it under **Recovery history**, click **Undo cleanup** and
   type `RESTORE`. Then scan the drive again: press Ctrl-C, start the command of
   [step 2](#2-scan-the-drive-nothing-on-it-changes) and click **Rescan drive**.

[Review a batch in the browser](guide/cleanup.md#review-a-batch-in-the-browser) explains
each check.

## 8. Deleting for good is a separate step

![Slide 8. The page Permanent purge. It names the file to remove and the verified exact copy that stays. An empty field waits for the code. The page says There is no Undo.](assets/tour-8.png)

A cleanup session cannot delete anything for good. You start a separate session for that.
It names the copy that stays and asks you to type a code.

> **There is no undo.** This step is experimental too. A second copy on the same drive
> is lost when that drive fails, so keep a separate backup. Read
> [Separate permanent removal](guide/cleanup.md#separate-permanent-removal) first.

```sh
pyvidsort web --volume SHOOT --allow-purge
```

Select a clip and click **Verify survivors**. Check the copy that stays, then type the
`PURGE` code. **Cancel** leaves the clip in the quarantine.

## 9. Try it on a few copies first

![Slide 9. A terminal with the installation commands, the command that makes the folder pyvidsort-try and the command that starts the workspace. The tool prints a private link to open in the browser.](assets/tour-9.png)

You need macOS or Linux with Python 3.9 or newer. Finding exact copies works without
FFmpeg. Install FFmpeg to play and compare clips as shown here. On macOS, run
`brew install ffmpeg`.

```sh
git clone https://github.com/kurok/pyvidsort.git
cd pyvidsort
python3 -m venv .venv
source .venv/bin/activate
python -m pip install .
```

Check that the tool can use FFmpeg:

```sh
pyvidsort doctor --redact
```

Look for `"ffmpeg_fd_input": true` and `"ffprobe_fd_input": true`. If one of them is
`false`, FFmpeg is missing or its version does not fit, even when the line also says
`"status": "ok"`.

Make a folder for the trial and put copies of a few clips there. Do not use your only
copy of a clip.

```sh
mkdir -p ~/pyvidsort-try
```

Start the workspace and open the link that it prints. Press Ctrl-C in the terminal to
stop it.

```sh
pyvidsort web --workspace --volume Trial --scan-folder ~/pyvidsort-try
```

## Make the pictures again

After a change to the web interface, run this command from a checkout. It needs
FFmpeg, Playwright and Chrome. Set `CHROME_PATH` if Playwright has no Chrome of
its own.

```sh
python -m tools.make_tour --output docs/assets
```
