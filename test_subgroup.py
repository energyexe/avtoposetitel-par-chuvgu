"""Offline tests for subgroup filtering."""

import unittest

from connect_webinars import lesson_matches_subgroup


class SubgroupFilterTests(unittest.TestCase):
    def test_shared_lesson_is_kept_for_each_subgroup(self):
        lesson = {"subject": "Безопасность жизнедеятельности"}
        self.assertTrue(lesson_matches_subgroup(lesson, "1"))
        self.assertTrue(lesson_matches_subgroup(lesson, "2"))

    def test_numbered_subgroup_matches_only_selected_group(self):
        first = {"subject": "Практика (1 подгруппа)"}
        second = {"subject": "Практика (2 подгруппа)"}
        self.assertTrue(lesson_matches_subgroup(first, "1"))
        self.assertFalse(lesson_matches_subgroup(first, "2"))
        self.assertFalse(lesson_matches_subgroup(second, "1"))
        self.assertTrue(lesson_matches_subgroup(second, "2"))

    def test_subgroup_marker_without_parentheses_is_supported(self):
        self.assertTrue(lesson_matches_subgroup({"discipline": "Лабораторная 2 подгруппы"}, "2"))
        self.assertFalse(lesson_matches_subgroup({"topic": "1-я подгруппа"}, "2"))

    def test_empty_selection_keeps_all_lessons(self):
        lesson = {"subject": "Практика (2 подгруппа)"}
        self.assertTrue(lesson_matches_subgroup(lesson, ""))


if __name__ == "__main__":
    unittest.main()
