# Contributing to pyvidsort

Start with the [roadmap](https://github.com/kurok/pyvidsort/issues/1) and the
[architecture overview](docs/development/architecture.md). Pick one issue or describe a
reproducible problem, the expected behavior and how to verify the change.
Use a short-lived branch. Target `main` for independent changes. For a
stacked change, target its parent branch and explain the dependency.
When updating issue status or moving a milestone, run the
[roadmap check](docs/development/testing.md#verify-the-github-roadmap). Keep the
criteria of a creator check unchecked until an independent reviewer
supplies the observations. Close an issue whose check will not be run as
not planned.

## Your first contribution

The project uses the [Apache License 2.0](LICENSE). Submit only work
you can share under that license. Keep third-party notices intact.

Read the [code of conduct](.github/CODE_OF_CONDUCT.md) and
[security policy](.github/SECURITY.md). [Report a bug or propose a feature](https://github.com/kurok/pyvidsort/issues/new/choose)
with a small, reproducible example. Documentation fixes, clearer errors
and tests using generated clips are good first contributions. Describe
what a creator can do after your change and how you checked it.

If you lack write access, fork the project where permitted and use
your fork's clone URL in the setup below. Push your branch and open a
pull request into `kurok/pyvidsort` on `main`. Keep unrelated changes
separate. If you cannot fork, a text report is still useful.

New reports can stay outside the roadmap until triage. When accepting
work into a milestone, add its acceptance checklist and tracker entry
together. See the [audit procedure](docs/development/testing.md#verify-the-github-roadmap).

CI runs the standard library test suite with the quality extra on
Linux with Python 3.14, checks Ruff and installs a wheel in an isolated environment.
Python 3.9 is supported but [checked locally](docs/development/testing.md#verify-the-python-distribution).
For local tests use one media job at a time per account. Run the
browser and optional dependency checks separately when relevant.

## Working with coding agents

Follow the [project instructions](AGENTS.md#delegate-work-on-every-task).
The lead agent delegates a focused check even for a small task. For larger
changes, separate implementation, testing and independent review. Assign
a subagent to monitor pull requests. Only one agent performs each
user-authorized merge. A separate agent checks the result on the target
branch and follows stacked changes through to `main`.

## Set up a checkout

The core uses Python 3.9 or newer on macOS or Linux. For the full test suite
use standard CPython 3.10–3.14 with a supported Silero VAD Lite wheel.
For a visual-only setup substitute `.[quality]` for `.[audio]` below. Install FFmpeg and ffprobe with
the `fd` protocol for media integration tests. Check local support with
`ffmpeg -protocols` and `ffprobe -protocols`.

```sh
git clone https://github.com/kurok/pyvidsort.git
cd pyvidsort
git switch -c feature/short-description
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -e '.[audio]' ruff
pyvidsort doctor
python -m unittest -v
ruff check pyvidsort tools tests
ruff format --check pyvidsort tools tests
```

The core should import without NumPy. Run the suite in a clean, minimal
environment when touching imports. Check test skips explicitly. A skipped
decoder test gives no evidence about media behavior.

## Work with safe inputs

- Generate your own fixtures with [the testing guide](docs/development/testing.md). Keep originals,
  private labels, excerpts, SQLite files and reports outside the checkout.
- Keep analysis read-only. Use disposable copies for write tests. Verify
  pre/post file contents and exercise a changed file or disconnected root.
- Use `--redact` for aggregate reports. Inspect stdout before sharing and omit
  stderr, private paths, serial numbers, titles, faces and location metadata.
  Never upload footage without permission.
- Prefer a failing test before a fix. Cover CLI and JSON behavior, cache
  invalidation, budgets and failure modes when relevant. For scoring changes,
  include an intentional counterexample such as a static shot or bright surf.
  For audio changes cover low-level sounds, stereo cancellation and unknown
  tracks. Keep recorded voices and private listening examples off GitHub.
  For ranking changes, test a picture and soundtrack that disagree, include
  a tie and check that overlapping evidence cannot increase byte totals twice.
- For browser changes run the [isolated browser check](docs/development/testing.md#local-browser-review)
  with synthetic media. Keep the loopback boundary, check stale marks and
  verify that neither the comparison reference nor the review file changes.
  Never post session links, exported decisions, browser logs or private
  screenshots. Keep static assets local and runnable without a build step.
- For cleanup or recovery changes, run [the Docker Desktop checks](docs/development/testing.md#docker-desktop)
  and `python -m unittest -v tests.test_cleanup`. Use only generated or explicitly
  disposable inputs for writes. Keep the default preview free of source
  writes. Test stale decisions, changed sources, movement interruption,
  recovery after restart and refusal to overwrite. Verify restored bytes,
  unchanged references and the actual effect on free space. Keep recovery
  manifests and journals private.
- For purge changes, run `tests.test_purge`, the Chromium workflow and the
  [Docker benchmark](docs/development/testing.md#measuring-recovery-and-purge) with generated
  files only. Never mount a personal media folder for these tests. Cover
  missing or changed survivors, protection changes, cancellation, replay,
  interrupted staging and untouched neighbors. Report logical bytes, actual
  free space and CPU separately. Include the edit cost in net savings.
- When changing move semantics or volume checks, run the [macOS image
  checks](docs/results/macos-validation.md) on a Mac. Preserve review on unsupported
  filesystems. Check that a block occurs before encoding or writing a
  journal intent. Record image and physical device coverage separately.
- For performance changes compare the same inputs, flags and hardware. Report
  elapsed and CPU seconds, peak RSS, catalog growth and both fresh and cached
  runs. Separate user-generated reports from catalog size.

## Keep changes and decisions together

Every update includes a documentation change. Update the user-facing example
or testing notes and record the architectural impact in
[the decision index](docs/decisions/README.md). If an existing decision still
applies, add a short dated applicability note or update its validation notes.
For a new trade-off, copy [the ADR template](docs/decisions/template.md) and
use the next four-digit number. Preserve the rationale of accepted decisions.
Link a replacement when a decision is superseded. Update the component map
when responsibilities change.

## Before opening a pull request

Run the checks above and `git diff --check`. Inspect staged files with
`git diff --cached --stat` and `git diff --cached`. Link the issue, summarize
observable changes, list the commands you ran and state any untested cases.
Include migration or rollback instructions for schema changes. A reviewer
should be able to reproduce results without access to personal media.
