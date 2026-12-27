"""PDF: Text (auch aus Scans) mit genauer Lage lesen und Namen schwärzen.

Geschwärzt wird wirklich: Text und Bildpunkte unter dem Balken werden aus der Datei
entfernt, nicht nur überdeckt. Auf dem Balken steht das Pseudonym.
"""
from __future__ import annotations

import itertools
import re
from collections import defaultdict
from pathlib import Path

import numpy as np
import pymupdf

from . import address, metadata
from .lexicon import SURNAMES
from .blocks import Block, Span
from .tables import classify_header, name_cells

OCR_DATA = Path(__file__).parent / "daten"
OCR_DPI = 200
BAD_TEXT = 0.35         # darunter gilt Text als Zeichensalat
POOR_SCAN = 0.6         # darunter wird gewarnt

pymupdf.TOOLS.mupdf_display_errors(False)
pymupdf.TOOLS.mupdf_display_warnings(False)


class Protected(Exception):
    """PDF mit Passwort."""


# ---- Lesen ---------------------------------------------------------------
class _Line:
    """Zusammenhängendes Textstück einer Zeile mit einem Rechteck je Zeichen."""
    _numbers = itertools.count()

    def __init__(self, chars: list[tuple[str, pymupdf.Rect]], angle: int = 0):
        self.id, self.angle = next(self._numbers), angle    # Leserichtung in Grad
        while chars and chars[-1][0].isspace():
            chars.pop()
        while chars and chars[0][0].isspace():
            chars.pop(0)
        self.chars = chars
        self.text = "".join(c for c, _ in chars)
        self.rect = pymupdf.Rect()
        for _, r in chars:
            self.rect |= r

    def same_row(self, other: "_Line") -> bool:
        overlap = min(self.rect.y1, other.rect.y1) - max(self.rect.y0, other.rect.y0)
        return overlap > 0.5 * min(self.rect.height, other.rect.height)


def _pieces(chars: list[tuple[str, pymupdf.Rect]]) -> list[_Line]:
    """Zeile an großen Lücken teilen (Tabellenspalten)."""
    out, run, last = [], [], None
    for c, r in chars:
        if not c.isspace():
            if last is not None and r.x0 - last.x1 > 1.6 * max(r.height, last.height):
                out.append(run)
                run = []
            last = r
        run.append((c, r))
    return [line for line in map(_Line, out + [run]) if line.text]


def _text_blocks(page) -> list[list[_Line]]:
    flags = pymupdf.TEXT_PRESERVE_WHITESPACE
    out = []
    for block in page.get_text("rawdict", flags=flags)["blocks"]:
        lines = []
        for line in block.get("lines", []):
            chars = [(c["c"], pymupdf.Rect(c["bbox"])) for s in line["spans"] for c in s["chars"]]
            x, y = line["dir"]
            if x > 0.9:
                lines += _pieces(chars)
            elif "".join(c for c, _ in chars).strip():      # gedrehter Text: nicht nach Spalten teilen
                lines.append(_Line(chars, 180 if x < -0.7 else 90 if y < 0 else 270))
        if lines:
            out.append(lines)
    return out


def _rows(lines: list[_Line]) -> list[list[_Line]]:
    """Textstücke nach ihrer Höhe auf der Seite zu Zeilen ordnen."""
    rows: list[list[_Line]] = []
    for line in sorted(lines, key=lambda l: (l.rect.y0 + l.rect.y1) / 2):
        if rows and rows[-1][0].same_row(line):
            rows[-1].append(line)
        else:
            rows.append([line])
    for r in rows:
        r.sort(key=lambda l: l.rect.x0)
    return rows


