"""Offline tests for waiting until the portal actually opens a lesson room."""

import unittest
from datetime import datetime, timedelta
from unittest import mock

import connect_webinars
from connect_webinars import WebinarConnector


class LessonAvailabilityTests(unittest.TestCase):
    def test_post_end_delay_is_random_but_bounded(self):
        end = datetime(2026, 12, 19, 9, 40)
        with mock.patch.object(connect_webinars.random, "randint", return_value=7):
            self.assertEqual(
                WebinarConnector._lesson_leave_at(end),
                datetime(2026, 12, 19, 9, 47),
            )

    def test_next_lesson_caps_post_end_delay(self):
        end = datetime(2026, 12, 19, 9, 40)
        next_start = datetime(2026, 12, 19, 9, 45)
        with mock.patch.object(connect_webinars.random, "randint", return_value=10):
            self.assertEqual(
                WebinarConnector._lesson_leave_at(end, next_start), next_start
            )

    def test_pending_row_is_not_available_even_with_old_link(self):
        self.assertFalse(
            WebinarConnector._lesson_is_available(
                {"state": "pending", "server_url": "https://webinar1.chuvsu.ru/room"}
            )
        )

    def test_pending_row_stays_unavailable_after_scheduled_start(self):
        self.assertFalse(
            WebinarConnector._lesson_is_available(
                {"state": "pending", "server_url": "https://webinar1.chuvsu.ru/room"},
                datetime.now() - timedelta(seconds=1),
            )
        )

    def test_active_row_with_room_link_is_available(self):
        self.assertTrue(
            WebinarConnector._lesson_is_available(
                {"state": "active", "server_url": "https://webinar1.chuvsu.ru/room"}
            )
        )

    def test_active_row_without_room_link_stays_pending(self):
        self.assertFalse(WebinarConnector._lesson_is_available({"state": "active"}))

    def test_unknown_row_with_link_waits_until_scheduled_start(self):
        self.assertFalse(
            WebinarConnector._lesson_is_available(
                {"state": "unknown", "server_url": "https://webinar1.chuvsu.ru/room"},
                datetime.now() + timedelta(minutes=1),
            )
        )

    def test_unknown_row_with_link_is_available_after_start(self):
        self.assertTrue(
            WebinarConnector._lesson_is_available(
                {"state": "unknown", "server_url": "https://webinar1.chuvsu.ru/room"},
                datetime.now() - timedelta(seconds=1),
            )
        )


class WaitForRoomTests(unittest.TestCase):
    def setUp(self):
        self.connector = WebinarConnector.__new__(WebinarConnector)
        self.base = datetime(2026, 12, 19, 8, 18)
        self.join_at = self.base - timedelta(seconds=1)
        self.leave_at = self.base + timedelta(seconds=60)

    def _fake_clock(self, values):
        clock = iter(values)
        return mock.patch.object(
            connect_webinars, "datetime", type("FakeDateTime", (), {
                "now": staticmethod(lambda: next(clock)),
            }),
        )

    def test_pending_row_refreshes_until_active_then_joins(self):
        pending = {
            "topic": "Лекция",
            "start_time": "08:20",
            "state": "pending",
            "server_url": "",
        }
        active = {**pending, "state": "active",
                  "server_url": "https://webinar1.chuvsu.ru/room"}
        self.connector.join_room = mock.Mock(return_value=True)
        self.connector._fresh_lesson = mock.Mock(return_value=active)

        # Initial poll sees pending; the next poll sees the room after the
        # portal has opened it. No real time is spent in this test.
        with self._fake_clock([self.base, self.base, self.base, self.base + timedelta(seconds=1)]), \
                mock.patch.object(connect_webinars.time, "sleep"):
                result = self.connector._wait_for_room(
                    pending, self.join_at, self.leave_at, self.base + timedelta(minutes=2)
                )

        self.assertIs(result, active)
        self.connector.join_room.assert_called_once_with(active)
        self.connector._fresh_lesson.assert_called_once_with(pending)

    def test_pending_row_expires_without_joining(self):
        pending = {
            "topic": "Лекция",
            "start_time": "08:20",
            "state": "pending",
            "server_url": "",
        }
        self.connector.join_room = mock.Mock(return_value=True)
        self.connector._fresh_lesson = mock.Mock(return_value=pending)
        deadline = self.base + timedelta(seconds=1)

        with self._fake_clock([self.base, self.base, self.base, self.base + timedelta(seconds=2)]), \
                mock.patch.object(connect_webinars.time, "sleep"):
                result = self.connector._wait_for_room(
                    pending, self.join_at, deadline, self.base + timedelta(minutes=2)
                )

        self.assertIsNone(result)
        self.connector.join_room.assert_not_called()


if __name__ == "__main__":
    unittest.main()
