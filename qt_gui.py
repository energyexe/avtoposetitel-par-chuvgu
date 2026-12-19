"""Qt desktop interface for the ChuvSU attendance assistant."""
import os
import sys
import time
import ctypes

from PySide6.QtCore import Qt, QTimer, QPropertyAnimation, QEasingCurve, QProcess, QUrl
from PySide6.QtGui import QIcon, QKeySequence, QShortcut, QDesktopServices
from PySide6.QtWidgets import (QApplication, QMainWindow, QWidget, QFrame,
    QVBoxLayout, QHBoxLayout, QLabel, QPushButton,
    QPlainTextEdit, QTableWidget, QTableWidgetItem, QHeaderView, QStackedWidget,
    QMessageBox, QGraphicsOpacityEffect, QAbstractItemView)
from PySide6.QtGui import QTextCursor

from backend import Backend, STATE_LABELS, BASE_DIR
from qt_settings import SettingsPage

STYLE = """
QWidget { background:#0b1017; color:#e9eef5; font-family:'Segoe UI'; font-size:13px; }
QFrame#rail { background:#101822; border-right:1px solid #23303e; }
QLabel#brand { font-size:15px; font-weight:700; color:#f2f5f8; background:transparent; }
QLabel#brandMark { color:#f1be62; font-size:23px; font-weight:700; background:transparent; }
QLabel#railCaption, QLabel#muted { color:#8c9bad; font-size:12px; background:transparent; }
QPushButton { background:#202c3a; border:1px solid #344457; border-radius:9px; padding:9px 15px; font-weight:600; }
QPushButton:hover { background:#2c3c50; border-color:#53667c; }
QPushButton:pressed { background:#182330; }
QPushButton:disabled { background:#18212c; border-color:#24313f; color:#69798a; }
QPushButton#nav { text-align:left; background:transparent; border:0; border-radius:9px; color:#a6b4c4; padding:11px 14px; }
QPushButton#nav:hover { background:#1b2938; color:#ffffff; }
QPushButton#nav:checked { background:#253547; color:#f5c773; }
QPushButton#primary { background:#efbe69; border:1px solid #efbe69; color:#21190e; }
QPushButton#primary:hover { background:#ffd48a; }
QPushButton#danger { background:#522b34; border:1px solid #8b4654; color:#ffdce0; }
QPushButton#danger:hover { background:#703a45; }
QLabel#title { font-size:28px; font-weight:700; color:#f6f8fb; }
QLabel#subtitle { color:#91a1b4; font-size:13px; }
QLabel#sectionTitle { font-size:16px; font-weight:700; }
QLabel#eyebrow { color:#e9bd74; font-size:11px; font-weight:700; }
QLabel#status { color:#bdcad7; background:#1d2a37; border:1px solid #304153; border-radius:12px; padding:6px 11px; }
QFrame#card { background:#141e2a; border:1px solid #263547; border-radius:14px; }
QFrame#card QLabel, QFrame#card QCheckBox { background:transparent; }
QPushButton#iconButton { background:#efbe69; color:#21190e; border:1px solid #efbe69; border-radius:9px; padding:0; font-size:20px; font-weight:700; }
QPushButton#iconButton:hover { background:#ffd48a; border-color:#ffd48a; }
QPushButton#iconButton:pressed { background:#dca64f; }
QCheckBox { color:#a9b7c7; spacing:8px; }
QPlainTextEdit, QTableWidget { background:#0b141e; border:1px solid #26384a; border-radius:9px; color:#c6d3df; padding:8px; selection-background-color:#304960; }
QPlainTextEdit { font-family:Consolas; font-size:12px; }
QTableWidget { gridline-color:#253443; padding:0; }
QHeaderView::section { background:#1b2a3a; color:#a5b5c6; border:0; padding:10px; font-weight:600; }
QScrollBar:vertical { background:transparent; width:9px; margin:3px; }
QScrollBar::handle:vertical { background:#435a70; border-radius:3px; min-height:25px; }
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height:0; }
QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical { background:transparent; }
"""

_INSTANCE_MUTEX = None


