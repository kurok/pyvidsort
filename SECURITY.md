# Reporting a security problem

Please report unexpected writes to source media, access outside a selected
folder, exposure of private catalog data or a way to bypass a review or
confirmation step. The current development branch is `main`. Include the
commit or installed version you tested.

## Contact the maintainer privately

If the repository's **Security** tab offers **Report a vulnerability**,
use [GitHub private reporting](https://github.com/kurok/pyvidsort/security/advisories/new).
If it is unavailable, contact the maintainer through your existing private
channel. If you have no channel, [request a private contact](https://github.com/kurok/pyvidsort/issues/new)
from @kurok with only the words “Private contact requested”. Wait for an
agreed private channel before describing the problem. Do not post
sensitive details in an issue, pull request, public fork or CI log.

## What to send privately

- Describe the affected command or page, OS, Python version and filesystem.
- Explain the impact and give the smallest reproduction you can with
  generated data. Include whether originals or recovery records changed.
- Omit real footage, catalogs, location data, access tokens, browser
  session URLs and absolute paths. Check redacted output before sharing.

If data may be at risk, stop write operations. Keep any quarantine
folder and its recovery journal together. Preserve the original drive
and reproduce problems on disposable inputs only. Coordinate disclosure
with the maintainer while a fix and regression test are prepared.