def _titles(lines: list[_Line]) -> dict[int, tuple[str, str, int]]:
    """Zellen von Tabellen: Zeilennummer -> (Text links daneben, Spaltentitel aus der obersten Zeile, Zahl der Spalten)."""
    out: dict[int, tuple[str, str, int]] = {}
    head, before = None, None
    for row in _rows(lines):
        if len(row) < 2 or before and row[0].rect.y0 - before[0].rect.y1 > 3 * row[0].rect.height:
            head = None
        if len(row) > 1:
            for c, line in enumerate(row):
                top = next((h.text for h in head if abs(h.rect.x0 - line.rect.x0) < 1.5 * line.rect.height), "") if head else ""
                out[line.id] = (row[c - 1].text if c else "", top, len(row))
            head = head or row
        before = row
    return out


def _table_lines(lines: list[_Line]) -> dict[int, tuple[str, str | None]]:
    """Tabellen anhand der Lage erkennen: Zeilennummer -> (Art, ganzer Name)."""
    rows = _rows(lines)
    label = lambda l: classify_header(l.text) if len(l.text) <= 40 else None
    out: dict[int, tuple[str, str | None]] = {}

    def near(a: list[_Line], b: list[_Line]) -> bool:
        return b[0].rect.y0 - a[0].rect.y1 < 3.5 * a[0].rect.height

    def store(grid: list[list[_Line | None]]) -> None:
        for (r, c), value in name_cells([[l.text if l else "" for l in row] for row in grid]).items():
            if grid[r][c]:
                out[grid[r][c].id] = value

    i = 0
    while i < len(rows):
        kinds = [label(l) for l in rows[i]]
        names = any(k in ("full", "first", "last", "birth") for k in kinds)
        end = i + 1
        if names and sum(k is not None for k in kinds) >= 2:            # Kopfzeile einer Liste
            starts = [l.rect.x0 - l.rect.height * 0.6 for l in rows[i]]
            grid: list[list[_Line | None]] = [list(rows[i])]
            while end < len(rows) and near(rows[end - 1], rows[end]) and label(rows[end][0]) is None:
                cells: list[_Line | None] = [None] * len(starts)
                for line in rows[end]:
                    column = max((c for c, x in enumerate(starts) if line.rect.x0 >= x), default=None)
                    if column is not None and cells[column] is None:
                        cells[column] = line
                if len(rows[end]) < 2 and len(starts) > 2:
                    break                                               # Tabelle zu Ende
                grid.append(cells)
                end += 1
            store(grid)
        elif len(rows[i]) >= 2 and kinds[0] is not None:                # Formular
            while end < len(rows) and len(rows[end]) >= 2 and label(rows[end][0]) is not None \
                    and near(rows[end - 1], rows[end]):
                end += 1
            if end - i >= 2:
                store([r[:2] for r in rows[i:end]])
        i = end
    return out


_HYPHEN = re.compile(r"[^\W\d_][-\u00ad\u2010\u2011¬]$")        # Trennstrich am Zeilenende, auch weicher und geschützter
_PAUSE = re.compile(r"(?:und|oder|bzw|sowie|bis)\b")               # "Kranken- und Pflegeversicherung"


def _paragraphs(blocks: list[list[_Line]], special: dict) -> list[list[_Line]]:
    """Manche PDFs machen aus jeder Zeile einen eigenen Block: Absätze und getrennte Wörter wieder zusammenführen."""
    out: list[list[_Line]] = []
    right = max((l.rect.x1 for b in blocks for l in b if not l.angle), default=0)

    def goes_on(last: _Line, first: _Line) -> bool:
        """Nächste Zeile desselben Absatzes: gleicher Rand und gleiche Schriftgröße, und das nächste Wort passte nicht mehr in die Zeile."""
        word = re.match(r"\S+", first.text).group()
        room = right - last.rect.x1
        return not last.angle and not first.angle and abs(last.rect.x0 - first.rect.x0) < 2 and abs(last.rect.height - first.rect.height) < 0.15 * last.rect.height \
            and 0.7 < (first.rect.y0 - last.rect.y0) / last.rect.height < 1.9 and last.rect.width > 0.5 * (right - last.rect.x0) \
            and room < first.chars[len(word) - 1][1].x1 - first.rect.x0 + 0.3 * first.rect.height
    for lines in blocks:
        last, first = out[-1][-1] if out else None, lines[0]
        if last and last.id not in special and first.id not in special and len(lines) == 1 and goes_on(last, first):
            out[-1] = out[-1] + lines
        elif last and _HYPHEN.search(last.text) and first.text[0].islower() and not _PAUSE.match(first.text) and last.angle == first.angle \
                and last.id not in special and first.id not in special and not last.same_row(first) \
                and (last.angle or 0 <= first.rect.y0 - last.rect.y0 < 3.5 * last.rect.height or first.rect.y0 < last.rect.y0):     # nächste Zeile oder nächste Textspalte
            out[-1] = out[-1] + lines
        else:
            out.append(lines)
    return out


