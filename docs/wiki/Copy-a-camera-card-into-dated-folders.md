# Copy a camera card into dated folders

**Your situation.** The card from your camera is mounted as `/Volumes/SHOOT`. The clips are in `DCIM/100MEDIA`. You want them on your computer, sorted into folders by year and month.

> **Do not erase the card yet.** Erase it only when every video on it is in two checked copies. Steps 2 and 6 name each file that is not, and step 7 lists what must be true. A command that prints nothing proves nothing.

## Before you start

Open Terminal and type two names once. Put the names of your card and your other drive in place of `SHOOT` and `VAULT`, as Finder shows them. Names with spaces work too. Keep the single quotation marks. If a name contains `'`, type `'\''` in its place.

```sh
card='/Volumes/SHOOT'
copy='/Volumes/VAULT/card-1'
```

The commands below use these names as `$card` and `$copy`. **Enter both lines again in every new Terminal window, also after a restart.** For your next card, use `card-2` in place of `card-1`, here and in every command below.

## 1. Copy the whole card to another drive

Cameras store more than the clips. There can be small preview files, subtitles and clips that are split over several files. The `organize` command on this page copies **video files only**.

So make a complete copy first, on another drive, here `/Volumes/VAULT`.

> **Use a new, empty folder for each card. Never choose Replace.** Cameras reuse the names of folders and files. If Finder replaces `DCIM` from an earlier card, the only full copy of that card can be gone, and step 2 does not notice it.

1. If a clip from this card is in the Trash and you want to keep it, put it back now. macOS can hide the Trash of the card from the checks below, and erasing the card deletes what is in it. If the checks name a file in `.Trashes` that you do not need, you can empty the Trash. Look through it first: this can also delete what is in the Trash of your Mac and of other connected drives.
2. Check that the other drive has enough free space.
3. Create the new folder for this card on the other drive, here `card-1`.
4. In Finder, select everything on the card and drag it into this folder. If Finder asks about files that already exist, stop. The folder was not empty.

## 2. Compare the whole copy with the card

When Finder is done, eject the card and the drive and connect them again. Then the computer reads the files from the drives and not from its memory.

This command belongs to your computer and not to pyvidsort. It reads both sides in full and looks for every file of the card in the copy. It can take as long as the copy, and it prints nothing until it is done:

```sh
find -E "$card" -type f \( -size +100k -o ! -name "._*" \( -iregex ".*\.(mp4|mov|m4v|mts|m2ts|mpg|mpeg|3gp|avi|mkv|webm|wmv|flv)" -o ! -name .DS_Store ! -regex "/Volumes/[^/]+/+(\.|System Volume Information/|.RECYCLE.BIN/).*" \) \) 2>&1 |
grep -vE "^(find: /Volumes/[^/]+/+\.(Trashes|Spotlight-V100|fseventsd|DocumentRevisions-V100|TemporaryItems)[:/]|/Volumes/[^/]+/+\.Spotlight-V100/Store-V)" |
while IFS= read -r f; do
  c="$copy/${f#"$card"}"
  [ ! "$f" -ef "$c" ] && cmp -s "$f" "$c" && echo "SAME in the copy" || echo "NOT in the copy: $f"
done | sort | uniq -c
```

```text
   5 SAME in the copy
```

**There must be exactly one line, and it must say `SAME`.** The number is the number of files. If nothing is printed, nothing is checked.

A line with `NOT` names a file that is missing in the copy, damaged or cannot be read:

```text
   1 NOT in the copy: /Volumes/SHOOT/DCIM/100MEDIA/clip-2.MP4
   1 NOT in the copy: /Volumes/SHOOT/DCIM/100MEDIA/clip-3.MOV
   3 SAME in the copy
```

