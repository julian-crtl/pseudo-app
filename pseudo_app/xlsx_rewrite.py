"""Schreibt eine .xlsx-Kopie mit ersetzten Texten.

Arbeitet direkt auf den XML-Teilen der Datei statt sie über openpyxl neu zu
speichern. So bleiben Diagramme, Formate, Formeln usw. erhalten, und auch
versteckte Stellen (Kommentare, Pivot-Zwischenspeicher, Dropdown-Listen,
Blattnamen, Metadaten) werden erfasst.
"""
from __future__ import annotations

import io
import posixpath
import re
import zipfile
from typing import Callable

from lxml import etree

_PARSER = etree.XMLParser(resolve_entities=False, no_network=True, huge_tree=True)
_REL_ID = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id"
_REL_ID_STRICT = "{http://purl.oclc.org/ooxml/officeDocument/relationships}id"
_SKIP = ("[Content_Types].xml", "xl/styles.xml", "xl/theme/")
_VALUE_PARTS = ("xl/pivotCache/", "xl/charts/", "xl/tables/")
_BLANK_META = {"creator", "lastModifiedBy", "Manager", "Company", "HyperlinkBase"}

# Steuerzeichen in Kopf-/Fußzeilen, z. B. &L, &"Arial,Fett", &12
_HF_CODE = re.compile(r'(&(?:"[^"]*"|\d+|K[0-9A-Fa-f]{6}|.))')
_HF_TAGS = {f"{a}{b}" for a in ("odd", "even", "first") for b in ("Header", "Footer")}

CellEdits = dict[str, dict[str, str]]       # Blattname -> {"A5": neuer Text}


def local(el) -> str:
    return el.tag.rsplit("}", 1)[-1] if isinstance(el.tag, str) else ""


def _parse(data: bytes):
    return etree.fromstring(data, _PARSER)


def _dump(root) -> bytes:
    return etree.tostring(root, xml_declaration=True, encoding="UTF-8", standalone=True)


def sheet_parts(zf: zipfile.ZipFile) -> dict[str, str]:
    """Blattname -> Pfad des XML-Teils."""
    rels = _parse(zf.read("xl/_rels/workbook.xml.rels"))
    targets = {r.get("Id"): r.get("Target") for r in rels}
    out = {}
    for el in _parse(zf.read("xl/workbook.xml")).iter():
        if local(el) == "sheet":
            target = targets.get(el.get(_REL_ID) or el.get(_REL_ID_STRICT))
            if target:
                out[el.get("name")] = target.lstrip("/") if target.startswith("/") \
                    else posixpath.normpath("xl/" + target)
    return out


def _joined(el, text_tag: str = "t") -> str:
    """Sichtbarer Text eines (evtl. formatierten) Textes, ohne Lautschrift."""
    parts = []
    for t in el.iter():
        if local(t) == text_tag and not any(local(a) == "rPh" for a in t.iterancestors()):
            parts.append(t.text or "")
    return "".join(parts)


def _set_plain(el, text: str) -> None:
    ns = etree.QName(el).namespace
    for child in list(el):
        el.remove(child)
    t = etree.SubElement(el, f"{{{ns}}}t")
    t.text = text
    if text != text.strip():
        t.set("{http://www.w3.org/XML/1998/namespace}space", "preserve")


def _edit_sheet(root, edits: dict[str, str], text_fn) -> set[int]:
    """Setzt neue Zelltexte. Liefert die noch benutzten Shared-String-Nummern."""
    used: set[int] = set()
    for cell in root.iter("{*}c"):
        ns = etree.QName(cell).namespace
        q = lambda tag: f"{{{ns}}}{tag}"
        new = edits.get(cell.get("r", ""))
        formula, value, inline = cell.find(q("f")), cell.find(q("v")), cell.find(q("is"))
        if formula is not None and formula.text:
            formula.text = text_fn(formula.text)
        if new is not None:
            if formula is not None:         # Formel behalten, nur gespeichertes Ergebnis ersetzen
                cell.set("t", "str")
                if value is None:
                    value = etree.SubElement(cell, q("v"))
                value.text = new
                continue
            for child in (value, inline):
                if child is not None:
                    cell.remove(child)
            cell.set("t", "inlineStr")
            holder = etree.Element(q("is"))
            cell.insert(0, holder)
            _set_plain(holder, new)
        elif cell.get("t") == "s" and value is not None and value.text:
            used.add(int(value.text))
        elif cell.get("t") == "str" and value is not None and value.text:
            value.text = text_fn(value.text)
        elif inline is not None:
            old = _joined(inline)
            if (changed := text_fn(old)) != old:
                _set_plain(inline, changed)
    return used


