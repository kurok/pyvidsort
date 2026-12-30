"""Select a browser for a private trial without using a persistent profile."""

import os


def add_browser_option(parser):
    parser.add_argument(
        "--browser",
        choices=("chromium", "firefox"),
        default="chromium",
        help="browser for the trial (default: chromium)",
    )


def launch_browser(playwright, name, *, headless):
    if name == "chromium":
        return playwright.chromium.launch(
            headless=headless, executable_path=os.getenv("CHROME_PATH")
        )

    from playwright.sync_api import Error

    try:
        return playwright.firefox.launch(headless=headless)
    except Error as exc:
        message = str(exc)
        if "Executable doesn't exist at " in message:
            raise SystemExit(
                "The Playwright-managed Firefox executable is missing. Run "
                "python -m playwright install firefox."
            ) from None
        if "Could not find profile folder." in message:
            raise SystemExit(
                "Firefox could not open its temporary profile. Check temporary directory access "
                "or retry with --browser chromium."
            ) from None
        raise SystemExit(
            "Firefox did not start. Check the Playwright-managed Firefox installation "
            "or retry with --browser chromium."
        ) from None