- **The line contains `find:`, or almost every file is listed:** a name at the start is wrong, both names are the same, this is a new Terminal window, or the card or the drive lost its connection. The drive can also be full, or Terminal has no permission to read a folder. Solve this first and repeat the command.
- **Finder does not show the file on the card:** follow [a file that Finder does not show](#a-file-that-finder-does-not-show).
- **All other files:** if there is a damaged file with this name in `/Volumes/VAULT/card-1`, move it to the Trash. Check that you are not in the folder of the card. Then copy the file again into the same folder.

Repeat this step until only the line with `SAME` is left.

The command leaves out what macOS and Windows write for themselves: the search index of macOS, system folders that macOS has locked, and some files up to 100 KB. These are `.DS_Store`, all files whose names start with `._`, and hidden files at the top of the card or in a hidden folder there, if their ending is not in the list in the command. A hidden `.MXF` file of 12 KB is an example.

## 3. Find every folder with videos

Some cameras also keep clips outside `DCIM`. This command searches the whole card and shows each folder with its number of videos:

```sh
find "$card" -name '.*' -prune -o -type f -print | grep -iE "\.(mp4|mov|m4v|mts|m2ts|mpg|mpeg|3gp|avi|mkv|webm|wmv|flv)$" | sed 's|/[^/]*$||' | sort | uniq -c
```

```text
   3 /Volumes/SHOOT/DCIM/100MEDIA
```

`organize` reads **one** folder and does not go into the folders below it. Do steps 4 and 5 for **every** folder in this list. Change only the part after `$card/` and keep the quotation marks. `organize` does not copy photos, preview files and raw formats such as `.MXF`, `.MOD` or `.braw`. Step 6 names them.

## 4. Preview

```sh
pyvidsort organize "$card/DCIM/100MEDIA" ~/Videos/Footage/card-1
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
pyvidsort organize "$card/DCIM/100MEDIA" ~/Videos/Footage/card-1 --apply
```

```text
Copied /Volumes/SHOOT/DCIM/100MEDIA/clip-2.MP4 -> ~/Videos/Footage/card-1/2026/08/clip-2.MP4
…
Clips: 3. Copied: 3. Already there with the same content: 0.
```

The files on the card stay as they are. `Copied` means that the copy has the full length. The content is not compared yet.

## 6. Compare the dated folders with the card

Eject the card and connect it again. If you can, restart the computer too, and then enter the two names again. Without a restart, the computer can compare files that it still has in its memory, and not the files on the drives.

This command looks for the content of every video and every other file over 100 KB of the whole card in your dated folders. It works like the one in step 2:

```sh
find -E "$card" -type f \( -size +100k -o -iregex ".*\.(mp4|mov|m4v|mts|m2ts|mpg|mpeg|3gp|avi|mkv|webm|wmv|flv)" ! -name "._*" \) 2>&1 |
grep -vE "^(find: /Volumes/[^/]+/+\.(Trashes|Spotlight-V100|fseventsd|DocumentRevisions-V100|TemporaryItems)[:/]|/Volumes/[^/]+/+\.Spotlight-V100/Store-V)" |
while IFS= read -r f; do
  find ~/Videos/Footage/card-1 -type f -size "$(stat -f %z "$f")c" -exec cmp -s "$f" {} \; -print | grep -q . && echo "SAME in the dated folders" || echo "NOT in the dated folders: $f"
done 2>/dev/null | sort | uniq -c
```

```text
   3 SAME in the dated folders
```

**If there is exactly one line and it says `SAME`, go on with step 7.** If nothing is printed, nothing is checked. A line with `NOT` names a file that has no second copy yet:

```text
   1 NOT in the dated folders: /Volumes/SHOOT/DCIM/100MEDIA/clip-4.MXF
   3 SAME in the dated folders
```

- **The line contains `find:`, or almost every file is listed:** see step 2.
- **The file is in a folder from the list in step 3 and has one of the formats there:** repeat steps 4 to 6 for this folder.
- **All other files, for example photos, `.LRF` previews or raw formats:** `organize` does not copy them. [Make a second full copy](#a-file-that-is-only-in-the-full-copy).

## 7. Before you erase the card

Erase it only if all of this is true:

1. Step 2 printed only the line with `SAME`.
2. Step 6 printed only the line with `SAME`. If it named other files, you made a second full copy and checked it with step 2.
3. The two copies are on two **different** drives.
4. You opened some clips from both copies, and they play.
5. You recorded nothing on the card after step 1.
6. The full copies of your earlier cards are still in their own folders.

### A file that is only in the full copy

Your dated folders have the videos only. If step 6 names a file that `organize` does not copy, do not erase the card. Do the same if you need two copies of small files such as `.XML` or `.SRT`.

Copy the whole card again, as in step 1, to a new, empty folder on another drive than the first full copy. This can be a folder on your computer, but not in `Footage`. Then enter the line `copy=…` with this folder. For a folder on your computer, use double quotation marks and `$HOME`, because `~` does not work in quotation marks:

```sh
copy="$HOME/Videos/Full/card-1"
```

Do step 2 for this copy. If it prints only the line with `SAME`, every file that step 2 checks has two checked copies.

## 8. Add the new footage to your library

```sh
pyvidsort scan ~/Videos/Footage -r --volume Footage --profile light
```

You can now tag and search the clips. See [Find an old clip with the drive unplugged](Find-an-old-clip-with-the-drive-unplugged.md).

## If it looks different

- **`Nothing to copy. … holds no video file in a supported format.`**: there are no videos directly in this folder. Nothing was copied. Give the folder that holds the clips, not the card itself.
- **`Would compare … (same size, content not compared)`**: a file with this name and size is already there. The preview does not compare. Step 6 does.
- **`Not copied. … exists with the same size but different content.`** or **`… with a different size or type.`**: nothing was overwritten. It is another clip with the same name, or one of the two files is damaged. Play both. For another clip, repeat steps 4 and 5 with a new folder inside the first one, such as `~/Videos/Footage/card-1/more`. Step 6 finds it there.
- **`Not copied. … is not safe to copy.`**: two real videos on the card have almost the same name, such as `clip.MP4` and `._clip.MP4`. Follow [a file that Finder does not show](#a-file-that-finder-does-not-show).
- **`Not copied. … could not be compared`**: the message names the file that cannot be read. Solve this first, then repeat steps 5 and 6.
- **`The copy is not complete.`**: read the other messages. `It stopped at clip …` means that a problem ended the command, and the last line names it, for example a disconnected card. The last copied clips can be missing too if the destination drive was lost. Solve the problem and run the same command again. It copies what is missing. `Some clips were not copied` means that each of these clips has its own line with `Not copied`. Do not erase the card. See [if the copy stops](../guide/organize-copies.md#if-the-copy-stops).
- **`The destination drive did not store all clips …`**: the last copied clips can be missing. Connect the destination drive again and repeat steps 5 and 6. The command copies what is missing.
- **`pyvidsort could not confirm that the destination drive has stored every file.`**: the clips are copied, but your drive or system did not confirm that they are stored. If the destination is an external drive, eject it and connect it again. Then do step 6.
- **You prefer folders by file type**: add `--by format`. You get `mp4`, `mov` and so on instead of dates.

### A file that Finder does not show

Finder hides files and folders whose names start with a dot, and some folders of Windows. Cameras do not use such places, so this is rare. **Do not erase the card.**

1. Move each file that step 2 or the message names to the top of the card and give it a new name. Use `found-2`, `found-3` and so on for the next files. Keep the ending, such as `.MP4`, if there is one:

   ```sh
   mv -n "$card/.private/clip.MP4" "$card/found-1.MP4"
   ```

   If the path after `$card/` contains a `$`, type `\$` in its place. If it contains `.Trashes`, the clip is in the Trash of the card: see point 1 of [the first step](#1-copy-the-whole-card-to-another-drive).
2. In Finder, drag the new files into the full copy, here `/Volumes/VAULT/card-1`.
3. Repeat step 2. If you did steps 3 to 6 already, repeat them too. If step 3 now lists `/Volumes/SHOOT` itself, use `"$card"` in place of `"$card/DCIM/100MEDIA"` in steps 4 and 5.

## How to undo

**Only if you have not erased the card yet:** the card is unchanged, but a file that you moved to a new name keeps it. Move the folder `~/Videos/Footage/card-1` to the Trash and start again. Check that you are not in the folder of the card.

If you have erased the card, delete nothing. These two copies are all that you have.

## What the tool does not do

- It does not copy preview files (`.LRF`), subtitles (`.SRT`), camera data (`.XML`, `.BIM`, `.PPN`, `.KLV`) or raw formats, and it does not mention them. They are in the full copy from step 1, and step 6 names the large ones.
- It does not join clips that the camera split.
- It does not rename clips, erase the card or eject it.

More details are in the [guide to organizing copies](../guide/organize-copies.md).