def _join(lines: list[_Line], page_width: float) -> tuple[str, list]:
    """Zeilen zu Fließtext verbinden. Umbrüche mitten im Satz werden zu Leerzeichen."""
    right = max(l.rect.x1 for l in lines)
    wide = right - min(l.rect.x0 for l in lines) > 0.3 * page_width
    text, boxes = "", []
    for n, line in enumerate(lines):
        if n:
            before = lines[n - 1]
            word = re.match(r"\S+", line.text).group()
            word_width = line.chars[len(word) - 1][1].x1 - line.rect.x0
            wrapped = wide and right - before.rect.x1 < word_width + 0.3 * line.rect.height
            if before.same_row(line):
                gap = "\t"
            elif _HYPHEN.search(text) and line.text[0].islower() and not _PAUSE.match(line.text):
                gap, text, boxes = "", text[:-1], boxes[:-1]        # "Hoff-" + "mann"
            elif wrapped and _HYPHEN.search(text):
                gap = ""                                            # "Müller-" + "Schmidt"
            else:
                gap = " " if wrapped else "\n"
            text += gap
            boxes += [None] * len(gap)
        text += line.text
        boxes += [(r, line.id, line.angle) for _, r in line.chars]
    return text, boxes


def _denoised(pix) -> tuple:
    """Rauschen entfernen: jeder Punkt wird zum Median seiner Nachbarn. Liefert (Bild, Grauwerte)."""
    a = np.frombuffer(pix.samples, np.uint8).reshape(pix.height, pix.stride)[:, :pix.width * 3]
    grey = a.reshape(pix.height, pix.width, 3).min(axis=2)      # farbige Schrift bleibt dunkel
    p = np.pad(grey, 1, mode="edge")
    around = np.stack([p[y:y + pix.height, x:x + pix.width] for y in range(3) for x in range(3)])
    clean = np.median(around, axis=0).astype(np.uint8)
    # Die Erkennung liefert nur bei RGB-Bildern Ergebnisse, bei Graustufen stillschweigend nichts.
    out = pymupdf.Pixmap(pymupdf.csRGB, pix.width, pix.height, np.repeat(clean[..., None], 3, 2).tobytes(), False)
    out.set_dpi(OCR_DPI, OCR_DPI)
    return out, clean