def _outside_cells(root, is_sheet: bool):
    """Alle Elemente; bei Tabellenblättern ohne den eigentlichen Zellbereich."""
    if not is_sheet:
        yield from root.iter()
        return
    for child in root:
        if local(child) != "sheetData":
            yield from child.iter()


def _generic(root, part: str, text_fn, value_map: dict[str, str]) -> None:
    """Alle übrigen Texte und Attribute eines XML-Teils bereinigen."""
    exact = value_map if part.startswith(_VALUE_PARTS) else {}
    for el in _outside_cells(root, part.startswith("xl/worksheets/")):
        tag = local(el)
        if not tag:
            continue
        if tag in _HF_TAGS and el.text:
            pieces = _HF_CODE.split(el.text)
            el.text = "".join(p if i % 2 else text_fn(p) for i, p in enumerate(pieces))
            continue
        # Texte, die über mehrere Formatierungs-Abschnitte verteilt sind
        if tag in ("p", "text", "si"):
            old = _joined(el)
            changed = exact.get(old) or text_fn(old)
            if changed != old:
                texts = [t for t in el.iter() if local(t) == "t"]
                texts[0].text = changed
                for t in texts[1:]:
                    t.text = ""
        if el.text and el.text.strip():
            el.text = exact.get(el.text) or text_fn(el.text)
        use = exact or (value_map if tag == "filter" else {})
        for name, val in el.attrib.items():
            if len(val) > 1:
                changed = use.get(val) or text_fn(val)
                if changed != val:
                    el.set(name, changed)


def _clean_workbook(root) -> None:
    for el in list(root.iter()):
        tag = local(el)
        if tag == "absPath":                # enthält oft C:\Users\<Name>\…
            el.set("url", "")
        elif tag == "fileSharing":
            el.attrib.pop("userName", None)
    # Excel soll alle Formeln beim Öffnen neu berechnen
    ns = etree.QName(root).namespace
    calc = root.find(f"{{{ns}}}calcPr")
    if calc is not None:
        calc.set("fullCalcOnLoad", "1")


