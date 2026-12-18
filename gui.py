#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Entry point kept compatible with the existing Windows launcher."""
import sys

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
