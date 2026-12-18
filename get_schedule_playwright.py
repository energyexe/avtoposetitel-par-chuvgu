#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Fetch the Saturday schedule from the ChuvSU timetable site."""

import json
import re
from datetime import date, datetime, timedelta
from pathlib import Path

from bs4 import BeautifulSoup
from playwright.sync_api import sync_playwright

from config import (
    BASE_DIR,
    BROWSER_CHANNEL,
    BROWSER_PROFILE_DIR,
    HEADLESS_MODE,
    LOGIN,
    PASSWORD,
    SCHEDULE_FILE,
)
from schedule_utils import parse_time_range


AUTH_URL = "https://tt.chuvsu.ru/auth"
SCHEDULE_URL = "https://tt.chuvsu.ru/index/grouptt/gr/8864"
DAY_CODES = {
    "Воскресенье": ("ВС",),
    "Понедельник": ("ПН",),
    "Вторник": ("ВТ",),
    "Среда": ("СР",),
    "Четверг": ("ЧТ",),
    "Пятница": ("ПТ",),
    "Суббота": ("СБ", "СО"),
}


class ScheduleParser:
    """Keep one Playwright context and page for the complete login flow."""

    def __init__(self):
        self.playwright = None
        self.context = None
        self.page = None
        self.selected_day = None

    def init_browser(self):
        try:
            self.playwright = sync_playwright().start()
            launch_options = {"headless": HEADLESS_MODE}
            if BROWSER_CHANNEL:
                launch_options["channel"] = BROWSER_CHANNEL
            profile_path = Path(BROWSER_PROFILE_DIR)
            if not profile_path.is_absolute():
                profile_path = BASE_DIR / profile_path
            profile_path.mkdir(parents=True, exist_ok=True)
            self.context = self.playwright.chromium.launch_persistent_context(
                str(profile_path), **launch_options
            )
            self.page = (
                self.context.pages[0]
                if self.context.pages
                else self.context.new_page()
            )
            return True
        except Exception as exc:
            print(f"Browser startup failed: {exc}")
            self.close_browser()
            return False

    @staticmethod
    def _first_visible(page, selectors):
        for selector in selectors:
            locator = page.locator(selector)
            if locator.count() and locator.first.is_visible():
                return locator.first
        return None

    def login_to_schedule(self):
        try:
            self.page.goto(AUTH_URL, wait_until="domcontentloaded", timeout=30000)
            try:
                self.page.locator('input[type="password"]').first.wait_for(
                    state="visible", timeout=3000
                )
            except Exception:
                pass

            password_field = self._first_visible(self.page, [
                'input[name="password"]',
                'input[id="password"]',
                'input[type="password"]',
            ])
            current_url = self.page.url.lower()
            login_path = any(
                marker in current_url for marker in ("/auth", "/login", "/signin")
            )
            if not password_field and not login_path:
                print("Using the existing timetable browser session.")
                return True
            if not LOGIN or not PASSWORD:
                print("Set CHUVSU_LOGIN and CHUVSU_PASSWORD in .env first.")
                return False

            login_field = self._first_visible(self.page, [
                'input[name="email"]',
                'input[name="login"]',
                'input[type="email"]',
                'input[id="login"]',
                'input[type="text"]',
            ])
            if not login_field or not password_field:
                print("Could not find the timetable login fields.")
                return False

            login_field.fill(LOGIN)
            password_field.fill(PASSWORD)
            submit = self._first_visible(self.page, [
                'input[type="submit"][value="Войти"]',
                'button:text-is("Войти")',
                'button:text-is("Войти в систему")',
                'button[type="submit"]',
                'input[type="submit"]',
            ])
            if not submit or not submit.is_enabled():
                print("Could not find an enabled login button.")
                return False

            submit.click()
            self.page.wait_for_load_state("domcontentloaded", timeout=15000)
            self.page.wait_for_timeout(500)
            remaining_password = self._first_visible(
                self.page, ['input[type="password"]']
            )
            if remaining_password:
                print("The timetable site still shows its login form.")
                return False
            return True
        except Exception as exc:
            print(f"Timetable login failed: {exc}")
            return False

    def get_schedule_for_day(self, day_name):
        codes = DAY_CODES.get(day_name)
        if not codes:
            print(f"Unsupported day: {day_name}")
            return False

        try:
            self.page.goto(SCHEDULE_URL, wait_until="domcontentloaded", timeout=30000)
            self.page.locator('input[type="radio"]').first.wait_for(
                state="visible", timeout=15000
            )
            radio = None
            for code in codes:
                candidate = self.page.locator(
                    f'input[type="radio"][value="{code}"]'
                )
                if candidate.count() and candidate.first.is_visible():
                    radio = candidate.first
                    break
            if not radio:
                print(f"Could not find the day selector for {day_name}.")
                return False

            radio.check()
            try:
                self.page.wait_for_load_state("networkidle", timeout=5000)
            except Exception:
                self.page.wait_for_timeout(500)
            self.selected_day = day_name
            return True
        except Exception as exc:
            print(f"Selecting {day_name} failed: {exc}")
            return False

    def parse_schedule_table(self):
        if not self.page:
            return []
        try:
            return self.parse_schedule_html(self.page.content())
        except Exception as exc:
            print(f"Parsing the timetable failed: {exc}")
            return []

    @staticmethod
    def parse_schedule_html(html):
        soup = BeautifulSoup(html, "html.parser")
        for table in soup.find_all("table"):
            schedule = []
            for row in table.find_all("tr"):
                cells = row.find_all(["td", "th"], recursive=False)
                if len(cells) < 2:
                    continue

                time_index = None
                time_range = None
                for index, cell in enumerate(cells):
                    candidate = cell.get_text(" ", strip=True)
                    parsed = parse_time_range(candidate)
                    if parsed:
                        time_index = index
                        time_range = parsed
                        time_text = candidate
                        break
                if time_index is None:
                    continue

                topic = next(
                    (
                        cell.get_text(" ", strip=True)
                        for cell in cells[time_index + 1:]
                        if cell.get_text(" ", strip=True)
                    ),
                    "",
                )
                if not topic and time_index > 0:
                    topic = " ".join(
                        cell.get_text(" ", strip=True)
                        for cell in cells[:time_index]
                        if cell.get_text(" ", strip=True)
                    )
                if not topic:
                    continue

                period = re.search(r"\b(\d+)\s*пара\b", time_text, re.I)
                label = f"{period.group(1)} пара " if period else ""
                start_time, end_time = time_range
                schedule.append({
                    "time": f"{label}{start_time} - {end_time}",
                    "start_time": start_time,
                    "end_time": end_time,
                    "topic": topic,
                })
            if schedule:
                return schedule
        return []

    @staticmethod
    def target_date(day_name, today=None):
        weekdays = {
            "Понедельник": 0,
            "Вторник": 1,
            "Среда": 2,
            "Четверг": 3,
            "Пятница": 4,
            "Суббота": 5,
            "Воскресенье": 6,
        }
        current = today or date.today()
        offset = (weekdays[day_name] - current.weekday()) % 7
        return current + timedelta(days=offset)

    def save_schedule_to_json(self, schedule, day_name="Суббота"):
        try:
            schedule_date = self.target_date(day_name)
            data = {
                "date": schedule_date.isoformat(),
                "day_of_week": day_name,
                "schedule": schedule,
                "parser_version": "4.0",
            }
            with SCHEDULE_FILE.open("w", encoding="utf-8") as output:
                json.dump(data, output, ensure_ascii=False, indent=2)
            print(f"Saved {len(schedule)} lessons to {SCHEDULE_FILE}.")
            return True
        except Exception as exc:
            print(f"Saving the timetable failed: {exc}")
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
        self.page = None
        self.context = None
        self.playwright = None


def main():
    parser = ScheduleParser()
    try:
        if not parser.init_browser():
            return 1
        if not parser.login_to_schedule():
            return 1
        if not parser.get_schedule_for_day("Суббота"):
            return 1
        schedule = parser.parse_schedule_table()
        if not schedule:
            print("No lessons were found. The saved schedule was left untouched.")
            return 1
        return 0 if parser.save_schedule_to_json(schedule) else 1
    finally:
        parser.close_browser()


if __name__ == "__main__":
    raise SystemExit(main())
