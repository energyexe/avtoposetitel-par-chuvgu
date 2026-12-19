"""Process and configuration services for the desktop interface.

All potentially slow subprocess work runs in daemon threads. Qt signals carry
results back to the UI thread; this module never manipulates widgets.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request

from dotenv import load_dotenv
from PySide6.QtCore import QObject, Signal

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
USER_DATA_DIR = os.path.join(os.getenv('APPDATA') or BASE_DIR, 'ChuvSU')
ENV_PATH = os.path.join(USER_DATA_DIR, '.env')
LEGACY_ENV_PATH = os.path.join(BASE_DIR, '.env')
LOG_PATH = os.path.join(BASE_DIR, 'live_run.log')
if not os.path.exists(ENV_PATH) and os.path.exists(LEGACY_ENV_PATH):
    os.makedirs(USER_DATA_DIR, exist_ok=True)
    try:
        shutil.copy2(LEGACY_ENV_PATH, ENV_PATH)
    except OSError:
        pass
load_dotenv(ENV_PATH, override=False)
APP_VERSION = '0.1.6'
UPDATE_MANIFEST_URL = (
    os.getenv('UPDATE_MANIFEST_URL', '').strip()
    or 'https://chgu.energyexe.ru/updates/manifest.json'
)

SETTINGS_FIELDS = [
    ('LOGIN', 'Логин (email)'),
    ('PASSWORD', 'Пароль', True),
    ('SUBGROUP', 'Подгруппа'),
    ('URL_WEBINARS', 'URL страницы «Мои вебинары»'),
    ('BROWSER_CHANNEL', 'Канал браузера (msedge / chrome)'),
    ('BROWSER_EXECUTABLE_PATH', 'Путь к браузеру (необязательно)'),
    ('HEADLESS_MODE', 'Без окна (true / false)'),
    ('STATUS_POLL_SECONDS', 'Опрос портала, секунд'),
    ('WEBINAR_LISTEN_ONLY_TIMEOUT_SECONDS', 'Таймаут модалки аудио, секунд'),
]
DIAG_ITEMS = [
    ('script', 'test_system.py', 'Проверка системы'),
    ('unittest', ('test_schedule_utils', 'test_live_table'), 'Парсинг и live-страница'),
    ('script', 'test_listen_only.py', 'Кнопка «Только слушать»'),
    ('script', 'test_edge.py', 'Проверка запуска браузера'),
]
STATE_LABELS = {'pending': 'не начата', 'active': 'идёт', 'ended': 'завершена',
                'cancelled': 'отменена', 'unknown': '—'}


def project_python():
    venv = os.path.join(BASE_DIR, '.venv', 'Scripts', 'python.exe')
    return venv if os.path.exists(venv) else sys.executable


def worker_command(*arguments):
    """Run the CLI worker from source or dispatch it through the frozen app."""
    if getattr(sys, 'frozen', False):
        return [sys.executable, *arguments]
    return [project_python(), os.path.join(BASE_DIR, 'main.py'), *arguments]


def parse_env(path=ENV_PATH):
    values = {}
    if os.path.exists(path):
        with open(path, encoding='utf-8-sig') as handle:
            for line in handle:
                line = line.strip()
                if not line or line.startswith('#') or '=' not in line:
                    continue
                key, value = line.split('=', 1)
                key = key.strip()
                if key.startswith('export '):
                    key = key[7:].strip()
                values[key] = value.strip()
    return values


def write_env(path, values):
    parent = os.path.dirname(os.path.abspath(path))
    if parent:
        os.makedirs(parent, exist_ok=True)
    lines = []
    if os.path.exists(path):
        with open(path, encoding='utf-8-sig') as handle:
            lines = handle.read().splitlines()
    for key, value in values.items():
        replaced = False
        for index, line in enumerate(lines):
            if line.split('=', 1)[0].strip() == key:
                lines[index] = f'{key}={str(value).strip()}'
                replaced = True
        if not replaced:
            lines.append(f'{key}={str(value).strip()}')
    with open(path, 'w', encoding='utf-8') as handle:
        handle.write('\n'.join(lines) + '\n')


def _process_args(args):
    return dict(args=args, cwd=BASE_DIR, env=dict(os.environ, PYTHONUNBUFFERED='1'),
                stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                text=True, encoding='utf-8', errors='replace',
                creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))


class Backend(QObject):
    bot_log = Signal(str)
    bot_state = Signal(str, bool)
    lessons_result = Signal(object)
    diagnostic_log = Signal(str)
    diagnostic_busy = Signal(bool)
    settings_checked = Signal(str, bool)
    update_checked = Signal(object)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.bot_proc = None
        self.bot_started = 0.0
        self._diag_running = False
        self._lesson_busy = False
        self._lock = threading.RLock()

    def is_bot_running(self):
        return self.bot_proc is not None and self.bot_proc.poll() is None

    def start_bot(self, dry=False, check_site=True):
        label = 'dry-run' if dry else 'полный сценарий'
        args = worker_command('--dry-run' if dry else '')
        args = [arg for arg in args if arg]
        with self._lock:
            if self.is_bot_running():
                return False
            self.bot_log.emit(f'\n=== запуск {time.strftime("%H:%M:%S")} · {label} ===\n')
            try:
                proc = subprocess.Popen(**_process_args(args))
            except OSError as exc:
                self.bot_log.emit(f'Не удалось запустить: {exc}\n')
                self.bot_state.emit('Не запущен', False)
                return False
            self.bot_proc = proc
            self.bot_started = time.time()
            self.bot_state.emit('Работает', True)
        threading.Thread(target=self._read_bot, args=(proc, label), daemon=True).start()
        if check_site and not dry:
            self.run_diagnostics([DIAG_ITEMS[0]])
        return True

    def _read_bot(self, proc, label):
        try:
            try:
                log = open(LOG_PATH, 'a', encoding='utf-8')
                log.write(f'\n=== запуск {time.strftime("%Y-%m-%d %H:%M:%S")} · {label} ===\n')
            except OSError:
                log = None
            try:
                for line in proc.stdout:
                    self.bot_log.emit(line)
                    if log:
                        try:
                            log.write(line)
                            log.flush()
                        except OSError:
                            pass
                code = proc.wait()
            finally:
                if log:
                    log.close()
            with self._lock:
                if self.bot_proc is proc:
                    self.bot_state.emit(f'Завершён · код {code}', False)
        except Exception as exc:
            self.bot_log.emit(f'Ошибка чтения журнала: {exc}\n')
            with self._lock:
                if self.bot_proc is proc:
                    self.bot_state.emit('Ошибка', False)

    def stop_bot(self):
        proc = self.bot_proc
        if proc is None or proc.poll() is not None:
            return
        self.bot_log.emit('\n=== остановлен пользователем ===\n')
        def stop():
            try:
                if os.name == 'nt':
                    result = subprocess.run(['taskkill', '/PID', str(proc.pid), '/T', '/F'],
                                            capture_output=True, timeout=20,
                                            creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
                    if result.returncode and proc.poll() is None:
                        proc.kill()
                else:
                    proc.terminate()
            except (OSError, subprocess.TimeoutExpired):
                try:
                    proc.kill()
                except OSError:
                    pass
        # При закрытии окна процесс Python должен дождаться отправки taskkill;
        # иначе daemon-поток может завершиться раньше остановки браузера и бота.
        threading.Thread(target=stop, daemon=False).start()

    def refresh_lessons(self):
        if self.is_bot_running():
            self.lessons_result.emit({
                'lessons': None,
                'error': 'Бот сейчас использует браузер. Остановите бота и повторите обновление.',
            })
            return False
        with self._lock:
            if self._lesson_busy:
                return False
            self._lesson_busy = True
        def worker():
            payload = {'lessons': None, 'error': None}
            try:
                process_options = _process_args(
                    worker_command('--dump-lessons')
                )
                # Schedule refresh is a background check. It must not open a
                # visible browser or disturb the room window used by the bot.
                process_options['env']['HEADLESS_MODE'] = 'true'
                proc = subprocess.Popen(**process_options)
                try:
                    output = proc.communicate(timeout=300)[0]
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.communicate()
                    payload['error'] = 'Таймаут чтения (300 секунд)'
                if payload['error'] is None:
                    for line in reversed(output.splitlines()):
                        line = line.strip()
                        if line.startswith('['):
                            try:
                                value = json.loads(line)
                                if isinstance(value, list):
                                    payload['lessons'] = value
                                    break
                            except ValueError:
                                pass
                    if payload['lessons'] is None:
                        normalized = output.lower()
                        if (
                            'gracefully close' in normalized
                            or 'target page, context or browser has been closed' in normalized
                            or 'browser has been closed' in normalized
                        ):
                            payload['error'] = (
                                'Браузерный профиль занят или уже закрыт. '
                                'Остановите бота и повторите обновление.'
                            )
                        else:
                            lines = [line for line in output.splitlines() if line.strip()]
                            payload['error'] = lines[-1] if lines else 'Не удалось получить список пар.'
            except OSError as exc:
                payload['error'] = f'Не удалось запустить процесс: {exc}'
            finally:
                with self._lock:
                    self._lesson_busy = False
                self.lessons_result.emit(payload)
        threading.Thread(target=worker, daemon=True).start()
        return True

    def run_diagnostics(self, items=None):
        with self._lock:
            if self._diag_running:
                return False
            self._diag_running = True
        items = DIAG_ITEMS if items is None else items
        self.diagnostic_busy.emit(True)
        def worker():
            try:
                for kind, name, title in items:
                    self.diagnostic_log.emit(f'\n=== {title} ===\n')
                    args = ([project_python(), '-m', 'unittest', *name] if kind == 'unittest'
                            else [project_python(), os.path.join(BASE_DIR, name)])
                    code = -1
                    try:
                        proc = subprocess.Popen(**_process_args(args))
                        for line in proc.stdout:
                            self.diagnostic_log.emit(line)
                        code = proc.wait()
                    except OSError as exc:
                        self.diagnostic_log.emit(f'Не удалось запустить: {exc}\n')
                    self.diagnostic_log.emit(f'--- {title}: код {code}\n')
            finally:
                with self._lock:
                    self._diag_running = False
                self.diagnostic_busy.emit(False)
        threading.Thread(target=worker, daemon=True).start()
        return True

    def load_settings(self):
        return parse_env(ENV_PATH)

    def save_settings(self, values):
        # The Qt panel now chooses a browser by name and discovers its path.
        # Clear the old manual path when a browser selection is saved so it
        # cannot silently override a newly selected browser.
        if 'BROWSER_CHANNEL' in values:
            values = dict(values)
            values['BROWSER_EXECUTABLE_PATH'] = ''
        write_env(ENV_PATH, values)

    def check_settings(self, values):
        self.save_settings(values)
        def worker():
            try:
                proc = subprocess.run([project_python(), 'config.py'], cwd=BASE_DIR,
                                      capture_output=True, text=True, encoding='utf-8',
                                      errors='replace', timeout=60,
                                      creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
                result = proc.stdout or proc.stderr
            except (OSError, subprocess.TimeoutExpired) as exc:
                result = f'Ошибка: {exc}'
            ok = 'Настройки готовы.' in result or 'Configuration is ready' in result
            self.settings_checked.emit(result, ok)
        threading.Thread(target=worker, daemon=True).start()

    def open_log(self):
        if os.path.exists(LOG_PATH):
            os.startfile(LOG_PATH)

    def check_updates(self):
        """Check a public HTTPS JSON manifest without downloading anything."""
        manifest_url = UPDATE_MANIFEST_URL
        if not manifest_url:
            self.update_checked.emit({
                'ok': False,
                'message': 'Сервер обновлений пока не настроен.',
            })
            return False
        if not manifest_url.lower().startswith('https://'):
            self.update_checked.emit({
                'ok': False,
                'message': 'Адрес обновлений должен начинаться с https://.',
            })
            return False

        def worker():
            result = {'ok': False, 'message': 'Не удалось проверить обновления.'}
            try:
                request = urllib.request.Request(
                    manifest_url,
                    headers={'Accept': 'application/json', 'User-Agent': 'ChuvSU-Attender'},
                )
                with urllib.request.urlopen(request, timeout=10) as response:
                    payload = json.loads(response.read().decode('utf-8'))
                latest = str(payload.get('version') or '').strip()
                if not latest:
                    result['message'] = 'Сервер обновлений вернул неполные данные.'
                elif latest == APP_VERSION:
                    result = {'ok': True, 'available': False,
                              'message': f'Установлена актуальная версия {APP_VERSION}.'}
                else:
                    result = {
                        'ok': True,
                        'available': True,
                        'version': latest,
                        'url': str(payload.get('url') or '').strip(),
                        'sha256': str(payload.get('sha256') or '').strip(),
                        'size': int(payload.get('size') or 0),
                        'installer_url': str(payload.get('installer_url') or '').strip(),
                        'notes': str(payload.get('notes') or '').strip(),
                        'message': f'Доступна версия {latest}.',
                    }
            except (OSError, ValueError, urllib.error.URLError) as exc:
                result['message'] = f'Проверка обновлений не удалась: {exc}'
            self.update_checked.emit(result)

        threading.Thread(target=worker, daemon=True).start()
        return True
