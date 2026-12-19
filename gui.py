#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Точка входа графической панели."""
import sys

# A frozen build uses this same executable for the background CLI worker.
# Dispatch before importing the Qt window so schedule refresh works without a
# second source tree next to the executable.
if __name__ == '__main__' and any(arg in {'--dump-lessons', '--dry-run', '--run-bot'} for arg in sys.argv[1:]):
    from main import main as cli_main
    raise SystemExit(cli_main(sys.argv[1:]))

try:
    from qt_gui import main
except ModuleNotFoundError as exc:
    if exc.name and (exc.name == 'PySide6' or exc.name.startswith('PySide6.')):
        import tkinter as tk
        from tkinter import messagebox
        root = tk.Tk()
        root.withdraw()
        messagebox.showerror(
            'ЧГУ · автопосещатель пар',
            'Для нового интерфейса нужно установить зависимости проекта:\n\n'
            '.venv\\Scripts\\python.exe -m pip install -r requirements.txt',
        )
        root.destroy()
        raise SystemExit(1)
    raise

if __name__ == '__main__':
    sys.exit(main())
