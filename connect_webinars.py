#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Auto-attender for ChuvSU distance lessons.

The bot reads the live "My webinars" page (URL_WEBINARS from .env), logs in to
the student portal when needed, and joins each of today's rooms by its actual
link taken from that page — no more probing webinar1..webinar50 subdomains.

While a lesson is open the bot keeps re-reading "My webinars" every
STATUS_POLL_SECONDS seconds (portal statuses refresh about every 3 minutes and
rooms restart about every 5 minutes) and reconnects to the current room link if
the tab was closed or restarted. It starts checking at the scheduled lesson
time, waits for the live page to expose an active/current room, and stays for
a short adaptive tail after the scheduled end time.
"""

import argparse
import json
import random
import re
import time
from datetime import date, datetime, timedelta
from pathlib import Path
from urllib.parse import urlsplit

from bs4 import BeautifulSoup
from playwright.sync_api import sync_playwright

from config import (
    BASE_DIR,
    BROWSER_CHANNEL,
    BROWSER_EXECUTABLE_PATH,
    BROWSER_PROFILE_DIR,
    HEADLESS_MODE,
    LOGIN,
    PASSWORD,
    SUBGROUP,
    STATUS_POLL_SECONDS,
    URL_WEBINARS,
    WEBINAR_LISTEN_ONLY_TIMEOUT_SECONDS,
    WEBINAR_LOGIN,
    WEBINAR_MANUAL_LOGIN_TIMEOUT_SECONDS,
    WEBINAR_PASSWORD,
    resolve_browser,
)
from schedule_utils import lesson_time_range

LOGIN_SELECTORS = (
    'input[name="email"]',
    'input[name="login"]',
    'input[name="username"]',
    'input[type="email"]',
    'input[id="login"]',
    'input[id="username"]',
)
PASSWORD_SELECTORS = (
    'input[name="password"]',
    'input[id="password"]',
    'input[type="password"]',
)
# The BBB html5client audio-join modal (listen-only mode) that shows up right
# after a room join. The listen button carries
# aria-describedby="listenOnly-description" in the 2.4 client bundle; the
# text-based fallbacks cover label or localisation changes.
LISTEN_ONLY_SELECTORS = (
    '[aria-describedby="listenOnly-description"]',
    'button:has-text("Только слушать")',
    'a:has-text("Только слушать")',
    '[role="button"]:has-text("Только слушать")',
    'button:has-text("Listen only")',
    'a:has-text("Listen only")',
)
VERIFICATION_SELECTORS = (
    'input[name="code"]',
    'input[id="code"]',
    'input[name="otp"]',
    'input[id="otp"]',
    'input[autocomplete="one-time-code"]',
)
AUTHENTICATION_SELECTORS = (
    *LOGIN_SELECTORS,
    *PASSWORD_SELECTORS,
    *VERIFICATION_SELECTORS,
)

# Header names used to locate the columns of the "My webinars" table.
DATE_HEADERS = ("дата", "date")
TIME_HEADERS = ("время", "time")
TOPIC_HEADERS = (
    "тема занятия",
    "тема",
    "занятие",
)
# The portal has both "Тема занятия" (often just "Лекция") and the actual
# discipline column. Keep both values: topic remains the stable row identity,
# while subject is what the panel should show to a person.
SUBJECT_HEADERS = ("дисциплина", "discipline", "предмет", "subject")
SERVER_HEADERS = ("сервер вебинара", "сервер", "ссылка", "server")
STATE_HEADERS = ("состояние", "статус", "завершен", "state", "status")
STATE_LABELS = {
    "pending": "не начата",
    "active": "идёт",
    "ended": "завершена",
    "cancelled": "отменена",
    "unknown": "неизвестно",
}

# Fallback: recognize a row by the shape of its cells when headers are absent.
_URL_RE = re.compile(r"https?://[^\s\"'<>]+", re.I)
_TIME_RANGE_RE = re.compile(
    r"(?<!\d)(\d{1,2}:\d{2})\s*[-–—−]\s*(\d{1,2}:\d{2})(?!\d)"
)
_DATE_CELL_RE = re.compile(r"^\s*\d{1,2}[./-]\d{1,2}[./-]\d{2,4}\s*$")
# Headerless tables have no "Состояние" header, so a state cell is recognized
# by its phrase instead of by a column name.
_STATE_PHRASE_RE = re.compile(
    r"^(?:не\s+начат|не\s+начата|заверш[её]н[оы]я?|отмен[её]н[оы]я?|"
    r"перенес[её]н[оы]я?|ид[её]т\s+заняти[ея]|заняти[ея]\s+ид[её]т|ид[её]т|"
    r"ожидает|live|active|ended|finished|completed|cancelled|canceled|"
    r"postponed|pending|scheduled|upcoming)[.,;]?$",
    re.I,
)

# The bare clock of one time cell, e.g. "08:20" inside "08:20 (1)".
_CLOCK_RE = re.compile(r"\d{1,2}:\d{2}")

# The live green "войти" button has no href at all: its room link comes from
# the portal's AJAX answer, so the button only carries the meeting id —
# onclick="jointo(132948);" POSTs joinweb.php, which answers {"mes": ..., "url": ...}.
_JOIN_ID_RE = re.compile(r"jointo\(\s*(\d+)\s*\)")
_SUBGROUP_RE = re.compile(
    r"(?:\(\s*)?([12])\s*(?:-?\s*я?\s*)?подгрупп(?:а|ы)(?:\s*\))?"
    r"|подгрупп(?:а|ы)\s*([12])",
    re.IGNORECASE,
)


def lesson_matches_subgroup(lesson, subgroup=None):
    """Keep shared lessons and rows matching the selected subgroup."""
    selected = str(SUBGROUP if subgroup is None else subgroup).strip()
    if selected not in {"1", "2"}:
        return True
    text = " ".join(
        str(lesson.get(key) or "")
        for key in ("topic", "subject", "discipline")
    )
    matches = {
        match.group(1) or match.group(2)
        for match in _SUBGROUP_RE.finditer(text)
    }
    return not matches or selected in matches


def normalize_state(raw):
    """Map the portal's Russian state words to stable machine states."""
    if not isinstance(raw, str):
        return "unknown"
    text = raw.strip().lower()
    if not text:
        return "unknown"
    if any(marker in text for marker in ("идёт", "идет", "занятие", "active", "live")):
        return "active"
    if any(marker in text for marker in ("заверш", "ended", "finished", "completed")):
        return "ended"
    if any(marker in text for marker in ("отмен", "cancelled", "canceled", "postponed")):
        return "cancelled"
    if any(
        marker in text
        for marker in ("не начат", "ожидает", "pending", "scheduled", "upcoming")
    ):
        return "pending"
    return "unknown"


