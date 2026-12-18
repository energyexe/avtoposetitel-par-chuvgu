#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Optional local Chromium/Edge launch check; it does not visit a website."""

from playwright.sync_api import sync_playwright

from config import BROWSER_CHANNEL, HEADLESS_MODE


def main():
    launch_options = {"headless": HEADLESS_MODE}
    if BROWSER_CHANNEL:
        launch_options["channel"] = BROWSER_CHANNEL
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(**launch_options)
        page = browser.new_page()
        print(f"Browser launched; blank page title is {page.title()!r}.")
        browser.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
