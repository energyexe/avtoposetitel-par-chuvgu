# -*- coding: utf-8 -*-
"""Tests for the parser against the live "My webinars" table shape."""

import unittest

from connect_webinars import _room_url_from_text, parse_webinars_html

LIVE_TABLE = """
<html><body>
<div class="row">
  <label>Дата:</label>
  <select id="day" name="day" onchange="$(('#day').val('2026-12-07'));">
    <option value="2026-11-30">30 ноября, Понедельник</option>
    <option value="2026-12-01">1 декабря, Вторник</option>
    <option value="2026-12-07" selected>7 декабря, Понедельник</option>
  </select>
</div>
<table class="table">
  <thead>
    <tr>
      <th colspan="2">Время (пара)</th>
      <th rowspan="2">Тема занятия</th>
      <th rowspan="2">Дисциплина</th>
      <th rowspan="2">Завершен </th>
      <th rowspan="2">Сервер (войти **)</th>
    </tr>
    <tr><th>с</th><th>по</th></tr>
  </thead>
  <tbody>
    <tr>
      <td>10:00</td><td>11:35</td>
      <td>Лекция по алгоритмизации</td>
      <td>Алгоритмы</td>
      <td>Не начат</td>
      <td><a href="https://webinar2.chuvsu.ru/html5client/join?fixture=room-a">Войти</a></td>
    </tr>
  </tbody>
</table>
</body></html>
"""


class ParseLiveTableTests(unittest.TestCase):
    def test_parses_the_live_table(self):
        lessons = parse_webinars_html(LIVE_TABLE)
        self.assertEqual(len(lessons), 1)
        lesson = lessons[0]
        self.assertEqual(lesson["start_time"], "10:00")
        self.assertEqual(lesson["end_time"], "11:35")
        self.assertEqual(lesson["topic"], "Лекция по алгоритмизации")
        self.assertEqual(lesson["subject"], "Алгоритмы")
        self.assertEqual(lesson["state_raw"], "Не начат")
        self.assertEqual(lesson["server_url"], "https://webinar2.chuvsu.ru/html5client/join?fixture=room-a")

    def test_the_date_comes_from_the_day_filter(self):
        lessons = parse_webinars_html(LIVE_TABLE)
        self.assertEqual(lessons[0]["date"], "2026-12-07")

    def test_a_row_without_a_time_is_skipped(self):
        broken = LIVE_TABLE.replace(
            "<td>10:00</td><td>11:35</td>",
            "<td></td><td></td>",
        )
        lessons = parse_webinars_html(broken)
        self.assertEqual(lessons, [])

    def test_the_day_filter_is_read_from_the_selected_option(self):
        html = LIVE_TABLE.replace(
            'onchange="$((\'#day\').val(\'2026-12-07\'));">',
            '>',
        )
        lessons = parse_webinars_html(html)
        self.assertEqual(lessons[0]["date"], "2026-12-07")

    def test_a_second_lesson_is_parsed(self):
        html = LIVE_TABLE.replace(
            "</tr>\n  </tbody>",
            "</tr>\n    <tr>\n      <td>12:00</td><td>13:00</td>\n      <td>Практикум</td>\n      <td>Практика</td>\n      <td>Идёт занятие</td>\n      <td><a href=\"https://webinar1.chuvsu.ru/room\">Войти</a></td>\n    </tr>\n  </tbody>",
        )
        lessons = parse_webinars_html(html)
        self.assertEqual(len(lessons), 2)
        self.assertEqual(lessons[1]["start_time"], "12:00")
        self.assertEqual(lessons[1]["end_time"], "13:00")

    def test_decorated_time_cells_are_still_parsed(self):
        # The real portal writes "08:20 (1)"; the "(1)" must not break parsing.
        html = LIVE_TABLE.replace(
            "<td>10:00</td><td>11:35</td>", "<td>10:00 (2)</td><td>11:35 (2)</td>"
        )
        lessons = parse_webinars_html(html)
        self.assertEqual(lessons[0]["start_time"], "10:00")
        self.assertEqual(lessons[0]["end_time"], "11:35")


