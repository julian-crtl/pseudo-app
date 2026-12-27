"""Baut logo.ico (Windows-Programm und Installation) aus pseudo_app/daten/symbole/logo.svg.  Aufruf: python werkzeug_logo.py"""
import struct
from pathlib import Path

from PySide6.QtCore import QBuffer, QIODevice
from PySide6.QtGui import QGuiApplication

from pseudo_app import theme

app = QGuiApplication([])
sizes, images = (16, 20, 24, 32, 40, 48, 64, 128, 256), []
for n in sizes:
    buffer = QBuffer()
    buffer.open(QIODevice.OpenModeFlag.WriteOnly)
    theme.logo_pixmap(n).save(buffer, "PNG")
    images.append(bytes(buffer.data()))
head, offset = struct.pack("<HHH", 0, 1, len(sizes)), 6 + 16 * len(sizes)
for n, data in zip(sizes, images):
    head += struct.pack("<BBBBHHII", n % 256, n % 256, 0, 0, 1, 32, len(data), offset)
    offset += len(data)
Path(__file__).with_name("logo.ico").write_bytes(head + b"".join(images))
