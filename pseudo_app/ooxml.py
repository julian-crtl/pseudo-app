"""Gemeinsames für .xlsx und .docx: beides sind ZIP-Dateien mit XML-Teilen."""
from __future__ import annotations

import io
import re
import zipfile
from typing import Callable

from lxml import etree

from . import metadata

_PARSER = etree.XMLParser(resolve_entities=False, no_network=True, huge_tree=True)
_BLANK_META = {"creator", "lastModifiedBy", "Manager", "Company", "HyperlinkBase"}
_SKIP = re.compile(r"\[Content_Types\]\.xml|(?:xl|word)/(?:styles\.xml|theme/.*|fontTable\.xml)")
_USER_DIR = re.compile(r"([\\/](?:Users|Benutzer|home)(?:[\\/]|%5C))([^\\/%]+)", re.I)


def parse(data: bytes):
    return etree.fromstring(data, _PARSER)


def dump(root) -> bytes:
    return etree.tostring(root, xml_declaration=True, encoding="UTF-8", standalone=True)


def local(el) -> str:
    return el.tag.rsplit("}", 1)[-1] if isinstance(el.tag, str) else ""


def is_text_part(part: str) -> bool:
    return part.endswith((".xml", ".rels", ".vml")) and not _SKIP.fullmatch(part)


def scrub_attributes(el, text_fn: Callable[[str], str], exact: dict[str, str] | None = None) -> None:
    for name, val in el.attrib.items():
        if len(val) > 3 or exact:
            changed = (exact or {}).get(val) or text_fn(val)
            changed = _USER_DIR.sub(r"\1Benutzer", changed)     # C:\Users\<Name>\…
            if changed != val:
                el.set(name, changed)


def rewrite_package(src: bytes, handle: Callable[[str, object], object], strip: bool = False) -> tuple[bytes, list[str]]:
    """Kopiert das Paket. `handle(teil, wurzel)` darf jeden XML-Teil verändern oder eine andere Wurzel zurückgeben.

    Autor, Firma und Vorschaubild werden immer entfernt, mit `strip` sämtliche Metadaten.
    Liefert (neue Datei, Hinweise auf nicht prüfbare Inhalte).
    """
    out, notes = io.BytesIO(), {}
    with zipfile.ZipFile(io.BytesIO(src)) as zin, \
            zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as zout:
        for info in zin.infolist():
            part, data = info.filename, zin.read(info.filename)
            if part.startswith("docProps/thumbnail"):
                continue                    # Vorschaubild zeigt den Inhalt
            if "/media/" in part:
                notes["Enthält Bilder – deren Inhalt wurde nicht geprüft."] = None
            if re.search(r"/(?:embeddings|activeX)/|vbaProject\.bin$", part):
                notes["Enthält eingebettete Objekte – deren Inhalt wurde nicht geprüft."] = None
            if is_text_part(part):
                try:
                    root = parse(data)
                except etree.XMLSyntaxError:
                    notes[f"Teil „{part}“ konnte nicht geprüft werden."] = None
                else:
                    other = handle(part, root)
                    root = root if other is None else other
                    if part.startswith("docProps/"):
                        for el in root.iter():
                            if local(el) in _BLANK_META:
                                el.text = ""
                    elif part == "_rels/.rels":
                        for rel in list(root):
                            if "thumbnail" in rel.get("Type", ""):
                                root.remove(rel)
                    if strip:
                        metadata.clean_part(part, root)
                    data = dump(root)
            if strip:
                info.date_time = (1980, 1, 1, 0, 0, 0)
                info.extra = info.comment = b""
                if "/media/" in part:
                    data = metadata.clean_image(data)
            zout.writestr(info, data, zipfile.ZIP_DEFLATED)
    return out.getvalue(), list(notes)
