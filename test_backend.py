"""Local process-service regression tests; no browser or network is used."""
import os
import tempfile
import threading
import time
import unittest
from unittest import mock

from PySide6.QtCore import QCoreApplication
import backend


class BackendTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QCoreApplication.instance() or QCoreApplication([])

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.env_path = os.path.join(self.temp.name, '.env')
        self.log_path = os.path.join(self.temp.name, 'bot.log')
        patcher = mock.patch.multiple(backend, ENV_PATH=self.env_path, LOG_PATH=self.log_path)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.service = backend.Backend()

    def wait_for(self, predicate):
        deadline = time.monotonic() + 3
        while not predicate() and time.monotonic() < deadline:
            self.app.processEvents()
            time.sleep(.005)
        self.app.processEvents()
        self.assertTrue(predicate(), 'worker did not finish')

    def test_settings_preserve_unrelated_lines(self):
        with open(self.env_path, 'w', encoding='utf-8') as file:
            file.write('# keep\nLOGIN=old\nOTHER=value\n')
        self.service.save_settings({'LOGIN': 'new', 'PASSWORD': 'secret'})
        self.assertEqual(self.service.load_settings()['LOGIN'], 'new')
        with open(self.env_path, encoding='utf-8') as file:
            result = file.read()
        self.assertIn('# keep\n', result)
        self.assertIn('OTHER=value\n', result)
        self.assertIn('PASSWORD=secret\n', result)

    def test_browser_selection_clears_legacy_manual_path(self):
        with open(self.env_path, 'w', encoding='utf-8') as file:
            file.write('BROWSER_CHANNEL=msedge\nBROWSER_EXECUTABLE_PATH=C:\\old\\edge.exe\n')
        self.service.save_settings({'BROWSER_CHANNEL': 'chrome'})
        self.assertEqual(self.service.load_settings()['BROWSER_CHANNEL'], 'chrome')
        self.assertEqual(self.service.load_settings()['BROWSER_EXECUTABLE_PATH'], '')

    def test_update_check_rejects_unconfigured_or_insecure_manifest(self):
        received = []
        self.service.update_checked.connect(received.append)
        with mock.patch.object(backend, 'UPDATE_MANIFEST_URL', ''):
            self.assertFalse(self.service.check_updates())
        self.assertIn('не настроен', received[-1]['message'])
        with mock.patch.object(backend, 'UPDATE_MANIFEST_URL', 'http://example.invalid/manifest.json'):
            self.assertFalse(self.service.check_updates())
        self.assertIn('https://', received[-1]['message'])

    def test_update_check_reads_public_manifest(self):
        response = mock.MagicMock()
        response.__enter__.return_value = response
        response.read.return_value = b'{"version":"0.2.0","url":"https://example.invalid/app"}'
        received = []
        self.service.update_checked.connect(received.append)
        with mock.patch.object(backend, 'UPDATE_MANIFEST_URL', 'https://example.invalid/manifest.json'), \
                mock.patch.object(backend.urllib.request, 'urlopen', return_value=response):
            self.assertTrue(self.service.check_updates())
            self.wait_for(lambda: bool(received))
        self.assertTrue(received[0]['available'])
        self.assertEqual(received[0]['version'], '0.2.0')

    def test_lessons_success_and_single_flight(self):
        release = threading.Event()
        process = mock.Mock()
        def communicate(timeout=None):
            release.wait(2)
            return ('progress\n[{"topic":"Алгебра","state":"active"}]\n', None)
        process.communicate.side_effect = communicate
        received = []
        self.service.lessons_result.connect(received.append)
        with mock.patch.object(backend.subprocess, 'Popen', return_value=process):
            self.assertTrue(self.service.refresh_lessons())
            self.assertFalse(self.service.refresh_lessons())
            release.set()
            self.wait_for(lambda: bool(received))
        self.assertEqual(received[0]['lessons'][0]['topic'], 'Алгебра')
        self.assertIsNone(received[0]['error'])

    def test_lessons_refresh_forces_headless_browser(self):
        process = mock.Mock()
        process.communicate.return_value = ('[]\n', None)
        received = []
        self.service.lessons_result.connect(received.append)
        with mock.patch.object(backend.subprocess, 'Popen', return_value=process) as popen:
            self.assertTrue(self.service.refresh_lessons())
            self.wait_for(lambda: bool(received))
        options = popen.call_args.kwargs
        self.assertEqual(options['env']['HEADLESS_MODE'], 'true')

    def test_lessons_timeout_kills_and_reports(self):
        process = mock.Mock()
        process.communicate.side_effect = [backend.subprocess.TimeoutExpired('cmd', 300), ('', None)]
        received = []
        self.service.lessons_result.connect(received.append)
        with mock.patch.object(backend.subprocess, 'Popen', return_value=process):
            self.service.refresh_lessons()
            self.wait_for(lambda: bool(received))
        process.kill.assert_called_once()
        self.assertIn('Таймаут', received[0]['error'])

    def test_lessons_are_blocked_while_bot_uses_browser_profile(self):
        process = mock.Mock()
        process.poll.return_value = None
        self.service.bot_proc = process
        received = []
        self.service.lessons_result.connect(received.append)
        self.assertFalse(self.service.refresh_lessons())
        self.assertIn('Остановите бота', received[0]['error'])

    def test_lessons_hide_playwright_profile_tail(self):
        process = mock.Mock()
        process.communicate.return_value = (
            'Error: [pid=123] <gracefully close end>\n', None
        )
        received = []
        self.service.lessons_result.connect(received.append)
        with mock.patch.object(backend.subprocess, 'Popen', return_value=process):
            self.assertTrue(self.service.refresh_lessons())
            self.wait_for(lambda: bool(received))
        self.assertIn('профиль занят', received[0]['error'])

    def test_diagnostics_runs_and_reports_exit(self):
        process = mock.Mock(stdout=iter(['output\n']))
        process.wait.return_value = 2
        lines = []
        states = []
        self.service.diagnostic_log.connect(lines.append)
        self.service.diagnostic_busy.connect(states.append)
        with mock.patch.object(backend.subprocess, 'Popen', return_value=process) as popen:
            self.service.run_diagnostics([('unittest', ('test_a', 'test_b'), 'Проверка')])
            self.wait_for(lambda: states == [True, False])
        args = popen.call_args.kwargs['args']
        self.assertEqual(args[1:], ['-m', 'unittest', 'test_a', 'test_b'])
        self.assertIn('код 2', ''.join(lines))

    def test_bot_failure_is_reported(self):
        logs, states = [], []
        self.service.bot_log.connect(logs.append)
        self.service.bot_state.connect(lambda text, running: states.append((text, running)))
        with mock.patch.object(backend.subprocess, 'Popen', side_effect=OSError('missing')):
            self.assertFalse(self.service.start_bot(dry=True))
        self.assertIn('missing', ''.join(logs))
        self.assertEqual(states[-1], ('Не запущен', False))

    def test_old_bot_exit_cannot_overwrite_new_state(self):
        old = mock.Mock(stdout=iter([]))
        old.wait.return_value = 0
        new = mock.Mock()
        self.service.bot_proc = new
        states = []
        self.service.bot_state.connect(lambda text, running: states.append((text, running)))
        self.service._read_bot(old, 'old')
        self.assertEqual(states, [])

    def test_taskkill_failure_falls_back_to_kill(self):
        proc = mock.Mock(pid=123)
        proc.poll.return_value = None
        self.service.bot_proc = proc
        result = mock.Mock(returncode=1)
        with mock.patch.object(backend.subprocess, 'run', return_value=result):
            self.service.stop_bot()
            self.wait_for(lambda: proc.kill.called)
        proc.kill.assert_called_once()


if __name__ == '__main__':
    unittest.main()
