# Results index

These pages hold the measurements and the test history of pyvidsort. Read them
when you want to know what a number in the guides is based on. To use the tool,
start with [getting started](../guide/getting-started.md).

| Page | Question it answers | Measured on |
| --- | --- | --- |
| [Detection accuracy](accuracy.md) | How often does the tool find the right copies, similar takes and edits, and what does that cost? Includes a private check for your own footage. | Generated clips, edited copies of camera previews, private recordings that were only read |
| [What a local review costs](walkthrough.md) | How much time, CPU, memory, work space and disk reading do scans, ranking and a scripted review need? | 16 and 216 private recordings that were only read, generated clips, a FAT32 USB drive |
| [macOS drive validation and recovery](macos-validation.md) | Do files survive interruptions, low space and a pulled cable? Includes the [recovery runbook](macos-validation.md#recovery-runbook). | Generated clips on APFS, exFAT and FAT32 |
| [Tag suggestion trials](tagging.md) | How good are keyword suggestions from a local Gemma model, and what do they cost? Includes the guided trial for your own clips. | Private camera previews, labeled by independent agents |
| [Test history and long protocols](test-history.md) | How is each feature tested, and what did past runs show? | Mostly generated clips, simulated models and disposable disk images |
| [Measurements from the README](readme-measurements.md) | Which figures stood on the front page before the guides were split? | A six-clip camera test and a FAT32 USB sample |
| [Release checks and verification history](release-checks.md) | Which acceptance item was checked, how, and in which commit? | Test runs and the measurements above |

## How to read the numbers

- **No creator evidence.** No creator has completed the timed review or the
  tagging trial, see [ADR 0054](../decisions/0054-unverified-closure.md).
  Scripted runs and agent labels are rehearsals. They do not prove that you save
  time.
- **Mostly one computer.** Most runs used an Apple M5 Max with 128 GiB of memory
  and internal storage. Your times will differ, most of all on a USB drive.
- **Small samples.** Many trials used 4 to 32 clips, often made from the same
  source recordings. They show how the tool behaves on known cases, not how often
  it is right on your footage.
- **Snapshots in time.** Each page names its date, commit or conditions where they
  are known. Later versions can behave differently.
- **Potential space is not free space.** A duplicate estimate or a quarantine
  frees nothing. Only a permanent removal does, and the
  [macOS page](macos-validation.md) shows the measured difference.

Cleanup is experimental and power loss during a write is untested. Keep a
separate backup before you move or remove anything.

## Terms used on these pages

| Term | Meaning |
| --- | --- |
| Wall / CPU s | Seconds that passed on the clock, and seconds of processor work. CPU can be larger when several cores work at once. |
| Peak RSS | The most memory a process held at one time. |
| Cold / warm | A run without, and with, files already in the memory of the operating system. |
| First / repeat | A run with an empty catalog, and a run that reuses saved measurements. |
| Precision | Of the pairs the tool reported, the share that was right. |
| Recall | Of the pairs that exist, the share the tool found. |
| LRF | The small preview video that some DJI cameras store beside a recording. |

More terms are in the [glossary](../guide/glossary.md).

## Repeat a measurement

The [tools index](../../tools/README.md) lists every script, what it reads and how
to run it. The [testing guide](../development/testing.md) helps you choose a check.
The [test history](test-history.md) has the long procedures.
