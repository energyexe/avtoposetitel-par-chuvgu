"""Offline configuration regression tests."""
import os
import unittest
from unittest import mock

import config


class ConfigTests(unittest.TestCase):
    def test_blank_integer_uses_documented_default(self):
        with mock.patch.dict(os.environ, {"WEBINAR_LISTEN_ONLY_TIMEOUT_SECONDS": ""}, clear=False):
            self.assertEqual(config._int_env("WEBINAR_LISTEN_ONLY_TIMEOUT_SECONDS", 15), 15)

    def test_whitespace_and_malformed_integer_use_default(self):
        with mock.patch.dict(os.environ, {"TEST_TIMING_VALUE": "   "}, clear=False):
            self.assertEqual(config._int_env("TEST_TIMING_VALUE", 42), 42)
        with mock.patch.dict(os.environ, {"TEST_TIMING_VALUE": "not-a-number"}, clear=False):
            self.assertEqual(config._int_env("TEST_TIMING_VALUE", 42), 42)

    def test_valid_integer_is_preserved(self):
        with mock.patch.dict(os.environ, {"TEST_TIMING_VALUE": " 27 "}, clear=False):
            self.assertEqual(config._int_env("TEST_TIMING_VALUE", 42), 27)

    def test_browser_resolution_prefers_legacy_existing_path(self):
        with mock.patch.object(config.Path, "exists", return_value=True):
            resolved = config.resolve_browser("brave", r"C:\Browsers\brave.exe")
        self.assertEqual(resolved["key"], "brave")
        self.assertEqual(resolved["path"], r"C:\Browsers\brave.exe")
        self.assertEqual(resolved["channel"], "")

    def test_browser_resolution_falls_back_to_detected_path(self):
        with mock.patch.object(config, "detect_browser_paths", return_value={"chrome": r"C:\Chrome\chrome.exe"}):
            resolved = config.resolve_browser("chrome", "")
        self.assertEqual(resolved["label"], "Google Chrome")
        self.assertEqual(resolved["path"], r"C:\Chrome\chrome.exe")

    def test_firefox_uses_the_firefox_playwright_engine(self):
        with mock.patch.object(config, "detect_browser_paths", return_value={"firefox": r"C:\Firefox\firefox.exe"}):
            resolved = config.resolve_browser("firefox", "")
        self.assertEqual(resolved["engine"], "firefox")
        self.assertEqual(resolved["path"], r"C:\Firefox\firefox.exe")

    def test_browser_choice_catalog_has_no_user_specific_paths(self):
        with mock.patch.object(config, "detect_browser_paths", return_value={}):
            choices = config.get_browser_choices()
        self.assertTrue(any(item["key"] == "msedge" for item in choices))
        self.assertTrue(all("path" in item and "installed" in item for item in choices))


if __name__ == "__main__":
    unittest.main()