def _acquire_instance():
    """Prevent a second panel window during an update restart or double click."""
    global _INSTANCE_MUTEX
    if os.name != 'nt':
        return True
    kernel32 = ctypes.WinDLL('kernel32', use_last_error=True)
    kernel32.CreateMutexW.argtypes = [ctypes.c_void_p, ctypes.c_bool, ctypes.c_wchar_p]
    kernel32.CreateMutexW.restype = ctypes.c_void_p
    kernel32.CloseHandle.argtypes = [ctypes.c_void_p]
    handle = kernel32.CreateMutexW(None, False, 'Local\\ChuvSUAutoAttender')
    if not handle:
        return True
    if ctypes.get_last_error() == 183:  # ERROR_ALREADY_EXISTS
        kernel32.CloseHandle(handle)
        return False
    _INSTANCE_MUTEX = handle
    return True


def label(text, name=None):
    w = QLabel(text)
    if name: w.setObjectName(name)
    return w


class AnimatedButton(QPushButton):
    """Кнопка с нативными hover/pressed состояниями Qt.

    Прозрачность на самом QPushButton здесь намеренно не анимируется:
    QGraphicsOpacityEffect поверх QSS иногда приводит к исчезновению кнопки
    во время быстрого перехода курсора между элементами. Переходы страниц и
    раскрытие панелей по-прежнему используют явные Qt-анимации.
    """
    pass


def button(text, name=None):
    w = AnimatedButton(text)
    w.setCursor(Qt.CursorShape.PointingHandCursor)
    if name: w.setObjectName(name)
    return w


def card():
    w = QFrame(); w.setObjectName('card')
    layout = QVBoxLayout(w); layout.setContentsMargins(22, 20, 22, 20); layout.setSpacing(14)
    return w, layout


def page(title, subtitle=None):
    w = QWidget(); layout = QVBoxLayout(w)
    layout.setContentsMargins(34, 28, 34, 30); layout.setSpacing(7)
    layout.addWidget(label(title, 'title'))
    if subtitle:
        desc = label(subtitle, 'subtitle'); desc.setWordWrap(True); layout.addWidget(desc)
    layout.addSpacing(17)
    return w, layout


def log_view():
    log = QPlainTextEdit(); log.setReadOnly(True); log.setMaximumBlockCount(4000)
    return log


