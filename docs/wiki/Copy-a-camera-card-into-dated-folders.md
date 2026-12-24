# Copy a camera card into dated folders

**Your situation.** The card from your camera is mounted as `/Volumes/SHOOT`. The clips are in `DCIM/100MEDIA`. You want them on your computer, sorted into folders by year and month.

> **Do not erase the card yet.** Erase only after two full comparisons. Step 7 lists what must be true. A command that prints nothing proves nothing.

## 1. Copy the whole card to another drive

Cameras store more than the clips. There can be small preview files, subtitles and clips that are split over several files. The `organize` command on this page copies **video files only**.

So make a complete copy first, on another drive, here `/Volumes/VAULT`.

> **Use a new, empty folder for each card. Never choose Replace.** Cameras reuse the names of folders and files. If Finder replaces `DCIM` from an earlier card, the only full copy of that card can be gone, and step 2 does not notice it.

1. Check that the other drive has enough free space.
2. Create a new folder for this card, here `card-1`. For the next card, create `card-2`, and use this name in every command below.
3. In Finder, select everything on the card and drag it into this folder. If Finder asks about files that already exist, stop. The folder was not empty.

## 2. Compare the whole copy with the card

When Finder is done, eject the card and the drive and connect them again. Then the computer reads the files from the drives and not from its memory.

These two commands belong to your computer and not to pyvidsort. The first one reads all files on both sides in full and counts the files that are the same. The second one counts the files on the card:

```sh
diff -rqs -x '.*' /Volumes/SHOOT /Volumes/VAULT/card-1 | grep -c "identical$"
find /Volumes/SHOOT -name '.*' -prune -o -type f -print | wc -l
```

```text
5
       5
```

**Both numbers must be the same and not 0, and there must be no error message.** Files whose names start with a dot are left out. macOS makes such helper files on some drives.

If the first number is lower, a file is damaged or missing in the copy, or the card or drive lost its connection. This command lists the files:

```sh
diff -rq -x '.*' /Volumes/SHOOT /Volumes/VAULT/card-1
```

```text
Files /Volumes/SHOOT/DCIM/100MEDIA/clip-2.MP4 and /Volumes/VAULT/card-1/DCIM/100MEDIA/clip-2.MP4 differ
Only in /Volumes/SHOOT/DCIM/100MEDIA: clip-3.MOV
```

Move the damaged file in `/Volumes/VAULT/card-1` to the Trash. Check that you are not in the folder of the card. Then copy the named files again and repeat this step. Do not take an empty list as proof. Only the two equal numbers count.

## 3. Find every folder with videos

Some cameras also keep clips outside `DCIM`. This command searches the whole card and shows each folder with its number of videos:

```sh
find /Volumes/SHOOT -name '.*' -prune -o -type f -print | grep -iE "\.(mp4|mov|m4v|mts|m2ts|mpg|mpeg|3gp|avi|mkv|webm|wmv|flv)$" | sed 's|/[^/]*$||' | sort | uniq -c
```

```text
   3 /Volumes/SHOOT/DCIM/100MEDIA
```

`organize` reads **one** folder and does not go into the folders below it. Repeat steps 4 to 6 for **every** folder in this list. Raw formats such as `.braw` are not in the list, and `organize` does not copy them. They are in the full copy from step 1.

## 4. Preview

```sh
pyvidsort organize /Volumes/SHOOT/DCIM/100MEDIA ~/Videos/Footage/card-1
```

```text
Would copy /Volumes/SHOOT/DCIM/100MEDIA/clip-2.MP4 -> ~/Videos/Footage/card-1/2026/08/clip-2.MP4
Would copy /Volumes/SHOOT/DCIM/100MEDIA/clip-3.MOV -> ~/Videos/Footage/card-1/2026/08/clip-3.MOV
Would copy /Volumes/SHOOT/DCIM/100MEDIA/clip.MP4 -> ~/Videos/Footage/card-1/2026/07/clip.MP4
```

Nothing is copied yet. Check three things before you go on:

- **The folder.** Each card has its own folder here too, such as `card-1` and `card-2`. Two cards can both have a `clip.MP4`.
- **The months.** The tool uses the date on which the file was last changed. If the clock of the camera was wrong, the folders are wrong too.
- **The free space on your computer.** The tool does not check it for you.

On some cards, macOS keeps small helper files with names such as `._clip.MP4`. They are not videos. The tool does not copy them and says how many it left out:

```text
Helper files of macOS left out: 3. Their names start with "._" and they are not videos.
```

## 5. Copy

Do not disconnect or change the card until the command ends.

```sh
pyvidsort organize /Volumes/SHOOT/DCIM/100MEDIA ~/Videos/Footage/card-1 --apply
```

```text
Copied /Volumes/SHOOT/DCIM/100MEDIA/clip-2.MP4 -> ~/Videos/Footage/card-1/2026/08/clip-2.MP4
…
Clips: 3. Copied: 3. Already there with the same content: 0.
```

The files on the card stay as they are. `Copied` means that the copy has the full length. The content is not compared yet.

## 6. Compare the sorted copies with the card

Eject the card and connect it again. If you can, restart the computer too. Otherwise the computer can compare files that it still has in its memory, and not the files on the drives.