def _fit_to_ink(line: _Line, grey) -> None:
    """Kästen jedes Wortes an die wirklich gedruckten Buchstaben anpassen.

    Die Texterkennung liefert die Höhe nur ungefähr; ohne Anpassung schauen Buchstaben
    unter dem Balken hervor.
    """
    zoom = OCR_DPI / 72
    for word in re.finditer(r"\S+", line.text):
        chars = line.chars[word.start():word.end()]
        box = pymupdf.Rect()
        for _, r in chars:
            box |= r
        height = box.height * zoom
        x0, x1 = max(0, int(box.x0 * zoom)), int(box.x1 * zoom) + 1
        middle = int((box.y0 + box.y1) / 2 * zoom)
        reach = int(height * 1.1) + 2
        start = max(0, middle - reach)
        area = grey[start:middle + reach, x0:x1]
        if area.size == 0:
            continue
        dark = area.min() + 0.55 * (float(np.median(area)) - area.min())
        ink = (area < dark).sum(axis=1) >= 2
        gap = max(2, int(height * 0.16))            # Lücke zwischen Buchstabe und Umlautpunkten
        edges = []
        for step in (-1, 1):
            edge = row = min(middle - start, len(ink) - 1)
            while 0 <= row < len(ink) and abs(row - edge) <= gap:
                if ink[row]:
                    edge = row
                row += step
            edges.append(edge)
        top, bottom = (start + edges[0] - 1.5) / zoom, (start + edges[1] + 2.5) / zoom
        if bottom - top < box.height * 0.3:
            top, bottom = box.y0, box.y1            # nichts Eindeutiges gefunden
        for i in range(word.start(), word.end()):
            c, r = line.chars[i]
            line.chars[i] = (c, pymupdf.Rect(r.x0 - 1, top, r.x1 + 1.2, bottom))


class _Group:
    """Textblöcke einer Quelle (Textebene oder Bild) mit Umrechnung auf die Seite."""

    def __init__(self, blocks: list[list[_Line]], width: float, matrix=None, angle: int = 0,
                 quality: float | None = None):
        self.blocks, self.width, self.quality = blocks, width, quality
        self.matrix, self.angle, self.ocr = matrix, angle, matrix is not None

    @property
    def text(self) -> str:
        return " ".join(l.text for b in self.blocks for l in b)

    def emit(self, part: str, out: list[Block]) -> None:
        """Zeilen zu Absätzen verbinden; Namenszellen von Tabellen bleiben einzeln."""
        straight = [l for b in self.blocks for l in b if not l.angle]
        special, titles = _table_lines(straight), _titles(straight)
        for lines in _paragraphs(self.blocks, special):
            for is_cell, run in itertools.groupby(lines, key=lambda l: l.id in special):
                run = list(run)
                for piece in ([l] for l in run) if is_cell else (run,):
                    text, boxes = _join(piece, self.width)
                    cells = []
                    for line in (l for l in piece if l.id in titles):
                        where = [i for i, b in enumerate(boxes) if b and b[1] == line.id]
                        cells.append((where[0], where[-1] + 1, *titles[line.id]))
                    if self.ocr:
                        boxes = [b and (b[0] * self.matrix, b[1], self.angle) for b in boxes]
                    kind = special[piece[0].id] if is_cell else (None, None)
                    out.append(Block(part, len(out), text, *kind, boxes=boxes, ocr=self.ocr, cells=cells))


_LONG = str.maketrans("āĀēĒīĪōŌūŪãÃõÕũŨ", "äÄeEiIöÖüÜäÄöÖüÜ")


def _umlauts(line: _Line) -> None:
    """Bei schwachen Scans liest die Texterkennung "Kāufer" oder "Mũller": Umlautpunkte wirken wie ein Strich."""
    from .detect import model
    known = lambda w: model().vocab.has_vector(w) or model().vocab.has_vector(w.lower()) or w.lower() in SURNAMES
    for word in re.finditer(r"[^\W\d_]+", line.text):
        old, new = word.group(), word.group().translate(_LONG)
        if new != old and (known(new) or not known(old) and not re.search("[ãõũ]", old, re.I)):     # "João" bleibt
            for i, c in enumerate(new, word.start()):
                line.chars[i] = (c, line.chars[i][1])
    line.text = "".join(c for c, _ in line.chars)