class MainWindow(QMainWindow):
    def __init__(self, initial=0):
        super().__init__()
        self.setWindowTitle('Автопосещатель пар ЧувГУ')
        self.setWindowIcon(QIcon(os.path.join(BASE_DIR, 'app.ico')))
        self.resize(1280, 800); self.setMinimumSize(940, 640)
        self.backend = Backend(self)
        self._animation = None
        self._outgoing_animation = None
        self._requested_page = 0
        self._start_after_schedule = False
        self._updating = False
        self._create_ui()
        self._connect_backend()
        self._timer = QTimer(self); self._timer.timeout.connect(self._update_elapsed); self._timer.start(1000)
        # Старые аргументы лаунчера остаются совместимыми: 0/1/3 открывают
        # главную, 2 — настройки. Отдельные страницы пар и диагностики убраны.
        self.navigate({1: 0, 2: 1, 3: 0}.get(initial, 0), animated=False)
        QTimer.singleShot(0, self._animate_page)
        shortcut = QShortcut(QKeySequence('Escape'), self); shortcut.activated.connect(self._escape)

    def _create_ui(self):
        root = QWidget(); self.setCentralWidget(root)
        base = QHBoxLayout(root); base.setContentsMargins(0, 0, 0, 0); base.setSpacing(0)
        rail = QFrame(); rail.setObjectName('rail'); rail.setFixedWidth(290)
        sidebar = QVBoxLayout(rail); sidebar.setContentsMargins(18, 26, 18, 22); sidebar.setSpacing(5)
        brand = QHBoxLayout(); brand.setSpacing(9)
        brand.addWidget(label('✦', 'brandMark'))
        brand.addWidget(label('Автопосещатель пар ЧувГУ', 'brand'))
        brand.addStretch()
        sidebar.addLayout(brand)
        sidebar.addSpacing(34)
        self.nav = []
        for index, text in enumerate(['Главная', 'Настройки']):
            nav = button(text, 'nav'); nav.setCheckable(True)
            nav.clicked.connect(lambda checked=False, i=index: self.navigate(i))
            sidebar.addWidget(nav); self.nav.append(nav)
        sidebar.addStretch()
        self.update_button = button('Проверить обновления', 'nav')
        self.update_button.setToolTip('Проверить доступность новой версии')
        self.update_button.clicked.connect(self._check_updates)
        sidebar.addWidget(self.update_button)
        self.update_status = label('', 'railCaption')
        self.update_status.setWordWrap(True)
        sidebar.addWidget(self.update_status)
        base.addWidget(rail)
        self.stack = QStackedWidget(); base.addWidget(self.stack, 1)
        self.stack.addWidget(self._overview_page())
        settings_shell = QWidget(); settings_layout = QVBoxLayout(settings_shell)
        settings_layout.setContentsMargins(34, 28, 34, 20)
        self.settings = SettingsPage(self.backend); settings_layout.addWidget(self.settings)
        self.stack.addWidget(settings_shell)

    def _overview_page(self):
        w, layout = page('Главная')
        layout.setSpacing(12)

        box, body = card()
        layout.addWidget(box, 0)
        top = QHBoxLayout()
        self.start_button = button('Запустить', 'primary')
        self.start_button.setMinimumHeight(44)
        self.start_button.setMinimumWidth(150)
        self.start_button.clicked.connect(self._toggle_bot)
        top.addWidget(self.start_button)
        # Kept as a compatibility attribute for integrations that referenced
        # the old two-button layout; the visible control is start_button.
        self.stop_button = button('Остановить', 'danger')
        self.stop_button.clicked.connect(self.backend.stop_bot)
        self.stop_button.hide()
        top.addStretch()
        self.status = label('●  Не запущен', 'status')
        top.addWidget(self.status)
        body.addLayout(top)
        log_column = QWidget()
        log_body = QVBoxLayout(log_column)
        log_body.setContentsMargins(0, 0, 0, 0)
        log_body.setSpacing(9)
        log_head = QHBoxLayout()
        log_head.addStretch()
        log_head.addWidget(label('журнал', 'sectionTitle'))
        log_head.addStretch()
        log_body.addLayout(log_head)
        self.bot_log = log_view()
        self.bot_log.setPlaceholderText('События появятся после запуска.')
        self.bot_log.setMinimumHeight(150)
        self.bot_log.setMaximumHeight(210)
        log_body.addWidget(self.bot_log)
        body.addWidget(log_column)

        lessons_column = QWidget()
        lessons_body = QVBoxLayout(lessons_column)
        lessons_body.setContentsMargins(0, 0, 0, 0)
        lessons_body.setSpacing(9)
        lessons_head = QHBoxLayout()
        lessons_head.addWidget(label('расписание', 'sectionTitle'))
        lessons_head.addStretch()
        self.lessons_status = label('Нет данных', 'muted')
        lessons_head.addWidget(self.lessons_status)
        self.refresh_button = button('⟳', 'iconButton')
        self.refresh_button.setFixedSize(38, 38)
        self.refresh_button.setToolTip('Обновить расписание')
        self.refresh_button.setAccessibleName('Обновить расписание')
        self.refresh_button.clicked.connect(self._refresh_lessons)
        lessons_head.addWidget(self.refresh_button)
        lessons_body.addLayout(lessons_head)
        self.table = QTableWidget(0, 3)
        self.table.setHorizontalHeaderLabels(['Время', 'Предмет', 'Состояние'])
        self.table.verticalHeader().hide()
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setMinimumHeight(150)
        self.table.setMaximumHeight(210)
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        lessons_body.addWidget(self.table)
        body.addWidget(lessons_column)
        body.addStretch(1)
        return w

    def _connect_backend(self):
        self.backend.bot_log.connect(lambda text: self._append(self.bot_log, text))
        self.backend.bot_state.connect(self._bot_state)
        self.backend.lessons_result.connect(self._lessons_result)
        self.backend.update_checked.connect(self._update_result)

    def _append(self, target, text, follow=True):
        bar = target.verticalScrollBar()
        cursor = target.textCursor(); cursor.movePosition(QTextCursor.MoveOperation.End); cursor.insertText(text); target.setTextCursor(cursor)
        bar.setValue(bar.maximum())

    def _start(self):
        if self.backend.is_bot_running() or self._start_after_schedule:
            return
        self._start_after_schedule = True
        self.start_button.setEnabled(False)
        self.status.setText('Проверяю расписание…')
        if not self.backend.refresh_lessons():
            self._start_after_schedule = False
            self.start_button.setEnabled(True)
            self.status.setText('Не удалось проверить расписание')

    def _toggle_bot(self):
        if self.backend.is_bot_running():
            self.backend.stop_bot()
            return
        self._start()

    def _check_updates(self):
        self.update_button.setEnabled(False)
        self.update_status.setText('Проверяю обновления…')
        if not self.backend.check_updates():
            self.update_button.setEnabled(True)

    def _update_result(self, result):
        self.update_button.setEnabled(True)
        self.update_status.setText(result.get('message', 'Нет данных.'))
        if not result.get('available'):
            return
        version = result.get('version', 'новая')
        package_url = str(result.get('url') or '').strip()
        sha256 = str(result.get('sha256') or '').strip()
        size = int(result.get('size') or 0)
        if package_url.startswith('https://') and len(sha256) == 64 and size > 0:
            answer = QMessageBox.question(
                self,
                'Доступно обновление',
                f'Доступна версия {version}. Установить её сейчас?\n\n'
                'Приложение закроется, проверит пакет и запустится снова.',
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.Yes,
            )
            if answer == QMessageBox.StandardButton.Yes:
                if self._start_updater(package_url, sha256, size):
                    self.update_status.setText('Обновление устанавливается…')
                    self.update_button.setEnabled(False)
                    self._updating = True
                    QTimer.singleShot(250, QApplication.instance().quit)
                    return
                QMessageBox.warning(self, 'Обновление', 'Не найден локальный обновлятор.')
        download_url = str(result.get('installer_url') or package_url).strip()
        if download_url.startswith('https://'):
            QMessageBox.information(
                self,
                'Обновление доступно',
                f'Версия {version} готова. Открою страницу загрузки установщика.',
            )
            QDesktopServices.openUrl(QUrl(download_url))

    def _start_updater(self, package_url, sha256, size):
        target = os.path.dirname(os.path.abspath(sys.executable)) if getattr(sys, 'frozen', False) else BASE_DIR
        if getattr(sys, 'frozen', False):
            updater = os.path.join(target, 'ChuvSU-Updater.exe')
            if not os.path.isfile(updater):
                return False
            program = updater
            arguments = []
        else:
            updater = os.path.join(BASE_DIR, 'updater.py')
            if not os.path.isfile(updater):
                return False
            program = sys.executable
            arguments = [updater]
        restart = os.path.join(target, 'ChuvSU.exe') if getattr(sys, 'frozen', False) else sys.executable
        arguments += [
            '--pid', str(os.getpid()), '--package-url', package_url,
            '--sha256', sha256, '--size', str(size), '--target', target,
            '--restart', restart,
        ]
        if not getattr(sys, 'frozen', False):
            arguments += ['--restart-arg', os.path.join(BASE_DIR, 'gui.py')]
        return QProcess.startDetached(program, arguments, target)

    def _bot_state(self, text, running):
        self.status.setText(('●  ' if running else '○  ') + text)
        self.start_button.setEnabled(True)
        self.start_button.setText('Остановить' if running else 'Запустить')
        self.start_button.setObjectName('danger' if running else 'primary')
        self.start_button.style().unpolish(self.start_button)
        self.start_button.style().polish(self.start_button)

    def _update_elapsed(self):
        if self.backend.is_bot_running():
            elapsed = int(time.time() - self.backend.bot_started)
            self.status.setText(f'●  Работает · {elapsed // 60}:{elapsed % 60:02d}')

    def _refresh_lessons(self):
        if self.backend.refresh_lessons():
            self.refresh_button.setEnabled(False); self.lessons_status.setText('Загрузка…')

    def _lessons_result(self, payload):
        self.refresh_button.setEnabled(True); lessons = payload.get('lessons')
        self.table.setRowCount(0)
        if lessons is None:
            error = str(payload.get('error') or 'Неизвестная ошибка')
            if 'Остановите бота' in error:
                self.lessons_status.setText('Сначала остановите бота')
            else:
                self.lessons_status.setText('Не загружено')
                QMessageBox.warning(self, 'Не удалось загрузить пары', error)
            if self._start_after_schedule:
                self._start_after_schedule = False
                self.start_button.setEnabled(True)
                self.status.setText(
                    'Сначала остановите бота' if 'Остановите бота' in error
                    else 'Расписание не загружено'
                )
            return
        self.table.setRowCount(len(lessons))
        for row, lesson in enumerate(lessons):
            state = lesson.get('state') or ''
            values = [
                f"{lesson.get('start_time') or '?'}–{lesson.get('end_time') or '?'}",
                lesson.get('subject') or lesson.get('topic') or '—',
                STATE_LABELS.get(state, state or '—'),
            ]
            for col, value in enumerate(values): self.table.setItem(row, col, QTableWidgetItem(str(value)))
        self.lessons_status.setText(f"Обновлено {time.strftime('%H:%M')} · {len(lessons)} пар")
        if self._start_after_schedule:
            self._start_after_schedule = False
            self.backend.start_bot(False, False)

    def navigate(self, index, animated=True):
        if index == self._requested_page and animated:
            return
        self._requested_page = index
        for i, nav in enumerate(self.nav): nav.setChecked(i == index)
        if not animated:
            self.stack.setCurrentIndex(index)
            return
        if self._animation: self._animation.stop()
        if self._outgoing_animation: self._outgoing_animation.stop()
        current = self.stack.currentWidget()
        if index == self.stack.currentIndex():
            effect = current.graphicsEffect()
            if effect is not None: effect.setOpacity(1.0)
            return
        effect = current.graphicsEffect()
        if effect is None:
            effect = QGraphicsOpacityEffect(current); current.setGraphicsEffect(effect)
        anim = QPropertyAnimation(effect, b'opacity', self)
        anim.setDuration(110); anim.setStartValue(effect.opacity()); anim.setEndValue(0.0)
        anim.setEasingCurve(QEasingCurve.Type.InCubic)
        def show_next():
            effect.setOpacity(1.0)
            self.stack.setCurrentIndex(index)
            self._animate_page()
        anim.finished.connect(show_next)
        self._outgoing_animation = anim
        anim.start()

    def _animate_page(self):
        current = self.stack.currentWidget()
        effect = current.graphicsEffect()
        if effect is None:
            effect = QGraphicsOpacityEffect(current); current.setGraphicsEffect(effect)
        effect.setOpacity(0.0)
        anim = QPropertyAnimation(effect, b'opacity', self)
        anim.setDuration(240); anim.setStartValue(0.0); anim.setEndValue(1.0)
        anim.setEasingCurve(QEasingCurve.Type.OutCubic); self._animation = anim; anim.start()

    def _escape(self):
        if self._requested_page == 1: self.navigate(0)

    def closeEvent(self, event):
        if self._updating:
            event.accept()
            return
        if self.backend.is_bot_running():
            answer = QMessageBox.question(self, 'Бот ещё работает', 'Остановить автопосещатель при выходе из панели?', QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No | QMessageBox.StandardButton.Cancel, QMessageBox.StandardButton.Cancel)
            if answer == QMessageBox.StandardButton.Cancel: event.ignore(); return
            if answer == QMessageBox.StandardButton.Yes: self.backend.stop_bot()
        event.accept()


def main():
    if not _acquire_instance():
        return 0
    app = QApplication(sys.argv); app.setStyle('Fusion'); app.setStyleSheet(STYLE)
    try: initial = int(sys.argv[1]) if len(sys.argv) > 1 else 0
    except ValueError: initial = 0
    window = MainWindow(initial); window.show()
    return app.exec()

if __name__ == '__main__':
    sys.exit(main())
