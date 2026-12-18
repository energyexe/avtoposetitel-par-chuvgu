#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Run the ChuvSU auto-attender for distance lessons.

The live "My webinars" page (URL_WEBINARS) is the source of truth; the stale
schedule.json from 2024-12-07 is no longer used by this flow.
"""

import sys

from config import validate_config
from connect_webinars import main as run_auto_attender


def main(argv=None):
    errors = validate_config()
    if errors:
        print("Проверьте настройки:")
        for error in errors:
            print(f"- {error}")
        return 1

    arguments = list(sys.argv[1:]) if argv is None else list(argv)
    dry_run = "--dry-run" in arguments
    dump_lessons = "--dump-lessons" in arguments
    forwarded = []
    if dry_run:
        forwarded.append("--dry-run")
    if dump_lessons:
        forwarded.append("--dump-lessons")
    return run_auto_attender(forwarded)


if __name__ == "__main__":
    raise SystemExit(main())
