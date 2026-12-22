# Measuring detection accuracy privately

Use this procedure for [#31](https://github.com/kurok/pyvidsort/issues/31)
when you have recordings with independently known relationships. It
measures detection. The [creator comparison](creator-trial.md) covers
review time, retrieval and rescues. Neither test authorizes cleanup.

## Make a private worksheet

Install the [quality extra and FFmpeg](../README.md#quick-start). Choose a
stable local input folder. Put the worksheet and temporary work space
outside that folder and the checkout. Use a private directory on the
computer. From the checkout, with the virtual environment active, run

```sh
root="$HOME/Movies/pyvidsort-test/input"
sheet="$HOME/Movies/pyvidsort-test/work/accuracy.json"
python -m tools.evaluate_accuracy "$root" "$sheet" --prepare
```

Preparation uses file statistics. It creates a new file with owner-only
permissions on a filesystem that supports them. It refuses to overwrite a
prior worksheet. Keep the file private. It lists relative paths for up to
10,000 nonempty clips. A version token ties each row to the root, master,
paired preview and catalog protections. A token cannot prove byte equality.

Have someone label the recordings before seeing the detector results.
Choose **2 to 64 clips** by removing the other rows from the worksheet.
Keep the original path keys, `version` and `bytes`. For every remaining row
fill in these fields.

| Field | Meaning |
| --- | --- |
| `exact` | Use the same short string for independently verified byte copies. Give every distinct file its own group, including singletons. |
| `picture` | Use the same short string for the same full picture sequence across copies, codecs and different soundtracks. Give separate takes, partial overlaps and unique endings separate groups. |
| `flags` | For each condition, set `true` if present anywhere in the clip, `false` if checked and absent, or `null` if unknown. |

For example, a master and its renamed copy could both use `"exact": "A"`
and `"picture": "P"`. A dubbed copy with unchanged pictures would have a
new exact group and the same picture group. Judge physical conditions
separately from whether the creator would keep the footage. A deliberate
night scene can be dark and valuable. If a pair relationship is uncertain,
leave one recording out of the worksheet.

## Run and interpret the check

```sh
python -m tools.evaluate_accuracy "$root" "$sheet"
python -m tools.evaluate_accuracy "$root" "$sheet" --aligned
python -m tools.evaluate_accuracy "$root" "$sheet" --originals --max-seconds 240
```

Each run uses a fresh temporary catalog, rescans the folder, compares
the selected recordings and checks source versions again at the end.
Use `--aligned` to decode to matching sample positions during visual
comparison. The quality and exact passes are unchanged. Leave the
default preview preference enabled for low CPU use. The
originals option can cost much more on long groups of pictures. Each
stage has a 128 GiB input charge limit and a 90-second time limit by
default. `--max-seconds` accepts 1 to 600 per stage. FFmpeg still has
independent timeouts. The report excludes initial and final inventories
from the four stage timings. The selected catalog size excludes the
temporary inventory database. File-length charges and direct byte reads
are separate. Neither measures physical USB traffic.

- **Exact** compares unordered pairs from full byte verification. Excluded
  clips and expected pairs involving them are counted separately. Any
  incorrect or missed eligible exact pair prints the aggregate result
  and exits with status 1. Investigate before relying on cleanup. A false
  `exact_agreement` can also indicate that the test had exclusions.
- **Visual** excludes labeled byte copies. A gap in usable samples can
  cause a missed pair. Such misses stay in the denominator. `comparisons`
  counts candidate pairs tested after duration filtering. `weak` reports
  weak resemblances separately. Sound remains unverified.
- **Signals** counts a condition once per clip when any sampled window
  carries that penalty. Unknown labels and labels lacking an applicable
  measurement are separate. Blur needs texture, shake needs a motion
  estimate and freeze detection needs enough frames.
- **Precision** is the share of reported positives that were correct.
  **Recall** is the share of labeled positives found. The **false positive
  rate** is the share of evaluated negatives flagged. A zero denominator
  gives `null`. A set without positive examples cannot establish recall.

A missing, changed, malformed or incomplete trial stops without a score.
Check the connected volume, free space, decoder support and per-stage
limits. If a recording changed, prepare a fresh worksheet and recheck the
labels. Never edit version tokens to make a mismatch disappear.

## Camera preview trials

The macOS trial used the same Apple M5 Max, local storage, Python 3.14
and FFmpeg 9.0.2 as the [private walkthrough](walkthrough.md). All
private paths, individual labels and media stayed local. Scripts checked
source file stamps before and after the trials, including the LRFs.
Only the separate, temporary control sets received new media files.
No recording was removed or approved for cleanup. Reclaimed space was
zero.

### Twelve camera recordings

From 28 unprotected, successfully probed recordings lasting 5–20 seconds
with paired LRFs, select twelve at equal intervals in size order before
scoring. The masters totaled 2,442,240,059 bytes and the previews
186,481,098 bytes. All sizes differed. To check for distinct picture
sequences independently of the matcher, FFmpeg sampled each checked
preview at four frames per second in 160 × 90 grayscale. At eight
evenly distributed positions, the smallest pairwise mean absolute
difference was 31.46 on the 0–255 scale. These were treated as distinct
sequences for a negative control. Similar subjects or partial overlaps
are possible.

The independent checks used conservative negative labels. For every
sample in each of the twelve sequences, mean brightness was between
65 and 190, brightness standard deviation was at least 15 and the mean
absolute change between successive frames was at least 1.5. This
provided 48 checks for sustained underexposure, overexposure, blank
frames and freezing. Focus, low detail and shake were left unlabeled.
These are sampled reference conditions from previews. They cannot
establish human judgments, physical camera settings or what happened
between frames.

| Pass | Visual CPU s | Quality CPU s | Catalog bytes | Preview cache bytes |
| --- | ---: | ---: | ---: | ---: |
| LRF, default | 1.8051 | 5.8577 | 155,648 | 0 |
| LRF, aligned | 3.7048 | 5.8086 | 167,936 | 0 |
| Originals, default | 3.4918 | 141.4982 | 102,400 | 0 |

Both LRF runs used all twelve previews without falling back. Each pass
sampled 36 visual frames and 288 quality frames. The duration window
admitted three of the 66 possible pairs for fingerprint comparison.
No exact or visual match was reported and none of the 48 labeled checks
triggered an alarm. With no positive labels, recall is undefined. The
original quality pass needed more than the default 90 seconds. The first
attempt stopped without a score. The table uses a completed run with
240 seconds allowed per stage. An earlier completed comparison used
5.8263 CPU seconds for LRF quality and 134.3757 for originals. Both
comparisons showed about 96% lower quality CPU time with previews.
The final originals trial overlapped container testing. These are
individual observations and scheduling can affect them.

### Re-encodes and changed sound

Two separate sets each used four different camera previews. Each preview
was copied to a temporary MP4 with an independent renamed byte copy,
a downscaled H.264 re-encode without audio and a version retaining the
compressed picture stream with a generated stereo soundtrack. Each set
also contained black, white and frozen examples. The second set used
different source previews and different encoder settings after the
comparison mode was implemented.

Each set had 19 files, 171 unordered pairs and four true byte pairs.
Excluding those four pairs left 167 pairs for visual scoring. Each of the
four families contributed five same-picture pairs. Three uninformative
controls lacked enough usable visual samples. The duration window
admitted 24 comparisons, including the four exact pairs.

| Set and re-encode | Method | Visual hits / 20 | False positives | Visual wall / CPU s |
| --- | --- | ---: | ---: | ---: |
| A, 384 × 216, 15-frame GOP | Keyframes | 8 | 0 | 2.2077 / 2.1744 |
| A | Aligned | 20 | 0 | 4.1908 / 4.5150 |
| B, 320 × 180, 37-frame GOP | Keyframes | 8 | 0 | 1.9556 / 1.9227 |
| B | Aligned | 20 | 0 | 3.2788 / 3.4982 |

On set A all twelve misses involved a re-encode. Keyframe gaps of
0.500–0.501 seconds fell to at most 0.033 seconds with forward decoding.
On both sets visual recall rose from 40% to 100%. Precision was 100%
for both methods on these specific sets. Both found all four exact
pairs without false matches. Each set had seven positive flags across
76 labeled clip and condition combinations and no measured errors.
The selected catalog occupied 77,824 bytes per run. A separate check
verified temporary file contents before and after scoring.

The [16 generated examples](walkthrough.md#generated-signal-trial)
provide a counterexample. Both methods found all five visual pairs
and flagged the two takes with the same backdrop, for 83.3% precision
and 100% recall. This happened with automatic preview selection and
with originals. Matching playback positions cannot distinguish all
similar scenes. Keep the fast first pass and reserve aligned sampling
for suspected re-encodes. Broader, human-labeled accuracy and creator
review times remain open.
