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
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Callable

from lxml import etree

from openpyxl.utils.cell import get_column_letter, range_boundaries
from openpyxl.utils.escape import escape, unescape

from .ooxml import is_text_part, local, parse, rewrite_package, scrub_attributes, scrub_links, technical
from .xlsx_names import Formulas, rename_columns, rename_plain, rename_sheets

_REL_ID = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id"
_REL_ID_STRICT = "{http://purl.oclc.org/ooxml/officeDocument/relationships}id"
_FORMULA_TAGS = {"f", "formula", "formula1", "formula2", "definedName", "calculatedColumnFormula", "totalsRowFormula"}
_CHARTS = ("xl/charts/", "xl/chartEx/")
_PIVOT_TEXTS = {"cacheField", "pivotField", "item", "s"}         # hier stehen Inhalte, überall sonst Nummern und Einstellungen
_LIST_LIMIT = 255                           # so lang darf eine fest eingetragene Auswahlliste sein

# Steuerzeichen in Kopf-/Fußzeilen, z. B. &L, &"Arial,Fett", &12
_HF_CODE = re.compile(r'(&(?:"[^"]*"|\d+|K[0-9A-Fa-f]{6}|.))')
_HF_TAGS = {f"{a}{b}" for a in ("odd", "even", "first") for b in ("Header", "Footer")}

_CONTROL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\ufffe\uffff]")          # in XML verboten, Excel schreibt dafür _x0007_
CellEdits = dict[str, dict[str, str]]       # Blattname -> {"A5": neuer Text}


def sheet_parts(zf: zipfile.ZipFile) -> dict[str, str]:
    """Blattname -> Pfad des XML-Teils."""
    rels = parse(zf.read("xl/_rels/workbook.xml.rels"))
    targets = {r.get("Id"): r.get("Target") for r in rels}
    out = {}
    for el in parse(zf.read("xl/workbook.xml")).iter():
        if local(el) == "sheet":
            target = targets.get(el.get(_REL_ID) or el.get(_REL_ID_STRICT))
            if target:
                out[el.get("name")] = target.lstrip("/") if target.startswith("/") \
                    else posixpath.normpath("xl/" + target)
    return out


@dataclass
class _Names:
    """Alle Namen der Mappe, vorab bestimmt: alter -> neuer Name."""
    sheets: dict[str, str]
    plain: dict[str, str]                   # Bereiche und Tabellen
    columns: dict[str, list[str]]           # XML-Teil einer Tabelle -> neue Spaltentitel
    formula: Formulas


def _tables_of(zf: zipfile.ZipFile, sheet: str) -> list[str]:
    folder, name = posixpath.split(sheet)
    rels = f"{folder}/_rels/{name}.rels"
    if rels not in zf.namelist():
        return []
    found = [r.get("Target") for r in parse(zf.read(rels)) if (r.get("Type") or "").endswith("/table") and r.get("Target")]
    paths = [t.lstrip("/") if t.startswith("/") else posixpath.normpath(f"{folder}/{t}") for t in found]
    return [p for p in paths if p in zf.namelist()]


def _titles(table) -> list[str]:
    return [c.get("name", "") for c in table.iter("{*}tableColumn")]


def _plan(zf: zipfile.ZipFile, sheets: dict[str, str], edits: CellEdits, text_fn) -> _Names:
    """Neue Namen festlegen. Ergänzt `edits` um Titelzellen: Sie müssen genau wie die Spalten ihrer Tabelle heißen."""
    plain, columns, by_table = [], {}, {}
    for el in parse(zf.read("xl/workbook.xml")).iter("{*}definedName"):
        plain.append(el.get("name", ""))
    for sheet, part in sheets.items():
        for path in _tables_of(zf, part):
            table = parse(zf.read(path))
            plain += [n for n in (table.get("displayName"), table.get("name")) if n]
            old = _titles(table)
            left, top, _, _ = range_boundaries(table.get("ref"))
            cells = [f"{get_column_letter(left + i)}{top}" for i in range(len(old))] if table.get("headerRowCount", "1") != "0" else []
            mine = edits.setdefault(sheet, {})
            new = rename_columns(old, [escape(mine[c]).replace("\n", "_x000a_") if c in mine else text_fn(o)
                                       for o, c in zip(old, cells or [""] * len(old))])
            for cell, before, after in zip(cells, old, new):
                if before != after:
                    mine[cell] = unescape(after)
            columns[path] = new
            by_table[table.get("displayName", "")] = {o: n for o, n in zip(old, new) if o != n}
    renamed, short = rename_sheets(list(sheets), text_fn), rename_plain(list(dict.fromkeys(plain)), text_fn)
    return _Names(renamed, short, columns, Formulas(text_fn, renamed, short, by_table))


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
    t.text = _CONTROL.sub(lambda m: f"_x{ord(m[0]):04X}_", text)
    if text != text.strip():
        t.set("{http://www.w3.org/XML/1998/namespace}space", "preserve")


