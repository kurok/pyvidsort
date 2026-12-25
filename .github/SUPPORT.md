# Getting help with pyvidsort

New to pyvidsort? Follow [getting started](../docs/guide/getting-started.md). If you see
an error message, look it up in [troubleshooting](../docs/guide/troubleshooting.md).
These two commands show the available commands and what your computer supports:

```sh
pyvidsort --help
pyvidsort doctor --redact
```

| Need | Where to go |
| --- | --- |
| Installation or the first scan | [Getting started](../docs/guide/getting-started.md) |
| An error message, or a page that does not work | [Troubleshooting](../docs/guide/troubleshooting.md) |
| Search, sort and tag clips | [Library guide](../docs/guide/library.md) |
| Another task | [List of all guides](../docs/README.md) |
| Interrupted cleanup or a missing file | Pause further writes. Follow the [recovery guide](../docs/guide/cleanup.md#when-a-move-stops-after-confirmation) and preserve the quarantine and journal together. |
| Unexpected behavior or a feature request | [Search existing issues](https://github.com/kurok/pyvidsort/issues) and [choose a form](https://github.com/kurok/pyvidsort/issues/new/choose). |
| A question the guides do not answer | [Open a blank issue](https://github.com/kurok/pyvidsort/issues/new) and describe what you want to do. |
| Security or privacy risk | Use the [private reporting instructions](SECURITY.md). |
| Community concern | Follow the [code of conduct](CODE_OF_CONDUCT.md). |

## What to include, and what to leave out

Include the expected result, what happened, the version (`pyvidsort --version`), the
commit that you use (`git rev-parse --short HEAD`) and a minimal example made with
[generated clips](../docs/guide/getting-started.md#practice-with-generated-clips).

- For a problem on a particular drive, note the OS and filesystem type.
- For a problem on a web page, note the browser name and its version. The pages are
  tested in Chrome and Chromium only. Safari and Firefox are not tested.
- Review the output of `doctor` before sharing it.

Use placeholder names. Keep the label, serial number and paths of your
drive private. Never attach personal videos, catalog databases, session
links or unfiltered logs.
