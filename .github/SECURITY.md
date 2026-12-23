# Reporting a security problem

Report any of these privately:

- a write to source media that nobody asked for
- access outside the selected folder
- exposure of private catalog data
- a way to bypass a review or confirmation step

## Protect your data first

If data may be at risk, stop write operations. Keep any quarantine
folder and its recovery journal together. Preserve the original drive,
and reproduce problems on disposable copies only.

## Supported versions

Fixes go to the `main` branch only. No version has been released yet.
If you can, check on generated clips or disposable copies whether the latest
commit still has the problem. A newer commit can upgrade your catalog, so use a
new work directory for the test. Include the commit you tested.

## Contact the maintainer privately

1. If the repository's **Security** tab offers **Report a vulnerability**,
   use [GitHub private reporting](https://github.com/kurok/pyvidsort/security/advisories/new).
2. If it is unavailable, contact the maintainer through your existing private
   channel.
3. If you have no channel, [request a private contact](https://github.com/kurok/pyvidsort/issues/new)
   from @kurok with only the words “Private contact requested”. Wait for an
   agreed private channel before describing the problem.

Do not post sensitive details in an issue, pull request, public fork or CI
log. One person maintains the project, so a reply can take some time.

## What to send privately

- Describe the affected command or page, OS, Python version and filesystem.
- Explain the impact and give the smallest reproduction you can with
  generated data. Include whether originals or recovery records changed.
- Omit real footage, catalogs, location data, access tokens, browser
  session URLs and absolute paths. Check redacted output before sharing.

Coordinate disclosure with the maintainer while a fix and a regression test
are prepared.