def _number_cells(root) -> None:
    """Manche Programme lassen die Zelladresse weg, dann zählt die Reihenfolge."""
    row = 0
    for line in root.iter("{*}row"):
        row, col = int(line.get("r") or row + 1), 0
        for cell in line:
            if local(cell) == "c":
                col = range_boundaries(cell.get("r"))[0] if cell.get("r") else col + 1
                cell.set("r", f"{get_column_letter(col)}{row}")


def _edit_sheet(root, edits: dict[str, str], text_fn, formula_fn) -> set[int]:
    """Setzt neue Zelltexte. Liefert die noch benutzten Shared-String-Nummern."""
    used: set[int] = set()
    first = next(root.iter("{*}c"), None)
    if first is not None and first.get("r") is None:
        _number_cells(root)
    for cell in root.iter("{*}c"):
        ns = etree.QName(cell).namespace
        q = lambda tag: f"{{{ns}}}{tag}"
        new = edits.get(cell.get("r", ""))
        formula, value, inline = cell.find(q("f")), cell.find(q("v")), cell.find(q("is"))
        if formula is not None and formula.text:
            formula.text = formula_fn(formula.text)
        if new is not None:
            if formula is not None:         # Formel behalten, nur gespeichertes Ergebnis ersetzen
                cell.set("t", "str")
                if value is None:
                    value = etree.SubElement(cell, q("v"))
                value.text = _CONTROL.sub(" ", new)
                continue
            for child in (value, inline):
                if child is not None:
                    cell.remove(child)
            cell.set("t", "inlineStr")
            cell.attrib.pop("vm", None)         # gehört zum alten Wert (Bild oder Datentyp in der Zelle)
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


def _list(formula: str, text_fn, exact: dict[str, str]) -> str:
    """Fest eingetragene Auswahlliste: "Max Müller,Anna Schmidt". Zu lange Listen hält Excel für einen Schaden."""
    new = ",".join(not entry.strip().isdigit() and exact.get(entry) or text_fn(entry) for entry in formula[1:-1].split(","))
    if new != formula[1:-1] and len(new) > _LIST_LIMIT:
        new = new[:_LIST_LIMIT + 1].rpartition(",")[0]
    return f'"{new}"'


def _generic(root, part: str, text_fn, value_map: dict[str, str], names: _Names) -> None:
    """Alle übrigen Texte und Attribute eines XML-Teils bereinigen."""
    pivot, chart = part.startswith("xl/pivot"), part.startswith(_CHARTS)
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
            changed = text_fn(old)
            if changed != old:
                texts = [t for t in el.iter() if local(t) == "t"]
                texts[0].text = changed
                for t in texts[1:]:
                    t.text = ""
        if el.text and el.text.strip():
            if tag in _FORMULA_TAGS:
                inside = tag == "formula1" and el.text or tag == "f" and local(el.getparent()) == "formula1" and el.text or ""
                plain_list = re.fullmatch(r'"[^"]*"', inside) is not None
                el.text = _list(el.text, text_fn, value_map) if plain_list else names.formula(el.text)
            elif chart and tag in ("v", "pt"):          # gespeicherte Werte; Zahlen müssen Zahlen bleiben
                number = any(local(a) in ("numCache", "numLit", "numDim") for a in el.iterancestors())
                new = value_map.get(el.text)
                el.text = "0" if number and new else el.text if number else new or text_fn(el.text)
            elif part == "docProps/app.xml":
                el.text = names.sheets.get(el.text) or text_fn(el.text)
            elif tag in ("t", "lpstr", "lpwstr") or not technical(el, "", el.text):
                el.text = text_fn(el.text)
        own: dict[str, str] = {}                        # Namen, die an mehreren Stellen gleich lauten müssen
        if tag == "sheet" and part == "xl/workbook.xml":
            own["name"] = names.sheets.get(el.get("name"), "")
        elif tag == "definedName" and part == "xl/workbook.xml":
            own["name"] = names.plain.get(el.get("name"), "")
        elif tag == "table" and part.startswith("xl/tables/"):
            own = {k: names.plain.get(el.get(k), "") for k in ("name", "displayName")}
        elif tag == "worksheetSource":
            own = {"sheet": names.formula.sheet(el.get("sheet", "")), "name": names.plain.get(el.get("name"), "")}
        elif tag == "hyperlink" and el.get("location"):
            own["location"] = names.formula.place(el.get("location"))
        for key, new in own.items():
            if new and el.get(key) not in (None, new):
                el.set(key, new)
        use = value_map if tag in ("filter", "customFilter") or pivot and tag in _PIVOT_TEXTS else {}
        if tag not in ("d", "n", "x") or not pivot:     # Werte: siehe _clean_pivot, x ist eine Nummer
            scrub_attributes(el, text_fn, use, frozenset(own))
    if part in names.columns:
        for el, new in zip(root.iter("{*}tableColumn"), names.columns[part]):
            el.set("name", new)
    if pivot:
        _clean_pivot(root, value_map)


