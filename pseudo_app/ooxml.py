"""Gemeinsames für .xlsx und .docx: beides sind ZIP-Dateien mit XML-Teilen."""
from __future__ import annotations

import io
import re
import zipfile
from typing import Callable
from urllib.parse import quote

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


# Zahlen, Kennungen, Farben, Zellbereiche, Zeitpunkte: Ein ersetzter Wert macht die ganze Datei unlesbar.
_TECHNICAL = re.compile(r"-?\d+(?:[.,]\d+)?(?:E[+-]?\d+)?(?:%|pt|px|in|cm|mm)?|\{?[0-9A-F]{8}-(?:[0-9A-F]{4}-){3}[0-9A-F]{12}\}?|(?=\D*\d)#?[0-9A-F]{6}(?:[0-9A-F]{2})?|"
                        r"\$?[A-Z]{1,3}\$?\d+(?::\$?[A-Z]{1,3}\$?\d+)?(?:\s+\$?[A-Z]{1,3}\$?\d+(?::\$?[A-Z]{1,3}\$?\d+)?)*|\d{4}-\d\d-\d\dT[\d:.]+Z?|"
                        r"(?:https?://schemas\.|http://purl\.oclc\.org/|urn:schemas).*", re.I)
# In diesen Attributen stehen Inhalte, dort ist auch eine bloße Zahl vielleicht eine Kundennummer.
_CONTENT = {"name", "displayName", "caption", "uniqueName", "title", "descr", "tooltip", "display", "alt", "prompt", "promptTitle", "error", "errorTitle",
            "location", "displayText", "value", "v"}
_CONTENT_VAL = {"filter", "customFilter", "tag", "alias", "sheetName"}


def technical(el, name: str, val: str) -> bool:
    """Gehört der Wert zum Aufbau der Datei statt zu ihrem Inhalt?"""
    short = name.rsplit("}", 1)[-1]
    return short not in _CONTENT and not (short == "val" and local(el) in _CONTENT_VAL) and _TECHNICAL.fullmatch(val) is not None


def scrub_attributes(el, text_fn: Callable[[str], str], exact: dict[str, str] | None = None, skip: frozenset[str] = frozenset()) -> None:
    for name, val in el.attrib.items():
        if (len(val) > 3 or exact) and name not in skip and not technical(el, name, val):
            changed = (exact or {}).get(val) or text_fn(val)
            changed = _USER_DIR.sub(r"\1Benutzer", changed)     # C:\Users\<Name>\…
            if changed != val:
                el.set(name, changed)


def scrub_links(root, text_fn: Callable[[str], str]) -> None:
    """Verweisliste eines Teils: nur Ziele außerhalb der Datei sind Inhalt, der Rest hält die Datei zusammen."""
    for el in root:
        target = el.get("Target", "") if isinstance(el.tag, str) else ""
        if el.get("TargetMode") == "External" or target.startswith("#"):
            changed = _USER_DIR.sub(r"\1Benutzer", text_fn(target))
            if changed != target:               # eine Adresse darf keine Leerzeichen und Balken enthalten
                el.set("Target", quote(changed, safe="%/:?#[]@!$&'()*+,;=~\\"))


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
            info.extra = info.comment = b""     # beschreibt die Größe im Original und passt nicht mehr
            if strip:
                info.date_time = (1980, 1, 1, 0, 0, 0)
                if "/media/" in part:
                    data = metadata.clean_image(data)
            zout.writestr(info, data, zipfile.ZIP_DEFLATED)
    return out.getvalue(), list(notes)
