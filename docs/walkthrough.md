# What a local review costs

## A private sample on macOS

Two runs used the same 16 evenly spaced nonempty recordings in path order
on internal storage. Together they occupied 21,657,029,482 logical bytes.
The set included 15 HEVC and one H.264 master, all with paired LRFs.
The host was an Apple M5 Max running macOS 27.2.1, Python 3.14 and
FFmpeg 9.0.2. Each profile began with an empty catalog. Filesystem caches
remained enabled. Timings exclude the initial inventory for sample selection,
argument parsing, directory setup and before/after checks.

| Operation | First pass, wall / CPU seconds | Repeat, wall / CPU seconds | Catalog bytes per clip |
| --- | ---: | ---: | ---: |
| Inventory | 0.0202 / 0.0200 | 0.0146 / 0.0144 | 2,048 |
| Light, 16 probes | 0.4741 / 0.4576 | 0.0541 / 0.0526 | 4,608 |
| Deep, 16 probes | 0.4647 / 0.4492 | 0.0639 / 0.0611 | 4,608 |
| Three visual samples per LRF | 2.7812 / 2.7372 | 0.0395 / 0.0386 | 6,656 |
| Rank, 1,716 sampled frames | 19.7619 / 20.9547 | 0.0689 / 0.0680 | 26,624 |

These figures come from run two. Run one took 19.5808 wall and 20.7008 CPU
seconds for ranking. Both repeats decoded zero new frames. CPU includes
children. The second initial rank averaged 106% of one core and the single
largest process high-water mark across the trial was 151,781,376 bytes.
SQLite allocated 425,984 bytes for the final light catalog, including page
overhead. Each pass reported zero cached preview bytes. The first in-memory
JPEG from a checked LRF took 42.4 ms after analysis. Browser startup and
player buffering are separate costs.

All 16 sizes differed. Exact checks skipped payload reads and found zero
groups. No space was claimed or freed. Both runs produced two ranked items.
Neither run found a changed source stamp, an analysis error or an incomplete
pass. The controls charge complete file lengths per external pass. The
57,068,948,740 bytes charged to ranking include repeated charges. Physical
drive traffic was unavailable. The private set lacks independent labels.
Its results measure cost only.

## Sampled working space

Two further runs on the same Mac and 16 clips enabled
[`--sample-storage`](../TESTING.md#private-review-measurements). The largest
observed work footprint was **442,936 bytes**. SQLite journals accounted
for all observed temporary space. The largest journal was 62,072 bytes
on a warm light or deep scan. No pass retained preview data on disk.
The figures below are from the second instrumented run.

| Stage | Final catalog B | Peak journal B | Peak total B | Wall / CPU s |
| --- | ---: | ---: | ---: | ---: |
| First inventory | 32,768 | 8,720 | 33,296 | 0.0201 / 0.0200 |
| Repeat inventory | 32,768 | 16,928 | 49,696 | 0.0146 / 0.0145 |
| First light | 73,728 | 16,928 | 73,728 | 0.4611 / 0.4511 |
| Repeat light | 73,728 | 62,072 | 135,800 | 0.0513 / 0.0506 |
| First deep | 73,728 | 16,928 | 73,728 | 0.4579 / 0.4471 |
| Repeat deep | 73,728 | 62,072 | 135,800 | 0.0523 / 0.0513 |
| First visual | 106,496 | 16,928 | 115,232 | 2.8489 / 2.8280 |
| First ranking | 425,984 | 29,240 | 442,936 | 19.5339 / 20.8353 |
| Repeat ranking | 425,984 | 0 | 425,984 | 0.0737 / 0.0729 |

The first ranking stage sampled 1,716 frames and averaged 106.7% of
one core. Its monitoring thread used 0.1361 CPU seconds over 1,567
observations. The earlier instrumented run took 20.8676 CPU seconds
including 0.1373 for monitoring and peaked at 425,984 work bytes. SQLite
can grow the database and remove a journal between observations.
Each sum covers one directory pass, excluding the other profiles and
the initial selection catalog. Use the figures as observations of
logical lengths only. Short spikes, allocation overhead and physical
drive traffic require separate headroom.

Both runs decoded zero new frames on repeat ranking. The first checked
LRF JPEG took 42.7 and 43.8 ms. There were zero changed source stamps,
errors, incomplete stages or exact groups. No cleanup was requested.

## Known answers on generated clips

Run `python -m tools.benchmark_walkthrough` with the quality extra and
FFmpeg. This builds eight short videos and two disposable LRFs. It checks
the privacy of the aggregate output, then starts a fresh catalog and
exercises a complete review without file operations.

1. The exact group contained only the original and its renamed copy.
   Scan through scripted rejection and Keep took 0.2224 s for the 195,710
   byte logical goal. Free space claimed was zero.
2. A version with an alternate audio track was protected. Six test patterns
   drew technical flags. The intentionally black clip with a tone was
   correctly flagged for exposure and had a valuable two-second range.
   Treating that flag as a deletion decision would lose the sound.
3. The generated folder was renamed offline. A keyword query returned the
   range at 2 s. Reconnecting, checking identity and decoding at that
   timestamp took 24.2 ms. No protected file was lost, no false exact
   match occurred and all eight masters and both LRFs retained their bytes
   and modification times.

The [labeled visual trial](../TESTING.md#labeled-visual-and-storage-review)
measures near matches separately. The [native recovery trials](macos-validation.md)
measure actual free space after restore and purge. Use only disposable copies
for that workflow.

## Remaining validation

The scripted decision time excludes human review. For an independent trial,
label equal-sized sets for manual scrubbing and assisted review before the
first scan. Counterbalance the order. Record time to the same reviewed byte
goal, rescued ranges, missed unique moments and technical false alarms
per labeled flag. Repeat offline search and seek without revealing the
answer in the query. Keep the answers private. Physical USB traffic, power
loss, a human comparison and model accuracy still need direct measurements.
