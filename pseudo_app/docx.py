"""Word-Dateien (.docx) lesen und mit ersetzten Texten neu schreiben.

Word verteilt einen Namen oft auf mehrere Abschnitte ("Max " + "Müller"). Deshalb
wird immer der ganze Absatz betrachtet und die Ersetzung danach zurückverteilt.
"""
from __future__ import annotations

import io
import re
import zipfile
from dataclasses import dataclass
from typing import Callable

from lxml import etree

from .names import apply_spans, is_placeholder
from .ooxml import is_text_part, local, parse, rewrite_package, scrub_attributes
from .project import FIRST, FULL, LAST
from .tables import classify_header, normalize_header

_TEXT_PARTS = re.compile(r"word/(?:document|header\d*|footer\d*|footnotes|endnotes|comments|glossary/document)\.xml")
_BREAKS = {"tab": "\t", "br": "\n", "cr": "\n", "noBreakHyphen": "-", "ptab": "\t"}

Span = tuple[int, int, str]


@dataclass
class Block:
    """Ein Absatz (oder gelöschter Text im Änderungsverlauf)."""
    part: str
    index: int
    text: str
    kind: str | None = None     # full/first/last: steht laut Tabellenkopf ein Name darin
    raw: str | None = None      # zusammengesetzter Name bei getrennten Spalten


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
    """Absätze in Namensspalten oder hinter Beschriftungen wie "Name:"."""
    out = {}
    for table in root.iter("{*}tbl"):
        grid = [[c for c in r if local(c) == "tc"] for r in table if local(r) == "tr"]
        texts = [[_cell_text(c) for c in r] for r in grid]
        if not grid:
            continue
        name_kinds = (FULL, FIRST, LAST)

        def mark(cells: dict[str, tuple]) -> None:
            """cells: Art -> (Zelle, Text) einer Person"""
            pair = FIRST in cells and LAST in cells and FULL not in cells
            raw = f"{cells[LAST][1]}, {cells[FIRST][1]}" if pair else None
            for kind, (cell, _) in cells.items():
                for p in cell.iter("{*}p"):
                    out[p] = (kind, raw)

        def kinds_of(labels: list[str]) -> list[str | None]:
            kinds = [classify_header(t) for t in labels]
            if FIRST in kinds and LAST not in kinds:
                kinds = [LAST if normalize_header(t) == "name" else k for t, k in zip(labels, kinds)]
            return kinds

        left = [r[0] if r else "" for r in texts]
        if sum(classify_header(t) is not None for t in left) >= 2:      # Formular: links Beschriftung
            found = {}
            for cells, words, kind in zip(grid, texts, kinds_of(left)):
                if kind in name_kinds and len(cells) > 1 and not is_placeholder(words[1]):
                    if kind in found:
                        mark(found)
                        found = {}
                    found[kind] = (cells[1], words[1])
            mark(found)
            continue
        kinds = kinds_of(texts[0])                                      # Liste: oben Kopfzeile
        for cells, words in zip(grid[1:], texts[1:]):
            mark({k: (c, w) for k, c, w in zip(kinds, cells, words)
                  if k in name_kinds and not is_placeholder(w)})
    return out


def read(data: bytes) -> list[Block]:
    blocks = []
    with zipfile.ZipFile(io.BytesIO(data)) as zf:
        if "word/document.xml" not in zf.namelist():
            raise ValueError("kein Word-Dokument")
        for part in zf.namelist():
            if _TEXT_PARTS.fullmatch(part):
                root = parse(zf.read(part))
                kinds = _table_kinds(root)
                for i, (p, nodes) in enumerate(_units(root)):
                    text = "".join(t for _, t in nodes)
                    if text.strip():
                        blocks.append(Block(part, i, text, *kinds.get(p, (None, None))))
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
            text_fn: Callable[[str], str]) -> tuple[bytes, list[str]]:
    def handle(part: str, root) -> None:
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

    return rewrite_package(src, handle)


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