def _ocr(page, clip) -> _Group | None:
    """Text aus dem Seitenbild lesen. Liegt das Blatt quer, wird gedreht gelesen."""
    from .detect import readable
    best: _Group | None = None
    for angle in (0, 90, 270, 180):
        zoom = pymupdf.Matrix(OCR_DPI / 72, OCR_DPI / 72).prerotate(angle)
        pix = page.get_pixmap(matrix=zoom, clip=clip, colorspace=pymupdf.csRGB, alpha=False)
        if pix.width < 20 or pix.height < 20:
            return best
        # Bildpunkte -> Seite: Lage des Ausschnitts berücksichtigen, dann zurückdrehen
        back = pymupdf.Matrix(OCR_DPI / 72, OCR_DPI / 72) * pymupdf.Matrix(1, 0, 0, 1, pix.x, pix.y) * ~zoom
        clean, grey = _denoised(pix)
        data = clean.pdfocr_tobytes(language="Latin", tessdata=str(OCR_DATA))
        with pymupdf.open("pdf", data) as doc:
            lines = _text_blocks(doc[0])
            for line in (l for b in lines for l in b):
                _umlauts(line)
            group = _Group(lines, doc[0].rect.width, back, angle)
        group.quality = readable(group.text)
        if best is None or (group.quality or 0) > (best.quality or 0):
            best, best_grey = group, grey
        if best.quality is None and len(group.text) < 40 or (best.quality or 0) >= POOR_SCAN:
            break
    for lines in best.blocks:
        for line in lines:
            _fit_to_ink(line, best_grey)
    return best


def _pages(numbers: list[int]) -> str:
    return ("Seite " if len(numbers) == 1 else "Seiten ") + ", ".join(map(str, numbers))


def read(data: bytes, status=lambda text: None) -> tuple[bytes, list[Block], list[str]]:
    """Liefert (vereinheitlichtes PDF, Textblöcke, Hinweise).

    Vereinheitlicht heißt: Formularfelder und Anmerkungen sind fester Seiteninhalt,
    Seiten sind nicht mehr gedreht. Die Rechtecke der Blöcke beziehen sich darauf.
    """
    from .detect import readable
    doc = pymupdf.open(stream=data, filetype="pdf")
    if doc.needs_pass:
        raise Protected
    notes, scanned, poor, empty = [], [], [], []
    if doc.is_form_pdf:
        notes.append("Formularfelder wurden in festen Text umgewandelt.")
    comments = 0
    for page in doc:
        for note in list(page.annots() or ()):
            comments += bool(note.info.get("content"))
            if note.type[1] in ("Text", "FileAttachment", "Sound", "Movie", "Popup"):
                page.delete_annot(note)         # nur ein Symbol, der Inhalt ginge ungeprüft mit
    if comments:
        notes.append("Kommentare wurden entfernt.")
    if doc.embfile_count():
        notes.append("Angehängte Dateien wurden entfernt.")
    if any(not o.get("on", True) for o in (doc.get_ocgs() or {}).values()):
        notes.append("Enthält ausgeblendete Ebenen – deren Inhalt wurde nicht geprüft.")
    doc.bake()
    # Zwischendurch neu laden: die Bibliothek liefert sonst veraltete Seiteninhalte
    doc = pymupdf.open(stream=doc.tobytes(), filetype="pdf")
    for page in doc:
        page.remove_rotation()
        page.clip_to_rect(page.rect)            # Text außerhalb des sichtbaren Bereichs
    doc = pymupdf.open(stream=doc.tobytes(garbage=3), filetype="pdf")
    blocks: list[Block] = []
    for number, page in enumerate(doc, 1):
        status(f"Seite {number} von {len(doc)} wird gelesen …")
        area = abs(page.rect)
        groups = [_Group(_text_blocks(page), page.rect.width)]
        text = groups[0].text
        quality = readable(text)
        images = [pymupdf.Rect(i["bbox"]) & page.rect for i in page.get_image_info()]
        images = [r for r in images if r.width > 45 and r.height > 9]
        covered = max((abs(r) for r in images), default=0) / area
        garbled = quality is not None and quality < BAD_TEXT
        whole = covered > 0.4 or garbled or not text.strip() and bool(images or page.get_drawings())
        if whole and not images:
            # Als Linien gezeichnete oder nicht auslesbare Schrift: Seite in ein Bild umwandeln,
            # damit beim Schwärzen nichts darunter übrig bleibt.
            pix = page.get_pixmap(dpi=OCR_DPI, colorspace=pymupdf.csRGB, alpha=False)
            page.clip_to_rect(pymupdf.Rect(0, 0, 0.01, 0.01))
            page.insert_image(page.rect, stream=pix.tobytes("jpeg", jpg_quality=88))
            groups = []
        for clip in [page.rect] if whole else images:
            group = _ocr(page, clip)
            if whole:
                (scanned if group and group.blocks else empty).append(number)
                if group and group.quality is not None and group.quality < POOR_SCAN:
                    poor.append(number)
            if group:
                groups.append(group)
        for group in groups:
            group.emit(f"Seite {number}", blocks)
    if scanned:
        notes.append(f"{_pages(scanned)}: aus einem Bild gelesen. Handschrift, Unterschriften und Stempel "
                     "werden dabei nicht erkannt – bitte ansehen.")
    if poor:
        notes.append(f"{_pages(poor)}: schlecht lesbar. Hier können Namen übersehen worden sein.")
    if empty:
        notes.append(f"{_pages(empty)}: Es wurde kein Text erkannt – bitte ansehen.")
    return doc.tobytes(garbage=3, deflate=True), blocks, notes