def _clean_cell(cell):
    """Collapse whitespace inside a table cell."""
    if not isinstance(cell, str):
        return ""
    return re.sub(r"\s+", " ", cell).strip()


def _first_clock(text):
    """The first HH:MM in a cell, ignoring decorations like "(2)"."""
    match = _CLOCK_RE.search(text or "")
    return match.group(0) if match else ""


def _cell_parts(tag):
    """Return (cleaned_text, http_links) for one table cell.

    The portal often renders the room link as an anchor whose visible text is
    only a hostname; the real URL lives in href and must be preferred.
    """
    if tag is None:
        return "", []
    text = _clean_cell(tag.get_text(" ", strip=True))
    links = []
    for anchor in tag.find_all("a", href=True):
        href = (anchor.get("href") or "").strip()
        if href.startswith(("http://", "https://")):
            links.append(href)
    return text, links


def _selected_day(soup, html):
    """The day the "My webinars" table shows (the day filter above it)."""
    match = re.search(
        r"\$\(\s*['\"]#day['\"]\s*\)\.val\(\s*['\"](\d{4}-\d{2}-\d{2})['\"]\s*\)",
        html,
    )
    if match:
        return match.group(1)
    select = soup.find("select", attrs={"name": "day"}) or soup.find(
        "select", attrs={"id": "day"}
    )
    if select is not None:
        options = select.find_all("option")
        for option in options:
            if option.has_attr("selected"):
                value = (option.get("value") or "").strip()
                if value:
                    return value
        if options:
            value = (options[0].get("value") or "").strip()
            if value:
                return value
    return None


def _column_matches(name, markers):
    """True when any marker appears in the column header text."""
    lowered = name.lower()
    return any(marker in lowered for marker in markers)


def _first_column(columns, markers):
    """The index of the first column whose header matches one of the markers."""
    for index, name in enumerate(columns):
        if _column_matches(name, markers):
            return index
    return None


def _header_rows(table):
    """Split the table into header rows and data rows.

    The header rows come from <thead> when present, otherwise from the
    leading all-<th> rows of the table.
    """
    rows = list(table.find_all("tr"))
    header_rows = []
    thead = table.find("thead")
    if thead is not None:
        header_rows = [row for row in thead.find_all("tr")]
    else:
        for row in rows:
            cells = row.find_all(["td", "th"], recursive=False)
            if cells and all(cell.name == "th" for cell in cells):
                header_rows.append(row)
            else:
                break
    header_ids = {id(row) for row in header_rows}
    data_rows = [row for row in rows if id(row) not in header_ids]
    return header_rows, data_rows


