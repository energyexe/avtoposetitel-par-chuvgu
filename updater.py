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
import shutil
import subprocess
import sys
import tempfile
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


def _download(url: str, destination: Path) -> tuple[str, int]:
    digest = hashlib.sha256()
    size = 0
    request = urllib.request.Request(
        _safe_url(url),
        headers={"User-Agent": "ChuvSU-Attender-Updater", "Accept": "application/zip"},
    )
    with urllib.request.urlopen(request, timeout=60) as response, destination.open("wb") as target:
        while True:
            chunk = response.read(1024 * 1024)
            if not chunk:
                break
            target.write(chunk)
            digest.update(chunk)
            size += len(chunk)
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


def _replace_installation(stage_root: Path, target_root: Path) -> None:
    app = _find_app(stage_root)
    if app.parent != stage_root:
        for item in app.parent.iterdir():
            shutil.move(str(item), stage_root / item.name)
        shutil.rmtree(app.parent, ignore_errors=True)

    backup = target_root.with_name(target_root.name + ".backup-" + str(os.getpid()))
    moved_old = False
    try:
        _copy_user_data(target_root, stage_root)
        if target_root.exists():
            target_root.rename(backup)
            moved_old = True
        stage_root.rename(target_root)
    except Exception:
        if target_root.exists() and not moved_old:
            shutil.rmtree(target_root, ignore_errors=True)
        if moved_old and backup.exists() and not target_root.exists():
            backup.rename(target_root)
        raise
    if moved_old:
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

    try:
        deadline = time.monotonic() + 45
        while _process_exists(args.pid) and time.monotonic() < deadline:
            time.sleep(0.25)
        if _process_exists(args.pid):
            raise RuntimeError("программа не закрылась вовремя")

        target = Path(args.target).resolve()
        target.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(prefix="chuvsu-download-") as temporary:
            package = Path(temporary) / "package.zip"
            digest, size = _download(args.package_url, package)
            if args.sha256 and digest.lower() != args.sha256.lower():
                raise ValueError("контрольная сумма пакета не совпадает")
            if args.size and size != args.size:
                raise ValueError("размер пакета не совпадает с манифестом")
            install_package(package, target, digest, size)

        restart = Path(args.restart)
        if not restart.is_file():
            raise FileNotFoundError("после обновления не найден файл запуска")
        subprocess.Popen([str(restart), *args.restart_arg], cwd=str(restart.parent), close_fds=True)
        _schedule_cleanup(args.cleanup_self)
        return 0
    except Exception as error:
        _schedule_cleanup(args.cleanup_self)
        _show_error(f"Не удалось установить обновление:\n{error}")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
