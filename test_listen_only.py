#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Fixture tests for the audio-modal "Только слушать" click.

No live meeting is needed: every test renders a local stand-in for the BBB
html5client audio-join modal and checks which button the helper clicks.
"""

import unittest

from playwright.sync_api import sync_playwright

from connect_webinars import WebinarConnector

AUDIO_MODAL_PAGE = """
<!DOCTYPE html>
<html><head><meta charset="utf-8"><title>audio modal</title></head>
<body>
<div id="app">
  <div class="audio-modal">
    <div class="audioOptions">
      <button id="mic" aria-describedby="mic-description">Микрофон</button>
      <span class="sr-only" id="mic-description">Присоединиться к аудио-конференции с микрофоном</span>
      <button id="listen" aria-describedby="listenOnly-description">Только слушать</button>
      <span class="sr-only" id="listenOnly-description">Присоединиться к аудио-конференции слушателем</span>
    </div>
  </div>
</div>
<script>
  window.CLICKED = "";
  document.getElementById("mic").addEventListener("click", function () { window.CLICKED = "mic"; });
  document.getElementById("listen").addEventListener("click", function () { window.CLICKED = "listen"; });
</script>
</body></html>
"""

PLAIN_BUTTON_PAGE = """
<!DOCTYPE html>
<html><head><meta charset="utf-8"></head>
<body>
<button id="listen">Только слушать</button>
<script>
  window.CLICKED = "";
  document.getElementById("listen").addEventListener("click", function () { window.CLICKED = "listen"; });
</script>
</body></html>
"""

HIDDEN_LISTEN_PAGE = """
<!DOCTYPE html>
<html><head><meta charset="utf-8"></head>
<body>
<button id="mic" aria-describedby="mic-description">Микрофон</button>
<button id="listen" aria-describedby="listenOnly-description" style="display:none">Только слушать</button>
<script>
  window.CLICKED = "";
  document.getElementById("mic").addEventListener("click", function () { window.CLICKED = "mic"; });
  document.getElementById("listen").addEventListener("click", function () { window.CLICKED = "listen"; });
</script>
</body></html>
"""

EMPTY_PAGE = """
<!DOCTYPE html>
<html><head><meta charset="utf-8"></head>
<body><p>webinar room</p></body></html>
"""


class ListenOnlyClickTests(unittest.TestCase):
    """The helper must click the listen-only button, never the microphone."""

    @classmethod
    def setUpClass(cls):
        cls.playwright = sync_playwright().start()
        try:
            cls.browser = cls.playwright.chromium.launch(
                headless=True, channel="msedge"
            )
        except Exception:
            cls.browser = cls.playwright.chromium.launch(headless=True)

    @classmethod
    def tearDownClass(cls):
        cls.browser.close()
        cls.playwright.stop()

    def setUp(self):
        self.connector = WebinarConnector()
        self.page = self.browser.new_page()

    def tearDown(self):
        self.page.close()

    def clicked(self):
        return self.page.evaluate("window.CLICKED || ''")

    def test_clicks_the_listen_only_button(self):
        self.page.set_content(AUDIO_MODAL_PAGE)
        self.assertTrue(self.connector._click_listen_only(self.page, timeout=3))
        self.assertEqual(self.clicked(), "listen")

    def test_text_only_fallback_still_clicks(self):
        self.page.set_content(PLAIN_BUTTON_PAGE)
        self.assertTrue(self.connector._click_listen_only(self.page, timeout=3))
        self.assertEqual(self.clicked(), "listen")

    def test_hidden_listen_button_is_not_clicked(self):
        self.page.set_content(HIDDEN_LISTEN_PAGE)
        self.assertFalse(self.connector._click_listen_only(self.page, timeout=2))
        self.assertEqual(self.clicked(), "")

    def test_missing_modal_times_out(self):
        self.page.set_content(EMPTY_PAGE)
        self.assertFalse(self.connector._click_listen_only(self.page, timeout=2))
        self.assertEqual(self.clicked(), "")


if __name__ == "__main__":
    unittest.main()