# ---- Schwärzen -----------------------------------------------------------
Bar = tuple[pymupdf.Rect, str, int]         # Rechteck, Beschriftung, Leserichtung


def _bars(block: Block, start: int, end: int) -> list[tuple[pymupdf.Rect, int]]:
    """Rechtecke einer Textstelle, eines je Zeile, mit Leserichtung."""
    if block.ocr:
        # Bei Scans ist nur die Lage ganzer Wörter genau, nicht die einzelner Buchstaben.
        while start > 0 and block.boxes[start - 1] and not block.text[start - 1].isspace():
            start -= 1
        while end < len(block.text) and block.boxes[end] and not block.text[end].isspace():
            end += 1
    lines: dict[int, tuple[pymupdf.Rect, int]] = {}
    for box in block.boxes[start:end]:
        if box and not box[0].is_empty:
            rect, line, angle = box
            if angle == 0 and not block.ocr:    # Kästen enthalten Luft und ragen in Nachbarzeilen
                rect = rect + (0, rect.height * 0.06, 0, -rect.height * 0.06)
            lines[line] = (lines[line][0] | rect if line in lines else pymupdf.Rect(rect), angle)
    return list(lines.values())


def page_bars(blocks: list[Block], spans: dict[tuple[str, int], list[Span]]) -> dict[int, list[Bar]]:
    """Seitennummer (ab 0) -> sichtbare Balken. Auch die Vorschau benutzt das."""
    found: dict[int, list[tuple[bool, list]]] = defaultdict(list)
    for block in blocks:
        for start, end, new in spans.get((block.part, block.index), []):
            bars = _bars(block, start, end)
            widest = max(bars, key=lambda b: abs(b[0]), default=None)
            for bar in bars:
                found[int(block.part.split()[1]) - 1].append(
                    (block.ocr, [bar[0], new if bar is widest else "", bar[1]]))
    out: dict[int, list[Bar]] = {}
    for page, bars in found.items():
        merged: list[list] = []
        # Durchsuchbare Scans: dieselbe Stelle kommt als Text und als Bild vor
        for _, bar in sorted(bars, key=lambda b: not b[0]):
            twin = next((m for m in merged
                         if abs(m[0] & bar[0]) > 0.4 * min(abs(m[0]), abs(bar[0]))), None)
            if twin:
                twin[0], twin[1] = twin[0] | bar[0], twin[1] or bar[1]
            else:
                merged.append(bar)
        out[page] = [tuple(m) for m in merged]
    return out


