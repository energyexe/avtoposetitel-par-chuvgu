"""Shared parsing helpers for schedule entries."""

import re
from datetime import datetime


_TIME_RANGE_RE = re.compile(
    r"(?<!\d)(\d{1,2}:\d{2})\s*[-–—−]\s*(\d{1,2}:\d{2})(?!\d)"
)


def parse_time_range(value):
    """Extract a validated start/end pair from lesson text or return None."""
    if not isinstance(value, str):
        return None
    match = _TIME_RANGE_RE.search(value)
    if not match:
        return None
    start, end = match.groups()
    try:
        datetime.strptime(start, "%H:%M")
        datetime.strptime(end, "%H:%M")
    except ValueError:
        return None
    return start, end


def lesson_time_range(lesson):
    """Read time fields from current and legacy schedule JSON formats."""
    if not isinstance(lesson, dict):
        return None
    start = lesson.get("start_time")
    end = lesson.get("end_time")
    if start and end:
        try:
            datetime.strptime(start, "%H:%M")
            datetime.strptime(end, "%H:%M")
            return start, end
        except (TypeError, ValueError):
            return None
    return parse_time_range(lesson.get("time", ""))
