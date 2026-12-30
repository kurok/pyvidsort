# pyvidsort

[![CI](https://github.com/kurok/pyvidsort/actions/workflows/ci.yml/badge.svg)](https://github.com/kurok/pyvidsort/actions/workflows/ci.yml)
[![License: Apache 2.0](https://img.shields.io/badge/license-Apache--2.0-blue.svg)](LICENSE)

pyvidsort helps video creators go through raw footage on local and USB drives:
it finds copies and similar takes, shows which clips to check first, and keeps a
list of your clips that you can search when the drive is away.

[![Nine slides: scan a drive, find exact copies, compare similar takes, mark what to keep, search with the drive unplugged, undo a cleanup, delete in a separate step, install.](docs/assets/tour.gif)](docs/tour.md)

The same slides as [still pictures with commands](docs/tour.md).

[Get started](docs/guide/getting-started.md) ·
[All documents](docs/README.md) ·
[Troubleshooting](docs/guide/troubleshooting.md) ·
[Get help](.github/SUPPORT.md) ·
[Contribute](CONTRIBUTING.md) ·
[Changelog](CHANGELOG.md)

## What it can do

- **Find exact copies.** It compares every byte, so a match is a real copy.
- **Find similar takes and other versions.** It compares sampled pictures of clips
  with almost the same length, and shows you the times to check.
- **Show what to look at first.** It points to dark, blurred, shaky, repeated or
  silent passages.
- **Review in your browser.** Play two clips side by side and mark what to keep,
  trim or delete.
- **Search without the drive.** Tags, ratings and saved ranges stay on your
  computer.
- **Clean up with a way back.** Files go to a quarantine folder first, and you
  can restore them.

You can also get [keyword suggestions from a local Gemma
model](docs/guide/local-tags.md). You review each one before it is saved as a tag.

## What it never does without your confirmation

- **It does not move or cut a recording.** Scans, comparisons, scores, tags and
  marks never change your footage. Cleanup is a separate step, and it needs your
  approval of a plan.
- **It does not delete a recording.** Permanent removal is another separate step.
  It checks which file survives and asks you to type a phrase.

It has no upload function. The review page and the optional model run on your own
computer.

> **Cleanup is experimental.** Power loss during a write is untested. Keep a
> separate backup on another drive, and try cleanup on disposable copies first.

## Requirements and installation

You need macOS or Linux and Python 3.9 or newer. Native Windows is not supported.

| Install | To use |
| --- | --- |
| Python only | File lists, exact copies, tags and offline search |
| FFmpeg with the `fd` protocol | Durations, similar takes, browser previews and trimmed copies |
| The `quality` extra | Checks for picture problems and repeated passages |
| The `audio` extra, with Python 3.10 to 3.14 | All of the above, plus sound checks and the ranked review |

On macOS with [Homebrew](https://brew.sh):

```sh
brew install git python@3.14 ffmpeg
git clone https://github.com/kurok/pyvidsort.git
cd pyvidsort
python3.14 -m venv .venv
source .venv/bin/activate
python -m pip install '.[audio]'
```

[Getting started](docs/guide/getting-started.md) has the steps for Linux, other
Python versions and a check of your FFmpeg.

## Quick start

These commands only read the drive. Replace `/Volumes/SHOOT` with your drive or
folder. To try the tool without your own footage, use the
[practice clips](docs/guide/getting-started.md#practice-with-generated-clips).

```sh
pyvidsort doctor --redact
pyvidsort scan /Volumes/SHOOT -r --volume SHOOT --profile light
pyvidsort duplicates --volume SHOOT --exact
pyvidsort duplicates --volume SHOOT --similar
pyvidsort web --workspace --volume SHOOT
```

1. `doctor` shows whether FFmpeg is ready.
2. `scan` lists the clips of the drive under the name `SHOOT`.
3. `duplicates --exact` lists files with identical content.
4. `duplicates --similar` lists clips that look alike. Check both before you
   decide.
5. `web` prints a private link. Open it in Chrome or Chromium on the same computer to
   browse, compare and tag clips. See [browser coverage](docs/guide/getting-started.md#which-browser-to-use).
   The terminal stays busy while the page is open. Press Ctrl-C there to stop.

Your list and decisions are in `~/.pyvidsort`, not on the drive.

## I want to ...

| I want to ... | Page |
| --- | --- |
| See the main steps in pictures | [Picture tour](docs/tour.md) |
| Install the tool and try it safely | [Getting started](docs/guide/getting-started.md) |
| Scan a drive, or scan it again | [Scanning](docs/guide/scanning.md) |
| Find copies and other versions of a clip | [Duplicates](docs/guide/duplicates.md) |
| Find weak, repeated or usable passages | [Finding moments](docs/guide/finding-moments.md) |
| Watch and mark passages in the browser | [Browser review](docs/guide/browser-review.md) |
| Tag clips and find a shot while the drive is away | [Library](docs/guide/library.md) |
| Free up space and undo a mistake | [Cleanup](docs/guide/cleanup.md) |
| Copy the clips I keep and verify the copies | [Verified archives](docs/guide/batch-and-exchange.md#verified-keeper-archives) |
| Run long jobs, or export tags and ranges | [Batch and exchange](docs/guide/batch-and-exchange.md) |
| Get keyword suggestions on my computer | [Local tags](docs/guide/local-tags.md) |
| Copy videos into folders by date or format | [Organize copies](docs/guide/organize-copies.md) |
| Look up a command or a word | [Commands](docs/guide/commands.md), [glossary](docs/guide/glossary.md) |
| Understand an error message | [Troubleshooting](docs/guide/troubleshooting.md) |

## Project status and known limits

pyvidsort is alpha software, version 0.1.0. The planned features are built, and the
[roadmap](docs/development/roadmap.md) shows what was checked.

- **No proven time savings.** No creator has completed the timed review or the
  tagging trial. [Decision 0054](docs/decisions/0054-unverified-closure.md) explains
  why these checks are closed.
- **Cleanup depends on the drive.** On macOS, the tested FAT32 drive and exFAT disk
  image allow review only. Quarantine, restore and purge passed on APFS test images.
  See the [macOS drive tests](docs/results/macos-validation.md).
- **Similar is not identical.** Picture matches and scores can be wrong, and they do
  not compare the sound. Watch and listen before you decide.
- **Test coverage.** Automatic checks run on Linux with Python 3.14 and Google Chrome.
  macOS and Python 3.9 are checked locally. Firefox coverage is limited to two
  [generated checks](docs/development/testing.md#try-the-two-firefox-workflows). Safari is untested.

[Measurements](docs/results/README.md) show the accuracy and the cost of each step.

## Get help and contribute

- Read [troubleshooting](docs/guide/troubleshooting.md), then
  [how to ask for help](.github/SUPPORT.md). Never attach footage, catalog files or
  session links to a public issue.
- Report a security or privacy problem [in private](.github/SECURITY.md).
- To fix or improve something, start with the [contributing guide](CONTRIBUTING.md) and
  [how pyvidsort works](docs/development/architecture.md). Everyone follows the
  [code of conduct](.github/CODE_OF_CONDUCT.md).

## License

[Apache License 2.0](LICENSE)