def _clean_pivot(root, value_map: dict[str, str]) -> None:
    """Zahlen und Daten im Pivot-Speicher behalten ihre Art: Ersetzte bekommen einen neutralen Wert, gleiche Texte eine Nummer."""
    fresh = False
    for el in root.iter("{*}n", "{*}d"):
        old, day = el.get("v") or "", local(el) == "d"
        if not value_map.get(old[:10] if day else old):
            continue
        fresh, shared = True, el.getparent()
        number = shared.index(el) if local(shared) == "sharedItems" else 0          # dort muss jeder Wert einmalig sein
        el.set("v", (date(1900, 1, 1) + timedelta(days=number)).isoformat() + "T00:00:00" if day else str(number))
        if local(shared) == "sharedItems":
            for key in ("minValue", "maxValue", "minDate", "maxDate"):
                shared.attrib.pop(key, None)
    for group in [root.iter("{*}cacheField")] + [iter(g) for g in root.iter("{*}sharedItems")]:
        taken: set[str] = set()
        for el in group:
            key = "name" if local(el) == "cacheField" else "v"
            if local(el) in ("cacheField", "s") and (old := el.get(key)) is not None:
                new, n = old, 1
                while new.casefold() in taken:
                    n += 1
                    new = f"{old} ({n})"
                taken.add(new.casefold())
                if new != old:
                    el.set(key, new)
    if fresh and local(root) == "pivotCacheDefinition":
        root.set("refreshOnLoad", "1")      # Excel liest die Werte neu aus dem Blatt


def _clean_workbook(root) -> None:
    for el in list(root.iter()):
        tag = local(el)
        if tag == "absPath":                # Speicherort auf dem Computer
            el.set("url", "")
        elif tag == "fileSharing":
            el.attrib.pop("userName", None)
    # Excel soll alle Formeln beim Öffnen neu berechnen
    ns = etree.QName(root).namespace
    calc = root.find(f"{{{ns}}}calcPr")
    if calc is not None:
        calc.set("fullCalcOnLoad", "1")


def rewrite(src: bytes, edits: CellEdits, text_fn: Callable[[str], str],
            value_map: dict[str, str] | None = None, strip: bool = False) -> tuple[bytes, list[str]]:
    """Liefert (neue Datei, Hinweise auf nicht prüfbare Inhalte)."""
    value_map = value_map or {}
    with zipfile.ZipFile(io.BytesIO(src)) as zf:
        by_name = sheet_parts(zf)
        sheets = {part: name for name, part in by_name.items()}
        edits = {name: dict(cells) for name, cells in edits.items()}
        names = _plan(zf, by_name, edits, text_fn)
        # Erst alle Blätter, denn sie bestimmen, welche gemeinsamen Texte noch gebraucht werden.
        roots, used = {}, set()
        for part, name in sheets.items():
            roots[part] = parse(zf.read(part))
            used |= _edit_sheet(roots[part], edits.get(name, {}), text_fn, names.formula)

    def handle(part: str, root):
        # Bearbeitete Wurzel weitergeben statt Zeilen umzuhängen: das dauert bei großen Blättern Minuten.
        root = roots.get(part, root)
        if part.endswith(".rels"):
            scrub_links(root, text_fn)
            return root
        if part == "xl/sharedStrings.xml":
            for i, si in enumerate(e for e in root if local(e) == "si"):
                if i not in used:           # nicht mehr benutzt: enthält noch echte Namen
                    _set_plain(si, "")
                elif (new := text_fn(old := _joined(si))) != old:
                    _set_plain(si, new)
            return None
        _generic(root, part, text_fn, value_map, names)
        if part == "xl/workbook.xml":
            _clean_workbook(root)
        elif part.startswith("xl/persons/"):
            for el in root.iter():
                if local(el) == "person":
                    el.set("displayName", "Autor")
                    el.set("userId", "Autor")
        elif part.startswith("xl/comments"):
            for el in root.iter():
                if local(el) == "author":
                    el.text = "Autor"
        return root

    return rewrite_package(src, handle, strip)


def all_texts(data: bytes):
    """Alle Texte der Datei als (Fundstelle, Text) – für die Endkontrolle."""
    with zipfile.ZipFile(io.BytesIO(data)) as zf:
        names = {part: name for name, part in sheet_parts(zf).items()}
        shared = []
        if "xl/sharedStrings.xml" in zf.namelist():
            shared = [_joined(si) for si in parse(zf.read("xl/sharedStrings.xml"))]
        for part in zf.namelist():
            if not is_text_part(part):
                continue
            try:
                root = parse(zf.read(part))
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
                for name, val in el.attrib.items():
                    if not technical(el, name, val):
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