def _label(page, bar: pymupdf.Rect, text: str, angle: int) -> None:
    """Weiße Schrift auf den Balken; bei wenig Platz kürzer oder gar nicht."""
    upright = angle in (90, 270)
    width, height = (bar.height, bar.width) if upright else (bar.width, bar.height)
    options = [text]
    if text.startswith(address.BAR[0]):
        return                                  # geschwärzt ohne Pseudonym
    if m := re.fullmatch(r"([^\W\d_])[^\W\d_]*_(\d+)", text):
        options.append(f"{m.group(1)}_{m.group(2)}")
    elif " " in text:
        options.append(text.split()[-1])
    font = pymupdf.Font("helv")
    middle = (bar.tl + bar.br) / 2
    for option in options:
        size = min(height * 0.78, (width - 1.5) / max(font.text_length(option, 1), 0.01))
        if size >= 4.5 or option == options[-1] and size >= 3:
            along, down = font.text_length(option, size) / 2, size * 0.35
            offset = {0: (-along, down), 90: (down, along), 180: (along, -down), 270: (-down, -along)}[angle]
            page.insert_text(middle + offset, option, fontname="helv", fontsize=size, color=(1, 1, 1),
                             rotate=angle)
            return


def _shrink_images(doc) -> None:
    """Beim Schwärzen werden JPEG-Bilder verlustfrei neu gespeichert und dadurch riesig."""
    done = set()
    for page in doc:
        for image in page.get_images(full=True):
            xref = image[0]
            if xref in done or image[1]:        # Bilder mit Transparenz nicht anfassen
                continue
            done.add(xref)
            info = doc.extract_image(xref)
            if info and info["ext"] == "png" and info["bpc"] == 8 and len(info["image"]) > 300_000:
                pix = pymupdf.Pixmap(doc, xref)
                if pix.colorspace and pix.colorspace.n in (1, 3) and not pix.alpha:
                    small = pix.tobytes("jpeg", jpg_quality=82)
                    if len(small) < len(info["image"]) * 0.7:
                        page.replace_image(xref, stream=small)


def rewrite(data: bytes, blocks: list[Block], spans: dict[tuple[str, int], list[Span]], text_fn,
            manual: dict[int, list[tuple]] | None = None, strip: bool = False) -> bytes:
    """`manual`: vom Nutzer gezogene Balken, Seitennummer (ab 0) -> Rechtecke."""
    doc = pymupdf.open(stream=data, filetype="pdf")
    visible = page_bars(blocks, spans)
    erase: dict[int, list[pymupdf.Rect]] = defaultdict(list)
    for block in blocks:
        for start, end, _ in spans.get((block.part, block.index), []):
            for bar, _ in _bars(block, start, end):
                if not block.ocr:       # schmaler, damit eng stehende Nachbarzeilen erhalten bleiben
                    bar = bar + (0.3, bar.height * 0.3, -0.3, -bar.height * 0.3)
                erase[int(block.part.split()[1]) - 1].append(bar)
    for number, page in enumerate(doc):
        drawn = [pymupdf.Rect(r) for r in (manual or {}).get(number, [])]
        bars = visible.get(number, []) + [(r, "", 0) for r in drawn]
        for bar in erase[number] + drawn:
            page.add_redact_annot(bar, fill=False, cross_out=False)
        if bars:
            page.apply_redactions(
                images=pymupdf.PDF_REDACT_IMAGE_PIXELS, text=pymupdf.PDF_REDACT_TEXT_REMOVE,
                graphics=pymupdf.PDF_REDACT_LINE_ART_REMOVE_IF_COVERED if drawn
                else pymupdf.PDF_REDACT_LINE_ART_NONE)
        for link in page.get_links():
            target = link.get("uri") or link.get("file") or ""
            if text_fn(target) != target or any(pymupdf.Rect(link["from"]).intersects(b[0]) for b in bars):
                page.delete_link(link)
        for bar, new, angle in bars:
            page.draw_rect(bar, color=None, fill=(0, 0, 0))
            if new:
                _label(page, bar, new, angle)
    if any(b.ocr for b in blocks) or manual:
        _shrink_images(doc)
    toc = doc.get_toc(simple=False)
    if toc:
        doc.set_toc([[level, text_fn(title), page, dest] for level, title, page, dest in toc])
    doc.scrub(hidden_text=False, redactions=False, remove_links=False, clean_pages=False, reset_fields=False)
    doc.set_metadata({})
    if strip:
        metadata.clean_pdf(doc)
    catalog = doc.pdf_catalog()
    for key in ("StructTreeRoot", "MarkInfo", "PieceInfo", "Names/EmbeddedFiles"):
        if doc.xref_get_key(catalog, key)[0] != "null":     # Alternativtexte können Namen enthalten
            doc.xref_set_key(catalog, key, "null")
    return doc.tobytes(garbage=4, deflate=True)


