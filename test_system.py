#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Offline preflight checks. This script does not access university websites."""

import importlib.util
from pathlib import Path

from config import (
    BROWSER_CHANNEL,
    BROWSER_EXECUTABLE_PATH,
    JOIN_EARLY_MINUTES,
    STATUS_POLL_SECONDS,
    URL_WEBINARS,
    validate_config,
)
from connect_webinars import normalize_state, parse_webinars_html
from schedule_utils import lesson_time_range, parse_time_range


def main():
    checks = []
    checks.append(("Playwright", importlib.util.find_spec("playwright") is not None))
    checks.append(("BeautifulSoup", importlib.util.find_spec("bs4") is not None))
    checks.append(("python-dotenv", importlib.util.find_spec("dotenv") is not None))
    checks.append(
        ("Schedule time parser", parse_time_range("1 пара 08:20 - 09:40") == ("08:20", "09:40"))
    )
    checks.append(
        ("Legacy schedule format", lesson_time_range({"time": "2 пара 09:50–11:10"}) == ("09:50", "11:10"))
    )
    checks.append(("Browser channel is msedge", BROWSER_CHANNEL == "msedge"))
    checks.append(
        (
            "Browser executable path",
            not BROWSER_EXECUTABLE_PATH or Path(BROWSER_EXECUTABLE_PATH).exists(),
        )
    )
    checks.append(
        (
            "URL_WEBINARS configured",
            URL_WEBINARS.startswith("https://lk.chuvsu.ru/"),
        )
    )
    checks.append(
        ("Schedule starts at lesson time", JOIN_EARLY_MINUTES == 0)
    )
    checks.append(("Status poll interval sane", 10 <= STATUS_POLL_SECONDS <= 600))

    sample_html = """
    <table>
      <tr><th>Дата</th><th>Время</th><th>Дисциплина</th><th>Сервер вебинара</th><th>Состояние</th></tr>
      <tr><td>2026-01-17</td><td>08:20 - 09:40</td><td>Математика</td>
          <td>https://webinar3.chuvsu.ru/room/x</td><td>Идёт занятие</td></tr>
    </table>
    """
    parsed = parse_webinars_html(sample_html)
    checks.append(
        (
            "My webinars parser",
            len(parsed) == 1
            and parsed[0]["start_time"] == "08:20"
            and parsed[0]["server_url"] == "https://webinar3.chuvsu.ru/room/x"
            and parsed[0]["state"] == "active",
        )
    )
    checks.append(
        ("State normalization", normalize_state("Не начат") == "pending"
         and normalize_state("Завершено") == "ended")
    )

    config_errors = validate_config()
    checks.append(("Configuration valid", not config_errors))

    print("Local project checks (no network access):")
    for name, passed in checks:
        print(f"{'PASS' if passed else 'FAIL'}  {name}")
    for error in config_errors:
        print(f"      {error}")
    return 0 if all(passed for _, passed in checks) else 1


if __name__ == "__main__":
    raise SystemExit(main())
