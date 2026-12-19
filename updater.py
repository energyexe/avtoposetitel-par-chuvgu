#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Небольшой обновлятор установленной панели.

Обновлятор запускается отдельным процессом, поэтому сам файл панели можно
заменить после её закрытия. Пакет принимается только по HTTPS и проверяется
по размеру и SHA-256 из манифеста.
"""

from __future__ import annotations

import argparse
import ctypes
import hashlib
import os
import queue
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import urllib.parse
import urllib.request
import zipfile
from pathlib import Path


def _process_exists(pid: int) -> bool:
    if pid <= 0:
        return False
    if os.name != "nt":
        try:
            os.kill(pid, 0)
            return True
        except OSError:
            return False
    handle = ctypes.windll.kernel32.OpenProcess(0x1000, False, pid)
    if not handle:
        return False
    try:
        code = ctypes.c_ulong()
        if not ctypes.windll.kernel32.GetExitCodeProcess(handle, ctypes.byref(code)):
            return False
        return code.value == 259  # STILL_ACTIVE
    finally:
        ctypes.windll.kernel32.CloseHandle(handle)


def _safe_url(value: str) -> str:
    parsed = urllib.parse.urlparse(value.strip())
    if parsed.scheme.lower() != "https" or not parsed.netloc:
        raise ValueError("адрес пакета должен начинаться с https://")
    return value.strip()


def _download(url: str, destination: Path, progress=None) -> tuple[str, int]:
    digest = hashlib.sha256()
    size = 0
    request = urllib.request.Request(
        _safe_url(url),
        headers={"User-Agent": "ChuvSU-Attender-Updater", "Accept": "application/zip"},
    )
    with urllib.request.urlopen(request, timeout=60) as response, destination.open("wb") as target:
        total = int(response.headers.get("Content-Length") or 0)
        while True:
            chunk = response.read(1024 * 1024)
            if not chunk:
                break
            target.write(chunk)
            digest.update(chunk)
            size += len(chunk)
            if progress:
                progress(size, total)
    return digest.hexdigest(), size


def _safe_extract(archive: Path, directory: Path) -> None:
    root = directory.resolve()
    with zipfile.ZipFile(archive) as zipped:
        for member in zipped.infolist():
            target = (directory / member.filename).resolve()
            if target != root and root not in target.parents:
                raise ValueError("пакет содержит недопустимый путь")
        zipped.extractall(directory)


def _find_app(directory: Path) -> Path:
    direct = directory / "ChuvSU.exe"
    if direct.is_file():
        return direct
    candidates = list(directory.rglob("ChuvSU.exe"))
    if len(candidates) == 1:
        return candidates[0]
    raise FileNotFoundError("в пакете не найден ChuvSU.exe")


def _copy_user_data(old_root: Path, new_root: Path) -> None:
    for name in (".env", "browser_profile"):
        source = old_root / name
        target = new_root / name
        if source.exists() and not target.exists():
            if source.is_dir():
                shutil.copytree(source, target)
            else:
                shutil.copy2(source, target)


def _running_from_target(target_root: Path) -> bool:
    if not getattr(sys, "frozen", False):
        return False
    try:
        return Path(sys.executable).resolve().parent == target_root.resolve()
    except OSError:
        return False


def _schedule_file_replace(source: Path, destination: Path) -> None:
    """Replace a locked updater after this process exits."""
    def quote(value: Path) -> str:
        return str(value).replace("'", "''")

    script = (
        f"$src='{quote(source)}';$dst='{quote(destination)}';"
        "for($i=0;$i -lt 60;$i++){"
        "try{"
        "if(Test-Path -LiteralPath $dst){Remove-Item -LiteralPath $dst -Force -ErrorAction Stop};"
        "Move-Item -LiteralPath $src -Destination $dst -Force -ErrorAction Stop;exit 0"
        "}catch{Start-Sleep -Milliseconds 500}}"
    )
    subprocess.Popen(
        ["powershell.exe", "-NoProfile", "-WindowStyle", "Hidden", "-ExecutionPolicy", "Bypass", "-Command", script],
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        close_fds=True,
    )


def _replace_installation(stage_root: Path, target_root: Path) -> None:
    app = _find_app(stage_root)
    if app.parent != stage_root:
        for item in app.parent.iterdir():
            shutil.move(str(item), stage_root / item.name)
        shutil.rmtree(app.parent, ignore_errors=True)

    target_root.mkdir(parents=True, exist_ok=True)
    _copy_user_data(target_root, stage_root)
    backup = Path(tempfile.mkdtemp(prefix="chuvsu-backup-"))
    changed = []
    pending_updater = None
    try:
        for item in stage_root.iterdir():
            destination = target_root / item.name
            if item.name in {".env", "browser_profile"} and destination.exists():
                continue
            if item.name.lower() == "chuvsu-updater.exe" and _running_from_target(target_root):
                pending_updater = backup / "ChuvSU-Updater.exe"
                shutil.move(str(item), pending_updater)
                _schedule_file_replace(pending_updater, destination)
                continue
            if destination.exists():
                saved = backup / item.name
                if destination.is_dir():
                    shutil.copytree(destination, saved)
                else:
                    shutil.copy2(destination, saved)
            if destination.is_dir():
                shutil.rmtree(destination)
            elif destination.exists():
                destination.unlink()
            shutil.move(str(item), destination)
            changed.append(item.name)
    except Exception:
        for name in changed:
            destination = target_root / name
            if destination.is_dir():
                shutil.rmtree(destination, ignore_errors=True)
            else:
                destination.unlink(missing_ok=True)
            saved = backup / name
            if saved.is_dir():
                shutil.copytree(saved, destination)
            elif saved.exists():
                shutil.copy2(saved, destination)
        if pending_updater and pending_updater.exists():
            pending_updater.unlink(missing_ok=True)
        raise
    finally:
        # A pending updater is moved by the helper process after this one exits.
        if not pending_updater:
            shutil.rmtree(backup, ignore_errors=True)


def install_package(package: Path, target: Path, expected_sha256: str, expected_size: int) -> None:
    digest = hashlib.sha256(package.read_bytes()).hexdigest()
    if expected_sha256 and digest.lower() != expected_sha256.lower():
        raise ValueError("контрольная сумма пакета не совпадает")
    if expected_size and package.stat().st_size != expected_size:
        raise ValueError("размер пакета не совпадает с манифестом")
    stage_parent = Path(tempfile.mkdtemp(prefix="chuvsu-update-"))
    stage = stage_parent / "payload"
    stage.mkdir()
    try:
        _safe_extract(package, stage)
        _replace_installation(stage, target)
    finally:
        shutil.rmtree(stage_parent, ignore_errors=True)


def _show_error(message: str) -> None:
    try:
        import tkinter as tk
        from tkinter import messagebox

        root = tk.Tk()
        root.withdraw()
        messagebox.showerror("Обновление автопосещателя", message)
        root.destroy()
    except Exception:
        pass


def _perform_update(args, notify=None) -> tuple[int, str]:
    """Run the update and return (exit_code, error_text)."""
    try:
        if notify:
            notify("Жду закрытия программы…")
        deadline = time.monotonic() + 45
        while _process_exists(args.pid) and time.monotonic() < deadline:
            time.sleep(0.25)
        if _process_exists(args.pid):
            raise RuntimeError("программа не закрылась вовремя")

        target = Path(args.target).resolve()
        target.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(prefix="chuvsu-download-") as temporary:
            package = Path(temporary) / "package.zip"
            if notify:
                notify("Загружаю пакет обновления…")
            digest, size = _download(
                args.package_url,
                package,
                lambda current, total: notify(
                    f"Загружаю пакет: {current / 1024 / 1024:.1f} МБ"
                    + (f" из {total / 1024 / 1024:.1f} МБ" if total else "")
                ) if notify else None,
            )
            if notify:
                notify("Проверяю контрольную сумму…")
            if args.sha256 and digest.lower() != args.sha256.lower():
                raise ValueError("контрольная сумма пакета не совпадает")
            if args.size and size != args.size:
                raise ValueError("размер пакета не совпадает с манифестом")
            if notify:
                notify("Устанавливаю обновление…")
            install_package(package, target, digest, size)

        restart = Path(args.restart)
        if not restart.is_file():
            raise FileNotFoundError("после обновления не найден файл запуска")
        subprocess.Popen([str(restart), *args.restart_arg], cwd=str(restart.parent), close_fds=True)
        _schedule_cleanup(args.cleanup_self)
        return 0, ""
    except Exception as error:
        _schedule_cleanup(args.cleanup_self)
        return 1, str(error)


def _run_visible(args) -> int:
    """Show a small progress window while the update is being installed."""
    try:
        import tkinter as tk
        from tkinter import messagebox, ttk
    except Exception:
        code, error = _perform_update(args)
        if error:
            _show_error(f"Не удалось установить обновление:\n{error}")
        return code

    root = tk.Tk()
    root.title("Обновление автопосещателя пар ЧувГУ")
    root.geometry("500x190")
    root.resizable(False, False)
    root.configure(bg="#101822")
    root.protocol("WM_DELETE_WINDOW", lambda: None)
    tk.Label(root, text="Обновление автопосещателя пар ЧувГУ", bg="#101822", fg="#f4f7fb", font=("Segoe UI", 15, "bold")).pack(anchor="w", padx=26, pady=(24, 8))
    status = tk.StringVar(value="Подготовка…")
    tk.Label(root, textvariable=status, bg="#101822", fg="#cbd6e1", font=("Segoe UI", 10)).pack(anchor="w", padx=26)
    progress = ttk.Progressbar(root, mode="indeterminate", length=448)
    progress.pack(padx=26, pady=(24, 10))
    progress.start(12)
    events = queue.Queue()
    result = {}

    def notify(text):
        events.put(('status', text))

    def worker():
        result['value'] = _perform_update(args, notify)
        events.put(('done', None))

    def poll_events():
        try:
            while True:
                kind, value = events.get_nowait()
                if kind == 'status':
                    status.set(value)
                else:
                    finish()
                    return
        except queue.Empty:
            pass
        root.after(100, poll_events)

    def finish():
        progress.stop()
        code, error = result['value']
        if error:
            root.destroy()
            _show_error(f"Не удалось установить обновление:\n{error}")
        else:
            status.set("Готово")
            root.after(450, root.destroy)

    threading.Thread(target=worker, daemon=True).start()
    root.after(100, poll_events)
    root.mainloop()
    return result.get('value', (1, 'обновление не завершилось'))[0]


def _schedule_cleanup(path: str) -> None:
    if not path:
        return
    if os.name != "nt":
        try:
            Path(path).unlink(missing_ok=True)
        except OSError:
            pass
        return
    command = f'timeout /t 2 /nobreak >nul & del /f /q "{path}"'
    subprocess.Popen(
        ["cmd.exe", "/d", "/c", command],
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        close_fds=True,
    )


def _relaunch_outside_installation(argv: list[str]) -> bool:
    """Run a frozen updater from %TEMP%, outside the folder it will replace."""
    if os.name != "nt" or not getattr(sys, "frozen", False) or "--worker" in argv:
        return False
    worker = Path(tempfile.gettempdir()) / (
        f"ChuvSU-Updater-{os.getpid()}-{int(time.time() * 1000)}.exe"
    )
    shutil.copy2(sys.executable, worker)
    subprocess.Popen(
        [str(worker), *argv, "--worker", "--cleanup-self", str(worker)],
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        close_fds=True,
    )
    return True


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Обновление автопосещателя пар ЧувГУ")
    parser.add_argument("--pid", type=int, required=True)
    parser.add_argument("--package-url", required=True)
    parser.add_argument("--sha256", default="")
    parser.add_argument("--size", type=int, default=0)
    parser.add_argument("--target", required=True)
    parser.add_argument("--restart", required=True)
    parser.add_argument("--restart-arg", action="append", default=[])
    parser.add_argument("--worker", action="store_true")
    parser.add_argument("--cleanup-self", default="")
    args = parser.parse_args(argv)

    if _relaunch_outside_installation(list(argv or sys.argv[1:])):
        return 0

    return _run_visible(args)


if __name__ == "__main__":
    raise SystemExit(main())
