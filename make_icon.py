#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Собирает мультитаймовый app.ico (16–256) из PNG-кандидата.

Использование:
    python make_icon.py [источник.png] [app.ico]

Источник по умолчанию — unsloth-tmp/iconA_256.png (молния на тёмном скруглённом
квадрате). Все размеры пишутся BMP-записями 32 бита (BGRA + маска) — так .ico
понятно и PyInstaller'у (--icon), и Inno Setup (SetupIconFile), и ярлык/Pusок.
"""

import os
import struct
import sys

from PIL import Image

SIZES = [16, 24, 32, 48, 64, 128, 256]
DEFAULT_SRC = "unsloth-tmp/iconA_256.png"
DEFAULT_OUT = "app.ico"


def bmp_entry(im):
    """Запись 32 бита: BITMAPINFOHEADER + XOR(BGRA, снизу вверх) + пустая AND-маска."""
    w, h = im.size
    raw = im.tobytes("raw", "RGBA")  # RGBA, сверху вниз
    bgra = bytearray(len(raw))
    for i in range(w * h):
        r, g, b, a = raw[4 * i:4 * i + 4]
        bgra[4 * i:4 * i + 4] = bytes((b, g, r, a))
    step = w * 4
    rows = [bytes(bgra[i * step:(i + 1) * step]) for i in range(h)]
    rows.reverse()  # ICO хранит строки снизу вверх
    xor = b"".join(rows)
    and_mask = b"\x00" * (((w + 31) // 8) * h)
    # BITMAPINFOHEADER — ровно 40 байт: размер, ширина, высота (2*h: XOR + маска),
    # planes, битность, сжатие, размер изображения, два поля DPI, clrUsed, clrImportant.
    header = struct.pack(
        "<IIIHHIIIIII",
        40, w, h * 2, 1, 32, 0, len(xor) + len(and_mask), 0, 0, 0, 0,
    )
    return header + xor + and_mask


def build(src, out):
    image = Image.open(src).convert("RGBA")
    entries = []
    for size in SIZES:
        scaled = image.resize((size, size), Image.LANCZOS)
        entries.append((size, bmp_entry(scaled)))

    header = struct.pack("<HHH", 0, 1, len(entries))
    offset = 6 + 16 * len(entries)
    directory = b""
    body = b""
    for size, blob in entries:
        directory += struct.pack("<BBBBHHII", size % 256, size % 256, 0, 0, 1, 32, len(blob), offset)
        body += blob
        offset += len(blob)
    with open(out, "wb") as handle:
        handle.write(header + directory + body)
    return out


if __name__ == "__main__":
    argv = sys.argv[1:]
    src = argv[0] if len(argv) > 0 else DEFAULT_SRC
    out = argv[1] if len(argv) > 1 else DEFAULT_OUT
    build(src, out)
    print(f"{out}: {len(SIZES)} размеров ({', '.join(str(s) for s in SIZES)}), "
          f"{os.path.getsize(out)} байт")