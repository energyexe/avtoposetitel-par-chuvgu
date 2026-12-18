import unittest

from connect_webinars import WebinarConnector, normalize_state, parse_webinars_html
from get_schedule_playwright import ScheduleParser
from schedule_utils import lesson_time_range, parse_time_range


class ScheduleTimeTests(unittest.TestCase):
    def test_parses_lesson_label_and_ascii_dash(self):
        self.assertEqual(
            parse_time_range("1 пара 08:20 - 09:40"), ("08:20", "09:40")
        )

    def test_parses_unicode_dash(self):
        self.assertEqual(parse_time_range("09:50–11:10"), ("09:50", "11:10"))

    def test_rejects_end_time_without_interval(self):
        self.assertIsNone(parse_time_range("09:40"))

    def test_rejects_invalid_clock_value(self):
        self.assertIsNone(parse_time_range("27:80 - 28:00"))

    def test_reads_structured_and_legacy_schedule_entries(self):
        self.assertEqual(
            lesson_time_range({"start_time": "08:20", "end_time": "09:40"}),
            ("08:20", "09:40"),
        )
        self.assertEqual(
            lesson_time_range({"time": "3 пара 11:20 - 12:40"}),
            ("11:20", "12:40"),
        )

    def test_html_parser_preserves_the_complete_lesson_interval(self):
        html = """
        <table>
          <tr><th>Время</th><th>Предмет</th></tr>
          <tr><td>1 пара 08:20 - 09:40</td><td>Математика</td></tr>
        </table>
        """
        lessons = ScheduleParser.parse_schedule_html(html)
        self.assertEqual(len(lessons), 1)
        self.assertEqual(lessons[0]["time"], "1 пара 08:20 - 09:40")
        self.assertEqual(lessons[0]["start_time"], "08:20")
        self.assertEqual(lessons[0]["end_time"], "09:40")

    def test_connector_accepts_the_generated_schedule_shape(self):
        lessons = WebinarConnector._lesson_datetimes([
            {"date": "2026-01-17", "start_time": "09:50", "end_time": "11:10",
             "topic": "Высшая математика"},
            {"date": "2026-01-17", "start_time": "08:20", "end_time": "09:40",
             "topic": "Анализ"},
        ])
        self.assertEqual([item[0].strftime("%H:%M") for item in lessons], ["08:20", "09:50"])


class NormalizeStateTests(unittest.TestCase):
    def test_maps_russian_states(self):
        self.assertEqual(normalize_state("Не начат"), "pending")
        self.assertEqual(normalize_state("Идёт занятие"), "active")
        self.assertEqual(normalize_state("Занятие идёт"), "active")
        self.assertEqual(normalize_state("Завершено"), "ended")
        self.assertEqual(normalize_state("Отменено"), "cancelled")

    def test_maps_english_states(self):
        self.assertEqual(normalize_state("Pending"), "pending")
        self.assertEqual(normalize_state("Live"), "active")
        self.assertEqual(normalize_state("Finished"), "ended")
        self.assertEqual(normalize_state("Cancelled"), "cancelled")

    def test_unknown_and_empty_values(self):
        self.assertEqual(normalize_state(""), "unknown")
        self.assertEqual(normalize_state(None), "unknown")
        self.assertEqual(normalize_state("что-то странное"), "unknown")


class ParseWebinarsHtmlTests(unittest.TestCase):
    def test_parses_table_with_headers(self):
        html = """
        <table>
          <tr><th>Дата</th><th>Время</th><th>Дисциплина</th><th>Сервер вебинара</th><th>Состояние</th></tr>
          <tr>
            <td>2026-01-17</td>
            <td>08:20 - 09:40</td>
            <td>Математический анализ</td>
            <td><a href="https://webinar3.chuvsu.ru/room/abc">webinar3.chuvsu.ru</a></td>
            <td>Идёт занятие</td>
          </tr>
          <tr>
            <td>2026-01-17</td>
            <td>11:20 - 12:40</td>
            <td>Дискретная математика</td>
            <td><a href="https://webinar7.chuvsu.ru/room/xyz">webinar7.chuvsu.ru</a></td>
            <td>Не начат</td>
          </tr>
        </table>
        """
        lessons = parse_webinars_html(html)
        self.assertEqual(len(lessons), 2)

        first, second = lessons
        self.assertEqual(first["date"], "2026-01-17")
        self.assertEqual(first["start_time"], "08:20")
        self.assertEqual(first["end_time"], "09:40")
        self.assertEqual(first["topic"], "Математический анализ")
        self.assertEqual(first["server_url"], "https://webinar3.chuvsu.ru/room/abc")
        self.assertEqual(first["state_raw"], "Идёт занятие")
        self.assertEqual(first["state"], "active")

        self.assertEqual(second["start_time"], "11:20")
        self.assertEqual(second["topic"], "Дискретная математика")
        self.assertEqual(second["server_url"], "https://webinar7.chuvsu.ru/room/xyz")
        self.assertEqual(second["state"], "pending")

    def test_parses_table_without_headers(self):
        html = """
        <table>
          <tr><td>17.01.2026</td><td>08:20 - 09:40</td><td>Математический анализ</td>
              <td>https://webinar3.chuvsu.ru/room/abc</td><td>Идёт занятие</td></tr>
          <tr><td>17.01.2026</td><td>11:20 - 12:40</td><td>Дискретная математика</td>
              <td>https://webinar7.chuvsu.ru/room/xyz</td><td>Не начат</td></tr>
        </table>
        """
        lessons = parse_webinars_html(html)
        self.assertEqual(len(lessons), 2)
        self.assertEqual(lessons[0]["date"], "17.01.2026")
        self.assertEqual(lessons[0]["start_time"], "08:20")
        self.assertEqual(lessons[0]["end_time"], "09:40")
        self.assertEqual(lessons[0]["topic"], "Математический анализ")
        self.assertEqual(lessons[0]["server_url"], "https://webinar3.chuvsu.ru/room/abc")
        self.assertEqual(lessons[1]["state"], "pending")

    def test_ignores_rows_without_a_time_interval(self):
        html = """
        <table>
          <tr><th>Дата</th><th>Время</th><th>Дисциплина</th></tr>
          <tr><td>2026-01-17</td><td>без времени</td><td>Что-то</td></tr>
        </table>
        """
        self.assertEqual(parse_webinars_html(html), [])

    def test_empty_or_invalid_input(self):
        self.assertEqual(parse_webinars_html(""), [])
        self.assertEqual(parse_webinars_html(None), [])


class LessonWindowTests(unittest.TestCase):
    def test_lesson_window_sorts_and_validates(self):
        lessons = WebinarConnector._lesson_datetimes([
            {"date": "2026-01-17", "start_time": "11:20", "end_time": "12:40"},
            {"date": "2026-01-17", "start_time": "08:20", "end_time": "09:40"},
        ])
        self.assertEqual([item[0].strftime("%H:%M") for item in lessons], ["08:20", "11:20"])

    def test_skips_invalid_entries(self):
        lessons = WebinarConnector._lesson_datetimes([
            {"date": "2026-01-17", "start_time": "abc", "end_time": "def"},
            None,
        ])
        self.assertEqual(lessons, [])


if __name__ == "__main__":
    unittest.main()