def _column_names(header_rows):
    """One header name per data column, expanding colspan and rowspan.

    Sub-header cells (the "с"/"по" pair under "Время (пара)") are joined with
    their parent column name so both parts stay recognizable.
    """
    if not header_rows:
        return []
    grid = {}
    row_count = len(header_rows)
    column_count = 0
    for row_index, row in enumerate(header_rows):
        cells = row.find_all(["td", "th"], recursive=False)
        cursor = 0
        for cell in cells:
            while (row_index, cursor) in grid:
                cursor += 1
            colspan = int(cell.get("colspan") or 1)
            rowspan = int(cell.get("rowspan") or 1)
            for covered_row in range(row_index, min(row_index + rowspan, row_count)):
                for covered_col in range(cursor, cursor + colspan):
                    grid[(covered_row, covered_col)] = _clean_cell(cell.get_text(" "))
            column_count = max(column_count, cursor + colspan)
            cursor += colspan
    if not grid:
        return []
    names = []
    for column in range(column_count):
        parts = []
        for row_index in range(row_count):
            value = grid.get((row_index, column), "")
            if value and value not in parts:
                parts.append(value)
        names.append(" ".join(parts))
    return names


def _cell_url(parts, index):
    """The room URL from the server column: a link, then a URL in the text."""
    if index is None or index >= len(parts):
        return ""
    text, links = parts[index]
    if links:
        return links[0]
    match = _URL_RE.search(text)
    return match.group(0) if match else ""


def parse_webinars_html(html):
    """Parse the "My webinars" page into lesson dictionaries.

    Returns a list of dicts with keys: date, start_time, end_time, topic,
    subject, server_url, state_raw, state. Handles the live portal table (a two-row
    header with colspan/rowspan, separate "с"/"по" time columns and the day
    filter above it) as well as plain tables with or without header cells.
    """
    if not isinstance(html, str) or not html.strip():
        return []

    soup = BeautifulSoup(html, "html.parser")
    selected_day = _selected_day(soup, html)
    lessons = []
    for table in soup.find_all("table"):
        header_rows, data_rows = _header_rows(table)
        columns = _column_names(header_rows)
        if columns:
            date_col = _first_column(columns, DATE_HEADERS)
            topic_col = _first_column(columns, TOPIC_HEADERS)
            subject_col = _first_column(columns, SUBJECT_HEADERS)
            server_col = _first_column(columns, SERVER_HEADERS)
            state_col = _first_column(columns, STATE_HEADERS)
            time_cols = [
                index
                for index, name in enumerate(columns)
                if _column_matches(name, TIME_HEADERS)
            ]
        else:
            date_col = topic_col = subject_col = server_col = state_col = None
            time_cols = []

        for row in data_rows:
            parts = [_cell_parts(tag) for tag in row.find_all(["td", "th"], recursive=False)]
            cells = [text for text, _links in parts]
            if not any(cells):
                continue

            def cell_at(index, default=""):
                if index is None or index >= len(parts):
                    return default
                value = parts[index][0]
                return value if value else default

            start_cell = cell_at(time_cols[0]) if time_cols else ""
            end_cell = cell_at(time_cols[1]) if len(time_cols) > 1 else ""
            # Real time cells carry decorations ("08:20 (1)"), so join the
            # bare clocks instead of the decorated cell texts.
            start_clock = _first_clock(start_cell)
            end_clock = _first_clock(end_cell)
            time_text = start_cell
            if start_clock and end_clock:
                time_text = f"{start_clock} - {end_clock}"

            date_text = cell_at(date_col)
            topic = cell_at(topic_col) or cell_at(subject_col)
            subject = cell_at(subject_col) or topic
            server_url = _cell_url(parts, server_col)
            state_raw = cell_at(state_col)

            # The live "войти" button stores no URL; remember its meeting id
            # so the connector can resolve the room link through joinweb.php.
            join_match = _JOIN_ID_RE.search(str(row))
            join_id = join_match.group(1) if join_match else ""

            # Fallback: locate the cells by their shape.
            if not (date_text and time_text and topic and subject and server_url):
                fallback_date = fallback_time = fallback_topic = ""
                fallback_server = fallback_state = ""
                for text, links in parts:
                    cleaned = _clean_cell(text)
                    if not cleaned:
                        continue
                    url_match = _URL_RE.search(cleaned)
                    link_text = (
                        url_match.group(0)
                        if url_match
                        else (links[0] if links else "")
                    )
                    if link_text and not fallback_server:
                        fallback_server = link_text.rstrip(".,;")
                        continue
                    range_match = _TIME_RANGE_RE.search(cleaned)
                    if range_match and not fallback_time:
                        fallback_time = cleaned
                        continue
                    if _DATE_CELL_RE.match(cleaned) and not fallback_date:
                        fallback_date = cleaned
                        continue
                    if not fallback_state and _STATE_PHRASE_RE.match(cleaned):
                        fallback_state = cleaned
                        continue
                    if (
                        len(cleaned) > 3
                        and not fallback_topic
                        and not link_text
                        and not range_match
                        and not _DATE_CELL_RE.match(cleaned)
                    ):
                        fallback_topic = cleaned

                date_text = date_text or fallback_date
                time_text = time_text or fallback_time
                topic = topic or fallback_topic
                subject = subject or topic
                server_url = server_url or fallback_server
                state_raw = state_raw or fallback_state

            # The live table has no date column; the day filter carries it.
            if not date_text:
                date_text = selected_day or ""

            if not (date_text and time_text and topic):
                continue
            subject = subject or topic
            start_time, end_time = lesson_time_range(
                {"start_time": None, "end_time": None, "time": time_text}
            ) or parse_time_pair(time_text)
            if not start_time:
                continue

            lessons.append({
                "date": date_text.strip(),
                "start_time": start_time,
                "end_time": end_time,
                "topic": topic,
                "subject": subject,
                "server_url": server_url,
                "join_id": join_id,
                "state_raw": state_raw,
                "state": normalize_state(state_raw),
            })

        if lessons:
            return lessons
    return []


