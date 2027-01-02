"""Word-Dateien (.docx) lesen und mit ersetzten Texten neu schreiben.

Word verteilt einen Namen oft auf mehrere Abschnitte ("Max " + "Müller"). Deshalb
wird immer der ganze Absatz betrachtet und die Ersetzung danach zurückverteilt.
"""
from __future__ import annotations

import io
import re
import zipfile
from typing import Callable

from lxml import etree

from .blocks import Block, Span
from .names import apply_spans
from .ooxml import is_text_part, local, parse, rewrite_package, scrub_attributes, scrub_links
from .tables import name_cells

_TEXT_PARTS = re.compile(r"word/(?:document|header\d*|footer\d*|footnotes|endnotes|comments|glossary/document)\.xml")
_BREAKS = {"tab": "\t", "br": "\n", "cr": "\n", "noBreakHyphen": "-", "ptab": "\t"}


def _walk(p):
    """Inhalt eines Absatzes ohne darin verschachtelte Absätze (Textfelder)."""
    for child in p:
        if local(child) == "p":
            continue
        yield child
        yield from _walk(child)


def _units(root):
    """Alle Absätze als Liste (Element oder None, Text), in fester Reihenfolge."""
    for p in root.iter("{*}p"):
        if "wordprocessingml" not in p.tag:
            continue
        main, deleted = [], []
        for el in _walk(p):
            tag = local(el)
            if tag == "t":
                main.append((el, el.text or ""))
            elif tag == "delText":
                deleted.append((el, el.text or ""))
            elif tag in _BREAKS and local(el.getparent()) == "r":
                main.append((None, _BREAKS[tag]))
        yield p, main
        if deleted:
            yield p, deleted


def _cell_text(cell) -> str:
    return " ".join("".join(t.text or "" for t in p.iter("{*}t")) for p in cell.iter("{*}p")).strip()


def _table_kinds(root) -> dict:
    """Absätze in Namensspalten oder hinter Beschriftungen wie "Name:" -> (Art, Name)."""
    out = {}
    for table in root.iter("{*}tbl"):
        grid = [[c for c in r if local(c) == "tc"] for r in table if local(r) == "tr"]
        found = name_cells([[_cell_text(c) for c in r] for r in grid])
        for (r, c), value in found.items():
            for p in grid[r][c].iter("{*}p"):
                out[p] = value
    return out


def _table_titles(root) -> dict:
    """Absätze in Tabellen -> (Text der Zelle links daneben, Titel der Spalte, Zahl der Spalten)."""
    out = {}
    for table in root.iter("{*}tbl"):
        grid = [[c for c in r if local(c) == "tc"] for r in table if local(r) == "tr"]
        texts = [[_cell_text(c) for c in r] for r in grid]
        for r, cells in enumerate(grid):
            for c, cell in enumerate(cells):
                for p in cell.iter("{*}p"):
                    out[p] = (texts[r][c - 1] if c else "", texts[0][c] if r and c < len(texts[0]) else "", len(cells))
    return out


def read(data: bytes) -> list[Block]:
    blocks = []
    with zipfile.ZipFile(io.BytesIO(data)) as zf:
        if "word/document.xml" not in zf.namelist():
            raise ValueError("kein Word-Dokument")
        for part in zf.namelist():
            if _TEXT_PARTS.fullmatch(part):
                root = parse(zf.read(part))
                kinds, titles = _table_kinds(root), _table_titles(root)
                for i, (p, nodes) in enumerate(_units(root)):
                    text = "".join(t for _, t in nodes)
                    if text.strip():
                        blocks.append(Block(part, i, text, *kinds.get(p, (None, None)), cells=[(0, len(text), *titles[p])] if p in titles else []))
    return blocks


def _apply(nodes: list, spans: list[Span]) -> None:
    """Neuen Text in den Abschnitt schreiben, in dem der Name beginnt (behält dessen Format)."""
    pos, places = 0, []
    for el, text in nodes:
        places.append((pos, pos + len(text), el, text))
        pos += len(text)
    for start, end, el, text in places:
        if el is None:
            continue
        local_spans = []
        for s, e, new in spans:
            if s < end and start < e:
                first = next((x for x in places if x[2] is not None and x[1] > s), None)
                local_spans.append((max(s, start) - start, min(e, end) - start,
                                    new if first and first[2] is el else ""))
        if local_spans:
            el.text = apply_spans(text, local_spans)
            if el.text != el.text.strip():
                el.set("{http://www.w3.org/XML/1998/namespace}space", "preserve")


def rewrite(src: bytes, spans: dict[tuple[str, int], list[Span]],
            text_fn: Callable[[str], str], strip: bool = False) -> tuple[bytes, list[str]]:
    def handle(part: str, root) -> None:
        if part.endswith(".rels"):
            scrub_links(root, text_fn)
            return
        if _TEXT_PARTS.fullmatch(part):
            for i, (_, nodes) in enumerate(_units(root)):
                if found := spans.get((part, i)):
                    _apply(nodes, found)
        for el in root.iter():
            tag = local(el)
            if not tag:
                continue
            if tag not in ("t", "delText") and el.text and el.text.strip():
                el.text = text_fn(el.text)          # Feldfunktionen, Eigenschaften, …
            elif tag == "t" and not _TEXT_PARTS.fullmatch(part) and el.text:
                el.text = text_fn(el.text)          # Diagramme, SmartArt
            scrub_attributes(el, text_fn)
            for name in el.attrib:
                short = etree.QName(name).localname
                if short == "author" or short == "userId" and part == "word/people.xml":
                    el.set(name, "Autor")
                elif short == "initials":
                    el.set(name, "A")

    return rewrite_package(src, handle, strip)


_PLACES = (("word/header", "Kopfzeile"), ("word/footer", "Fußzeile"), ("word/footnotes", "Fußnote"),
           ("word/endnotes", "Endnote"), ("word/comments", "Kommentar"), ("docProps", "Dateieigenschaften"),
           ("word/charts", "Diagramm"), ("word/diagrams", "SmartArt"))


def all_texts(data: bytes):
    """Alle Texte als (Fundstelle, Text) – für die Endkontrolle."""
    for block in read(data):
        short = re.sub(r"\s+", " ", block.text).strip()
        short = short if len(short) <= 60 else short[:57] + "…"
        place = next((label for prefix, label in _PLACES if block.part.startswith(prefix)), "Text")
        yield f"{place} „{short}“", block.text
    with zipfile.ZipFile(io.BytesIO(data)) as zf:
        for part in zf.namelist():
            if not is_text_part(part):
                continue
            where = next((label for prefix, label in _PLACES if part.startswith(prefix)), "Dokument")
            for el in parse(zf.read(part)).iter():
                tag = local(el)
                if not tag:
                    continue
                if el.text and el.text.strip() and not (
                        tag in ("t", "delText") and _TEXT_PARTS.fullmatch(part)):
                    yield where, el.text
                for val in el.attrib.values():
                    if len(val) > 4:
                        yield where, val