def render(data: bytes, page: int, dpi: int) -> tuple[bytes, int, int, int]:
    """Seite als Bild für die Vorschau: (RGB-Daten, Breite, Höhe, Bytes je Zeile)."""
    with pymupdf.open(stream=data, filetype="pdf") as doc:
        pix = doc[page].get_pixmap(dpi=dpi, colorspace=pymupdf.csRGB, alpha=False)
        return pix.samples, pix.width, pix.height, pix.stride


def page_width(data: bytes, page: int) -> float:
    with pymupdf.open(stream=data, filetype="pdf") as doc:
        return doc[page].rect.width


def page_count(data: bytes) -> int:
    with pymupdf.open(stream=data, filetype="pdf") as doc:
        return len(doc)


def all_texts(data: bytes, blocks: list[Block], spans: dict[tuple[str, int], list[Span]],
              manual: dict[int, list[tuple]] | None = None):
    """Texte der fertigen Datei als (Fundstelle, Text) – für die Endkontrolle."""
    doc = pymupdf.open(stream=data, filetype="pdf")
    for number, page in enumerate(doc, 1):
        for lines in _text_blocks(page):
            joined, _ = _join(lines, page.rect.width)
            yield f"Seite {number}", joined
        for link in page.get_links():
            yield f"Seite {number}, Link", link.get("uri") or link.get("file") or ""
    for _, title, *_ in doc.get_toc():
        yield "Lesezeichen", title
    for value in (doc.metadata or {}).values():
        yield "Dateieigenschaften", value or ""
    yield "Dateieigenschaften", doc.get_xml_metadata() or ""
    for block in blocks:            # aus Bildern gelesener Text, der nicht geschwärzt wurde
        if not block.ocr:
            continue
        gone = [False] * len(block.text)
        for start, end, _ in spans.get((block.part, block.index), []):
            gone[start:end] = [True] * (end - start)
        drawn = [pymupdf.Rect(r) for r in (manual or {}).get(int(block.part.split()[1]) - 1, [])]
        for i, box in enumerate(block.boxes):
            if box and any((box[0].tl + box[0].br) / 2 in r for r in drawn):
                gone[i] = True
        yield f"{block.part} (Bild)", "".join("█" if g else c for c, g in zip(block.text, gone))


def self_test(text: str) -> str:
    """Schreibt Text als Bild in ein PDF und liest ihn per Texterkennung zurück."""
    doc = pymupdf.open()
    page = doc.new_page()
    page.insert_text((60, 100), text, fontsize=14)
    pix = page.get_pixmap(dpi=200)
    scan = pymupdf.open()
    target = scan.new_page()
    target.insert_image(target.rect, stream=pix.tobytes("png"))
    return "\n".join(b.text for b in read(scan.tobytes())[1])
