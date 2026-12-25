# Try it safely with sample clips

**Your situation.** You want to see what pyvidsort does before it gets near your own footage. This page makes a set of small test clips, finds the copies among them, moves one away and brings it back.

The [getting started guide](../guide/getting-started.md#practice-with-generated-clips) has a shorter practice without cleanup. It uses the same folder, so do one of them at a time.

You need the `pyvidsort` folder that you downloaded for the installation, because the clip generator is part of it. You also need FFmpeg.

## 1. Make the clips

Run these commands in the `pyvidsort` folder:

```sh
export PYVIDSORT_HOME="$HOME/pyvidsort-practice/catalog"
python tools/fixtures.py ~/pyvidsort-practice/clips --labeled
```

Everything on this page stays in the folder `~/pyvidsort-practice`. The second command fills `clips` with 18 tiny files. It stops with an error if `clips` already exists, so it cannot overwrite anything.

The first command keeps the practice catalog apart from your real one. It applies to this terminal window only. If you open another window, run it again.

## 2. Scan the folder

```sh
pyvidsort scan ~/pyvidsort-practice/clips -r --volume PRACTICE --profile light
```

You see:

```text
17 probes planned (2012868 input bytes)
broken.mov Unreadable or unsupported video
PRACTICE: 18 videos, 2,012,868 bytes, 2 protected, 0 reused probes
…
  Recording issue: empty.mp4 (Empty)
  Recording issue: broken.mov (Unreadable or unsupported video)
```

Two files are broken on purpose. The tool names them, protects them from cleanup and goes on. `PRACTICE` is the name you gave this folder. You use it in the next commands.

## 3. Find exact copies

```sh
pyvidsort duplicates --volume PRACTICE --exact --prefer 'a/*'
```

```text
Keep a/001.mp4 (preferred path)
  Identical: -renamed copy.MP4
  Identical: b/001.mp4
1 verified group, 2 excluded, 217,180 potential bytes
  1 excluded: probe failed or changed
  1 excluded: empty
…
```

The tool compared every byte of these files. `--prefer 'a/*'` says which folder holds the file you want to keep. Without it, the first name in the alphabet wins, which here is `-renamed copy.MP4`.

`different.mp4` has the same size but is not in the list, because one byte differs. The 2 excluded files are the broken ones.

## 4. See the difference between an exact copy and a similar clip

```sh
pyvidsort duplicates --volume PRACTICE --similar --clip scene/main.mp4 --clip scene/small.mp4
```

```text
98.9% fingerprint agreement: 'scene/main.mp4' and 'scene/small.mp4'
…
  Different: video codec, width, height
  Only sampled pictures matched. Audio, edits between frames and unique endings are unverified.
1 candidate pair. No storage savings inferred.
```

The small file is a reduced version of the main one. The pictures look alike, but the files are not the same. A similar clip is a reason to look, never a reason to delete.

## 5. Mark one copy as not needed

```sh
pyvidsort review --volume PRACTICE --goal 200KiB --evidence exact --prefer 'a/*' --interactive
```

The tool shows one copy at a time. For the first one, type `r` and Enter, then `REJECT`, then a short reason. For the second one, press Enter to skip it.

```text
Review bbf444fbe5076a906948f07357923315 '-renamed copy.MP4' 108590 B …
Reference e4d5f173c3783f99f2b1200c8dadc52b 'a/001.mp4' 108590 B …
Keep [k], protect [p], later [l], reject [r], skip [Enter], quit [q] > r
The full byte comparison found an exact copy, 'a/001.mp4'. Check that you keep that one. Type REJECT to record the choice > REJECT
Reason (optional) > copy of a/001.mp4
```

Nothing has moved. You only recorded a decision.

## 6. Make a plan and move the copy away

```sh
pyvidsort plan --volume PRACTICE --out ~/pyvidsort-practice/plan.json
```

```text
43eadfaf2a589926c7c0c484c1fafe40 '-renamed copy.MP4' 108590 bytes
  Quarantine '.pyvidsort-quarantine/43eadfaf2a589926c7c0c484c1fafe40/original.MP4'
  Reject 'copy of a/001.mp4'
  Verified survivor 'a/001.mp4'
Quarantine frees 0 bytes. Estimated staging 0 bytes.
```

Read two lines in every plan: the file that moves and the **verified survivor**, which is the exact copy that stays. Then apply the plan:

```sh
pyvidsort quarantine --plan ~/pyvidsort-practice/plan.json --apply
```

The tool shows the plan again and asks you to type a phrase such as `QUARANTINE 6c7525a0`. If you press Enter instead, nothing happens. Afterwards `-renamed copy.MP4` is gone from the folder. It is now in the hidden folder `.pyvidsort-quarantine`.

## 7. Bring it back

List what can be restored:

```sh
pyvidsort restore --volume PRACTICE
```

```text
1 entry that you can restore
43eadfaf2a589926c7c0c484c1fafe40 applied '-renamed copy.MP4'
…
```

Copy the ID at the start of the line and use it in place of `OPERATION_ID`:

```sh
pyvidsort restore --volume PRACTICE OPERATION_ID --preview
pyvidsort restore --volume PRACTICE OPERATION_ID --apply
```

Type the phrase, here `RESTORE 1`. The file is back under its old name. Scan again after every quarantine or restore, so that the records match the folder:

```sh
pyvidsort scan ~/pyvidsort-practice/clips -r --volume PRACTICE --profile light
```

The restored file now counts as new. Your reject mark from step 5 is no longer attached to it.

## If it looks different

- **`can't open file … tools/fixtures.py`**: you are not in the `pyvidsort` folder. Go there with `cd` and try again.
- **`Error: Choose separate, non-overlapping work and source folders`**: `PYVIDSORT_HOME` points into the clip folder, or the other way round. Use two separate folders.
- **`This volume lacks verified exclusive rename support. Review only.`**: the disk format does not allow safe moves. Keep the practice folder in your home folder on the internal disk.
- **`Error: Plan consumed.`**: a plan works once. Scan, review and make a new plan with a new file name.

## Clean up after the practice

Move the folder `~/pyvidsort-practice` to the Trash. Check the name twice. Then close the terminal window. New windows use your normal catalog again.

## What this does not show

Generated clips are small and simple. They do not tell you how fast a scan of your drive is or how well picture matching works on your footage. For your own footage, start with [Free space on a USB drive](Free-space-on-a-USB-drive.md) or [Compare several takes and keep the best](Compare-several-takes-and-keep-the-best.md), and begin with copies. The guide shows how to [try your own footage](../guide/scanning.md#try-your-own-footage) with a separate catalog.
