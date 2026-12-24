# Find the useful parts of a long recording

**Your situation.** You let the camera run. `Long/clip.mp4` on `/Volumes/SHOOT` has long stretches where nothing happens. You want to know where to look first, and you want to save the good passages so that you find them again.

You need FFmpeg, the quality extra and the audio extra. The [getting started guide](../guide/getting-started.md) shows how to install them. The example recording is 3 minutes long.

## 1. Scan the drive

```sh
pyvidsort scan /Volumes/SHOOT -r --volume SHOOT --profile light
```

## 2. Find dark, blank or blurred stretches

```sh
pyvidsort quality --volume SHOOT --segments --clip Long/clip.mp4
```

```text
Long/clip.mp4 [original]
  0.00–119.00s good 99/100 underexposure · motion unknown
  120.00–143.00s review 0/100 low contrast or detail, near blank, underexposure · motion unknown
    Review 120.50–142.50s · 5,746,142 potential bytes
  144.00–179.00s good 100/100  · motion unknown
```

Here the lens was covered from second 120 to 143. "Good" means that the picture has no technical problem. It does not mean that the passage is interesting.

## 3. Find still and quiet stretches

```sh
pyvidsort rank --volume SHOOT --clip Long/clip.mp4 --limit 0
```

```text
#1  87/100 · compare · Long/clip.mp4 [original] 106.000–119.000s
  Compare with Long/clip.mp4 90.000–103.000s
…
#2  70/100 · quiet · Long/clip.mp4 [original] 40.000–89.000s
  100.0% agreement between adjacent samples. … 49.00s near-silence. …
#3  60/100 · listen · Long/clip.mp4 [original] 120.000–143.000s
…
```

**A high number means "check this for removal first".** It does not mark the best part.

| Word | Meaning |
| --- | --- |
| `quiet` | The picture hardly changes and the sound is almost silent |
| `compare` | The pictures look like another passage |
| `listen` | The picture has a problem, but there is sound. Listen before you decide. |

The useful parts are often what is left over. The guide explains [how the list is made](../guide/finding-moments.md#rank-segments-for-cleanup-review). Here that is the start, seconds 90 to 106, and the end.

You may also see `Candidate cap reached.` The list is still valid, but a repeat can be missing. The message names the clip and says how many time shifts the tool did not test. If it finds a check of fewer clips that tests more, it gives the command. Otherwise watch the clip for repeats yourself. The guide explains [this limit](../guide/troubleshooting.md#the-search-reached-its-limit).

## 4. Watch the passages

```sh
pyvidsort web --volume SHOOT --library
```

Open the whole private link in [Chrome or Chromium](../guide/getting-started.md#which-browser-to-use) on the same computer. Search for `Long`, choose **Find**, select the clip and then **Inspect recording**. Seek to the times from steps 2 and 3, and watch and listen.

Press Ctrl-C in the terminal when you are done. Until then, the terminal is busy. For other commands, open a second window and activate the environment there too.

## 5. Save the good passages

A saved passage puts a [hold](../guide/library.md#what-blocks-cleanup) on the recording. Cleanup leaves the whole recording alone, and it never counts as a copy to remove. If you also want to remove copies, do [Free space on a USB drive](Free-space-on-a-USB-drive.md) first.

In the terminal, get the clip ID, which is the long code at the start of the line. Then save the start and end in seconds.

```sh
pyvidsort find --volume SHOOT --path Long/clip.mp4
pyvidsort tag add CLIP_ID --in 91 --out 101.5 --name "Leaving the harbour" --tag speech --tag boat
pyvidsort tag add CLIP_ID --in 158 --out 175 --name "Market walk" --tag market
```

```text
Saved batch 97ecdc7b2b36d50284ba9187
…
  91.0 – 101.5 'Leaving the harbour' ['speech', 'boat']
  158.0 – 175.0 'Market walk' ['market']
```

Or do it in the library page: select the clip, open **Mark a select**, fill in start, end and name, choose **Preview changes** and then **Save changes**.

## 6. Find a passage again

```sh
pyvidsort find --tag market
```

```text
1 matches
5e98fd8c1e1a52c1de10a1ceea1ac4a9 'SHOOT' 'Long/clip.mp4'  revision 2 seek 158.0 s
```

`seek 158.0 s` is the place to jump to in your player. To give the times to an editor, go to [Hand picks over to an editor](Hand-picks-over-to-an-editor.md).

## If it looks different

- **`Error: The range must end after it starts and fit within 180.0 s.`**: a time is outside the recording or the order is wrong. Nothing was saved.
- **`motion unknown`**: normal for this check. Judge movement yourself.
- **The list is empty**: the tool found nothing to point at. Watch the recording.
- **It takes long**: run it for one clip with `--clip`, as above, and not for the whole drive.

## How to undo

Undo the last saved change with `pyvidsort tag undo BATCH_ID --preview` and then `--apply`. The batch ID is in the line `Saved batch …`. No video file changes on this page.

## What the tool does not do

- It does not cut the recording or write a shorter one. You do that in your editor.
- It does not write down what people say and does not find funny, important or beautiful moments.
- It checks samples, not every frame. A short event between two samples can be missed, so never delete a passage because of a number.

More options are in the [guide to finding moments](../guide/finding-moments.md).