Then run the same command again. It finds the copies and now compares each one with the card, byte by byte. This takes about as long as the copy. The part after `|` counts the clips that are the same:

```sh
pyvidsort organize /Volumes/SHOOT/DCIM/100MEDIA ~/Videos/Footage/card-1 --apply | grep -c "(same content)"
```

```text
Comparing existing files byte by byte. Equal files are read in full, which can take as long as copying them.
Helper files of macOS left out: 3. Their names start with "._" and they are not videos.
Clips: 3. Copied: 0. Already there with the same content: 3.
3
```

Then count the videos on the card:

```sh
ls -A /Volumes/SHOOT/DCIM/100MEDIA | grep -v "^\._" | grep -ciE "\.(mp4|mov|m4v|mts|m2ts|mpg|mpeg|3gp|avi|mkv|webm|wmv|flv)$"
```

```text
3
```

**Do not erase the card until both numbers are the same and not 0, and there is no line with `Not copied`.**

- **The first number is lower:** some clips were not compared. Run both commands again.
- **The first number is higher:** a real video on the card has a name that starts with `._`, like a helper file. Step 2 does not check such a file, so your full copy can be without it. Follow [a video whose name starts with `._`](#a-video-whose-name-starts-with-_).

To see the names, run the first command without the part from `|` on. Every clip needs its own line:

```text
Skipping existing ~/Videos/Footage/card-1/2026/07/clip.MP4 (same content)
```

Count the lines. A missing line means a missed clip. If the card loses its connection, the command stops with the message `The copy is not complete`. Connect the card again and repeat this step from the start.

## 7. Before you erase the card

Erase it only if all of this is true:

1. Step 2 gave two equal numbers for the whole card.
2. Step 6 gave two equal numbers for **every** folder in the list from step 3.
3. The two copies are on two **different** drives.
4. You opened some clips from both copies, and they play.
5. You recorded nothing on the card after step 1.
6. The full copies of your earlier cards are still in their own folders.

Your sorted folder has the videos only. If you also need the other camera files, make a second copy of the whole card and check it as in step 2.

## 8. Add the new footage to your library

```sh
pyvidsort scan ~/Videos/Footage -r --volume Footage --profile light
```

You can now tag and search the clips. See [Find an old clip with the drive unplugged](Find-an-old-clip-with-the-drive-unplugged.md).

## If it looks different

- **`Nothing to copy. … holds no video file in a supported format.`**: there are no videos directly in this folder. Nothing was copied. Give the folder that holds the clips, not the card itself.
- **`Would compare … (same size, content not compared)`**: a file with this name and size is already there. The preview does not compare. Step 6 does.
- **`Not copied. … exists with the same size but different content.`** or **`… with a different size or type.`**: nothing was overwritten. It is another clip with the same name, or one of the two files is damaged. Play both. For another clip, use a new folder such as `~/Videos/Footage/card-1b`, and do step 6 for it too.
- **`Not copied. … is not safe to copy.`**: two real videos on the card have almost the same name, such as `clip.MP4` and `._clip.MP4`. Follow [a video whose name starts with `._`](#a-video-whose-name-starts-with-_).
- **`Not copied. … could not be compared`**: the message names the file that cannot be read. Solve this first, then repeat step 6.
- **`The copy is not complete.`**: read the other messages. `It stopped at clip …` means that a problem ended the command, and the last line names it, for example a disconnected card. The last copied clips can be missing too if the destination drive was lost. Solve the problem and run the same command again. It copies what is missing. `Some clips were not copied` means that each of these clips has its own line with `Not copied`. Do not erase the card. See [if the copy stops](../guide/organize-copies.md#if-the-copy-stops).
- **You prefer folders by file type**: add `--by format`. You get `mp4`, `mov` and so on instead of dates.

### A video whose name starts with `._`

This is rare, because cameras do not use such names. Your full copy from step 1 can be without this video, and step 2 does not notice it. **Do not erase the card.**

1. Find the name. Run the first command of step 6 without the part from `|` on, and look for a line with `._`.
2. Give the video a new name without `._` on the card. The name must not be in use there. Here `._other.MP4` becomes `other.MP4`:

   ```sh
   mv -n /Volumes/SHOOT/DCIM/100MEDIA/._other.MP4 /Volumes/SHOOT/DCIM/100MEDIA/other.MP4
   ```

3. If your sorted folder has the video too, give it the same new name there. The line from point 1 shows its folder:

   ```sh
   mv -n ~/Videos/Footage/card-1/2026/07/._other.MP4 ~/Videos/Footage/card-1/2026/07/other.MP4
   ```

4. Repeat step 2. The first number is now lower if the full copy is without this video. Copy the named file as step 2 describes, until both numbers are equal.
5. Repeat steps 5 and 6.

## How to undo

**Only if you have not erased the card yet:** the card is unchanged. Move the folder `~/Videos/Footage/card-1` to the Trash and start again. Check that you are not in the folder of the card.

If you have erased the card, delete nothing. These two copies are all that you have.

## What the tool does not do

- It does not copy preview files (`.LRF`), subtitles (`.SRT`), camera data (`.XML`, `.BIM`) or raw formats, and it does not mention them. They are in the full copy from step 1.
- It does not join clips that the camera split.
- It does not rename clips, erase the card or eject it.

More details are in the [guide to organizing copies](../guide/organize-copies.md).
