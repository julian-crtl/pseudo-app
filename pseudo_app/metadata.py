"""Metadaten vollständig entfernen: Dokumenteigenschaften, Bearbeitungsspuren, Fotodaten (EXIF)."""
from __future__ import annotations

import re
import struct

from lxml import etree

NEUTRAL_DATE = "2000-01-01T00:00:00Z"
# Diese PNG-Blöcke beschreiben das Bild, statt es darzustellen
_PNG_META = {b"tEXt", b"zTXt", b"iTXt", b"eXIf", b"tIME"}


def _orientation(exif: bytes) -> int:
    """Drehung aus den EXIF-Daten (1 = normal)."""
    try:
        tiff = exif[6:]
        order = "<" if tiff[:2] == b"II" else ">"
        offset = struct.unpack(order + "I", tiff[4:8])[0]
        for i in range(struct.unpack(order + "H", tiff[offset:offset + 2])[0]):
            at = offset + 2 + i * 12
            if struct.unpack(order + "H", tiff[at:at + 2])[0] == 0x0112:
                return struct.unpack(order + "H", tiff[at + 8:at + 10])[0]
    except struct.error:
        pass
    return 1


def clean_jpeg(data: bytes, keep_rotation: bool = True) -> bytes:
    """EXIF (Ort, Datum, Kamera), XMP, IPTC und Kommentare entfernen, ohne das Bild neu zu komprimieren."""
    if data[:2] != b"\xff\xd8":
        return data
    out, pos, rotation = [b"\xff\xd8"], 2, 1
    while pos + 4 <= len(data) and data[pos] == 0xFF and data[pos + 1] != 0xDA:
        marker = data[pos + 1]
        if marker == 0xFF:                      # Füllbyte
            pos += 1
            continue
        size = struct.unpack(">H", data[pos + 2:pos + 4])[0]
        segment = data[pos:pos + 2 + size]
        body = segment[4:]
        if marker == 0xE1 and body.startswith(b"Exif\0\0"):
            rotation = _orientation(body)
        # Farbprofil (APP2) und Adobe-Farbangabe (APP14) sind für die Darstellung nötig
        elif not (marker in (0xE1, 0xFE) or 0xE3 <= marker <= 0xED or marker == 0xEF
                  or marker == 0xE2 and not body.startswith(b"ICC_PROFILE")):
            out.append(segment)
        pos += 2 + size
    if keep_rotation and 2 <= rotation <= 8:
        tiff = b"MM\0*\0\0\0\x08" + struct.pack(">HHHIHHI", 1, 0x0112, 3, 1, rotation, 0, 0)
        out.insert(1, b"\xff\xe1" + struct.pack(">H", 8 + len(tiff)) + b"Exif\0\0" + tiff)
    return b"".join(out) + data[pos:]


def clean_png(data: bytes) -> bytes:
    if data[:8] != b"\x89PNG\r\n\x1a\n":
        return data
    out, pos = [data[:8]], 8
    while pos + 12 <= len(data):
        size = struct.unpack(">I", data[pos:pos + 4])[0]
        if data[pos + 4:pos + 8] not in _PNG_META:
            out.append(data[pos:pos + 12 + size])
        pos += 12 + size
    return b"".join(out)


def clean_image(data: bytes) -> bytes:
    return clean_png(clean_jpeg(data))


def clean_part(part: str, root) -> None:
    """Einen XML-Teil einer .docx- oder .xlsx-Datei bereinigen."""
    name = lambda el: etree.QName(el).localname if isinstance(el.tag, str) else ""
    if part.startswith("docProps/"):
        for child in list(root):
            root.remove(child)
        return
    if re.fullmatch(r"customXml/item\d+\.xml", part):
        if name(root) != "Sources":             # Literaturverzeichnis wird noch gebraucht
            for child in list(root):
                root.remove(child)
            root.text = None
        return
    if part.startswith("word/"):
        for el in list(root.iter()):
            tag = name(el)
            if tag in ("dataBinding", "rsids", "docVars", "attachedTemplate") and el.getparent() is not None:
                # Inhalte sind sonst an gelöschte Eigenschaften gebunden und verschwinden beim Öffnen
                el.getparent().remove(el)
                continue
            for key in list(el.attrib) if tag else ():
                short = etree.QName(key).localname
                if short.startswith("rsid") or short == "date" and tag not in ("sdt",) or short == "dateUtc":
                    del el.attrib[key]
    elif part.startswith("xl/threadedComments/"):
        for el in root.iter():
            if name(el) == "threadedComment" and el.get("dT"):
                el.set("dT", NEUTRAL_DATE.rstrip("Z") + ".00")


def clean_pdf(doc) -> None:
    """Zusätzlich zu Titel, Autor usw.: Metadaten einzelner Seiten und Bilder."""
    for xref in range(1, doc.xref_length()):
        try:
            keys = doc.xref_get_keys(xref)
        except Exception:                       # freie oder beschädigte Einträge
            continue
        for key in ("Metadata", "PieceInfo", "LastModified"):
            if key in keys:
                doc.xref_set_key(xref, key, "null")
        if doc.xref_get_key(xref, "Subtype")[1] == "/Image" and doc.xref_get_key(xref, "Filter")[1] == "/DCTDecode":
            raw = doc.xref_stream_raw(xref)
            clean = clean_jpeg(raw, keep_rotation=False)
            if len(clean) < len(raw):
                doc.update_stream(xref, clean, compress=False)
                doc.xref_set_key(xref, "Filter", "/DCTDecode")