def _room_url_from_text(text):
    """The room URL from joinweb.php's answer (a JSON text with mes/url)."""
    if not isinstance(text, str) or not text.strip():
        return ""
    try:
        data = json.loads(text)
    except ValueError:
        data = None
    if isinstance(data, dict):
        url = data.get("url")
        if isinstance(url, str) and url.startswith("http"):
            return url
    match = re.search(r'"url"\s*:\s*"(https?://[^"\\]+)"', text)
    return match.group(1) if match else ""


def parse_time_pair(value):
    """Extract a validated (start, end) pair from free text or None."""
    if not isinstance(value, str):
        return None, None
    match = _TIME_RANGE_RE.search(value)
    if not match:
        return None, None
    start, end = match.groups()
    try:
        datetime.strptime(start, "%H:%M")
        datetime.strptime(end, "%H:%M")
    except ValueError:
        return None, None
    return start, end


def _is_chuvsu_url(url):
    hostname = (urlsplit(url).hostname or "").lower()
    return hostname == "chuvsu.ru" or hostname.endswith(".chuvsu.ru")


class WebinarConnector:
    """Drives the visible browser through login, rooms and status polling."""

    def __init__(self):
        self.playwright = None
        self.context = None
        self.webinars_page = None
        self.active_room_pages = []
        self.last_lessons = []

    # ------------------------------------------------------------------
    # Browser lifecycle
    # ------------------------------------------------------------------
    def init_browser(self):
        try:
            self.playwright = sync_playwright().start()
            launch_options = {"headless": HEADLESS_MODE}
            browser = resolve_browser(BROWSER_CHANNEL, BROWSER_EXECUTABLE_PATH)
            if browser["path"]:
                print(f"Запускаю браузер: {browser['label']}")
                launch_options["executable_path"] = browser["path"]
            elif browser["channel"]:
                launch_options["channel"] = browser["channel"]
            else:
                raise RuntimeError(
                    f"Браузер «{browser['label']}» не найден. "
                    "Установите его или выберите другой браузер в настройках."
                )
            profile_path = Path(BROWSER_PROFILE_DIR)
            if not profile_path.is_absolute():
                profile_path = BASE_DIR / profile_path
            if browser["engine"] == "firefox":
                # Firefox cannot safely reuse a Chromium profile directory.
                # Keep a separate persistent profile while retaining the
                # configured base directory for the Chromium browsers.
                profile_path = profile_path.parent / f"{profile_path.name}-firefox"
            profile_path.mkdir(parents=True, exist_ok=True)
            engine = getattr(self.playwright, browser["engine"])
            self.context = engine.launch_persistent_context(
                str(profile_path), **launch_options
            )
            return True
        except Exception as exc:
            print(f"Не удалось запустить браузер: {exc}")
            self.close_browser()
            return False

    def close_browser(self):
        if self.context:
            try:
                self.context.close()
            except Exception:
                pass
        if self.playwright:
            try:
                self.playwright.stop()
            except Exception:
                pass
        self.active_room_pages = []
        self.webinars_page = None
        self.context = None
        self.playwright = None

    # ------------------------------------------------------------------
    # Page helpers
    # ------------------------------------------------------------------
    @staticmethod
    def _first_visible(page, selectors):
        for selector in selectors:
            locator = page.locator(selector)
            if locator.count() and locator.first.is_visible():
                return locator.first
        return None

    @staticmethod
    def _join_control(page):
        for selector in (
            'button:has-text("Войти")',
            'a:has-text("Войти")',
            'button:has-text("Join")',
            'a:has-text("Join")',
            'input[type="submit"][value*="Войти"]',
            'input[type="submit"][value*="Join"]',
        ):
            locator = page.locator(selector)
            if locator.count() and locator.first.is_visible():
                control = locator.first
                if control.is_enabled():
                    return control
        return None

    def _click_listen_only(self, page, timeout=None):
        """Click the audio-join modal's "Только слушать" button when it shows.

        The BBB html5client opens the modal right after the join
        (listenOnlyMode); the click keeps the lesson tab in listen-only mode,
        so the room needs no microphone. A missing modal is not an error —
        the helper simply reports False and leaves the page as is.
        """
        if timeout is None:
            timeout = WEBINAR_LISTEN_ONLY_TIMEOUT_SECONDS
        deadline = time.monotonic() + timeout
        control = None
        while time.monotonic() < deadline:
            try:
                control = self._first_visible(page, LISTEN_ONLY_SELECTORS)
            except Exception:
                control = None
            if control is not None:
                break
            page.wait_for_timeout(1000)
        if control is None:
            print("Модальное окно аудио не появилось.")
            return False
        print("Модальное окно аудио найдено, нажимаю «Только слушать».")
        try:
            control.click(timeout=10000)
        except Exception as exc:
            print(f"Не удалось нажать «Только слушать»: {exc}")
            return False
        page.wait_for_timeout(2500)
        return True

    def _wait_for_manual_login(self, page):
        timeout = max(0, WEBINAR_MANUAL_LOGIN_TIMEOUT_SECONDS)
        if HEADLESS_MODE or timeout == 0:
            return False

        print(f"Завершите вход в браузере (таймаут {timeout} с).")
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            try:
                login_form_visible = self._first_visible(page, AUTHENTICATION_SELECTORS)
                if not login_form_visible and self._join_control(page):
                    print("Вход в браузере завершён.")
                    return True
                page.wait_for_timeout(1000)
            except Exception:
                return False
        print("Время ожидания входа истекло.")
        return False

    def _login_if_needed(self, page, credentials=None):
        """Fill the portal login form when it is shown on a chuvsu.ru domain."""
        password_field = self._first_visible(page, PASSWORD_SELECTORS)
        if not password_field:
            return True

        hostname = (urlsplit(page.url).hostname or "").lower()
        if not _is_chuvsu_url(page.url):
            print("Форма входа открыта вне chuvsu.ru, данные не отправлены.")
            return self._wait_for_manual_login(page)

        login_field = self._first_visible(
            page, (*LOGIN_SELECTORS, 'input[type="text"]')
        )
        if not login_field or not LOGIN or not PASSWORD:
            print("На портале есть форма входа, но логин или пароль не задан.")
            return self._wait_for_manual_login(page)

        submit = self._first_visible(
            page,
            (
                'input[type="submit"][value="Войти"]',
                'button:text-is("Войти")',
                'button:text-is("Войти в систему")',
                'button:text-is("Sign in")',
                'button:text-is("Log in")',
                'button[type="submit"]',
                'input[type="submit"]',
            ),
        )
        if not submit or not submit.is_enabled():
            print("Не найдена активная кнопка входа.")
            return self._wait_for_manual_login(page)

        login_value, password_value = credentials if credentials else (LOGIN, PASSWORD)

        try:
            login_field.fill(login_value)
            password_field.fill(password_value)
            submit.click(timeout=10000)
            try:
                page.wait_for_load_state("domcontentloaded", timeout=20000)
            except Exception:
                pass
            page.wait_for_timeout(500)
        except Exception as exc:
            print(f"Ошибка входа на портале: {exc}")
            return False

        if self._first_visible(page, PASSWORD_SELECTORS):
            print("Портал по-прежнему показывает форму входа.")
            return self._wait_for_manual_login(page)
        return True

    # ------------------------------------------------------------------
    # "My webinars" page
    # ------------------------------------------------------------------
    def _select_today(self, page):
        """Make the day filter show today's webinars when that day is listed."""
        try:
            today = date.today().isoformat()
            select = page.locator("#day")
            if not select.count():
                return
            current = page.evaluate("document.querySelector('#day')?.value || ''")
            if current == today:
                return
            if not page.locator(f'#day option[value="{today}"]').count():
                return
            select.select_option(today)
            page.wait_for_load_state("domcontentloaded", timeout=15000)
            page.wait_for_timeout(1000)
        except Exception:
            pass

    def open_webinars_page(self):
        """Open (or re-open) the live 'My webinars' page and log in if needed."""
        page = self.webinars_page
        if not page or page.is_closed():
            page = self.context.new_page()
            self.webinars_page = page

        for _attempt in range(3):
            try:
                page.goto(
                    URL_WEBINARS,
                    wait_until="domcontentloaded",
                    timeout=30000,
                )
            except Exception as exc:
                print(f"Не удалось открыть {URL_WEBINARS}: {exc}")
                return False

            if not self._login_if_needed(page):
                return False

            if self._on_webinars_page(page):
                break
            # A fresh login lands on the portal's own page, not on the
            # requested one; go back now that the session exists.
            print("После входа портал открыл другую страницу, возвращаюсь.")
        else:
            print("Не удалось открыть «Мои вебинары», читаю текущую страницу.")

        self._select_today(page)

        # Wait until the table with lessons is present.
        deadline = time.monotonic() + 20
        while time.monotonic() < deadline:
            try:
                if page.locator("table").count():
                    break
            except Exception:
                pass
            page.wait_for_timeout(500)

        lessons = self.read_webinars(page)
        self.last_lessons = lessons
        print(f"Получено пар: {len(lessons)}.")
        return bool(lessons) or not self._first_visible(page, PASSWORD_SELECTORS)

    @staticmethod
    def _on_webinars_page(page):
        """True when the shown page really is the 'My webinars' table."""
        try:
            if page.evaluate("!!document.querySelector('#day')"):
                return True
        except Exception:
            pass
        return "mywebinars" in (page.url or "").lower()

    def _resolve_room_urls(self, page, join_ids):
        """Ask the portal's joinweb.php which room each 'войти' button opens."""
        script = """
            async (ids) => {
                const answers = {};
                for (const idw of ids) {
                    try {
                        const response = await fetch('joinweb.php', {
                            method: 'POST',
                            body: new URLSearchParams({idw: String(idw)})
                        });
                        answers[idw] = await response.text();
                    } catch (error) {
                        answers[idw] = '';
                    }
                }
                return answers;
            }
        """
        try:
            answers = page.evaluate(script, [str(join_id) for join_id in join_ids])
        except Exception as exc:
            print(f"Не удалось получить ссылки через joinweb.php: {exc}")
            return {}
        resolved = {}
        for join_id, answer in (answers or {}).items():
            url = _room_url_from_text(answer)
            if url:
                resolved[str(join_id)] = url
            else:
                print(f"joinweb.php не вернул ссылку для {join_id}: {str(answer)[:80]!r}")
        return resolved

    def read_webinars(self, page=None):
        """Return the current lesson list parsed from the live page."""
        page = page or self.webinars_page
        if not page or page.is_closed():
            return []
        try:
            html = page.content()
        except Exception as exc:
            print(f"Не удалось прочитать «Мои вебинары»: {exc}")
            return []
        lessons = parse_webinars_html(html)

        # Buttons without an href get their room link from joinweb.php.
        pending = [
            lesson["join_id"]
            for lesson in lessons
            if lesson.get("join_id") and not lesson.get("server_url")
        ]
        room_urls = self._resolve_room_urls(page, pending) if pending else {}
        for lesson in lessons:
            if lesson.get("join_id") and not lesson.get("server_url"):
                lesson["server_url"] = room_urls.get(str(lesson["join_id"]), "")

        for lesson in lessons:
            state = lesson["state_raw"] or STATE_LABELS.get(
                lesson["state"], "неизвестно"
            )
            display_name = lesson.get("subject") or lesson.get("topic") or "занятие"
            print(
                f"  {lesson['date']} {lesson['start_time']}-{lesson['end_time']}  "
                f"{display_name}  [{state}]"
            )
        return lessons

    # ------------------------------------------------------------------
    # Room joining
    # ------------------------------------------------------------------
    def _close_room_pages(self):
        for room_page in self.active_room_pages:
            try:
                if not room_page.is_closed():
                    room_page.close()
            except Exception:
                pass
        self.active_room_pages = []

    def join_room(self, lesson):
        """Open the lesson's room by its actual link and click Войти/Join."""
        server_url = (lesson.get("server_url") or "").strip()
        if not server_url:
            topic = lesson.get("topic") or "занятие"
            print(f"Нет ссылки на пару «{topic}», пропускаю.")
            return False

        self._close_room_pages()
        room_page = self.context.new_page()
        try:
            print(f"Открываю комнату пары: {server_url}")
            room_page.goto(
                server_url, wait_until="domcontentloaded", timeout=30000
            )
            if not self._login_if_needed(room_page, credentials=(WEBINAR_LOGIN, WEBINAR_PASSWORD)):
                room_page.close()
                return False

            control = self._join_control(room_page)
            if control:
                print("Нажимаю кнопку входа в комнате.")
                pages_before_click = list(self.context.pages)
                control.click(timeout=10000)
                room_page.wait_for_timeout(1500)
                opened_pages = [
                    candidate
                    for candidate in self.context.pages
                    if candidate not in pages_before_click and not candidate.is_closed()
                ]
                active = opened_pages[-1] if opened_pages else room_page
                if active is not room_page:
                    try:
                        room_page.close()
                    except Exception:
                        pass
                    room_page = active
            else:
                print("Кнопка входа не найдена, оставляю страницу открытой.")
            self._click_listen_only(room_page)
            self.active_room_pages.append(room_page)
            print("Вошёл в комнату, оставляю её открытой.")
            return True
        except Exception as exc:
            print(f"Не удалось открыть комнату: {exc}")
            try:
                room_page.close()
            except Exception:
                pass
            self.active_room_pages = []
            return False

    def _room_alive(self):
        """Check that at least one joined room tab is still usable."""
        for room_page in self.active_room_pages:
            if room_page.is_closed():
                continue
            try:
                if not self._first_visible(room_page, PASSWORD_SELECTORS) or self._join_control(
                    room_page
                ):
                    return True
            except Exception:
                continue
        return False

    # ------------------------------------------------------------------
    # Scheduling loop
    # ------------------------------------------------------------------
    @staticmethod
    def _lesson_datetimes(lessons):
        """Attach start/end datetimes to lessons that have valid times."""
        result = []
        for lesson in lessons:
            if not isinstance(lesson, dict):
                continue
            time_range = (
                (lesson.get("start_time"), lesson.get("end_time"))
                if lesson.get("start_time") and lesson.get("end_time")
                else None
            ) or lesson_time_range(lesson)
            if not time_range:
                print(f"Пропускаю пару с неверным временем: {lesson.get('time', '')}")
                continue
            start_time, end_time = time_range
            try:
                start_dt = datetime.strptime(start_time, "%H:%M").time()
                end_dt = datetime.strptime(end_time, "%H:%M").time()
            except ValueError:
                continue
            raw_date = (lesson.get("date", "") or "").strip()
            lesson_date = None
            if re.fullmatch(r"\d{4}-\d{2}-\d{2}", raw_date):
                try:
                    lesson_date = date.fromisoformat(raw_date)
                except ValueError:
                    lesson_date = None
            elif re.fullmatch(r"\d{1,2}[./]\d{1,2}[./]\d{4}", raw_date):
                # The portal may use DD.MM.YYYY.
                try:
                    lesson_date = datetime.strptime(raw_date, "%d.%m.%Y").date()
                except ValueError:
                    lesson_date = None
            if lesson_date is None:
                # Unknown date format; fall back to today.
                lesson_date = date.today()
            start = datetime.combine(lesson_date, start_dt)
            end = datetime.combine(lesson_date, end_dt)
            if end <= start:
                continue
            result.append((start, end, lesson))
        return sorted(result, key=lambda item: item[0])

    @staticmethod
    def _wait_until(target):
        while True:
            remaining = (target - datetime.now()).total_seconds()
            if remaining <= 0:
                return
            time.sleep(min(15, max(1, remaining)))

    @staticmethod
    def _lesson_is_available(lesson, available_after=None):
        """Return whether the live page currently exposes a room to enter.

        The scheduled start is only the earliest moment when we check.  The
        portal can publish a room later, so a pending row without a room URL
        must stay in the polling loop instead of being treated as a failed
        one-shot join.
        """
        state = (lesson.get("state") or "unknown").strip().lower()
        if state in {"ended", "cancelled", "pending"}:
            return False
        # ``unknown`` is used by portal rows whose status cell is a time or
        # another decoration.  In that case a current room URL is the useful
        # availability signal.  A clearly pending row must wait for the
        # portal to switch to active, even when an old link is still visible.
        has_room = bool((lesson.get("server_url") or "").strip())
        if state == "active":
            return has_room
        if state == "unknown":
            # A status cell containing a time or decoration is common on the
            # portal.  Do not enter a not-yet-started row early: use its room
            # link only once the scheduled start has arrived.
            return has_room and (
                available_after is not None and datetime.now() >= available_after
            )
        return False

    @staticmethod
    def _same_lesson(candidate, lesson):
        return (
            candidate.get("topic") == lesson.get("topic")
            and candidate.get("start_time") == lesson.get("start_time")
        )

    def _fresh_lesson(self, lesson):
        """Refresh the portal and return the current row for one lesson."""
        if not self.open_webinars_page():
            return None
        for candidate in self.last_lessons:
            if self._same_lesson(candidate, lesson):
                return candidate
        return None

    def _wait_for_room(self, lesson, join_at, leave_at, start_at):
        """Wait from the earliest join time until the portal opens the room.

        A lesson may appear in the timetable before its join button or room
        link is published.  Re-read the live page until the row has a current
        room URL, then retry the join.  The loop ends at the scheduled room
        deadline, so a missing lesson cannot block later lessons forever.
        """
        now = datetime.now()
        # If the portal already says the lesson is active, availability wins
        # over the configured early-entry window and we can enter now.
        if self._lesson_is_available(lesson):
            if self.join_room(lesson):
                return lesson
            print("Не удалось войти, проверяю доступность снова…")
        if now < join_at:
            print(
                f"Проверяю доступность с {join_at:%H:%M}: "
                f"{lesson.get('topic', 'следующая пара')}."
            )
            self._wait_until(join_at)

        current = lesson
        interval = max(5, min(STATUS_POLL_SECONDS, 30))
        while datetime.now() < leave_at:
            if self._lesson_is_available(current, start_at):
                joined = self.join_room(current)
                if joined:
                    return current
                print("Не удалось войти, проверяю доступность снова…")
            else:
                print("Пара ещё не открыта, проверяю снова…")

            remaining = (leave_at - datetime.now()).total_seconds()
            if remaining <= 0:
                break
            time.sleep(min(interval, remaining))
            fresh = self._fresh_lesson(lesson)
            if fresh is not None:
                current = fresh

        print(
            f"Пара «{lesson.get('topic', 'занятие')}» "
            "не открылась до конца времени ожидания."
        )
        return None

    @staticmethod
    def _lesson_leave_at(end_at, next_start=None):
        """Pick a short natural tail after a lesson, capped by the next one."""
        delay_minutes = random.randint(3, 10)
        deadline = end_at + timedelta(minutes=delay_minutes)
        if next_start is not None and next_start < deadline:
            return next_start
        return deadline

    def run(self, dry_run=False):
        """Main auto-attendance loop driven by the live 'My webinars' page."""
        if not self.open_webinars_page():
            print("Не удалось прочитать «Мои вебинары».")
            return False

        today = date.today()
        lessons = [item for item in self._lesson_datetimes(self.last_lessons)]
        todays_lessons = [
            (start, end, lesson)
            for start, end, lesson in lessons
            if start.date() == today
            and lesson_matches_subgroup(lesson)
            and not lesson.get("server_url", "").startswith(
                ("http://localhost", "https://localhost")
            )
        ]

        print(f"Пары в расписании: {len(lessons)}; на сегодня: {len(todays_lessons)}.")
        if dry_run:
            return True

        if not todays_lessons:
            print("На сегодня пар нет.")
            return True

        connection_failed = False
        for index, (start, end, lesson) in enumerate(todays_lessons):
            join_at = start
            next_start = (
                todays_lessons[index + 1][0]
                if index + 1 < len(todays_lessons)
                else None
            )
            leave_at = self._lesson_leave_at(end, next_start)

            now = datetime.now()
            if now >= leave_at:
                print(f"Пара «{lesson.get('topic', 'занятие')}» уже закончилась, пропускаю.")
                continue

            current_lesson = self._wait_for_room(lesson, join_at, leave_at, start)
            if current_lesson is None:
                connection_failed = True
                continue

            joined = True
            joined_url = (current_lesson.get("server_url") or "").strip()
            if next_start is not None and leave_at == next_start:
                print(f"Остаюсь до следующей пары ({leave_at:%H:%M}) или до её появления.")
            else:
                print(f"Остаюсь ещё на короткое время, до {leave_at:%H:%M}.")

            # Poll the portal while inside the room; reconnect on restarts.
            poll_interval = max(1, STATUS_POLL_SECONDS)
            deadline = leave_at.timestamp()
            last_state = current_lesson.get("state", "unknown")
            while datetime.now().timestamp() < deadline:
                time.sleep(min(poll_interval, 30))

                # Re-read the live page in its own tab.
                if not self.open_webinars_page():
                    continue
                current_lessons = self.last_lessons
                next_is_available = False
                for fresh in current_lessons:
                    if self._same_lesson(fresh, lesson):
                        fresh_state = fresh.get("state", "unknown")
                        if fresh_state != last_state:
                            print(
                                f"Статус портала изменился: {last_state} → {fresh_state}"
                            )
                            last_state = fresh_state
                        # The portal may have restarted the room with a new link.
                        fresh_url = (fresh.get("server_url") or "").strip()
                        if fresh_url and _is_chuvsu_url(fresh_url):
                            url_changed = fresh_url != joined_url
                            if url_changed:
                                print("Ссылка на комнату изменилась, переподключаюсь.")
                                joined_url = fresh_url
                            if self.active_room_pages and url_changed:
                                joined = self.join_room({**lesson, "server_url": fresh_url})
                    if next_start is not None:
                        next_lesson = todays_lessons[index + 1][2]
                        if self._same_lesson(fresh, next_lesson) and self._lesson_is_available(
                            fresh, next_start
                        ):
                            next_is_available = True
                if next_is_available:
                    print("Следующая пара уже доступна, переключаюсь на неё.")
                    break

                if not self._room_alive():
                    print("Вкладка пары закрыта или перезапущена, переподключаюсь.")
                    joined = self.join_room({**lesson, "server_url": joined_url})

            self._close_room_pages()
            connection_failed = connection_failed or not joined
        return not connection_failed


def main(argv=None):
    argument_parser = argparse.ArgumentParser(description=__doc__)
    argument_parser.add_argument(
        "--dry-run",
        action="store_true",
        help="войти, прочитать «Мои вебинары» и вывести пары без входа в комнаты",
    )
    argument_parser.add_argument(
        "--dump-lessons",
        action="store_true",
        help="войти, прочитать «Мои вебинары» и вывести список пар в JSON (для панели)",
    )
    args = argument_parser.parse_args(argv)

    if args.dump_lessons:
        # The GUI control panel asks for the lesson list as JSON.
        dump_connector = WebinarConnector()
        if not dump_connector.init_browser():
            return 1
        try:
            dump_connector.open_webinars_page()
            lessons = [
                lesson for lesson in dump_connector.last_lessons
                if lesson_matches_subgroup(lesson)
            ]
            print(json.dumps(lessons, ensure_ascii=False))
        finally:
            dump_connector.close_browser()
        return 0

    connector = WebinarConnector()
    if not connector.init_browser():
        return 1
    try:
        return 0 if connector.run(dry_run=args.dry_run) else 1
    finally:
        connector.close_browser()


if __name__ == "__main__":
    raise SystemExit(main())
