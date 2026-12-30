# Find weak, repeated and usable parts of a recording

Use this page to decide where to look first in long or numerous recordings. The
commands measure pictures and sound, then point you to times worth checking.
They only read your footage. They never cut, move or delete anything.

**A score is a hint for your review order, not a judgment of the shot.** The
commands look at samples and can miss a defect or a good moment. Always play the
original with sound before you decide.

| What you want to know | Command | Needs |
| --- | --- | --- |
| Which clips may be dark, blurred or shaky? | [`quality`](#technical-quality-review) | quality extra |
| What is wrong with this one clip, and can I hide a flag? | [`inspect --evidence`](#inspect-and-dismiss-a-technical-flag) | quality extra |
| Which parts of a recording look usable? | [`quality --segments`](#find-usable-sections-inside-a-recording) | quality extra |
| What did I film twice, or hold for too long? | [`redundancy`](#find-repeated-footage-and-long-holds) | quality extra |
| Is there speech in this quiet-looking shot? | [`redundancy --audio`](#listen-for-speech-and-sounds-in-low-change-shots) | audio extra |
| What should I check first? | [`rank`](#rank-segments-for-cleanup-review) | audio extra |

If you do not know where to start, use `rank`. It combines the other checks.

## Before you start

You need FFmpeg and a finished light or deep scan. See [scan a drive](scanning.md).

```sh
pyvidsort scan /Volumes/SHOOT -r --volume SHOOT --profile light
```

Then install one extra package set. Run the command in the pyvidsort folder, in
the Python environment you use for pyvidsort.

For pictures only:

```sh
python -m pip install '.[quality]'
```

For pictures and sound:

```sh
python -m pip install '.[audio]'
```

The audio extra contains NumPy and the voice detector
[Silero VAD Lite](https://pypi.org/project/silero-vad-lite/). It needs standard
CPython 3.10 to 3.14 on a system the detector supports. After the installation it
works on your computer without a network connection. It writes no transcript.

### Options that work everywhere

These options work for `quality`, `redundancy` and `rank`.

| Option | What it does |
| --- | --- |
| `--clip 'Camera/clip.mp4'` | Checks one recording. Repeat it for more. The path is relative to the scanned folder. |
| `--originals` | Reads the original recording and not its small LRF preview. Use it to confirm a finding. |
| `--force` | Measures again. Without it, saved measurements are reused. |
| `--duty 50` | Leaves rest time, so the computer stays responsive. |
| `--json` or `--redact` | Prints a full private report, or totals without names. |

If a recording has a matching LRF preview from a DJI camera, the picture checks
read that small file. The compression of the preview, HDR, color grading and
scaling all affect the measurements.

## Technical quality review

```sh
pyvidsort quality --volume SHOOT
```

The lowest scores come first. This is one clip from a folder of generated clips.
Its middle part is black:

```text
 43/100 Camera/night.mp4 [original]
  3.71–4.29s  no flags
  11.71–12.29s  underexposure (-65), low contrast or detail (-25), static or frozen (-15), near blank (-100), motion unknown
  19.71–20.29s  no flags
```

Each line is a short **window**, a moment pyvidsort looked at. The times are
seconds in the recording. The numbers in brackets are penalty points. Play the
clip at those times.

By default pyvidsort checks up to three windows per clip. Choose 1 to 5 with
`--samples`:

```sh
pyvidsort quality --volume SHOOT --samples 5 --duty 50
```

To confirm a finding on the camera file:

```sh
pyvidsort quality --volume SHOOT --clip 'Camera/clip.mp4' --originals
```

- A score of 100 means that the samples gave no penalty. It does not mean that
  the clip is good.
- "Motion unknown" means that pyvidsort could not measure camera movement there.
- Clips that are empty, unsupported or contain only a thumbnail are listed as
  "Unscored". A file that cannot be decoded gets an error, not a score.

No score gives permission to change a file.

### How the score is made

Each window starts at 100. Penalties add up, and the lowest possible score is 0.
The clip score is 65% of the average window score plus 35% of the worst one. This
is version 1 of the scoring. The rules are practical estimates for a review
order, not probabilities.

| Flag | What pyvidsort measures | Most points lost |
| --- | --- | --- |
| Underexposure, overexposure | The share of pixels at or below 16 or at or above 244 on a scale to 255, and average brightness below 60 or above 202. | 65 |
| Possible blur | Fine detail compared with edges, in scenes with texture. The ratio of Laplacian to gradient RMS is below 0.95. | 43 |
| Possible shake | Changes in the speed of the picture shift, above 0.09 picture widths per second. Needs at least three reliable changes. | 40 |
| Low contrast or detail | Spread of brightness below 16, or gradient RMS below 4. | 25 |
| Static or frozen | Almost no change between at least five pictures, below 0.15 gray levels. A calm tripod shot can cause this. | 15 |
| Near blank | More than 95% of pixels near black or white, with a brightness spread below 4. | 100 |

A window has up to eight gray pictures of 320×180 pixels, at least 70 ms apart.
pyvidsort saves the measurements separately from the data for
[visual comparison](duplicates.md) and works out the score again on each run.

### Inspect and dismiss a technical flag

Use this to look at the technical flags of one clip, and to hide a flag that does not
matter. First find the ID of the clip:

```sh
pyvidsort find --volume SHOOT --path 'Camera/night.mp4'
```

The ID is the long code at the start of the result. Put it in the next command:

```sh
pyvidsort inspect CLIP_ID --evidence
```

```text
Technical score v1 · 98/100 · original · 16 frames in 2 windows
Motion measured in 2 windows. Other moments are unchecked.
3628d3d8fe438e4a3308d3b6 review possible shake 1 of 2 windows
  5.708–6.292 s · −3 points
  Check the action and whether stabilization could help.
Sound · unchecked
```

**`inspect` can miss the moment that `quality` flagged.** It always looks at two
windows, the same ones that the
[storage review](duplicates.md#review-against-a-storage-goal) uses. `quality` looks at
three. So the score can differ, and so can the flags. In the example, `quality` found the
black part of `night.mp4` at 11.7 seconds. The two windows of `inspect` are at 5.7 and
17.7 seconds. They miss the black part, and the first one shows another flag. To see why
`quality` gave its flag, play the clip at the times that `quality` printed.

With the audio extra, add `--audio` to also check up to half a second of the first
original audio track at each window. It can show near silence or possible
clipping. A signal at full scale is a reason to listen. It does not prove
distortion.

If the shot is fine as it is, dismiss the flag. Use the code at the start of its
line:

```sh
pyvidsort inspect CLIP_ID --evidence --dismiss FLAG_ID
```

Bring it back with `--restore FLAG_ID`. If you used `--originals` to see the flag,
use it again when you dismiss or restore it.

A dismissed flag no longer counts in the technical part of
`pyvidsort review --goal SIZE --list`, as long as the measurements stay the same.
It does not change the results of `quality` or `rank`, your ratings, your
decisions or any protection. The dismissal is stored in your private catalog, not
in the video.

You can do the same in the browser [library](library.md). Open **Technical
evidence**, request the picture or sound check and select a time to play it. The
[design decision](../decisions/0022-technical-flags.md) explains the limits.

## Find usable sections inside a recording

Use this for a long recording with a weak start, a covered lens or a camera left
running.

```sh
pyvidsort quality --volume SHOOT --segments --clip 'Camera/night.mp4'
```

```text
Potential original bytes after reviewed edits: 745,294 (estimate only)
Camera/night.mp4 [original]
  0.00–7.50s good 100/100  · motion unknown
  8.00–15.50s review 0/100 low contrast or detail, near blank, static or frozen, underexposure · motion unknown
    Review 8.50–15.00s · 745,294 potential bytes
  16.00–23.54s good 100/100  · motion unknown
```

| State | Score | What to do |
| --- | --- | --- |
| good | 96–100 | Likely usable. Needs at least two pictures in the section. |
| mixed | 86–95 | Look at it in context. |
| review | 0–85 | Check this section first. |
| unknown | none | Only one picture was seen. |

Leave out `--clip` to check the whole drive. Start with one clip, because this
reads pictures along the full recording and costs more than the short windows. It
keeps its own saved measurements. You cannot combine it with `--samples`.

- pyvidsort divides the recording into parts of four seconds and joins neighbors
  with the same state.
- Gaps of more than 1.25 seconds without a picture stay outside the listed times.
- The pictures are far apart, so fast shake can be missed. Check movement with the
  normal `quality` command and by playing the original.

### Read the space estimate

"Potential bytes" is what you might save if you cut the weak section out. pyvidsort
counts a section only if it has at least three pictures over at least two seconds
and the recording also has a good stretch of two seconds. It leaves half a second
on each side.

Example: a weak section of six seconds in a 50-second file of 100 MB. Five seconds
at 2 MB per second give about 10 MB.

The real saving depends on your edit, the codec and the drive. If you keep both the
original and the new export, you need more space, not less. The
[design decision](../decisions/0004-segments.md) has the full rules.

<details>
<summary>Read segments in the JSON report</summary>

Each section can have a `trim_range`, `potential_bytes`, its flags and the time of
the worst picture. `sampled_seconds` adds up the time between the first and last
picture of each run. It does not mean that every moment was seen. `motion_bins`
counts the parts with enough reliable movement data.

</details>

## Find repeated footage and long holds

Use `redundancy` to find a moving sequence that appears twice, in one recording or
in two. It can find a short edit inside its longer source. It also lists long holds,
shots in which almost nothing changes. This kind of hold is not the
[marker that protects a clip](scanning.md#hold-a-recording).

```sh
pyvidsort redundancy --volume SHOOT
```

A clip marked Keep can still explain a match. Its own ranges contribute zero
bytes and zero seconds to the savings estimate. The same applies to favorites,
project holds and held ranges. Rerun the report after changing a decision.
The check uses current holds even when the pictures come from the cache.

To check one pair, name both files. With a single `--clip` pyvidsort looks only
inside that recording.

```sh
pyvidsort redundancy --volume SHOOT --clip 'Camera/clip.mp4' --clip 'Exports/clip-short.mp4'
```

```text
1 repeated sequences · 361,280 potential bytes
  99.0% fingerprint agreement across 28 samples
    Reference Camera/clip.mp4 [lrf, audio] 4.00–17.50s
    Compare   Exports/clip-short.mp4 [original, audio] 0.00–13.50s
    Review 0.50–13.00s · 361,280 potential bytes
  Outside reported matches · Camera/clip.mp4 0.00–4.00s, 17.50–24.00s
  Outside reported matches · Exports/clip-short.mp4 13.50–14.00s
0 low-change shots · 0 potential bytes if shortened. These may contain unique events.
```

| Part of the report | How to read it |
| --- | --- |
| **Repeated sequences** (`matches`) | Two passages that look alike, with at least seven matching pictures in order over at least six seconds. The percentage describes the pictures only. |
| **Outside reported matches** (`unmatched`) | The parts before, between and after the matches. They can hold unique footage or a match pyvidsort missed. |
| **Low-change shots** (`holds`) | At least ten seconds with little visual change. An interview or a distant subject can still be important. |
| `insufficient`, `skipped`, `fallbacks` | Clips with fewer than seven usable pictures, named with the cause, clips that could not be checked, and clips where pyvidsort read the original because the preview failed. |

**Reference** is only the side used for comparison. pyvidsort prefers a protected
file, then one with sound, then the longer one. It does not know which version is
better.

### Read the space estimate for repeats and holds

- For a repeat, half a second stays at each end. For a hold, three seconds stay at
  each end.
- Protected recordings count as zero. A match also counts as zero if only the side
  under review has sound.
- The sound of the two passages is not compared.
- Do not add the two totals to each other, or to the totals of `quality` and
  `duplicates`. They can describe the same footage.

You save space only after you make a shorter file and remove the old one. The real
number depends on the encoding, the cut points and the drive.

### What it can miss

Shared intros and similar backgrounds can look like a repeat. Fast cuts, few
stored pictures, cropping, speed changes and flat scenes can hide one.

`Candidate cap reached.` means that a clip has more similar passages than the search
tests. The matches shown are still valid, but a repeat can be missing, so the command ends
with status 1. The message names each clip and the number of time shifts that were not
tested. If it finds a check of fewer clips that tests more, it names those clips and gives
a command. It does not try every pair, so name two clips yourself if you suspect a repeat.
For a clip that reaches the limit alone, no option raises the limit, and splitting the
clip does not help. Watch it for repeats. [More about this limit](troubleshooting.md#the-search-reached-its-limit). The
[design decision](../decisions/0005-redundancy.md) lists the thresholds. To line up
two known versions, use [`compare --overlap`](duplicates.md#check-which-passages-two-recordings-share).

## Listen for speech and sounds in low-change shots

A shot can look still and yet hold a conversation, a bird or a warning tone. Add
`--audio` before you trust the space estimate of a hold.

```sh
pyvidsort redundancy --volume SHOOT --audio --clip 'Camera/tripod.mp4'
```

```text
1 low-change shots · 386,912 visual-only bytes · 347,643 potential bytes in sustained near-silence.
  Camera/tripod.mp4 [original, audio] 0.00–39.50s · 100.0% adjacent agreement
    Original audio · analyzed
    0.000–17.760s near-silence · peak -120.0 dBFS · voice 0.01
    17.760–20.160s tone · peak -10.0 dBFS · voice 0.14
    20.160–39.500s near-silence · peak -120.0 dBFS · voice 0.00
    Quiet review 3.000–17.260s
    Quiet review 20.660–36.500s
```

Here the generated clip has a tone in the middle. The estimate now leaves that
part out.

| Label | Name in JSON | What to do |
| --- | --- | --- |
| speech | `speech` | Probably a voice. Listen for dialogue or narration. |
| tone, transient (a short sound), prominent level, possible voice | `sound` | Listen and decide whether it matters. |
| ambience | `ambience` | Background sound. A quiet scene can still hold a detail you need. |
| near-silence | `silence` | Very low level. Very faint sounds can remain. |

`peak` is the loudest sample in decibels below full scale. A value nearer to 0 is
louder. `voice` is the highest result of the voice detector, from 0 to 1.

The sound always comes from the **original recording**, even if the LRF preview has
sound. `--originals` changes only which pictures are read. The check covers holds
only. It does not compare the sound of repeated sequences.

### How sound changes the estimate

Only near-silence inside an unprotected hold counts. Three seconds stay at each end
of the hold and half a second at each end of the quiet part. At least two seconds
must remain. Five quiet seconds well inside a hold count as four.

Missing or unchecked sound counts as zero. A recording without an audio track is
shown as `no_track`. Several audio tracks, an unsupported number of channels or an
interruption make the result `unknown`, and the report is partial.

The visual-only number and the near-silence number describe the same footage. Never
add them. A sound label is an estimate, so do not assume that a marked sound has no
value.

<details>
<summary>Read sound results in the JSON report</summary>

Times in `audio_regions` are seconds from the start of the original. `voice_score`,
`peak_dbfs` and `max_rms_dbfs` give the detector result, the loudest sample and the
loudest block. `visual_holds_bytes` is the earlier estimate and `holds_bytes` the
new one. `quiet_ranges` replace the visual trim proposal. `audio_summary` has times
and counts. Results are saved and reused. `--force` measures pictures and sound
again. See the [design decision](../decisions/0006-audio.md).

</details>

## Rank segments for cleanup review

`rank` combines repeats, long holds, weak sections and the original sound in one
list. Start at the top.

```sh
pyvidsort rank --volume SHOOT --limit 5
```

```text
#1  63/100 · quiet · Camera/tripod.mp4 [original] 0.000–39.500s
  Overlapping visual issues · static or frozen, underexposure. 100.0% agreement between adjacent samples. 0.00s likely speech, 2.40s sound cues, 0.00s ambience, 37.10s near-silence. Listen for tone. Only the listed near-silent ranges count after margins.
  visual +43 · quiet +28 · cues -8
  Listen at 17.760–20.160s · tone
  Check quiet range 3.000–17.260s
  Check quiet range 20.660–36.500s
  Quiet edits 347,643 bytes · versions 0 bytes
```

A higher score means **look at this sooner**. A score of 80 does not mean that a cut
is safe with a chance of 80%.

| Action | What to do |
| --- | --- |
| `quiet` | Listen around the start and end of each quiet range. Only these ranges count as potential space. |
| `listen` | Play the original with sound. No space is counted. |
| `compare` | Compare the two versions. An export can contain a color grade or an edit you do not have elsewhere. Space is counted only if neither side has an audio track. |

By default the terminal shows ten rows. `--limit 0` shows all. With `--clip`, only
the named recordings are compared, so include both sides of a suspected repeat.

To play the same list in the browser and mark what to keep, continue with the
[browser review](browser-review.md).

### How the ranking score is made

| Part | Points |
| --- | --- |
| Pictures: a repeat, a hold or a weak section | up to +60 |
| Near-silence | up to +30 |
| Ambience | up to +12 |
| Size, reached at 1 GiB | up to +10 |
| Likely speech | −25 |
| Tone, short sound (`transient`) or possible voice | −8, once |

A dark shot can therefore rank below a quiet hold, because someone speaks in it.
The [scoring decision](../decisions/0007-ranking.md) has the complete formula.

- Protected recordings, recordings whose sound could not be checked completely and
  the only version with sound are left out. The report counts them as excluded.
- A missing audio track is not treated as silence.
- A weak section that overlaps a repeat or a hold is not listed again. It can raise
  the score of the hold.
- Measurements from `quality --segments` and `redundancy` are reused when they fit.
  `--force` measures pictures and sound again.

The JSON report always contains the whole `queue`, whatever `--limit` says.
`potential_bytes` covers quiet ranges and `version_bytes` covers versions without
sound. `visual_bytes` is the size under review before the sound check. Do not add
it to the other two. None of these numbers is free space.

## What to do next

- Save a good range or rate a clip in the [library](library.md).
- Play and mark the ranked passages in the [browser review](browser-review.md).
- To cut or remove something, follow the [cleanup guide](cleanup.md). Cleanup is
  experimental, and power loss during a write is untested. Keep a separate backup.