def rewrite(src: bytes, edits: CellEdits, text_fn: Callable[[str], str],
            value_map: dict[str, str] | None = None) -> tuple[bytes, list[str]]:
    """Liefert (neue Datei, Hinweise auf nicht prüfbare Inhalte)."""
    value_map, notes = value_map or {}, []
    out = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(src)) as zin, \
            zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as zout:
        sheets = {part: name for name, part in sheet_parts(zin).items()}
        roots, used = {}, set()
        for part, name in sheets.items():
            roots[part] = _parse(zin.read(part))
            used |= _edit_sheet(roots[part], edits.get(name, {}), text_fn)
        for info in zin.infolist():
            part = info.filename
            data = zin.read(part)
            if part.startswith("docProps/thumbnail"):
                continue                    # Vorschaubild zeigt das erste Blatt
            if part.startswith("xl/media/") and "Bilder" not in "".join(notes):
                notes.append("Enthält Bilder – deren Inhalt wurde nicht geprüft.")
            if part.startswith(("xl/embeddings/", "xl/activeX/")) or part.endswith("vbaProject.bin"):
                notes.append("Enthält eingebettete Objekte – deren Inhalt wurde nicht geprüft.")
            is_xml = part.endswith((".xml", ".rels", ".vml"))
            if not is_xml or part.startswith(_SKIP):
                zout.writestr(info, data, zipfile.ZIP_DEFLATED)
                continue
            try:
                root = roots[part] if part in roots else _parse(data)
            except etree.XMLSyntaxError:
                notes.append(f"Teil „{part}“ konnte nicht geprüft werden.")
                zout.writestr(info, data, zipfile.ZIP_DEFLATED)
                continue
            if part == "xl/sharedStrings.xml":
                for i, si in enumerate(e for e in root if local(e) == "si"):
                    if i not in used:       # nicht mehr benutzt: enthält noch echte Namen
                        _set_plain(si, "")
                    else:
                        old = _joined(si)
                        if (new := text_fn(old)) != old:
                            _set_plain(si, new)
            else:
                _generic(root, part, text_fn, value_map)
            if part == "xl/workbook.xml":
                _clean_workbook(root)
            elif part.startswith("docProps/"):
                for el in root.iter():
                    if local(el) in _BLANK_META:
                        el.text = ""
            elif part == "_rels/.rels":
                for rel in list(root):
                    if "thumbnail" in rel.get("Type", ""):
                        root.remove(rel)
            elif part.startswith("xl/persons/"):
                for el in root.iter():
                    if local(el) == "person":
                        el.set("displayName", "Autor")
                        el.set("userId", "Autor")
            elif re.match(r"xl/comments", part):
                for el in root.iter():
                    if local(el) == "author":
                        el.text = "Autor"
            zout.writestr(info, _dump(root), zipfile.ZIP_DEFLATED)
    return out.getvalue(), list(dict.fromkeys(notes))


def all_texts(data: bytes):
    """Alle Texte der Datei als (Fundstelle, Text) – für die Endkontrolle."""
    with zipfile.ZipFile(io.BytesIO(data)) as zf:
        names = {part: name for name, part in sheet_parts(zf).items()}
        shared = []
        if "xl/sharedStrings.xml" in zf.namelist():
            shared = [_joined(si) for si in _parse(zf.read("xl/sharedStrings.xml"))]
        for part in zf.namelist():
            if not part.endswith((".xml", ".rels", ".vml")) or part.startswith(_SKIP):
                continue
            try:
                root = _parse(zf.read(part))
            except etree.XMLSyntaxError:
                continue
            where = f"Blatt „{names[part]}“" if part in names else _describe(part)
            if part == "xl/sharedStrings.xml":
                if any(shared):             # auch unbenutzte Einträge müssen sauber sein
                    yield from (("Textspeicher der Datei", text) for text in shared)
                continue
            if part in names:
                for cell in root.iter("{*}c"):
                    ref = f"{where}, Zelle {cell.get('r')}"
                    if cell.get("t") == "s":
                        v = cell.findtext("{*}v")
                        yield ref, shared[int(v)] if v else ""
                    elif cell.get("t") == "inlineStr":
                        yield ref, _joined(cell)
                    elif cell.get("t") == "str":
                        yield ref, cell.findtext("{*}v") or ""
                    if formula := cell.findtext("{*}f"):
                        yield ref, formula
            for el in _outside_cells(root, part in names):
                tag = local(el)
                if not tag:
                    continue
                if tag in _HF_TAGS:
                    yield f"{where}, Kopf-/Fußzeile", _HF_CODE.sub(" ", el.text or "")
                elif tag in ("p", "text"):
                    yield where, _joined(el)
                elif el.text and el.text.strip():
                    yield where, el.text
                for val in el.attrib.values():
                    yield where, val


def _describe(part: str) -> str:
    for prefix, label in (("xl/comments", "Kommentar"), ("xl/threadedComments", "Kommentar"),
                          ("xl/charts", "Diagramm"), ("xl/pivot", "Pivot-Tabelle"),
                          ("xl/tables", "Tabellenbereich"), ("docProps", "Dateieigenschaften"),
                          ("xl/drawings", "Zeichnung/Textfeld"), ("xl/workbook", "Arbeitsmappe"),
                          ("xl/externalLinks", "Verknüpfung zu anderer Datei")):
        if part.startswith(prefix):
            return label
    return part