REAL_LIVE_TABLE = """
<html><body>
<select class="input" name="day" id="day" onchange="document.f1.submit();">
  <option value="2026-12-07"> 7 декабря, Понедельник</option>
  <option value="2026-12-08"> 8 декабря, Вторник</option>
</select>
<table class="webtable" align="left" width="100%" cellspacing="0">
  <thead>
    <tr>
      <th colspan="2">Время (пара)</th>
      <th rowspan="2">Тема занятия</th>
      <th rowspan="2">Дисциплина</th>
      <th rowspan="2">Завершен </th>
      <th rowspan="2">Сервер<br>(войти<sup style="color: green;">**</sup>)</th>
    </tr>
    <tr><th>с</th><th>по</th></tr>
  </thead>
  <tbody>
    <tr>
      <td>08:20 (1)</td><td>09:40 (1)</td>
      <td>лабораторное занятие</td>
      <td>Компьютерная графика(лб) Ильина Л. А. ИБТ-21-24 (1 подгруппа)</td>
      <td>09:45</td>
      <td>webinar11 <a href="https://webinar11.chuvsu.ru/html5client/join?fixture=room-a">Войти</a></td>
    </tr>
    <tr>
      <td>09:50 (2)</td><td>11:10 (2)</td>
      <td>лабораторное занятие</td>
      <td>Компьютерная графика(лб) Ильина Л. А. ИБТ-21-24 (2 подгруппа)</td>
      <td></td>
      <td>webinar10 <a href="https://webinar10.chuvsu.ru/html5client/join?fixture=room-b">Войти</a></td>
    </tr>
  </tbody>
</table>
</body></html>
"""


class RealLiveTableTests(unittest.TestCase):
    """The shape the live portal actually rendered on 2026-12-07."""

    def test_both_rows_parse_with_the_date_from_the_day_filter(self):
        lessons = parse_webinars_html(REAL_LIVE_TABLE)
        self.assertEqual(len(lessons), 2)
        first, second = lessons
        self.assertEqual(first["start_time"], "08:20")
        self.assertEqual(first["end_time"], "09:40")
        self.assertEqual(first["date"], "2026-12-07")
        self.assertEqual(
            first["server_url"],
            "https://webinar11.chuvsu.ru/html5client/join?fixture=room-a",
        )
        self.assertEqual(
            first["subject"],
            "Компьютерная графика(лб) Ильина Л. А. ИБТ-21-24 (1 подгруппа)",
        )
        self.assertEqual(second["start_time"], "09:50")
        self.assertEqual(second["end_time"], "11:10")
        self.assertEqual(
            second["server_url"],
            "https://webinar10.chuvsu.ru/html5client/join?fixture=room-b",
        )

    def test_the_join_button_id_is_extracted(self):
        # The live green button has no href; only its onclick carries the id.
        html = REAL_LIVE_TABLE.replace(
            '<td>webinar10 <a href="https://webinar10.chuvsu.ru/html5client/join?fixture=room-b">Войти</a></td>',
            '<td>webinar10<br><button id="meet132948" name="meet132948" '
            'onclick="jointo(132948);" class="headphone" title="Подключиться">'
            '<span class="ui-button-icon"></span></button></td>',
        )
        lessons = parse_webinars_html(html)
        self.assertEqual(lessons[1]["server_url"], "")
        self.assertEqual(lessons[1]["join_id"], "132948")
        self.assertEqual(lessons[0]["join_id"], "")

    def test_the_empty_day_state_parses_to_no_lessons(self):
        empty = REAL_LIVE_TABLE.replace(
            """    <tr>
      <td>08:20 (1)</td><td>09:40 (1)</td>
      <td>лабораторное занятие</td>
      <td>Компьютерная графика(лб) Ильина Л. А. ИБТ-21-24 (1 подгруппа)</td>
      <td>09:45</td>
      <td>webinar11 <a href="https://webinar11.chuvsu.ru/html5client/join?fixture=room-a">Войти</a></td>
    </tr>
    <tr>
      <td>09:50 (2)</td><td>11:10 (2)</td>
      <td>лабораторное занятие</td>
      <td>Компьютерная графика(лб) Ильина Л. А. ИБТ-21-24 (2 подгруппа)</td>
      <td></td>
      <td>webinar10 <a href="https://webinar10.chuvsu.ru/html5client/join?fixture=room-b">Войти</a></td>
    </tr>""",
            '    <tr><th colspan="6" align="center">Не найдено!</th></tr>',
        )
        self.assertEqual(parse_webinars_html(empty), [])


class RoomUrlAnswerTests(unittest.TestCase):
    """joinweb.php answers {"mes": ..., "url": ...}; the bot needs the url."""

    def test_the_success_answer_yields_the_room_url(self):
        answer = '{"mes":"SUCCESS","url":"https://webinar10.chuvsu.ru/html5client/join?fixture=room-a"}'
        self.assertEqual(
            _room_url_from_text(answer),
            "https://webinar10.chuvsu.ru/html5client/join?fixture=room-a",
        )

    def test_error_and_empty_answers_yield_nothing(self):
        self.assertEqual(_room_url_from_text('{"mes":"ERROR"}'), "")
        self.assertEqual(_room_url_from_text(""), "")
        self.assertEqual(_room_url_from_text(None), "")

    def test_a_url_hiding_in_odd_wrapping_is_still_found(self):
        answer = 'noise {"mes":"SUCCESS","url":"https://webinar7.chuvsu.ru/r"} tail'
        self.assertEqual(_room_url_from_text(answer), "https://webinar7.chuvsu.ru/r")
