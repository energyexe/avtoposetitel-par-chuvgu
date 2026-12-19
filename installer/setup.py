#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Графический установщик, который получает проверенный пакет с сервера."""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import tempfile
import threading
import urllib.parse
import urllib.request
import zipfile
from pathlib import Path
import tkinter as tk
from tkinter import messagebox, ttk


MANIFEST_URL = "https://chgu.energyexe.ru/updates/manifest.json"
INSTALL_DIR = Path(os.environ.get("LOCALAPPDATA", Path.home())) / "Programs" / "ChuvSU"


def _https(value: str) -> str:
    parsed = urllib.parse.urlparse(value.strip())
    if parsed.scheme.lower() != "https" or not parsed.netloc:
        raise ValueError("сервер установщика должен использовать HTTPS")
    return value.strip()


def _request(url: str) -> bytes:
    request = urllib.request.Request(_https(url), headers={"User-Agent": "ChuvSU-Setup"})
    with urllib.request.urlopen(request, timeout=60) as response:
        return response.read()


def _safe_extract(archive: Path, destination: Path) -> None:
    root = destination.resolve()
    with zipfile.ZipFile(archive) as zipped:
        for item in zipped.infolist():
            target = (destination / item.filename).resolve()
            if target != root and root not in target.parents:
                raise ValueError("пакет содержит недопустимый путь")
        zipped.extractall(destination)


def _find_app(directory: Path) -> Path:
    direct = directory / "ChuvSU.exe"
    if direct.is_file():
        return direct
    candidates = list(directory.rglob("ChuvSU.exe"))
    if len(candidates) == 1:
        return candidates[0]
    raise FileNotFoundError("в пакете не найден ChuvSU.exe")


def _shortcut(executable: Path) -> None:
    try:
        shell = __import__("win32com.client", fromlist=["Dispatch"]).Dispatch("WScript.Shell")
        link = Path(os.environ["APPDATA"]) / "Microsoft" / "Windows" / "Start Menu" / "Programs" / "Автопосещатель пар ЧувГУ.lnk"
        link.parent.mkdir(parents=True, exist_ok=True)
        shortcut = shell.CreateShortcut(str(link))
        shortcut.TargetPath = str(executable)
        shortcut.WorkingDirectory = str(executable.parent)
        shortcut.IconLocation = f"{executable},0"
        shortcut.Description = "Автопосещатель пар ЧувГУ"
        shortcut.Save()
        return
    except Exception:
        pass
    # Windows ships with this COM host even when pywin32 is not installed.
    script = Path(tempfile.mkstemp(suffix=".vbs")[1])
    try:
        script.write_text(
            'Set shell = CreateObject("WScript.Shell")\n'
            f'Set link = shell.CreateShortcut("{(Path(os.environ.get("APPDATA", "")) / "Microsoft/Windows/Start Menu/Programs/Автопосещатель пар ЧувГУ.lnk")}")\n'
            f'link.TargetPath = "{executable}"\nlink.WorkingDirectory = "{executable.parent}"\nlink.Save\n',
            encoding="utf-8",
        )
        subprocess.run(["wscript.exe", "//nologo", str(script)], check=False, creationflags=0x08000000)
    finally:
        script.unlink(missing_ok=True)


class Setup(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title("Автопосещатель пар ЧувГУ")
        self.geometry("520x260")
        self.resizable(False, False)
        self.configure(bg="#101822")
        self.status = tk.StringVar(value="Подготовка установки…")
        tk.Label(self, text="Автопосещатель пар ЧувГУ", bg="#101822", fg="#f4f7fb", font=("Segoe UI", 18, "bold")).pack(anchor="w", padx=28, pady=(28, 8))
        tk.Label(self, text="Установщик сам загрузит актуальную версию и создаст ярлык.", bg="#101822", fg="#9aabbd", font=("Segoe UI", 10)).pack(anchor="w", padx=28)
        self.progress = ttk.Progressbar(self, mode="indeterminate", length=464)
        self.progress.pack(padx=28, pady=(34, 15))
        tk.Label(self, textvariable=self.status, bg="#101822", fg="#cbd6e1", font=("Segoe UI", 10)).pack(anchor="w", padx=28)
        self.after(100, self._start)

    def _start(self):
        self.progress.start(12)
        threading.Thread(target=self._install, daemon=True).start()

    def _set_status(self, text: str):
        self.after(0, self.status.set, text)

    def _install(self):
        stage_parent = Path(tempfile.mkdtemp(prefix="chuvsu-setup-"))
        try:
            self._set_status("Получаю сведения о выпуске…")
            manifest = json.loads(_request(MANIFEST_URL).decode("utf-8"))
            package_url = str(manifest.get("url") or "").strip()
            expected_hash = str(manifest.get("sha256") or "").strip().lower()
            expected_size = int(manifest.get("size") or 0)
            if not package_url or not expected_hash or expected_size <= 0:
                raise ValueError("сервер пока не опубликовал готовый пакет")
            self._set_status("Загружаю программу…")
            package = stage_parent / "package.zip"
            package.write_bytes(_request(package_url))
            if package.stat().st_size != expected_size:
                raise ValueError("размер загруженного пакета не совпадает")
            if hashlib.sha256(package.read_bytes()).hexdigest().lower() != expected_hash:
                raise ValueError("контрольная сумма загруженного пакета не совпадает")
            stage = stage_parent / "payload"
            stage.mkdir()
            _safe_extract(package, stage)
            app = _find_app(stage)
            self._set_status("Устанавливаю программу…")
            INSTALL_DIR.parent.mkdir(parents=True, exist_ok=True)
            old_env = INSTALL_DIR / ".env"
            if old_env.exists():
                shutil.copy2(old_env, stage / ".env")
            if INSTALL_DIR.exists():
                shutil.rmtree(INSTALL_DIR)
            if app.parent != stage:
                for item in app.parent.iterdir():
                    shutil.move(str(item), stage / item.name)
                shutil.rmtree(app.parent, ignore_errors=True)
            stage.rename(INSTALL_DIR)
            executable = INSTALL_DIR / "ChuvSU.exe"
            _shortcut(executable)
            self._set_status("Установка завершена")
            self.after(650, lambda: (self.destroy(), subprocess.Popen([str(executable)], cwd=str(INSTALL_DIR))))
        except Exception as error:
            self.progress.stop()
            self._set_status("Установка не завершена")
            self.after(0, lambda: messagebox.showerror("Автопосещатель пар ЧувГУ", str(error)))
        finally:
            if self.status.get() == "Установка завершена":
                self.progress.stop()
            shutil.rmtree(stage_parent, ignore_errors=True)


if __name__ == "__main__":
    Setup().mainloop()
