"""Baut logo.ico (Windows-Programm und Installation) aus pseudo_app/daten/symbole/logo.svg.  Aufruf: python werkzeug_logo.py

Nur die Größe 256 ist als PNG gespeichert: Kleinere PNG-Symbole zeigt Windows auf Desktop und Taskleiste nicht überall an.
"""
import struct
from pathlib import Path

from PySide6.QtCore import QBuffer, QIODevice
from PySide6.QtGui import QGuiApplication, QImage

from pseudo_app import theme



def bitmap(image: QImage) -> bytes:
    """Klassisches Symbolformat: Kopf, Bildzeilen von unten nach oben (BGRA), leere Maske."""
    n = image.width()
    pixels = bytes(image.convertToFormat(QImage.Format.Format_ARGB32).constBits())
    rows = b"".join(pixels[y * n * 4:(y + 1) * n * 4] for y in reversed(range(n)))
    mask = bytes((n + 31) // 32 * 4 * n)
    return struct.pack("<IiiHHIIiiII", 40, n, 2 * n, 1, 32, 0, len(rows) + len(mask), 0, 0, 0, 0) + rows + mask


app = QGuiApplication([])
sizes, images = (16, 20, 24, 32, 40, 48, 64, 128, 256), []
for n in sizes:
    if n < 256:
        images.append(bitmap(theme.logo_pixmap(n).toImage()))
        continue
    buffer = QBuffer()
    buffer.open(QIODevice.OpenModeFlag.WriteOnly)
    theme.logo_pixmap(n).save(buffer, "PNG")
    images.append(bytes(buffer.data()))
head, offset = struct.pack("<HHH", 0, 1, len(sizes)), 6 + 16 * len(sizes)
for n, data in zip(sizes, images):
    head += struct.pack("<BBBBHHII", n % 256, n % 256, 0, 0, 1, 32, len(data), offset)
    offset += len(data)
Path(__file__).with_name("logo.ico").write_bytes(head + b"".join(images))
