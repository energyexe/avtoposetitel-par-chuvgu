#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Лаунчер панели «ЧГУ · автопосещатель пар».

Однофайловый windowed-exe: ищет рядом собой папку проекта и запускает панель
интерпретатором из `.venv` (там bs4 + playwright), а не системным python.

Сборка:
    python -m PyInstaller --noconfirm --onefile --windowed --icon app.ico \
        --name ChuvSuLauncher --distpath dist --workpath build launcher.py

Папка проекта ищется по списку кандидатов (первая подходящая побеждает):
  1. каталог, где лежит сам лаунчер (установленный %LOCALAPPDATA%\\Programs\\…);
  2. каталог выше лаунчера (лаунчер в подпапке установки);
  3. %LOCALAPPDATA%\\Programs\\ChuvSuAutoAttend;
  4. каталог этого скрипта (запуск из дерева проекта).
Подходящей считается папка, где есть `gui.py` и интерпретатор venv.

Аргумент `0–3` прокидывается в gui.py — выбрать раздел главной страницы:
  0 главная · 1 фокус на «Пары» · 2 раскрыть настройки · 3 фокус на диагностику:
    ChuvSuLauncher.exe 2   # сразу с раскрытыми настройками
"""

import os
import shutil
import subprocess
import sys

TAB_ARGS = {"0", "1", "2", "3"}

# Трассировка запуска: CHUVSU_LAUNCHER_DEBUG=1 печатает в консоль и в файл.
DEBUG = bool(os.environ.get("CHUVSU_LAUNCHER_DEBUG"))


def launcher_dir():
    """Каталог лаунчера: у frozen-exe это каталог самого exe."""
    if getattr(sys, "frozen", False):
        return os.path.dirname(os.path.abspath(sys.executable))
    return os.path.dirname(os.path.abspath(__file__))


def candidate_roots():
    """Кандидаты на папку проекта, без дублей и в порядке приоритета."""
    here = launcher_dir()
    roots = [here, os.path.dirname(here)]
    local = os.environ.get("LOCALAPPDATA")
    if local:
        roots.append(os.path.join(local, "Programs", "ChuvSuAutoAttend"))
    roots.append(os.path.dirname(os.path.abspath(__file__)))
    unique = []
    for root in roots:
        if root and os.path.isdir(root) and root not in unique:
            unique.append(root)
    return unique


def find_project():
    """Папка, где лежат gui.py и venv-интерпретатор; None, если ничего нет."""
    for root in candidate_roots():
        gui = os.path.join(root, "gui.py")
        if os.path.exists(gui) and venv_python(root) is not None:
            return root
    return None


def venv_python(root):
    """Интерпретатор venv: pythonw, иначе python; None, если venv не найден."""
    scripts = os.path.join(root, ".venv", "Scripts")
    for name in ("pythonw.exe", "python.exe"):
        path = os.path.join(scripts, name)
        if os.path.exists(path):
            return path
    for name in ("pythonw.exe", "python.exe"):
        found = shutil.which(name)
        if found:
            return found
    return None


def debug(message):
    """Трассировка запуска: всегда в launcher_debug.log, при CHUVSU_LAUNCHER_DEBUG=1
    дополнительно печатается в консоль."""
    try:
        path = os.path.join(launcher_dir(), "launcher_debug.log")
        with open(path, "a", encoding="utf-8") as handle:
            handle.write(message + "\n")
    except OSError:
        pass
    if DEBUG:
        print(message, flush=True)


def child_stdio():
    """Куда направить std-потоки панели.

    Панель — тоже GUI-приложение, консольный вывод ей не нужен, поэтому хендллы
    даём явно. Наследовать нельзя: когда `pythonw.exe` наследует оба хендла
    (stdout=stderr=None), интерпретатор venv падает ещё до выполнения скрипта —
    с кодом 1 и без трейсбека (лаучер из PyInstaller и запуск из оболочки).
    При CHUVSU_LAUNCHER_DEBUG=1 вывод панели пишем в launcher_stderr.log.
    """
    if DEBUG:
        try:
            handle = open(os.path.join(launcher_dir(), "launcher_stderr.log"), "ab")
        except OSError:
            handle = None
        if handle is not None:
            return {"stdout": handle, "stderr": handle}
    return {"stdout": subprocess.DEVNULL, "stderr": subprocess.DEVNULL}


def forward_args(argv):
    """Из аргументов командной строки оставляем только раздел 0–3."""
    tabs = [arg for arg in argv if arg in TAB_ARGS]
    return tabs[:1]


def report(message):
    """Лаунчер windowed: пишем ошибку в лог и показываем диалог, если можно."""
    debug("ошибка: " + message.replace("\n", " | "))
    log = os.path.join(launcher_dir(), "launcher_error.log")
    try:
        with open(log, "a", encoding="utf-8") as handle:
            handle.write(message + "\n")
    except OSError:
        pass
    try:
        import tkinter as tk
        from tkinter import messagebox

        root = tk.Tk()
        root.withdraw()
        messagebox.showerror("ЧГУ · автопосещатель пар", message)
        root.destroy()
    except Exception:
        pass


def main():
    debug(f"exe={sys.executable}")
    debug(f"frozen={getattr(sys, 'frozen', False)}")
    debug(f"файл={__file__}")
    debug(f"launcher_dir={launcher_dir()}")
    debug("кандидаты: " + " | ".join(candidate_roots()))
    root = find_project()
    debug(f"выбрана: {root}")
    if root is None:
        report(
            "Не найдена папка проекта.\n"
            "Рядом с лаунчером должны лежать gui.py и .venv\\Scripts\\pythonw.exe.\n"
            f"Искали в:\n" + "\n".join(candidate_roots())
        )
        return 1

    interpreter = venv_python(root)
    if interpreter is None:
        report(f"В {root} не найден pythonw.exe/python.exe.")
        return 1

    gui = os.path.join(root, "gui.py")
    arguments = forward_args(sys.argv[1:])
    command = [interpreter, gui] + arguments
    debug(f"интерпретатор={interpreter}")
    debug("команда: " + " ".join(command))
    for name in ("PYTHONPATH", "PYTHONHOME", "VIRTUAL_ENV", "TEMP", "TMP"):
        debug(f"env {name}=" + repr(os.environ.get(name)))
    debug("sys.path=" + " | ".join(sys.path))
    try:
        code = subprocess.call(command, cwd=root, **child_stdio())
        debug(f"код возврата={code}")
        return code
    except OSError as error:
        report(f"Не удалось запустить {gui}:\n{error}")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
