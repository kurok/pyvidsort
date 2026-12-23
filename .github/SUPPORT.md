# Getting help with pyvidsort

Start with the [quick start](../README.md#quick-start) and
[diagnostic checks](../docs/development/testing.md). For a problem on a particular drive,
note the OS and filesystem type. Keep its label, serial number and
paths private.

| Need | Where to go |
| --- | --- |
| Installation, options or platform support | Run `pyvidsort --help` and `pyvidsort doctor --redact`. Review the output before sharing. |
| Unexpected behavior or a feature request | [Search existing issues](https://github.com/kurok/pyvidsort/issues) and [choose a form](https://github.com/kurok/pyvidsort/issues/new/choose). |
| Interrupted cleanup | Pause further writes. Follow the [recovery guide](../docs/guide/cleanup.md) and preserve the quarantine and journal together. |
| Security or privacy risk | Use the [private reporting instructions](SECURITY.md). |
| Community concern | Follow the [code of conduct](CODE_OF_CONDUCT.md). |

A useful report includes the expected result, what happened, the version
or commit and a minimal example made with [generated clips](../docs/development/testing.md).
Use placeholder names. Never attach personal videos, catalog databases,
session links or unfiltered logs.
