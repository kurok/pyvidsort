# Get started

On this page you install pyvidsort, practice on small generated clips, and then
make a first scan and review of your own footage. Everything here only reads your
recordings. To see the main steps first, look at the [picture tour](../tour.md).

You type the commands in a terminal. On macOS this is the app **Terminal**. The
[glossary](glossary.md) explains words that are new to you.

## What you need

- macOS or Linux. Native Windows is not supported.
- Python 3.9 or newer. Use Python 3.10 to 3.14 if you can, because the sound
  checks need it.
- FFmpeg, for everything except file lists, exact copies, tags and offline search.

## Install on macOS

1. Install [Homebrew](https://brew.sh) if you do not have it.
2. Install Git, Python and FFmpeg:

   ```sh
   brew install git python@3.14 ffmpeg
   ```

3. Download pyvidsort and install it in its own Python environment, the folder
   `.venv`:

   ```sh
   git clone https://github.com/kurok/pyvidsort.git
   cd pyvidsort
   python3.14 -m venv .venv
   source .venv/bin/activate
   python -m pip install '.[audio]'
   ```

Name the version, `python@3.14`, as shown. Plain `brew install python` can give
you a newer Python that the sound checks do not support yet.

## Install on Linux

1. Install Git, Python and FFmpeg. On Ubuntu and Debian:

   ```sh
   sudo apt install git python3 python3-venv ffmpeg
   ```

2. Download pyvidsort and install it in its own Python environment, the folder
   `.venv`:

   ```sh
   git clone https://github.com/kurok/pyvidsort.git
   cd pyvidsort
   python3 -m venv .venv
   source .venv/bin/activate
   python -m pip install '.[audio]'
   ```

The project tests the FFmpeg packages of Ubuntu 24.04 and Debian 13. An older
system can have an FFmpeg without the `fd` protocol. The
[next check](#check-the-installation) tells you.

In all examples, replace `/Volumes/SHOOT` with the folder where your system shows
the drive. On many Linux desktops that is a folder below `/media` or `/run/media`.

## Choose a smaller installation

The commands above install everything. If you do not need the sound checks, or
have Python 3.9, choose another line for the last step.

| Command | What you get |
| --- | --- |
| `python -m pip install '.[audio]'` | Everything, with sound checks and the ranked review. Needs Python 3.10 to 3.14. |
| `python -m pip install '.[quality]'` | Scans, copies, similar takes, library, picture quality and repeated passages. |
| `python -m pip install .` | The same without picture quality and repeated passages. |

To try pyvidsort without installing it, stay in the `pyvidsort` folder and write
`python3 -m pyvidsort` instead of `pyvidsort`.

Use the commands as shown, without the option `-e`. That option is for people who change
the code. It fails with the old pip that comes with the system Python 3.9 of macOS.

## Check the installation

```sh
pyvidsort doctor --redact
```

You see one line. These four values must be `true`:

```text
"ffmpeg_available": true, "ffprobe_available": true, "ffmpeg_fd_input": true, "ffprobe_fd_input": true
```

- If one is `false`, FFmpeg is missing or does not fit. The line then says
  `"status": "partial"`, and the exit status is 1. Run `pyvidsort doctor` to see what to
  do, or read [FFmpeg with the fd protocol](#ffmpeg-with-the-fd-protocol).
  You can still list files and find exact copies.
- `missing` names each part that is not there and what needs it. Extras and programs for
  one task, such as `exiftool`, are optional and do not change the status.
- `native_visual` is normally `false`. It is `true` only if you install the
  [optional Rust extension](duplicates.md#optional-rust-acceleration).

The line contains no paths, so you can share it when you ask for help. Without
`--redact` the report also shows paths and versions.

**In a new terminal window**, go to the `pyvidsort` folder and activate the
environment again. Otherwise the terminal does not find the command.

```sh
cd pyvidsort
source .venv/bin/activate
```

### FFmpeg with the fd protocol

FFmpeg is a free program that reads and writes video. pyvidsort opens each file
itself, checks that it is still the file from the scan, and hands the open file to
FFmpeg. For this, FFmpeg needs the `fd` input protocol.

```sh
ffmpeg -hide_banner -protocols
```

Look for `fd` in the list below `Input:`. If it is only below `Output:`, or not
there at all, install a newer or more complete FFmpeg build. On macOS, the build
from `brew install ffmpeg` has it. Then run `pyvidsort doctor --redact` again.

## Practice with generated clips

This makes 18 tiny test clips (2 MB), scans them and removes them again. You need
FFmpeg. Stay in the `pyvidsort` folder.

1. Use a separate catalog, so that the practice clips do not mix with your own.
   This applies only to the terminal window you are in.

   ```sh
   export PYVIDSORT_HOME="$HOME/pyvidsort-practice/catalog"
   ```

2. Make the clips. The folder must not exist yet.

   ```sh
   python tools/fixtures.py ~/pyvidsort-practice/clips --labeled
   ```

3. Scan the folder.

   ```sh
   pyvidsort scan ~/pyvidsort-practice/clips -r --volume PRACTICE --profile light
   ```

   ```text
   17 probes planned (2012868 input bytes)
   broken.mov Unreadable or unsupported video
   PRACTICE: 18 videos, 2,012,868 bytes, 2 protected, 0 reused probes
   ...
     Protected empty.mp4: empty
     Protected broken.mov: probe failed or changed
   ```

   The message about `broken.mov` is expected. The practice set has one broken and
   one empty file on purpose. pyvidsort protects both and continues.

4. Find exact copies.

   ```sh
   pyvidsort duplicates --volume PRACTICE --exact
   ```

   ```text
   Keep -renamed copy.MP4 (first path alphabetically)
     Identical: a/001.mp4
     Identical: b/001.mp4
   1 verified group, 2 excluded, 217,180 potential bytes
     1 excluded: probe failed or changed
     1 excluded: empty
   ...
   ```

   Three files have the same content. "Keep" is only a suggestion, here the first
   name in the alphabet. The file `different.mp4` has the same size but other
   content, so it is not in the list.

5. Compare a clip with a smaller version of it.

   ```sh
   pyvidsort duplicates --volume PRACTICE --similar --clip scene/main.mp4 --clip scene/small.mp4
   ```

   ```text
   98.9% fingerprint agreement: 'scene/main.mp4' and 'scene/small.mp4'
   ...
   1 candidate pair. No storage savings inferred.
   ```

   The pictures look alike, but the files are not identical. That is why pyvidsort
   promises no savings here.

6. Open the browser page. Continue with [review in the
   browser](#review-in-the-browser), and use the volume name `PRACTICE`.

7. Press Ctrl-C to stop the page. Then remove the practice clips and their catalog,
   and go back to your normal catalog.

   ```sh
   rm -r ~/pyvidsort-practice
   unset PYVIDSORT_HOME
   ```

## First scan of your own footage

Start with copies of a few clips, for example in a new folder `~/pyvidsort-try`, or with a
drive that you only want to look at. A scan writes nothing to the drive.

```sh
pyvidsort scan /Volumes/SHOOT -r --volume SHOOT --profile light
```

- `-r` includes all subfolders.
- `--volume SHOOT` gives the drive a name. Use the same name in every later command.
- `--profile light` also reads durations and formats, which you need for playback
  and for similar takes.

The first line of the result shows how many videos it found. **Protected** clips
stay in your list, but pyvidsort never offers them as space to save. Clips from a
camera card folder such as `DCIM` are always protected. See
[why a recording is protected](scanning.md#why-a-recording-is-protected).

If the scan reports a problem, look it up in [troubleshooting](troubleshooting.md).

Now look for copies, then for clips that look alike:

```sh
pyvidsort duplicates --volume SHOOT --exact
pyvidsort duplicates --volume SHOOT --similar
```

The first command compares every byte. The second compares a few pictures of each
clip, so its results are hints. It only compares clips of almost the same length and can
miss a pair, most of all if the framing differs. It can also show two different takes.
The page about [duplicates](duplicates.md) explains both.

## Review in the browser

```sh
pyvidsort web --workspace --volume SHOOT
```

1. The terminal prints a link that starts with `http://127.0.0.1`. Open the whole
   link in [Chrome or Chromium](#which-browser-to-use) on the same computer. Keep the
   link private and leave the terminal open. It stays busy until you press Ctrl-C there.
2. Choose **Review storage**. Enter a goal, leave **Exact copies** selected and
   choose **Build queue**.
3. Choose **Compare clips** on a row and play both sides. If a video does not
   play, choose **Compatible**.
4. If you are sure, choose **Keep A**, **Keep B**, **Later**, **Protect** or
   **Reject** below a clip. **Undo clip choice** takes back the last choice, but
   only until you close the comparison. After that, you need the terminal to
   [take back a Keep, Later or Protect](library.md#what-blocks-cleanup).
5. Go back to **Workspace** and choose **Open library** to search and tag clips.

A choice is a note in your catalog. Even **Reject** does not touch the file. The
session ends after eight hours, or when you press Ctrl-C in the terminal.

When you choose Keep, Later or Protect for a clip, it leaves the duplicate reports. If
you want a list of all copies, make it before you decide about clips.

### Which browser to use

Use Google Chrome or Chromium for the workspace, sorting and cleanup.
If your Mac opens a private link in Safari, paste the whole link into
Chrome on the same computer.

Firefox has limited coverage in two [guided trial tools](../development/testing.md#try-the-two-firefox-workflows).
On Linux, those checks cover offline lookup and independent labeling with
generated clips. On macOS, Firefox failed to open its temporary profile.
The checks do not cover the full workspace, cleanup confirmations or
keyboard shortcuts. Safari is untested.

## Where your data is

pyvidsort keeps its list, your tags and your decisions in one private folder,
`~/.pyvidsort`. It is called the work directory. It is not on the drive, so you can
search it while the drive is away. Keep it out of the folders that you scan. See
[where your data lives](scanning.md#where-your-data-lives).

## Update pyvidsort

1. Stop all pyvidsort commands and browser sessions.
2. Back up the work directory. A new version can upgrade the catalog, and an older
   version cannot open it after that. If you have files in quarantine, leave the
   quarantine folder on its drive and keep this backup until you no longer need them.

   ```sh
   cp -R ~/.pyvidsort ~/pyvidsort-backup-$(date +%Y-%m-%d-%H%M)
   ```

   The date and time in the name give every backup its own folder. Never copy to a
   folder that already exists. `cp` would put the new copy inside the old backup, and a
   later restore could bring back your old decisions.

3. In the `pyvidsort` folder, get the new version and install it:

   ```sh
   git pull
   source .venv/bin/activate
   python -m pip install '.[audio]'
   ```

   The last line is always necessary. Without it, the `pyvidsort` command stays at the old
   version. The [changelog](../../CHANGELOG.md) lists what changed, and says if you need a new
   scan.

Read [back up and upgrade the catalog](library.md#back-up-and-upgrade-the-catalog)
before you go back to an older version.

## Remove pyvidsort

Delete the `pyvidsort` folder that you cloned. This removes the program, not your
footage.

The work directory `~/.pyvidsort` stays. It holds your tags, your decisions and the
records that you need to restore files from quarantine. Delete it only if you need
none of these.

## What to do next

- [Scan a drive again](scanning.md#scan-again), leave out folders or pause a scan.
- [Tag clips and find them later](library.md).
- [Review ranked passages](browser-review.md).
- [Free up space](cleanup.md). This is experimental. Make a separate backup first
  and practice on copies.
