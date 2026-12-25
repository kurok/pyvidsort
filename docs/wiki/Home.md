# pyvidsort how-to pages

pyvidsort helps you look through raw video on your computer and on USB drives. It finds exact copies, shows takes that look alike, remembers your tags and decisions, and lets you search them when the drive is unplugged. It runs on your own computer, on macOS and Linux.

These pages each follow one real situation from start to finish. You copy the commands into a terminal. You do not need to know how to program.

## Pick a page

| Your situation | Page |
| --- | --- |
| You have never used the tool | [Try it safely with sample clips](Try-it-safely-with-sample-clips.md) |
| The drive is full | [Free space on a USB drive](Free-space-on-a-USB-drive.md) |
| You filmed the same thing several times | [Compare several takes and keep the best](Compare-several-takes-and-keep-the-best.md) |
| You remember a shot, but the drive is in a drawer | [Find an old clip with the drive unplugged](Find-an-old-clip-with-the-drive-unplugged.md) |
| One long recording has a few good minutes | [Find the useful parts of a long recording](Find-the-useful-parts-of-a-long-recording.md) |
| A project is done and you want safe copies | [Archive a finished project with verified copies](Archive-a-finished-project-with-verified-copies.md) |
| Somebody else edits your footage | [Hand picks over to an editor](Hand-picks-over-to-an-editor.md) |
| You already run a local picture model | [Get keyword suggestions from a local model](Get-keyword-suggestions-from-a-local-model.md) |
| The camera card is full | [Copy a camera card into dated folders](Copy-a-camera-card-into-dated-folders.md) |
| Something moved and you want it back | [Undo a cleanup or get files back](Undo-a-cleanup-or-get-files-back.md) |
| You have a short question | [Frequently asked questions](Frequently-asked-questions.md) |
| You do not know a word | [Glossary](Glossary.md) |

## Before you start

1. Install the tool with the [getting started guide](../guide/getting-started.md). In each new terminal window, go to the `pyvidsort` folder and activate the environment. Otherwise you see `command not found: pyvidsort`.

   ```sh
   cd pyvidsort
   source .venv/bin/activate
   ```

2. Check your computer:

   ```sh
   pyvidsort doctor --redact
   ```

   Look for these values in the answer:

   ```text
   "ffmpeg_available": true, "ffprobe_available": true, "ffmpeg_fd_input": true, "ffprobe_fd_input": true
   ```

   If one of these values is `false`, the answer also says `"status": "partial"`. Run `pyvidsort doctor` to see how to install what is missing. Without FFmpeg, exact copies still work. Durations, picture checks and sound checks need FFmpeg. See [check the installation](../guide/getting-started.md#check-the-installation).
3. Make a separate backup of footage that you cannot film again. A second copy on the same drive is not a backup.

## How to read the examples

- `/Volumes/SHOOT` is a USB drive, `~/Videos` is a folder on your computer and `clip.mp4` is a file. Replace them with your own names. Put quotes around a path that contains spaces.
- `pyvidsort web` prints a private link. Open the whole link in [Chrome or Chromium](../guide/getting-started.md#which-browser-to-use). Other browsers are not tested. The terminal stays busy until you press Ctrl-C. To type other commands in the meantime, open a second terminal window and activate the environment there too.
- Words in capitals, such as `CLIP_ID`, stand for a value that you copy from an earlier answer.
- The answers come from runs with generated clips. They are shortened, and `…` marks a missing part. Your numbers and codes differ.

## What is safe and what is not

| Action | What happens to your video files |
| --- | --- |
| `scan`, `duplicates`, `find`, `review`, `quality`, `rank` | Nothing. The tool only reads them. |
| `decide`, `tag` | Nothing. Decisions and tags are stored on your computer. |
| `organize --apply`, `archive --apply` | They are copied. The originals stay. |
| `quarantine --apply` | They move to a hidden folder on the same drive. You can move them back, but without their tags and decisions. |
| `purge --apply` | They are deleted for good. There is no undo. |

Cleanup, which means `quarantine`, `restore` and `purge`, is experimental. Power loss during a write has not been tested. Practice on copies first and keep a separate backup.
