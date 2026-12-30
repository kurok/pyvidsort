# 0074 · Offer a managed Firefox session for offline lookup and accuracy labeling

Status — Accepted

## Context

[Offline lookup](0023-offline-reference.md) relies on saved frames and
replay after reconnect. [Accuracy labeling](0069-guided-accuracy-labels.md)
uses two players and a pinned time. A browser can display the page and
still fail to decode or seek a clip. An organizer needs a way to check
both behaviors before involving a reviewer.

## Decision

Let the organizer choose `--browser firefox` for `tools.observe_lookup`
and `tools.label_accuracy`, including their generated checks. Keep
Chromium as the default and honor `CHROME_PATH` only for Chromium.
Use Playwright's installed Firefox with a fresh profile. If launch fails,
stop without exposing the browser log or switching browsers.

Keep the same local server, request restrictions, media checks and
output formats. Record the browser in the organizer's trial notes.
Run the generated check first and keep the browser fixed across sessions
that will be compared.

## Alternatives and consequences

Opening an existing profile could bring extensions and stored state into
a private trial. Falling back to another browser could hide a playback
problem and make two sessions hard to compare. Explicit selection requires
a separate browser installation. A passing rehearsal covers only the
tested build, environment and media. It cannot establish full workspace
or cleanup compatibility, or satisfy a creator criterion.

## Verification

The [lookup tests](../../tests/test_lookup.py) check launch options and
private error handling. The [labeling tests](../../tests/test_label_accuracy.py)
check that a generated run refuses user inputs and output paths.
[Run both rehearsals](../development/testing.md#try-the-two-firefox-workflows)
with four generated clips and no external drive.
The [required browser job](../development/testing.md#browser-and-audio-tests-in-ci)
runs the launch tests and checks playback in Chrome. The launch tests
verify browser selection without installing Firefox on the runner.
