# Contributing to pyvidsort

You can help without writing code. Good first contributions are a clear
[bug report](https://github.com/kurok/pyvidsort/issues/new/choose), a
documentation fix, a clearer error message or a test that uses generated
clips.

Please read the [code of conduct](.github/CODE_OF_CONDUCT.md). Report a
security problem as the [security policy](.github/SECURITY.md) describes, not
in an issue or a pull request.

## Your first contribution

1. Pick one [open issue](https://github.com/kurok/pyvidsort/issues), or
   [describe a problem or an idea](https://github.com/kurok/pyvidsort/issues/new/choose).
   Say what you expect and how to verify the change.
2. [Set up a checkout](#set-up-a-checkout) and create a branch from `main`. If
   you cannot push to this repository, fork it first where that is permitted,
   and use your fork's clone URL in the setup. If you cannot fork, a text report
   is still useful.
3. Make one change. Add a test that fails without it. Use
   [generated clips only](#work-with-safe-inputs).
4. [Update the documents](#keep-changes-and-decisions-together) that describe
   the behavior.
5. [Run the checks](#before-opening-a-pull-request), push your branch, then open
   a pull request into `main` of `kurok/pyvidsort`. Describe what a creator can do
   after your change and how you checked it.

The project uses the [Apache License 2.0](LICENSE). Submit only work you can
share under that license, and keep third-party notices intact.

New to the code? Start with [how pyvidsort works](docs/development/architecture.md).

## Set up a checkout

You need Python 3.9 or newer on macOS or Linux. Install FFmpeg and ffprobe with
the `fd` input protocol for the media tests. `pyvidsort doctor` shows whether
your build has it.

```sh
git clone https://github.com/kurok/pyvidsort.git
cd pyvidsort
git switch -c feature/short-description
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -e '.[audio]' ruff
pyvidsort doctor
```

The `audio` extra needs standard CPython 3.10–3.14 and a supported Silero VAD
Lite wheel. Without one, install `.[quality]` instead. The audio tests are then
skipped.

## Work with safe inputs

These rules apply to every change:

- Generate your own fixtures with [the testing guide](docs/development/testing.md#reproducible-check).
  Keep originals, private labels, excerpts, SQLite files and reports outside the
  checkout. Never upload footage without permission.
- Keep analysis read-only. Use disposable copies for write tests. Compare file
  contents before and after, and exercise a changed file or disconnected root.
- Print a name or a saved text in the terminal with `safe` from `wording.py`, or with `repr`. It
  can hold a line break or an escape sequence. A new command also needs a call in
  `tests.test_safe_names`.
- Use `--redact` for aggregate reports. Inspect stdout before sharing and omit
  stderr, private paths, serial numbers, titles, faces and location metadata.
- Prefer a failing test before a fix. Cover CLI and JSON behavior, cache
  invalidation, budgets and failure modes when relevant.

Some areas have [extra checks](#extra-checks-by-area).

## Before opening a pull request

Run these checks from the repository root:

```sh
python -m unittest -v
ruff check pyvidsort tools tests
ruff format --check pyvidsort tools tests
git diff --check
```

To run one test module, name it: `python -m unittest -v tests.test_library`.

- Run one media job at a time per account.
- Check the skipped tests. A skipped decoder test gives no evidence about media
  behavior.
- The core must import without NumPy. When you touch imports, also run the suite
  in a clean environment without the extras.
- Run the browser and optional dependency checks when your change affects them.

CI runs three jobs on Linux with Python 3.14. One runs the test suite with the
`quality` extra and checks Ruff. One runs the browser and audio tests with Google
Chrome and the `audio` extra, and fails if one of them is skipped. One installs the
wheel in an isolated environment.

CI does not run the longer browser checks such as `tools.check_web`, the suite
without extras, the metadata image, the Rust extension, macOS or Python 3.9. Run
these yourself when your change affects them. See [what CI leaves out](docs/development/testing.md#what-ci-leaves-out).

Then inspect what you are about to share with `git diff --cached --stat` and
`git diff --cached`. In the pull request:

- link the issue and summarize the changes that a user can observe
- list the commands you ran and state any untested cases
- include migration or rollback instructions for schema changes
- keep unrelated changes separate

A reviewer should be able to reproduce the results without access to personal
media. Use a short-lived branch. Target `main` for independent changes. For a
stacked change, target its parent branch and explain the dependency.

## Keep changes and decisions together

Every update includes a documentation change:

| What changed | What to update |
| --- | --- |
| Something a user can notice | The guide in [`docs/guide`](docs/README.md) that describes it, the [README](README.md) if it is named there, and an entry under **Unreleased** in the [changelog](CHANGELOG.md) |
| How something is tested | The [testing guide](docs/development/testing.md), or the [test history](docs/results/test-history.md) for a detailed procedure or a result |
| Which part is responsible for what | The [component map](docs/development/architecture.md) |
| The design | A new record in the [decision index](docs/decisions/README.md) |
| Anything else | A short entry in the [applicability log](docs/decisions/applicability-log.md) |

If an existing decision still applies, add a short dated entry at the top of the
applicability log or update the validation notes of the record. For a new trade-off, copy
[the ADR template](docs/decisions/template.md) and use the next four-digit
number. An ADR is a short record of one design decision. Preserve the rationale
of accepted decisions. Link a replacement when a decision is superseded.

## Issues on the roadmap

This part is for people who manage issues. The [roadmap](https://github.com/kurok/pyvidsort/issues/1)
tracks milestone work. New reports can stay outside it until triage.

- When you accept work into a milestone, add its acceptance checklist and tracker
  entry together.
- When you update issue status or move a milestone, run the
  [roadmap check](docs/development/testing.md#verify-the-github-roadmap).
- Keep the criteria of a creator check unchecked until an independent reviewer
  supplies the observations. Close an issue whose check will not be run as not
  planned.

## Working with coding agents

Follow the [project instructions](AGENTS.md#delegate-work-on-every-task).
The lead agent delegates a focused check even for a small task. For larger
changes, separate implementation, testing and independent review. Assign
a subagent to monitor pull requests. Only one agent performs each
user-authorized merge. A separate agent checks the result on the target
branch and follows stacked changes through to `main`.

## Extra checks by area

Read the part that matches your change.

### Scoring, audio and ranking

- For scoring, include an intentional counterexample such as a static shot or
  bright surf.
- For audio, cover low-level sounds, stereo cancellation and unknown tracks. Keep
  recorded voices and private listening examples off GitHub.
- For ranking, test a picture and soundtrack that disagree, include a tie and
  check that overlapping evidence cannot increase byte totals twice.

### Browser pages

- Run the [isolated browser check](docs/development/testing.md#local-browser-review)
  with synthetic media.
- Keep the loopback boundary, check stale marks and verify that neither the
  comparison reference nor the review file changes.
- Keep static assets local and runnable without a build step.
- Use the [words of the browser pages](#words-of-the-browser-pages). A page never says that
  something happened before the server confirmed it.
- Never post session links, exported decisions, browser logs or private
  screenshots.

#### Words of the browser pages

One word stands for one thing on all pages. `tests.test_page_labels` looks for the words in
the last column.

| Word | Meaning | Do not write |
| --- | --- | --- |
| Clip | One video in the catalog. | recording, footage |
| File | What is on the drive. Use it for bytes and paths, an LRF file or an edited copy. | |
| Segment | A part of a clip that the ranking proposes. | passage |
| Saved range | A part of a clip that a person saved in the library. | selects |
| Undecided, Keep, Later, Protected, Reject | The decision about a whole clip, always with a capital letter. A list of clips with Reject is called Rejected clips. | flagged |
| Pending | Only for a keyword that a model suggested and nobody has checked. | |
| Held | Cleanup leaves the clip alone because of a decision, a favorite, a project or a saved range. | |
| Verified copy | Another file whose bytes were all compared and are the same. | |
| Survivor | The file that stays on the drive when its copy goes. | keeper |
| Quarantine | The folder where cleanup puts a file. The file still uses space. | |

These rules go with the words:

- `text.js` has the shared functions. `formatSize` writes every file size, in B, KiB, MiB,
  GiB or TiB with four digits. `amount` writes a number with its noun, so that it says 1 clip
  and 2 clips. `choiceName` writes a decision.
- The answer to a choice names the clip and the saved choice.
- `It may be the only copy.` stays unless a full byte comparison in this tab found the other
  file, or the server names a verified survivor. Missing data never removes it. The page
  forgets all verified pairs (`fullMatches.clear`) after any error and before a new queue.
- A text with a file name goes through `visibleText`, because a name can hold marks that
  reverse the text after it. A message of the server goes through `showMessage`. The page
  writes out a line break in it, because it can come from a file name. If a message needs real
  lines, for example for a command to copy, build it with `Lines` from `commands.py` and join
  its parts with `+`, not in an f-string. `joinMessages` puts nothing after a command on its
  line.
- The main action of a page or a dialog has the class `primary`. It needs a visible focus
  and a visible disabled state.
- The terminal and the JSON output keep their own words, such as `applied`. The
  [cleanup guide](docs/guide/cleanup.md#cut-or-quarantine-one-recording) shows both.
- Some server messages also appear in the terminal and still say recording. The test does not
  cover them. Use the list for new messages.

### Cleanup and recovery

- Run `python -m unittest -v tests.test_cleanup` and [the Docker Desktop checks](docs/development/testing.md#docker-desktop).
- Use only generated or explicitly disposable inputs for writes. Keep the default
  preview free of source writes.
- Test stale decisions, changed sources, movement interruption, recovery after
  restart and refusal to overwrite.
- Verify restored bytes, unchanged references and the actual effect on free
  space. Keep recovery manifests and journals private.

### Purge

- Run `python -m unittest -v tests.test_purge`, the [browser check](docs/development/testing.md#local-browser-review)
  in Chromium and the
  [Docker benchmark](docs/results/test-history.md#measuring-recovery-and-purge) with
  generated files only. Never mount a personal media folder for these tests.
- Cover missing or changed survivors, protection changes, cancellation, replay,
  interrupted staging and untouched neighbors.
- Report logical bytes, actual free space and CPU separately. Include the edit
  cost in net savings.

### Moves and volume checks

- Run the [macOS image checks](docs/results/macos-validation.md#repeat-the-native-checks)
  on a Mac.
- Preserve review on unsupported filesystems. Check that a block occurs before
  encoding or writing a journal intent.
- Record image and physical device coverage separately.

### Performance

- Compare the same inputs, flags and hardware.
- Report elapsed and CPU seconds, peak RSS, catalog growth and both fresh and
  cached runs. Separate user-generated reports from catalog size.
