"""Compact settings screen for the Qt desktop panel."""
from PySide6.QtCore import QEasingCurve, QPropertyAnimation, Qt
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QFrame, QGridLayout, QHBoxLayout, QLabel,
    QLineEdit, QPushButton, QScrollArea, QSizePolicy,
    QToolButton, QVBoxLayout, QWidget,
)

from backend import SETTINGS_FIELDS
from config import URL_WEBINARS, get_browser_choices


class SettingsPage(QWidget):
    """Edit the existing .env with common values visible and advanced values collapsed."""

    BASIC_KEYS = {"LOGIN", "PASSWORD", "SUBGROUP"}
    ADVANCED_KEYS = {"BROWSER_CHANNEL", "STATUS_POLL_SECONDS", "WEBINAR_LISTEN_ONLY_TIMEOUT_SECONDS"}
    LABELS = {
        "LOGIN": "Логин (email)",
        "PASSWORD": "Пароль",
        "SUBGROUP": "Подгруппа",
        "BROWSER_CHANNEL": "Браузер",
        "STATUS_POLL_SECONDS": "Проверять портал каждые, секунд",
        "WEBINAR_LISTEN_ONLY_TIMEOUT_SECONDS": "Ждать кнопку аудио, секунд",
    }
    DEFAULT_VALUES = {
        "SUBGROUP": "1",
        "BROWSER_CHANNEL": "msedge",
        "STATUS_POLL_SECONDS": "60",
        "WEBINAR_LISTEN_ONLY_TIMEOUT_SECONDS": "15",
    }

    def __init__(self, backend, parent=None):
        super().__init__(parent)
        self.backend = backend
        self.entries = {}
        self._password_entries = []
        self._password_visible = False
        self._advanced_cells = []
        self.setObjectName("settingsPage")

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        scroll = QScrollArea()
        scroll.setObjectName("settingsScroll")
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        outer.addWidget(scroll)

        content = QWidget()
        content.setObjectName("settingsContent")
        scroll.setWidget(content)
        layout = QVBoxLayout(content)
        layout.setContentsMargins(0, 0, 6, 20)
        layout.setSpacing(14)

        title = QLabel("Настройки")
        title.setObjectName("settingsTitle")
        layout.addWidget(title)
        description = QLabel("Основные параметры запуска. Изменения применятся при следующем запуске.")
        description.setObjectName("settingsDescription")
        description.setWordWrap(True)
        layout.addWidget(description)

        self.form_card = QFrame()
        self.form_card.setObjectName("settingsCard")
        card_layout = QVBoxLayout(self.form_card)
        card_layout.setContentsMargins(22, 20, 22, 20)
        card_layout.setSpacing(12)
        form = QGridLayout()
        form.setHorizontalSpacing(20)
        form.setVerticalSpacing(14)
        form.setColumnStretch(0, 1)
        form.setColumnStretch(1, 1)
        card_layout.addLayout(form)
        layout.addWidget(self.form_card)

        fields = {item[0]: item for item in SETTINGS_FIELDS}
        basic = [key for key, *_ in SETTINGS_FIELDS if key in self.BASIC_KEYS]
        advanced = [key for key, *_ in SETTINGS_FIELDS if key in self.ADVANCED_KEYS]
        for index, key in enumerate(basic):
            item = fields[key]
            self._add_field(form, index // 2, index % 2, item)

        self.advanced_toggle = QToolButton()
        self.advanced_toggle.setObjectName("advancedToggle")
        self.advanced_toggle.setText("Показать дополнительные настройки")
        self.advanced_toggle.setArrowType(Qt.ArrowType.RightArrow)
        self.advanced_toggle.setCheckable(True)
        self.advanced_toggle.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.advanced_toggle.toggled.connect(self._toggle_advanced)
        layout.addWidget(self.advanced_toggle)

        self.advanced_panel = QFrame()
        self.advanced_panel.setObjectName("advancedPanel")
        advanced_form = QGridLayout(self.advanced_panel)
        advanced_form.setContentsMargins(18, 16, 18, 18)
        advanced_form.setHorizontalSpacing(20)
        advanced_form.setVerticalSpacing(14)
        advanced_form.setColumnStretch(0, 1)
        advanced_form.setColumnStretch(1, 1)
        for index, key in enumerate(advanced):
            item = fields[key]
            self._add_field(advanced_form, index // 2, index % 2, item)
        self.advanced_panel.setMaximumHeight(0)
        self.advanced_panel.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.advanced_panel.hide()
        layout.addWidget(self.advanced_panel)
        self._advanced_animation = QPropertyAnimation(self.advanced_panel, b"maximumHeight", self)
        self._advanced_animation.setDuration(220)
        self._advanced_animation.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._advanced_animation.finished.connect(self._hide_advanced_after_animation)

        actions = QHBoxLayout()
        actions.setSpacing(8)
        self.save_button = QPushButton("Сохранить")
        self.save_button.setObjectName("settingsPrimary")
        self.save_button.clicked.connect(self.save_settings)
        actions.addWidget(self.save_button)
        self.reload_button = QPushButton("Сбросить изменения")
        self.reload_button.setObjectName("settingsSecondary")
        self.reload_button.clicked.connect(self.load_settings)
        actions.addWidget(self.reload_button)
        actions.addStretch(1)
        layout.addLayout(actions)

        self.status = QLabel("")
        self.status.setObjectName("settingsStatus")
        self.status.setWordWrap(True)
        layout.addWidget(self.status)
        layout.addStretch(1)

        self.setStyleSheet("""
            QWidget#settingsPage, QWidget#settingsContent, QScrollArea#settingsScroll { background: transparent; border: 0; }
            QLabel#settingsTitle { color: #f4f6fa; font-size: 26px; font-weight: 700; }
            QLabel#settingsDescription { color: #9aa8bc; font-size: 13px; }
            QFrame#settingsCard, QFrame#advancedPanel { background: #151d29; border: 1px solid #273449; border-radius: 14px; }
            QFrame#settingsCard QWidget, QFrame#advancedPanel QWidget { background: transparent; }
            QLabel#settingsFieldLabel { color: #aebacc; font-size: 12px; font-weight: 500; background: transparent; }
            QLineEdit#settingsField { background: #0e151f; color: #f0f4fa; border: 1px solid #334156; border-radius: 8px; padding: 9px 11px; selection-background-color: #a87c31; }
            QLineEdit#settingsField:focus { border: 1px solid #efbd61; }
            QComboBox#settingsField { background: #0e151f; color: #f0f4fa; border: 1px solid #334156; border-radius: 8px; padding: 9px 11px; }
            QComboBox#settingsField:hover, QComboBox#settingsField:focus { border: 1px solid #efbd61; }
            QComboBox#settingsField QAbstractItemView { background: #172432; color: #edf2f9; selection-background-color: #344b61; }
            QCheckBox#settingsSwitch { color: #edf2f9; font-weight: 600; spacing: 10px; padding: 7px 0; }
            QCheckBox#settingsSwitch::indicator { width: 38px; height: 22px; border-radius: 11px; background: #2a394b; border: 1px solid #43566b; }
            QCheckBox#settingsSwitch::indicator:checked { background: #eeba61; border-color: #eeba61; }
            QToolButton#advancedToggle { color: #eeba61; border: 0; padding: 8px 2px; font-weight: 600; text-align: left; }
            QToolButton#advancedToggle:hover { color: #ffd58d; }
            QPushButton#settingsPrimary, QPushButton#settingsSecondary { border-radius: 8px; padding: 9px 14px; font-weight: 600; }
            QPushButton#settingsPrimary { background: #f0bd62; color: #202016; border: 1px solid #f0bd62; }
            QPushButton#settingsPrimary:hover { background: #ffd38b; }
            QPushButton#settingsSecondary { background: #202c3c; color: #edf2f9; border: 1px solid #354459; }
            QPushButton#settingsSecondary:hover { background: #2a3a50; }
            QPushButton:disabled { color: #718094; background: #192230; border-color: #293545; }
            QLabel#settingsStatus { color: #9eafc4; font-size: 12px; }
            QPlainTextEdit#settingsOutput { background: #0c131c; color: #bdcad9; border: 1px solid #273449; border-radius: 8px; padding: 10px; font-family: Consolas; font-size: 12px; }
        """)
        self.backend.settings_checked.connect(self._checked)
        self.load_settings()

    def _add_field(self, form, row, column, item):
        key, label_text = item[:2]
        password = len(item) > 2 and bool(item[2])
        cell = QWidget()
        cell_layout = QVBoxLayout(cell)
        cell_layout.setContentsMargins(0, 0, 0, 0)
        cell_layout.setSpacing(6)
        caption = QLabel(self.LABELS.get(key, label_text))
        caption.setObjectName("settingsFieldLabel")
        caption.setWordWrap(True)
        cell_layout.addWidget(caption)
        row_layout = QHBoxLayout()
        row_layout.setSpacing(8)
        if key == "BROWSER_CHANNEL":
            entry = QComboBox()
            entry.setObjectName("settingsField")
            choices = get_browser_choices()
            installed = [choice for choice in choices if choice.get("installed")]
            # Keep a useful fallback if detection is unavailable while the
            # user is editing settings on a different machine.
            for choice in installed or choices:
                entry.addItem(choice["label"], choice["key"])
            entry.setCurrentIndex(-1)
        elif key == "SUBGROUP":
            entry = QComboBox()
            entry.setObjectName("settingsField")
            entry.addItem("1 подгруппа", "1")
            entry.addItem("2 подгруппа", "2")
            entry.setCurrentIndex(0)
        else:
            entry = QLineEdit()
            entry.setObjectName("settingsField")
            entry.setClearButtonEnabled(not password)
            if password:
                entry.setEchoMode(QLineEdit.EchoMode.Password)
                self._password_entries.append(entry)
            caption.setBuddy(entry)
        row_layout.addWidget(entry, 1)
        if password:
            self.password_toggle = QPushButton("Показать")
            self.password_toggle.setObjectName("settingsSecondary")
            self.password_toggle.setCheckable(True)
            self.password_toggle.toggled.connect(self._toggle_password)
            row_layout.addWidget(self.password_toggle)
        cell_layout.addLayout(row_layout)
        form.addWidget(cell, row, column)
        self.entries[key] = entry

    def _toggle_advanced(self, opened):
        self.advanced_toggle.setText("Скрыть дополнительные настройки" if opened else "Показать дополнительные настройки")
        self.advanced_toggle.setArrowType(Qt.ArrowType.DownArrow if opened else Qt.ArrowType.RightArrow)
        self._advanced_animation.stop()
        if opened:
            self.advanced_panel.show()
            self.advanced_panel.setMaximumHeight(0)
            target = max(1, self.advanced_panel.layout().sizeHint().height() + 2)
        else:
            target = 0
        self._advanced_animation.setStartValue(self.advanced_panel.maximumHeight())
        self._advanced_animation.setEndValue(target)
        self._advanced_animation.start()

    def _hide_advanced_after_animation(self):
        if not self.advanced_toggle.isChecked():
            self.advanced_panel.hide()

    def _values(self):
        values = {}
        for key, entry in self.entries.items():
            if isinstance(entry, QComboBox):
                values[key] = str(entry.currentData() or entry.currentText()).strip()
            elif isinstance(entry, QCheckBox):
                values[key] = "true" if entry.isChecked() else "false"
            else:
                values[key] = entry.text().strip()
        return values

    def _set_value(self, key, value):
        entry = self.entries[key]
        if isinstance(entry, QComboBox):
            index = entry.findData(value)
            if index < 0:
                if value:
                    entry.addItem(value, value)
                    index = entry.findData(value)
            if index < 0:
                index = entry.findText(value)
            if index < 0 and key == "SUBGROUP":
                index = 0
            entry.setCurrentIndex(index)
        elif isinstance(entry, QCheckBox):
            entry.setChecked(str(value).strip().lower() in {"1", "true", "yes", "on"})
        else:
            entry.setText(value or "")

    def _toggle_password(self, visible):
        self._password_visible = visible
        for entry in self._password_entries:
            entry.setEchoMode(QLineEdit.EchoMode.Normal if visible else QLineEdit.EchoMode.Password)
        self.password_toggle.setText("Скрыть" if visible else "Показать")

    def load_settings(self):
        try:
            values = self.backend.load_settings()
        except (OSError, UnicodeError) as exc:
            self.status.setText(f"Не удалось прочитать настройки: {exc}")
            return
        for key in self.entries:
            self._set_value(key, values.get(key, self.DEFAULT_VALUES.get(key, "")))
        if self._password_entries:
            self.password_toggle.setChecked(False)
        # Не занимать экран служебным сообщением при обычном открытии.
        self.status.clear()

    def save_settings(self):
        try:
            values = self._values()
            # The portal address is fixed for this application and is no
            # longer shown as an editable field. Add the documented default
            # only when an older/new .env has no value at all.
            existing = self.backend.load_settings()
            values.setdefault("URL_WEBINARS", existing.get("URL_WEBINARS") or URL_WEBINARS or "https://lk.chuvsu.ru/student/mywebinars.php")
            # A selected browser must be resolved automatically. Clear the
            # legacy manual path so it cannot override the selection.
            values["BROWSER_EXECUTABLE_PATH"] = ""
            self.backend.save_settings(values)
        except (OSError, UnicodeError) as exc:
            self.status.setText(f"Не удалось сохранить настройки: {exc}")
            return False
        self.status.setText("Настройки сохранены")
        return True

    def _checked(self, result, ok):
        self.status.setText("Настройки готовы" if ok else "Есть замечания — подробности ниже")
