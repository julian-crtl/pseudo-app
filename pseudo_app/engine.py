"""Ablauf: Dateien einlesen -> Namen sammeln -> zuordnen -> Kopien schreiben."""
from __future__ import annotations

import copy
import io
import itertools
import os
import re
from collections import Counter
from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path
from typing import TYPE_CHECKING

from openpyxl.utils import get_column_letter

from . import address, companies, custom, details, diagnose, docx, history, nameorder, pdf, tables, word_convert, xlsx_rewrite
from .blocks import PURPOSE, Block, Span
from .lexicon import SURNAMES, first_name_gender
from .names import WORD, PhraseIndex, apply_spans, fold, is_placeholder, locate, parse_name, split_people, words
from .project import FIRST, FULL, LAST, STYLE_FAKE, Person, Project
from .resolver import Mentions, NameRef, Resolver, Spot
from .tables import COMPANY, NONE, SWAPPED, TABLE_SUFFIXES, TEXT, Table, classify_header, normalize_header

if TYPE_CHECKING:                       # das Sprachmodell wird erst bei Bedarf geladen
    from .detect import FirmHit, Hit, Suggestion

FIRM_TAIL = re.compile(r"(?:[ \u00a0](?:&[ \u00a0])?[A-ZÄÖÜ][\w-]+){0,3}")         # großgeschriebene Wörter gleich dahinter
READ_CELLS = 15000          # so viele Zeichen aus Textspalten liest das große Modell höchstens selbst
SUFFIXES = TABLE_SUFFIXES | {".docx", ".doc", ".pdf"}

_GENDERS = {"m": "m", "maennlich": "m", "mann": "m", "herr": "m", "male": "m",
            "w": "f", "weiblich": "f", "frau": "f", "f": "f", "female": "f"}
_CLOUD = re.compile(r"onedrive|dropbox|google ?drive|icloud|com~apple~clouddocs|nextcloud", re.I)


class FileProblem(Exception):
    """Fehler mit einer für Nutzer verständlichen Meldung."""


@dataclass
class CellBlock:
    """Freitext einer Tabellenzeile: eine Zelle oder der zusammengesetzte Verwendungszweck."""
    block: Block
    table: int
    row: int
    places: list[tuple[int, int, int]]      # (Spalte, Anfang, Ende) im Text


@dataclass
class CompanyCell:
    """Firma in einer Namensspalte."""
    file: "SourceFile"
    table: Table
    row: int
    col: int
    name: str
    category: str
    mode: str


@dataclass
class SourceFile:
    path: Path
    relative: Path                      # Lage innerhalb des gewählten Ordners
    tables: list[Table] = field(default_factory=list)
    data: bytes = b""                   # Inhalt als .xlsx, .docx oder .pdf
    csv_format: tables.CsvFormat | None = None
    cell_blocks: list[CellBlock] = field(default_factory=list)      # Freitext-Spalten in Tabellen
    blocks: list[Block] | None = None   # nur bei Word und PDF
    notes: list[str] = field(default_factory=list)
    manual: dict[int, list[tuple]] = field(default_factory=dict)    # PDF: selbst gezogene Balken
    digest: str = ""                    # Stand des Originals beim Einlesen
    size: int = -1
    modified: int = -1

    @property
    def is_pdf(self) -> bool:
        return self.path.suffix.lower() == ".pdf"


@dataclass
class Segment:
    text: str
    ref: NameRef | None = None          # gesetzt = Name


@dataclass
class CellHit:
    file: SourceFile
    table: Table
    row: int
    col: int
    kind: str
    segments: list[Segment]


@dataclass
class FileResult:
    source: Path
    target: Path | None = None
    target_digest: str = ""
    replaced: int = 0
    person_ids: set[int] = field(default_factory=set)
    error: str = ""
    leaks: list[str] = field(default_factory=list)      # voller Name noch vorhanden
    hints: list[str] = field(default_factory=list)      # bitte ansehen


def collect_paths(inputs: list[Path]) -> tuple[list[tuple[Path, Path]], list[Path]]:
    """Ordner auflösen. Liefert (unterstützte Dateien mit relativem Pfad, übrige)."""
    good, other, seen = [], [], set()
    for item in inputs:
        files = sorted(p for p in item.rglob("*") if p.is_file()) if item.is_dir() else [item]
        for path in files:
            if path.name.startswith(("~$", ".")) or path.resolve() in seen:
                continue
            seen.add(path.resolve())
            relative = path.relative_to(item.parent) if item.is_dir() else Path(path.name)
            if path.suffix.lower() in SUFFIXES:
                good.append((path, relative))
            else:
                other.append(path)
    return good, other


# Unterordner, die die App selbst anlegt
OWN_FOLDERS = ("Pseudonymisiert", "Wiederhergestellt")


def scan_folder(source: Path, target: Path | None) -> tuple[list[tuple[Path, Path]], int]:
    """Quellordner durchsuchen. Liefert (Dateien mit Lage im Ordner, Zahl nicht unterstützter).

    Der Zielordner und eigene Unterordner werden ausgelassen, sonst würden Kopien wieder eingelesen.
    """
    if not source.is_dir():
        raise FileProblem("Der Quellordner wurde nicht gefunden.")
    root, skip = source.resolve(), target.resolve() if target else None
    good, other = [], 0
    for folder, folders, names in os.walk(root):
        here = Path(folder)
        folders[:] = sorted(f for f in folders if not f.startswith((".", "$")) and f not in OWN_FOLDERS
                            and here / f != skip)
        for name in sorted(names):
            if name.startswith(("~$", ".")) or name.lower() in ("desktop.ini", "thumbs.db") \
                    or name.endswith(".teil"):
                continue
            path = here / name
            if path.suffix.lower() in SUFFIXES:
                good.append((path, path.relative_to(root)))
            else:
                other += 1
    return good, other


def is_cloud_path(path: Path) -> bool:
    return bool(_CLOUD.search(str(path)))


def load(path: Path, relative: Path, project: Project, status=lambda text: None) -> SourceFile:
    source, suffix = SourceFile(path, relative), path.suffix.lower()
    try:
        info = path.stat()
        source.size, source.modified = info.st_size, info.st_mtime_ns
        source.digest = history.digest(path.read_bytes())
        if suffix == ".csv":
            table, source.csv_format = tables.read_csv(path)
            source.tables = [table]
        elif suffix == ".pdf":
            source.data, source.blocks, notes = pdf.read(
                path.read_bytes(), lambda text: status(f"{path.name}: {text}"))
            source.notes += notes
        elif suffix in (".docx", ".doc"):
            if suffix == ".doc":
                source.data = word_convert.doc_to_docx(path)
                source.notes.append("Altes .doc-Format: als .docx gespeichert.")
            else:
                source.data = path.read_bytes()
            source.blocks = docx.read(source.data)
        else:
            if suffix == ".xls":
                source.data = tables.xls_to_xlsx(path)
                source.notes.append("Altes .xls-Format: als .xlsx gespeichert. Formeln wurden "
                                    "durch ihre Ergebnisse ersetzt, die Formatierung vereinfacht.")
            else:
                source.data = path.read_bytes()
            source.tables = tables.read_xlsx(io.BytesIO(source.data))
    except PermissionError as e:
        raise FileProblem("Die Datei ist gesperrt. Ist sie noch in Excel oder Word geöffnet?") from e
    except pdf.Protected as e:
        raise FileProblem("Das PDF ist mit einem Passwort geschützt. Bitte zuerst ohne Passwort "
                          "speichern.") from e
    except word_convert.WordMissing as e:
        raise FileProblem("Für alte .doc-Dateien muss Microsoft Word auf diesem Computer installiert "
                          "sein. Alternativ die Datei in Word als .docx speichern.") from e
    except Exception as e:
        diagnose.record(e)
        if source.data[:4] == b"\xd0\xcf\x11\xe0":
            raise FileProblem("Die Datei ist mit einem Passwort geschützt. Bitte zuerst in "
                              "Excel oder Word den Schutz entfernen.") from e
        raise FileProblem("Die Datei konnte nicht gelesen werden. Ist sie beschädigt?") from e
    for table in source.tables:
        table.detect(project.column_rules)
        custom.assign(table, project.custom)
    return source


def remember_columns(project: Project, files: list[SourceFile]) -> None:
    """Vom Nutzer geänderte Spaltenentscheidungen für die nächste Datei merken."""
    for file in files:
        for table in file.tables:
            if table.header_row < 0:
                continue
            for col in table.columns:
                if col.judged and col.kind == NONE:     # nur der Nutzer legt fest, dass nie Namen drinstehen
                    continue
                key = table.rule_key(col.header) if normalize_header(col.header) else ""
                automatic = classify_header(col.header)
                named = col.kind in (FULL, SWAPPED, FIRST, LAST)
                if key and (automatic not in (FULL, FIRST, LAST) and col.kind != NONE
                            or automatic in (FULL, FIRST, LAST, "maybe") and not named
                            or table.bank or col.chosen or key in project.column_rules):
                    # Die Reihenfolge wird bei jeder Datei neu bestimmt
                    project.column_rules[key] = FULL if col.kind == SWAPPED else col.kind


@dataclass
class OwnDoubt:
    """Eigene Angabe, die erst die Nachkontrolle bemerkt hat. Der Nutzer entscheidet."""
    kind: str
    name: str
    value: str
    sentence: str
    answer: bool | None = None


class Scan:
    """Alle Namensfunde eines Durchlaufs, aus Tabellen und Dokumenten."""

    def __init__(self, files: list[SourceFile], project: Project, before: "Scan | None" = None, status=lambda text: None):
        """`before`: früherer Durchlauf derselben Dateien, dessen Entscheidungen weiter gelten."""
        self.files, self.project, self._status = files, project, status
        self.mentions = Mentions()
        self.cells: list[CellHit] = []
        self.hits: list[tuple[SourceFile, Hit]] = []
        self.suggestions: list[Suggestion] = list(before.suggestions) if before else []
        self.reading: dict[str, dict[str, list[str]]] = dict(before.reading) if before else {}      # Kontrolllesung: Abschnitt -> Funde
        self.unread = before.unread if before else 0                # Abschnitte, für die dabei die Zeit fehlte
        self.denied: set[str] = set(before.denied) if before else set()     # Schlüssel vermeintlicher Namen: "Bewilli"
        self.renamed: dict[str, str] = dict(before.renamed) if before else {}       # davon Firmen: Schlüssel -> was noch zum Namen gehört
        self.own_hits: dict[tuple[str, str, str], None] = dict(before.own_hits) if before else {}   # eigene Angaben vom Sprachmodell: (Art, Wert, Text)
        self.own_doubts: list[OwnDoubt] = list(before.own_doubts) if before else []         # Nachkontrolle: vielleicht übersehen
        self.own_unread = before.own_unread if before else 0        # Abschnitte, für die dabei die Zeit fehlte
        self.terms: list[str] = []              # medizinische Fachbegriffe, bleiben stehen
        self.extra: list[str] = list(before.extra) if before else []
        self.company_cells: list[CompanyCell] = []
        self.firms = companies.CompanyBook(project)         # Firmen und eigene Regeln
        self.firm_hits: list[tuple[SourceFile, FirmHit]] = []           # mögliche Firmen in Briefen und Verträgen
        self.firm_votes: dict[str, bool] = dict(before.firm_votes) if before else {}         # Urteil des großen Sprachmodells
        self.firm_spans: dict[tuple[int, str, int], list[tuple[int, int, str]]] = {}        # (Datei, Block) -> Firmenschlüssel
        self.book = address.Book(project, address.KEEP)     # Adressen, füllt resolver()
        self.details = details.DetailBook(project)          # Geburtsdaten, Telefon-, Versichertennummern
        self._looks = self._judge_names()
        self._known = {k for p in project.persons.values() for k in [p.name.key] + [parse_name(a).key for a in p.aliases]}
        self._scan_tables()
        self.groups: dict[str, str] = dict(before.groups) if before else {}      # vom großen Sprachmodell
        for file in files:
            file.cell_blocks = _cell_blocks(file)
        self._table_counts = [(ref, ref.count) for ref in self.mentions.refs.values()]
        self.scan_documents()

    def _judge_names(self) -> dict[str, tuple[float, float]]:
        """Mensch oder Firma? Einschätzung des zweiten Sprachmodells für Zahlungspartner."""
        from . import ner
        names: dict[str, None] = {}
        for table in (t for f in self.files for t in f.tables):
            if ner.available() and (self.project.company_mode not in (companies.AUTO, companies.AS_PERSON)
                                    or table.bank and self.project.company_mode == companies.AUTO):
                cols = [c.index for c in table.columns if c.kind in (FULL, SWAPPED)]
                names |= dict.fromkeys(t.strip() for r in range(table.data_start, len(table.rows)) for c in cols if (t := table.text(r, c)))
        return {name: (max((e.person for e in found), default=0.0), max((e.company for e in found), default=0.0))
                for name, found in zip(names, ner.cached(list(names), 0.05) if names else ())}

    def _scan_tables(self) -> None:
        project = self.project
        for file in self.files:
            label = str(file.relative)
            for table in file.tables:
                by_kind = {k: [c.index for c in table.columns if c.kind == k or k == FULL and c.kind == SWAPPED]
                           for k in (FULL, FIRST, LAST)}
                swapped = {c.index for c in table.columns if c.kind == SWAPPED}
                mixed = {c.index for c in table.columns if c.mixed}
                ordered = {c.index for c in table.columns if c.ordered or c.kind == SWAPPED}
                firms = {c.index for c in table.columns if c.kind == COMPANY}
                pair = (by_kind[FIRST][0], by_kind[LAST][0]) if by_kind[FIRST] and by_kind[LAST] else None
                singles = [c for k in by_kind for c in by_kind[k] if not pair or c not in pair]
                # Geschlecht und Geburtsdatum gehören nur dann sicher zum Namen,
                # wenn es in der Zeile genau eine Person gibt.
                personal = len(singles) + bool(pair) == 1
                for r in range(table.data_start, len(table.rows)):
                    gender = birth = ""
                    if personal:
                        birth = table.birth(r)
                        if table.gender_col is not None:
                            word = fold((table.text(r, table.gender_col) or "").strip())
                            gender = _GENDERS.get(word, "")
                    if pair:
                        first, last = ((table.text(r, c) or "").strip() for c in pair)
                        first = "" if is_placeholder(first) else first
                        last = "" if is_placeholder(last) else last
                        if (first or last) and not project.is_code(first) and not project.is_code(last) \
                                and classify_header(last or first) not in (FIRST, LAST, FULL):
                            raw = f"{last}, {first}" if last and first else last or first
                            ref = self.mentions.add(raw, label, gender=gender, birth=birth, ordered=True, spot=Spot(label, "", table.name, r, frozenset(pair), table))
                            for c, kind, text in ((pair[0], FIRST, first), (pair[1], LAST, last)):
                                if text:
                                    self.cells.append(CellHit(file, table, r, c, kind, [Segment(text, ref)]))
                    for c in singles + sorted(firms):
                        text = table.shown(r, c) if c in firms else table.text(r, c)
                        numbered = c in firms and any(x.isdigit() for x in text or "")     # "1&1", "4711"
                        if not text or is_placeholder(text) and not numbered or project.is_code(text) \
                                or normalize_header(text) in ("name", "vorname", "nachname"):
                            continue
                        mode = self._company_mode(table, text, c in firms)
                        if mode != companies.AS_PERSON:
                            category = table.text(r, table.category_col) if table.category_col is not None else ""
                            self.company_cells.append(CompanyCell(file, table, r, c, text.strip(), category or "", mode))
                            continue
                        pieces = _joint_names(split_people(text))
                        alone = sum(1 for name, _ in pieces if name) == 1
                        segments = []
                        for name, piece in pieces:
                            ref = None
                            if name and (c in swapped or c in mixed and nameorder.vote(name) == nameorder.LAST_FIRST):
                                name = nameorder.with_comma(name)
                            if name and parse_name(name).key and not project.is_code(name):
                                ref = self.mentions.add(name, label, ordered="," in name or c in ordered,
                                                        gender=gender if alone else "",
                                                        birth=birth if alone else "", spot=Spot(label, "", table.name, r, frozenset((c,)), table))
                            segments.append(Segment(piece, ref))
                        if any(s.ref for s in segments):
                            self.cells.append(CellHit(file, table, r, c, FULL, segments))

    def _company_mode(self, table: Table, text: str, chosen: bool = False) -> str:
        """`chosen`: Der Nutzer hat die Spalte als Firmenspalte festgelegt, das geht vor den Optionen."""
        if rule := self.firms.rule_for(text):
            if rule.action == "person":
                return companies.AS_PERSON
            return companies.BLACK if self.project.company_mode == companies.BLACK else companies.GROUPS
        mode = self.project.company_mode
        if any(self.project.is_code(w) for w in re.findall(r"[\w-]+", text)):
            return companies.AS_PERSON                      # eigene Kopie: "Person_002 U. Person_003"
        if chosen:
            return companies.BLACK if mode == companies.BLACK else companies.GROUPS
        if mode == companies.AUTO:
            mode = companies.GROUPS
            if text.strip() in table.firms:
                return mode
            if not table.bank:                              # sonst nur, was sicher eine Firma und noch keine Person ist
                return mode if companies.is_company(text) and parse_name(text).key not in self._known else companies.AS_PERSON
        if mode == companies.AS_PERSON or companies.is_company(text, *self._looks.get(text.strip(), ())):
            return mode
        return companies.AS_PERSON

    def cell_names(self) -> dict[int, str]:
        """Personen aus Spalten, in denen auch Firmen stehen: Nummer -> Text der Zelle."""
        out: dict[int, str] = {}
        for hit in self.cells:
            text = (hit.table.text(hit.row, hit.col) or "").strip()
            chosen = any(c.index == hit.col and c.kind == COMPANY for c in hit.table.columns)
            if hit.kind == FULL and (chosen or text in self._looks) and sum(s.ref is not None for s in hit.segments) == 1:
                ref = next(s.ref for s in hit.segments if s.ref)
                if ref.pid is not None:
                    out.setdefault(ref.pid, text)
        return out

    @property
    def documents(self) -> list[SourceFile]:
        """Dateien mit Fließtext, auch Tabellen mit durchsuchten Textspalten."""
        return [f for f in self.files if f.blocks is not None or f.cell_blocks]

    def scan_documents(self) -> None:
        """Fließtext durchsuchen. Bekannte Namen aus Projekt und Tabellen helfen dabei."""
        if not self.documents:
            return
        from . import detect
        known, shown = PhraseIndex(), {}
        for person in self.project.persons.values():
            for name in [person.name] + [parse_name(a) for a in person.aliases]:
                shown.setdefault(name.key, (name, person.display))
        for ref in self.mentions.refs.values():
            shown.setdefault(ref.name.key, (ref.name, ref.raw))
        for name, display in shown.values():
            if name.first_tokens:
                known.add_name(name, display)
        decided = {parse_name(s.raw).key: s for s in self.suggestions}
        self.hits, self.firm_hits, terms = [], [], {}
        # Laut Regel ein Mensch und keine Firma
        extra = tuple(self.extra) + tuple(r.text for r in self.project.rules if r.action == "person" and r.text.strip())
        for file in self.documents:
            self._status(f"{file.path.name} wird durchsucht …")
            blocks = file.blocks if file.blocks is not None else [b.block for b in file.cell_blocks]
            for hit in detect.detect(blocks, known, extra):
                if hit.term:
                    terms[hit.raw] = None
                elif not Project.is_code(hit.raw) and not re.match(r"_\d{3}", hit.block.text[hit.end:]):    # "Herrn Person_005"
                    self.hits.append((file, hit))
            if self._firms_wanted:
                self.firm_hits += [(file, h) for h in detect.firm_hits(_prose(file)) if not self._is_code(h.raw)]
            self._add_partners(file)
        self.terms = sorted(terms, key=str.casefold)
        # Was in einer Datei sicher ist, ist es auch in den anderen.
        sure = {h.key for _, h in self.hits if h.sure}
        for _, hit in self.hits:
            hit.sure = hit.sure or hit.key in sure
        self.suggestions = detect.suggestions([h for _, h in self.hits], set(self.project.ignored))
        for item in self.suggestions:
            if old := decided.get(parse_name(item.raw).key):
                item.accepted, item.settled, item.chosen, item.meaning = old.accepted, old.settled, old.chosen, old.meaning
        self._add_doubtful_firms()
        self._apply_reading()

    def _read_again(self, status) -> None:
        """Das große Modell liest die Texte selbst; Abweichungen von der bisherigen Suche werden geklärt."""
        from . import assist
        from .detect import context
        texts = [b.text for f in self.documents if f.blocks is not None for b in f.blocks]
        cells = list(dict.fromkeys(c.block.text for f in self.documents if f.blocks is None for c in f.cell_blocks))
        texts += cells if sum(map(len, cells)) < READ_CELLS else []         # lange Kontoauszüge würden zu lange dauern
        self.reading, self.unread = assist.reread(texts, status)
        self._apply_reading()
        # Vermeintliche Menschen, die das Modell beim Lesen nicht genannt hat, einzeln nachfragen
        named = {t for found in self.reading.values() for v in found[assist.PEOPLE] for t in parse_name(v).tokens}
        fixed = {h.key for _, h in self.hits if h.titled or h.prio <= 1 and not h.read}
        doubtful: dict[str, Hit] = {}
        accepted = {parse_name(s.raw).key for s in self.suggestions if s.accepted and not s.chosen}
        for _, hit in self.hits:
            if (hit.sure or hit.key in accepted) and hit.key not in fixed and not hit.read and not set(parse_name(hit.raw).tokens) & named \
                    and any(hit.block.text in p or p in hit.block.text for p in self.reading):
                doubtful.setdefault(hit.key, hit)
        for number, (key, hit) in enumerate(doubtful.items(), 1):
            status(f"Zweifelhafte Namen werden nachgeprüft: {number} von {len(doubtful)}")
            meaning = assist.meaning(context(hit, 160))
            if meaning == "firma" and self._firms_wanted:           # "Zimmermann Dachbau": als Firma ersetzen, nicht stehen lassen
                self.renamed[key] = FIRM_TAIL.match(hit.block.text, hit.end).group().rstrip()
            if meaning != "mensch":
                self.denied.add(key)
        self._apply_reading()

    def _apply_reading(self) -> None:
        """Ergebnis der Kontrolllesung auf die Funde anwenden, auch nach einer erneuten Suche."""
        if not self.reading:
            return
        from . import assist, medicine
        from .detect import FirmHit, Hit, Suggestion
        for _, hit in self.hits:
            if hit.key in self.denied and not hit.titled:
                hit.sure = hit.likely = False
        for file, hit in self.hits:
            if hit.key in self.renamed and not hit.titled:
                tail = self.renamed[hit.key]
                end = hit.end + len(tail) if hit.block.text.startswith(tail, hit.end) else 0
                over = [h for _, h in self.firm_hits if h.block is hit.block and h.start < end and hit.start < h.end]
                if end and not any(h.start <= hit.start and end <= h.end for h in over):
                    self.firm_hits = [(f, h) for f, h in self.firm_hits if not any(h is x for x in over)] + [(file, FirmHit(hit.block, hit.start, end, 1.0, True))]
        known = {parse_name(s.raw).key: s for s in self.suggestions}
        for key in self.denied:
            if key in known and not known[key].chosen:
                known[key].accepted, known[key].settled = False, True
            elif key not in known and (raw := next((h.raw for _, h in self.hits if h.key == key), "")):
                self.suggestions.append(Suggestion(raw, accepted=False, settled=True))
        by_block: dict[int, list] = {}
        for _, h in self.hits + self.firm_hits:
            by_block.setdefault(id(h.block), []).append(h)
        kept = {k for s in self.suggestions if s.chosen and not s.accepted for k in [parse_name(s.raw).key]} | set(self.project.ignored)
        for file in self.documents:
            prose = {id(b) for b in _prose(file)}
            for block in file.blocks if file.blocks is not None else [c.block for c in file.cell_blocks]:
                if block.kind in (FULL, FIRST, LAST):
                    continue
                for passage, found in self.reading.items():
                    if block.text not in passage and passage not in block.text:
                        continue
                    here = by_block.setdefault(id(block), [])
                    for value in sorted(found[assist.FIRMS], key=len, reverse=True) if self._firms_wanted and id(block) in prose else ():
                        for start, end in _places(block.text, value):
                            if self._is_code(value) or any(isinstance(h, FirmHit) and h.start <= start and end <= h.end for h in here):
                                continue
                            inner = [h for h in here if isinstance(h, FirmHit) and h.start < end and start < h.end]     # "Meier" statt "Meier Immobilien GmbH"
                            self.firm_hits = [(f, h) for f, h in self.firm_hits if not any(h is x for x in inner)]
                            hit = FirmHit(block, start, end, 0.95)
                            here[:] = [h for h in here if not any(h is x for x in inner)] + [hit]
                            self.firm_hits.append((file, hit))
                    for value in found[assist.PEOPLE]:
                        name = parse_name(value)
                        if not name.tokens or len(name.tokens) > 5 or name.key in kept | self.denied or self._is_code(value) or not value[0].isupper():
                            continue
                        for start, end in _places(block.text, value):
                            near = [h for h in here if h.start < end and start < h.end]
                            for h in near:                              # zwei Meinungen für einen Menschen: ersetzen
                                if isinstance(h, Hit) and not h.sure and not h.term:
                                    h.sure = True
                            if not near and not medicine.overrides_name(block.text, start, end):
                                hit = Hit(block, start, end, value, sure=True, read=True)
                                here.append(hit)
                                self.hits.append((file, hit))

    def all_text(self) -> str:
        """Ganzer Text der Dateien, um nach Nachgetragenem zu suchen."""
        texts = [b.text for f in self.files if f.blocks is not None for b in f.blocks]
        texts += [str(v) for f in self.files if f.blocks is None for t in f.tables for row in t.rows for v in row if v is not None]
        return "\n".join(texts)

    def teach(self, kind: str, value: str) -> None:
        """Vom Nutzer nachgetragen: "menschen", "firmen" oder "anschriften", siehe assist.reread(). Wirkt nach einer erneuten Suche."""
        if kind == "menschen":
            self.extra.append(value)
            return
        self.firm_votes[value] = True
        for file in self.documents:
            for block in file.blocks if file.blocks is not None else [c.block for c in file.cell_blocks]:
                if at := locate(block.text, value):
                    self.firm_votes[re.sub(r"\s+", " ", at)] = True
                    found = self.reading.setdefault(block.text, {"menschen": [], "firmen": [], "anschriften": []})
                    found[kind].append(at)
        if kind == "anschriften" and not any(value in f[kind] for f in self.reading.values()):      # geht über einen Absatz hinaus
            self.reading.setdefault(value, {"menschen": [], "firmen": [], "anschriften": []})[kind].append(value)

    def _add_partners(self, file: SourceFile) -> None:
        """Wer Zahlungspartner ist, steht im Verwendungszweck derselben Zeile oft nur mit Nachnamen: "Nebenkosten Schlichting"."""
        partners: dict[tuple[int, int], dict[str, str]] = {}
        for cell in self.cells:
            if cell.file is file and cell.table.bank:
                words_of = partners.setdefault((id(cell.table), cell.row), {})
                for ref in (s.ref for s in cell.segments if s.ref):
                    words_of.update({t: ref.raw for t in ref.name.tokens if len(t) > 2 and t not in ("von", "van", "der", "den", "del", "zur", "zum")})
        if not partners:
            return
        from .detect import Hit
        there: dict[int, list[Hit]] = {}
        for _, hit in self.hits:
            there.setdefault(id(hit.block), []).append(hit)
        for cell in file.cell_blocks:
            wanted = partners.get((id(file.tables[cell.table]), cell.row), {})
            for m in WORD.finditer(cell.block.text) if wanted else ():
                raw = wanted.get(fold(m.group()))
                if not raw or not m.group()[0].isupper():
                    continue
                near = [h for h in there.get(id(cell.block), ()) if h.start < m.end() and m.start() < h.end]
                for hit in [h for h in near if not h.sure]:
                    rest = [w for w in WORD.findall(hit.raw) if fold(w) not in wanted]
                    if hit.score >= 0.5 or all(first_name_gender(w) is not None or w.lower() in SURNAMES for w in rest):
                        hit.sure = True
                    else:                                   # "Tankkosten Skiurlaub Danke Bernd": nur der Name
                        near.remove(hit)
                        self.hits = [(f, h) for f, h in self.hits if h is not hit]
                if not near:
                    self.hits.append((file, Hit(cell.block, m.start(), m.end(), raw, sure=True)))

    @property
    def _firms_wanted(self) -> bool:
        return self.project.company_mode not in (companies.KEEP, companies.AS_PERSON)

    def _is_code(self, text: str) -> bool:
        return any(self.project.is_code(w) for w in re.findall(r"[\w-]+", text))

    def _add_doubtful_firms(self) -> None:
        """Vermeintliche Namen, die das große Sprachmodell für eine Firma oder Marke hält: "Firma Lindhorst"."""
        from .detect import FirmHit
        keys = {parse_name(s.raw).key for s in self.suggestions if not s.accepted and not s.chosen and s.meaning in ("marke", "firma")}
        prose = {id(b) for f in self.documents for b in _prose(f)}
        for file, hit in self.hits if self._firms_wanted else ():
            if id(hit.block) in prose and not hit.sure and hit.key in keys and not any(
                    h.block is hit.block and h.start < hit.end and hit.start < h.end for _, h in self.firm_hits):
                self.firm_hits.append((file, FirmHit(hit.block, hit.start, hit.end, 0.0)))

    def is_firm(self, hit: FirmHit) -> bool:
        if rule := self.firms.rule_for(hit.raw):
            return rule.action == "group"
        if hit.sure or companies.surely_named(hit.raw) or companies.company_key(hit.raw) in self.firms.entries:
            return True
        if "Pharmafirma" in (self.groups.get(hit.raw), companies.listed_group(hit.raw, whole=True)):         # "Ramipril von Hexal"
            return False
        if companies.serves_people(hit.raw):
            return True
        vote = self.firm_votes.get(hit.raw)
        return vote if vote is not None else hit.score >= 0.9 and companies.probably_named(hit.raw)

    def _chosen_firms(self, accepted: set[str]) -> list[tuple[SourceFile, FirmHit]]:
        """Firmen, die ersetzt werden, nachdem feststeht, wer ein Mensch ist."""
        people: dict[int, list[Hit]] = {}
        for _, hit in self.hits:
            if hit.sure or hit.key in accepted:
                people.setdefault(id(hit.block), []).append(hit)
        # Der Name eines Menschen geht vor: "Küchenleiter Gernot Haug"
        return [(f, h) for f, h in self.firm_hits if self.is_firm(h) and not any(
            p.start <= h.start and h.end <= p.end or not h.score and (h.start < p.start < h.end < p.end or p.start < h.start < p.end)
            for p in people.get(id(h.block), ()))]

    def _find_firms(self, chosen: list[tuple[SourceFile, FirmHit]]) -> None:
        """Firmen in Briefen und Verträgen ins Projekt aufnehmen und ihre Stellen merken."""
        keys = {companies.company_key(h.raw) for _, h in chosen}
        full = {k: self.firms.full_key(k, keys) for k in keys}
        names = {companies.company_key(h.raw): h.raw for _, h in reversed(chosen)}
        self.firm_spans = {}
        for file, hit in chosen:
            key = full[companies.company_key(hit.raw)]
            self.firms.learn(names.get(key) or self.firms.entries[key].name, "", self.groups.get(names.get(key, ""), ""))
            self.firm_spans.setdefault((id(file), hit.block.part, hit.block.index), []).append((hit.start, hit.end, key))

    def firms_left(self) -> list[str]:
        """Mögliche Firmen in Texten, die stehen bleiben: Marken, Behörden, gewöhnliche Wörter."""
        return sorted({h.raw for _, h in self.firm_hits if not self.is_firm(h)}, key=str.casefold)

    def firms_in_text(self) -> list[str]:
        """Ersetzte Firmen aus Briefen und Verträgen, wie sie im Text stehen."""
        keys = {k for spans in self.firm_spans.values() for _, _, k in spans} - self.firms.skipped
        return [f"{self.firms.entries[k].name} = {self.firms.render(k, self.firms.text_mode)}" for k in sorted(keys)]

    def document_firms(self, file: SourceFile, block) -> list[Span]:
        """Ersetzungen für Firmen in einem Absatz."""
        mode = self.firms.text_mode
        own = [(s, e, self.firms.render(key, mode)) for s, e, key in self.firm_spans.get((id(file), block.part, block.index), ())
               if key not in self.firms.skipped]
        return _merge(own, self.firms.name_spans(block.text, mode))

    def add_name(self, name: str) -> int:
        """Vom Nutzer ergänzter Name. Liefert die Zahl der Fundstellen."""
        self.extra.append(name.strip())
        self.scan_documents()
        key = parse_name(name).key
        return sum(1 for _, h in self.hits if h.sure and parse_name(h.raw).key == key)

    def ask_model(self, status=lambda text: None) -> None:
        """Branche unbekannter Firmen und zweifelhafte Namen vom großen Sprachmodell klären lassen, falls vorhanden."""
        from . import assist
        book, names = companies.CompanyBook(self.project), Counter()
        for cell in self.company_cells:
            if cell.mode == companies.GROUPS and companies.company_key(cell.name) not in book.entries \
                    and cell.name not in self.groups and book.group_for(cell.name, cell.category) == companies.OTHER:
                names[cell.name] += 1
        assist.settle(self.suggestions, status)
        self._read_again(status)
        self._add_doubtful_firms()
        from .detect import context
        places: dict[str, list[str]] = {}
        for _, hit in self.firm_hits:
            if hit.raw not in self.firm_votes and not hit.sure and not self.firms.rule_for(hit.raw) and not companies.surely_named(hit.raw) \
                    and not companies.serves_people(hit.raw) and companies.company_key(hit.raw) not in book.entries:
                places.setdefault(hit.raw, []).append(context(hit, 70))
        self.firm_votes |= assist.firms(places, status)
        for _, hit in self.firm_hits:
            if self.is_firm(hit) and companies.company_key(hit.raw) not in book.entries and hit.raw not in self.groups \
                    and book.group_for(hit.raw) == companies.OTHER:
                names[hit.raw] += 1
        self.groups |= assist.groups([n for n, _ in names.most_common()], status)
        self._ask_own(status)

    def _ask_own(self, status) -> None:
        """Eigene Angaben des Nutzers im Fließtext suchen lassen."""
        if not self.project.custom:
            return
        from . import assist
        texts = list(dict.fromkeys(b.text for f in self.documents for b in (f.blocks if f.blocks is not None else [c.block for c in f.cell_blocks])))
        found, self.own_unread = assist.own_texts(texts, [f for f in self.project.custom if not f.exact], status, unsure := [])
        for field, value, passage in found:
            if not self._is_code(value):
                self.add_own(field.kind, value, passage)
        # Weiche Angaben wie "Hobby" übersieht das Modell eher: Satz für Satz nachkontrollieren, Neues dem Nutzer zeigen
        soft = [f for f in self.project.custom if not f.numeric and not f.exact]
        known = {f.kind: {v for k, v, _ in self.own_hits if k == f.kind} for f in soft}

        def done(field: custom.Field, sentence: str) -> bool:
            return bool(custom.find(sentence, [field])) or any(locate(sentence, v) for v in known[field.kind])
        doubts = assist.own_control(texts, soft, done, status)[0] if soft else []
        taken = {custom.key(v) for _, v, _ in self.own_hits} | {custom.key(w) for f in self.project.custom for w in f.wrong}
        for field, value, sentence in unsure + doubts:
            if custom.key(value) not in taken and not self._is_code(value):
                taken.add(custom.key(value))
                self.own_doubts.append(OwnDoubt(field.kind, field.name, value, sentence))

    def add_own(self, kind: str, value: str, passage: str) -> None:
        """Eigene Angabe `value` merken, gefunden in `passage` (Abschnitt oder Satz)."""
        texts = dict.fromkeys(b.text for f in self.documents for b in (f.blocks if f.blocks is not None else [c.block for c in f.cell_blocks]))
        inside = [t for t in texts if (t in passage or passage in t) and value in t]
        for text in inside or [passage]:                # sonst geht der Wert über einen Absatz hinaus
            self.own_hits[kind, value, text] = None

    def resolver(self, assume: bool = False) -> Resolver:
        """Schließt die Suche ab: angenommene Funde werden zu Namensangaben."""
        accepted = {parse_name(s.raw).key for s in self.suggestions if s.accepted}
        mentions = copy.copy(self.mentions)
        mentions.refs = dict(self.mentions.refs)
        for ref, count in self._table_counts:       # evtl. zweiter Durchlauf nach "Zurück"
            ref.pid, ref.count = None, count
        firm_places: dict[int, list[FirmHit]] = {}
        chosen_firms = self._chosen_firms(accepted)         # nur was hier steht, darf einen Namen verdrängen
        for _, h in chosen_firms:
            firm_places.setdefault(id(h.block), []).append(h)
        for file, hit in self.hits:
            hit.ref = None
            inside = any(h.start <= hit.start and hit.end <= h.end and h.end - h.start > hit.end - hit.start
                         for h in firm_places.get(id(hit.block), ()))       # "Vogel" in "Vogel Immobilien"
            if not inside and (hit.sure or hit.key in accepted):
                from .detect import context
                hit.ref = mentions.add(hit.raw, str(file.relative), prose=True, gender=hit.gender,
                                       context=context(hit), spot=Spot(str(file.relative), context(hit, 90)))
        project = self.project.clone()
        remember_columns(project, self.files)
        wanted = {parse_name(n).key for n in self.extra}
        project.ignored = [k for k in project.ignored if k.split(" (")[0] not in wanted]
        for item in self.suggestions:
            key = parse_name(item.raw).key
            if not item.accepted and item.chosen and key not in project.ignored:
                project.ignored.append(key)
        resolver = Resolver(project, mentions, assume)
        self.book = address.Book(resolver.project, project.address_mode)
        self.details = details.DetailBook(resolver.project)
        self.firms = companies.CompanyBook(resolver.project)
        self.firms.skipped = set(resolver.project.ignored_companies)
        for cell in self.company_cells:
            if cell.mode == companies.GROUPS:
                self.firms.learn(cell.name, cell.category, self.groups.get(cell.name, ""))
        self._find_firms(chosen_firms)
        for passage, found in self.reading.items():
            for value in found["anschriften"]:
                self.book.learn_whole(value)
        for kind, value, text in self.own_hits:
            if kind in self.details.fields:
                self.details.learn_custom(kind, value, text)
        if project.address_mode != address.KEEP or self.details.on or self.firms.rules_on:
            self._learn_other()
        return resolver

    def _learn_other(self) -> None:
        """Adressen und weitere Angaben sammeln, auch aus Kommentaren, Kopfzeilen und Tabellenspalten."""
        def learn(text: str) -> None:
            self.book.learn_text(text)
            self.details.learn_text(text)
            self.firms.learn_text(text)

        for file in self.files:
            for table in file.tables:
                for r in range(table.data_start, len(table.rows)):
                    row_address(table, r, self.book, learn=True)
                    row_details(table, r, self.details, learn=True)
                    for whole, _ in table.purposes(r):
                        learn(whole)
            if file.blocks is not None:
                for text, _ in address.joined(file.blocks):
                    self.book.learn_text(text)
                self.details.learn_blocks(file.blocks)
                for block in file.blocks:
                    self.firms.learn_text(block.text)
                if file.is_pdf:
                    continue
                # Absätze sind schon gelesen, hier nur noch Eigenschaften, Diagramme usw.
                done = {b.text for b in file.blocks}
                for _, text in docx.all_texts(file.data):
                    if text not in done:
                        learn(text)
            elif file.csv_format:
                pieces = set(file.tables[0].purpose_cols if len(file.tables[0].purpose_cols) > 1 else []) | file.tables[0].removed
                for row in file.tables[0].rows:
                    for c, text in enumerate(row):
                        if c not in pieces:             # Bruchstücke sind oben schon zusammengesetzt
                            learn(text)
            else:
                gone = {t.text(r, c) for t in file.tables for c in t.removed for r in range(t.data_start, len(t.rows))}
                for _, text in xlsx_rewrite.all_texts(file.data):
                    if text not in gone:
                        learn(text)


# ---- Eigene Angaben ausprobieren ------------------------------------------
@dataclass
class Trial:
    """Ergebnis eines Probelaufs: nichts wird gespeichert."""
    hits: list[tuple[str, str, str]]            # (Art, Wert, Textstelle mit » «)
    texts: str                                  # ganzer Text, um nach Übersehenem zu suchen
    unread: int = 0


def try_fields(path: Path, fields: list[custom.Field], status=lambda text: None) -> Trial:
    """Was würde mit diesen eigenen Angaben in der Datei gefunden?"""
    from . import assist
    project = Project("Probe", custom=copy.deepcopy(fields))
    file = load(path, Path(path.name), project, status)
    book, texts, places = details.DetailBook(project), [], {}
    for table in file.tables:
        assist.own_columns(table, project, status)
        for r in range(table.data_start, len(table.rows)):
            row_details(table, r, book, learn=True)
            texts.append(" | ".join(str(v) for v in table.rows[r] if v is not None))
    if file.blocks is not None:
        book.learn_blocks(file.blocks)
        texts = [b.text for b in file.blocks]
        prose = texts
    else:
        for text in texts:
            book.learn_text(text)
        prose = [c.block.text for c in _cell_blocks(file)]
    found, unread = assist.own_texts(list(dict.fromkeys(prose)), [f for f in project.custom if not f.exact], status)
    for f, value, passage in found:
        book.learn_custom(f.kind, value, passage)
    whole = "\n".join(texts)
    for name, entry in book.entries.items():
        if custom.is_custom(entry.kind):
            at = locate(whole, entry.value)
            i = whole.find(at) if at else -1
            around = f"{whole[max(0, i - 50):i]}»{at}«{whole[i + len(at):i + len(at) + 50]}" if i >= 0 else f"»{entry.value}«"
            places[name] = (entry.kind, entry.value, re.sub(r"\s+", " ", around).strip())
    return Trial(list(places.values()), whole, unread)


# ---- Schreiben -----------------------------------------------------------
def _free_target(folder: Path, relative: Path, source: Path, subfolder: str,
                 earlier: history.FileRecord | None = None) -> Path:
    if (folder / relative).parent.resolve() == source.parent.resolve():
        folder = folder / subfolder         # nie zwischen die Originale mischen
    target, n = folder / relative, 2
    while target.exists() and not history.own_copy(earlier, target):
        target, n = folder / relative.with_name(f"{relative.stem} ({n}){relative.suffix}"), n + 1
    target.parent.mkdir(parents=True, exist_ok=True)
    return target


def _write(target: Path, file: SourceFile, data: bytes, rows: list[list] | None) -> None:
    tmp = target.with_name(target.name + ".teil")
    try:
        if file.csv_format:
            tables.write_csv(tmp, rows or [], file.csv_format)
        else:
            tmp.write_bytes(data)
        os.replace(tmp, target)
    finally:
        tmp.unlink(missing_ok=True)


def _out_name(file: SourceFile, text_fn) -> Path:
    parts = [text_fn(p) for p in file.relative.parts[:-1]]
    suffix = {".xls": ".xlsx", ".doc": ".docx"}.get(file.path.suffix.lower(), file.path.suffix)
    return Path(*parts, text_fn(file.relative.stem) + suffix)


def _export(files: list[SourceFile], folder: Path, subfolder: str, progress, convert,
            records: dict[str, history.FileRecord] | None = None) -> list[FileResult]:
    """Gemeinsamer Rahmen: jede Datei einzeln umwandeln, Fehler betreffen nur diese Datei.

    `records`: Dateiliste des Projekts. Die eigene Kopie vom letzten Mal wird ersetzt,
    solange sie niemand bearbeitet hat; alles andere bleibt unangetastet.
    """
    results = []
    for i, file in enumerate(files):
        result = FileResult(file.path)
        try:
            data, rows, relative = convert(file, result)
            result.hints += file.notes
            earlier = (records or {}).get(history.key(file.path))
            target = _free_target(folder, relative, file.path, subfolder, earlier)
            _write(target, file, data, rows)
            result.target, result.target_digest = target, history.digest(target.read_bytes())
        except FileProblem as e:
            result.error = str(e)
        except PermissionError:
            result.error = "Die Kopie konnte nicht gespeichert werden. Ist sie noch in einem anderen " \
                           "Programm geöffnet?"
        except OSError as e:
            result.error = f"Konnte nicht gespeichert werden: {e.strerror or e}"
        except Exception as e:
            diagnose.record(e)
            result.error = f"Unerwarteter Fehler ({type(e).__name__}). Es wurde nichts gespeichert."
        results.append(result)
        progress(i + 1)
    return results


def _stored(value) -> str:
    """Ein Zellwert, wie er auch in Pivot-Tabellen, Filtern und Diagrammen der Datei steht."""
    if isinstance(value, (date, datetime)):
        return value.isoformat()[:10]
    return str(int(value)) if isinstance(value, float) and value.is_integer() else str(value)


def _apply_tables(file: SourceFile, edits: dict[int, dict[tuple[int, int], str]], text_fn,
                  value_map: dict[str, str], strip: bool = False) -> tuple[bytes, list[list] | None, list[str]]:
    """edits: Tabellennummer -> {(Zeile, Spalte): Text}"""
    if file.csv_format:
        cells = edits.get(0, {})
        rows = [[cells[(r, c)] if (r, c) in cells else text_fn(v) for c, v in enumerate(row)]
                for r, row in enumerate(file.tables[0].rows)]
        return b"", rows, []
    named = {file.tables[i].name: {f"{get_column_letter(c + 1)}{r + 1}": t
                                   for (r, c), t in cells.items()} for i, cells in edits.items()}
    data, notes = xlsx_rewrite.rewrite(file.data, named, text_fn, value_map, strip)
    return data, None, notes


def row_address(table: Table, r: int, book: address.Book, learn: bool = False) -> dict[tuple[int, int], str]:
    """Adressspalten einer Zeile. Liefert die neuen Zelltexte (leer beim Lernen)."""
    cols, cells = table.address_cols, table.rows[r]
    values = {}
    for kind, c in cols.items():
        value = cells[c] if c < len(cells) else None
        text = str(int(value)).zfill(5) if kind == "plz" and isinstance(value, (int, float)) else str(value or "").strip()
        if text and not is_placeholder(text) and kind not in ("plz", "house") or text and any(x.isdigit() for x in text):
            values[kind] = text
    out: dict[tuple[int, int], str] = {}

    def handle(street: str, plz: str, city: str, kinds: dict[str, str]) -> None:
        if learn:
            book.learn(street, plz, city)
        elif book.active(entry := book.lookup(street, plz, city)):
            for column, kind in kinds.items():
                out[(r, cols[column])] = book.render(entry, kind) if kind else "–"

    if "full" in values and not any(f.street for f in address.find(values["full"])):
        handle(values["full"], "", "", {"full": "Adresse"})     # ungewöhnliche Schreibweise: ganze Zelle
    parts = {k: v for k, v in values.items() if k != "full"}
    if parts:
        plz, city = parts.get("plz", ""), parts.get("city", "")
        if "place" in parts:
            m = re.match(r"\s*((?:[A-Z]{1,2}-)?\d{4,5})?\s*(.*)", parts["place"])
            plz, city = m[1] or "", m[2]
        street = " ".join(parts[k] for k in ("street", "house") if k in parts)
        handle(street, plz, city, {k: {"street": "Straße", "house": "", "plz": "PLZ", "city": "Stadt", "place": "Ort"}[k]
                                   for k in parts})
    return out


def row_details(table: Table, r: int, book: details.DetailBook, learn: bool = False) -> dict[tuple[int, int], str]:
    """Geburtsdaten, Telefon- und Versichertennummern einer Tabellenzeile."""
    out: dict[tuple[int, int], str] = {}
    gone, own = table.removed, {c.index: c.kind for c in table.columns if custom.is_custom(c.kind)}
    for c, value in enumerate(table.rows[r]):
        kind = table.detail_cols.get(c)
        if c in own and value is not None:                              # Spalte mit einer eigenen Angabe: jeder Eintrag
            shown = tables.iso_date(value) if not isinstance(value, (str, int, float)) else (table.shown(r, c) or "").strip()
            key = custom.key(shown)
            if key and not Project.is_code(shown) and not (is_placeholder(shown) and not any(x.isdigit() for x in shown)):
                if learn:
                    book.learn(own[c], shown, key)
                elif new := book.replacement(own[c], key):
                    out[(r, c)] = new
            continue
        if value is None or not book.on or c in gone:
            continue
        if iso := tables.iso_date(value) if not isinstance(value, str) else "":
            if kind == details.BIRTH or iso in book.births:         # echtes Datum in der Zelle
                shown, key, kind = value.strftime("%d.%m.%Y"), iso, details.BIRTH
            else:
                continue
        elif kind and kind != details.BIRTH:
            shown = str(int(value)) if isinstance(value, float) and value.is_integer() else str(value).strip()
            least = {details.ACCOUNT: 6, details.BANK: 0, details.MANDATE: 1}.get(kind, 4)      # "Konto 4400" ist ein Buchungskonto
            if not shown or sum(x.isdigit() for x in shown) < least:
                continue
            key = details.normal(kind, shown)
            if kind == details.ACCOUNT and shown.replace(" ", "").isdigit():
                # Bankleitzahl daneben: dasselbe Konto wie in der IBAN
                near = next((str(table.rows[r][b]) for b in (c - 1, c + 1) if 0 <= b < len(table.rows[r])
                             and table.detail_cols.get(b) == details.BANK and table.rows[r][b]), "")
                key = details.account_key(near, shown)
        elif kind == details.BIRTH and isinstance(value, str):
            shown, key = value.strip(), details.normal(kind, value)
        else:
            continue
        if learn:
            book.learn(kind, shown, key)
        elif new := book.replacement(kind, key):
            out[(r, c)] = new
    return out


def _joint_names(pieces: list[tuple[str | None, str]]) -> list[tuple[str | None, str]]:
    """Gemeinschaftskonto "AICHINGER MAX U. ANNA": Anna bekommt den Nachnamen dazu."""
    names = [n for n, _ in pieces if n]
    if len(names) < 2 or len(words(names[0])) < 2:
        return pieces
    first = parse_name(nameorder.with_comma(names[0]) if nameorder.vote(names[0]) == nameorder.LAST_FIRST else names[0])
    return [(f"{first.last}, {n.strip()}" if n and n != names[0] and len(words(n)) == 1 and first_name_gender(n.strip()) is not None
             else n, text) for n, text in pieces]


def _cell_blocks(file: SourceFile) -> list[CellBlock]:
    """Texte aus Spalten, die nach Namen durchsucht werden sollen."""
    out: list[CellBlock] = []
    for n, table in enumerate(file.tables):
        wanted = [c.index for c in table.columns if c.kind == TEXT]
        whole = [c for c in table.purpose_cols if c in wanted] if len(table.purpose_cols) > 1 else []
        for r in range(table.data_start, len(table.rows)) if wanted else ():
            parts = [_join_purpose(table, r, whole)] if whole else []
            parts += [(t, [(c, 0, len(t))]) for c in wanted if c not in whole and (t := table.text(r, c))]
            for text, places in parts:
                if text.strip():
                    out.append(CellBlock(Block(f"Tabelle {n}", len(out), _readable_case(text), PURPOSE if table.bank else None), n, r, places))
    return out


def _places(text: str, value: str) -> list[tuple[int, int]]:
    """Stellen, an denen `value` als ganzes Wort steht; im Text darf dazwischen ein Zeilenumbruch liegen."""
    pattern = r"\s+".join(map(re.escape, value.split()))
    return [m.span() for m in re.finditer(rf"(?<![\w-]){pattern}(?![\w-])", text)] if pattern else []


def _prose(file: SourceFile) -> list[Block]:
    """Texte, in denen auch Firmen gesucht werden: Dokumente und durchsuchte Textspalten."""
    return file.blocks if file.blocks is not None else [c.block for c in file.cell_blocks]


_FORM_CASE = {f.lower(): f for f in ("GmbH", "mbH", "KG", "AG", "OHG", "UG", "GbR", "SE", "eG", "e.K.", "e.V.")}
_FORMS = re.compile(r"(?<![\w.-])(?:" + "|".join(map(re.escape, sorted(_FORM_CASE, key=len, reverse=True))) + r")(?![\w-])", re.I)


def _readable_case(text: str) -> str:
    """Banken schreiben oft GROSS, das Sprachmodell braucht "Max Aichinger". Die Länge bleibt gleich."""
    letters = [c for c in text if c.isalpha()]
    if len(letters) < 6 or sum(c.isupper() for c in letters) < 0.8 * len(letters):
        return text
    titled = _FORMS.sub(lambda m: _FORM_CASE[m.group().lower()], text.lower().title())
    return titled if len(titled) == len(text) else text


def _join_purpose(table: Table, r: int, cols: list[int]) -> tuple[str, list[tuple[int, int, int]]]:
    """Verwendungszweck so zusammensetzen, wie er gemeint war: Wörterbuch entscheidet über das Leerzeichen."""
    from .detect import model
    known = lambda w: model().vocab.has_vector(w) or model().vocab.has_vector(w.lower()) or model().vocab.has_vector(w.title())
    text, places = "", []
    for c in cols:
        part = table.text(r, c) or ""
        if not part:
            continue
        if places and not text.endswith(" ") and not part.startswith(" "):
            a, b = re.search(r"[^\W\d_]*$", text).group(), re.match(r"[^\W\d_]*", part).group()
            full = places[-1][2] - places[-1][1] >= 27
            inside = full and (a and b and (known(a + b) or not (known(a) and (known(b) or b[0].isupper() and not a.isupper())))
                               or not a and not b and text[-1:] in "0123456789/-." and part[:1].isdigit())
            text += "" if inside else " "
        places.append((c, len(text), len(text) + len(part)))
        text += part
    return text, places


def row_purpose(table: Table, r: int, find_spans) -> dict[tuple[int, int], str]:
    """Ersetzungen im zusammengesetzten Verwendungszweck auf die einzelnen Spalten zurückverteilen."""
    found: dict[int, list[Span]] = {}
    for text, places in table.purposes(r):
        for b, e, new in find_spans(text) if text else ():
            parts = [(c, (max(b, start) - start, min(e, end) - start, new if start <= b < end else ""))
                     for c, start, end in places if b < end and start < e]
            if not any(s[0] < y and x < s[1] for c, s in parts for x, y, _ in found.get(c, [])):
                for c, span in parts:
                    found.setdefault(c, []).append(span)
    return {(r, c): apply_spans(table.text(r, c) or "", spans) for c, spans in found.items()}


def _merge(first: list[Span], second: list[Span]) -> list[Span]:
    """`first` hat Vorrang ("Max-Müller-Straße 5" ist eine Adresse, keine Person)."""
    return first + [s for s in second if not any(s[0] < e and b < s[1] for b, e, _ in first)]


def _outside(span: Span, fixed: list[Span]) -> list[Span]:
    """Ragt ein Name über eine andere Ersetzung hinaus, wird der Rest trotzdem ersetzt."""
    start, end, new = span
    for b, e, _ in fixed:
        if b <= start < e < end:
            start = e
        elif start < b < end <= e:
            end = b
    return [(start, end, new)]


def pseudonymize(scan: Scan, project: Project, folder: Path, progress=lambda i: None) -> list[FileResult]:
    """`project` ist das fertig zugeordnete (und schon gespeicherte) Projekt."""
    index = project.real_index()
    unclear: set[str] = set()

    def render(pids: tuple[int, ...]) -> str:
        if len(pids) > 1:
            unclear.add(project.pseudonyms(pids))
        return project.pseudonyms(pids)

    book, more, firms = scan.book, scan.details, scan.firms

    def fixed_spans(text: str) -> list[Span]:
        return _merge(firms.rule_spans(text), _merge(more.spans(text), book.spans(text)))

    def all_spans(text: str) -> list[Span]:
        return _merge(_merge(fixed_spans(text), firms.name_spans(text, firms.text_mode)), index.spans(text, render))

    def text_fn(text: str) -> str:
        spans = all_spans(text)
        return apply_spans(text, spans) if spans else text

    cells: dict[int, list[CellHit]] = {}
    for hit in scan.cells:
        cells.setdefault(id(hit.file), []).append(hit)
    hits: dict[int, list[Hit]] = {}
    for file, hit in scan.hits:
        hits.setdefault(id(file), []).append(hit)

    def convert(file: SourceFile, result: FileResult):
        unclear.clear()
        relative = _out_name(file, text_fn)
        if file.blocks is not None:
            found = [h for h in hits.get(id(file), []) if h.ref and h.ref.pid is not None]
            spans = _document_spans(file, found, project, index, render, scan)
            result.replaced = sum(map(len, spans.values()))
            result.person_ids = {h.ref.pid for h in found}
            rows, notes, persons = None, [], {h.ref.pid for h in found}
            if file.is_pdf:
                data = pdf.rewrite(file.data, file.blocks, spans, text_fn, file.manual, project.strip_metadata)
                texts = pdf.all_texts(data, file.blocks, spans, file.manual)
            else:
                data, notes = docx.rewrite(file.data, spans, text_fn, project.strip_metadata)
                texts = docx.all_texts(data)
        else:
            edits, value_map = _table_edits(file, cells.get(id(file), []), project, result)
            if book.mode != address.KEEP or more.on:
                for n, table in enumerate(file.tables):
                    for r in range(table.data_start, len(table.rows)):
                        for cell, new in (row_address(table, r, book) | row_details(table, r, more)).items():
                            edits.setdefault(n, {}).setdefault(cell, new)
                            value_map.setdefault(_stored(table.rows[r][cell[1]]), new)
                            result.replaced += 1
            result.person_ids = {s.ref.pid for h in cells.get(id(file), []) for s in h.segments
                                 if s.ref and s.ref.pid is not None}
            for n, table in enumerate(file.tables):
                for r in range(table.data_start, len(table.rows)) if len(table.purpose_cols) > 1 else ():
                    changed = row_purpose(table, r, all_spans)
                    edits.setdefault(n, {}).update(changed)
                    result.replaced += bool(changed)
            found = [h for h in hits.get(id(file), []) if h.ref and h.ref.pid is not None]
            result.person_ids |= {h.ref.pid for h in found}
            result.replaced += _text_columns(file, found, project, fixed_spans, lambda text: index.spans(text, render), scan, edits)
            result.replaced += _company_edits(scan, file, edits, value_map)
            for n, table in enumerate(file.tables):
                for c in table.removed:
                    for r in range(table.data_start, len(table.rows)):
                        if c < len(table.rows[r]) and table.rows[r][c] not in (None, ""):
                            edits.setdefault(n, {})[(r, c)] = ""
                            value_map[_stored(table.rows[r][c])] = address.BAR
            data, rows, notes = _apply_tables(file, edits, text_fn, value_map, project.strip_metadata)
            texts = _csv_texts(rows, file.tables[0]) if rows is not None else xlsx_rewrite.all_texts(data)
            persons = set(project.persons)
        result.leaks, result.hints = check(texts, relative, project, persons, scan)
        result.hints += notes
        result.hints += [f"Nicht eindeutig, wer gemeint ist: „{u}“" for u in sorted(unclear)]
        return data, rows, relative

    return _export(scan.files, folder, OWN_FOLDERS[0], progress, convert, project.files)


def preview_bars(scan: Scan, project: Project, file: SourceFile, skip: set[int]) -> dict[int, list[pdf.Bar]]:
    """Balken je PDF-Seite, wie sie beim Speichern entstehen. `skip` = abgewählte Personen.

    Abgewählte Adressen und andere Angaben stehen in `scan.book.skipped` und `scan.details.skipped`.
    """
    found = [h for f, h in scan.hits if f is file and h.ref and h.ref.pid is not None and h.ref.pid not in skip]
    index = project.real_index()

    def render(pids: tuple[int, ...]) -> str:
        return project.pseudonyms(pids)

    spans = _document_spans(file, found, project, index, render, scan)
    if skip:                            # abgewählte Personen auch nicht über den Textabgleich
        names = {project.pseudonym(p) for p in skip}
        spans = {k: [s for s in v if s[2] not in names] for k, v in spans.items()}
    return pdf.page_bars(file.blocks, spans)


def _hit_code(hit: Hit, project: Project) -> str:
    """Pseudonym für einen Fund im Text: "Frau Schmidt" -> "Frau Winterfeld"."""
    person, kind, name = project.persons[hit.ref.pid], hit.kind, parse_name(hit.raw)
    if kind == FULL and project.style == STYLE_FAKE and len(name.tokens) == 1 and name.tokens[0] in person.name.last_tokens:
        kind = LAST
    return project.pseudonym(person.id, kind)


def _together(own: list[Span], fixed: list[Span], firms: list[Span], known: list[Span]) -> list[Span]:
    """Namen `own` und `known`, Firmen und übrige Angaben `fixed` ohne Überschneidung zusammenführen."""
    fixed = _merge(fixed, [f for f in firms if not any(b <= f[0] and f[1] <= e and e - b > f[1] - f[0] for b, e, _ in own)])    # "Holtkötter" in "Bernd Holtkötter"
    return _merge(fixed, [s for span in own for s in _outside(span, fixed)] + [s for s in known if not any(s[0] < e and b < s[1] for b, e, _ in own)])


def _text_columns(file: SourceFile, found: list[Hit], project: Project, fixed_spans, known_spans, scan: Scan, edits: dict) -> int:
    """Gefundene Namen und alles Übrige in durchsuchten Textspalten ersetzen."""
    count, by_block = 0, {}
    for hit in found:
        by_block.setdefault(id(hit.block), []).append((hit.start, hit.end, _hit_code(hit, project)))
    for cell in file.cell_blocks:
        table = file.tables[cell.table]
        text = cell.block.text
        spans = _together(by_block.get(id(cell.block), []), fixed_spans(text), scan.document_firms(file, cell.block), known_spans(text))
        for c, start, end in cell.places if spans else ():
            mine = [(max(b, start) - start, min(e, end) - start, new if start <= b < end else "") for b, e, new in spans if b < end and start < e]
            if mine:
                edits.setdefault(cell.table, {})[(cell.row, c)] = apply_spans(table.text(cell.row, c) or "", mine)
        count += len(spans)
    return count


def _company_edits(scan: Scan, file: SourceFile, edits: dict, value_map: dict[str, str]) -> int:
    count, number = 0, {id(t): n for n, t in enumerate(file.tables)}
    for cell in scan.company_cells:
        key = companies.company_key(cell.name)
        if cell.file is not file or cell.mode == companies.KEEP or key in scan.firms.skipped:
            continue
        new = address.BAR if cell.mode == companies.BLACK else scan.firms.render(key, cell.mode)
        edits.setdefault(number[id(cell.table)], {})[(cell.row, cell.col)] = new
        value_map.setdefault(cell.table.shown(cell.row, cell.col) or "", new)
        count += 1
    return count


def _table_edits(file: SourceFile, cell_hits: list[CellHit], project: Project, result: FileResult):
    edits: dict[int, dict[tuple[int, int], str]] = {}
    value_map: dict[str, str] = {}
    table_no = {id(t): n for n, t in enumerate(file.tables)}
    for hit in cell_hits:
        out, changed = "", False
        for seg in hit.segments:
            if seg.ref is None or seg.ref.pid is None:
                out += seg.text
                continue
            lead = seg.text[:len(seg.text) - len(seg.text.lstrip())]
            trail = seg.text[len(seg.text.rstrip()):]
            out += lead + project.pseudonym(seg.ref.pid, hit.kind) + trail
            changed, result.replaced = True, result.replaced + 1
        if changed:
            edits.setdefault(table_no[id(hit.table)], {})[(hit.row, hit.col)] = out
            original = hit.table.text(hit.row, hit.col) or ""
            if value_map.setdefault(original, out) != out:
                value_map[original] = "Person"      # mehrdeutig, z. B. nur Vorname
    return edits, value_map


def _document_spans(file: SourceFile, found: list[Hit], project: Project, index, render, scan: Scan):
    addresses, more_spans = scan.book.block_spans(file.blocks), scan.details.block_spans(file.blocks)
    spans: dict[tuple[str, int], list[Span]] = {}
    for hit in found:
        spans.setdefault((hit.block.part, hit.block.index), []).append(
            (hit.start, hit.end, _hit_code(hit, project)))
    # Namen, die erst durch eine andere Datei bekannt wurden
    for block in file.blocks:
        place = (block.part, block.index)
        fixed = _merge(scan.firms.rule_spans(block.text), _merge(more_spans.get(place, []), addresses.get(place, [])))
        both = _together(spans.get(place, []), fixed, scan.document_firms(file, block), index.spans(block.text, render))
        if both:
            spans[place] = both
    return spans


def _csv_texts(rows: list[list], table: Table | None = None):
    if table and len(table.purpose_cols) > 1:           # auch über die Spaltengrenzen hinweg prüfen
        whole = Table("", rows, purpose_cols=table.purpose_cols)
        for r in range(len(rows)):
            for text, _ in whole.purposes(r):
                yield f"Zeile {r + 1}, Verwendungszweck", text
    for r, row in enumerate(rows):
        for c, value in enumerate(row):
            yield f"Zeile {r + 1}, Spalte {c + 1}", value


def check(texts, relative: Path, project: Project, persons: set[int],
          scan: Scan | None = None) -> tuple[list[str], list[str]]:
    """Endkontrolle der fertigen Datei: Sind noch echte Namen darin?

    Liefert (volle Namen, einzelne Nachnamen der Personen `persons`).
    """
    index, fakes = project.real_index(), project.fake_index()
    ignored = set(project.ignored)
    single = set()
    for pid in persons:
        person = project.persons[pid]
        for name in [person.name] + [parse_name(a) for a in person.aliases]:
            single |= {t for t in name.last_tokens
                       if len(t) > 2 and t not in ("von", "van", "der", "den", "del", "zur", "zum")}
    leaks: dict[str, None] = {}
    hints: dict[str, None] = {}
    pages: dict[str, list[str]] = {}
    for where, text in itertools.chain([("Dateiname", str(relative))], texts):
        if not text or len(text) < 3:
            continue
        pages.setdefault(where, []).append(text)
        for start, end, _, _ in index.find(text):
            leaks[f"{where}: „{text[start:end]}“"] = None
        if scan is not None:
            for found in [f"Adresse „{a}“" for a in scan.book.remaining(text)] + scan.details.remaining(text) \
                    + [f"Firma „{text[s:e]}“" for s, e, _ in scan.firms.name_spans(text, scan.firms.text_mode)] \
                    + [f"Text „{text[s:e]}“" for s, e, _ in scan.firms.rule_spans(text)]:
                hints[f"{where}: {found} kommt noch vor."] = None
        rest = fakes.replace(text, lambda _: "")
        if parse_name(rest).key in ignored:
            continue
        for match in WORD.finditer(rest):
            word = fold(match.group())
            hit = word in single or word.endswith("s") and word[:-1] in single
            # Kleingeschriebenes ("klein", "lang") nur in E-Mail-Adressen beachten
            if hit and (match.group()[0].isupper() or "@" in rest):
                hints[f"{where}: Nachname „{match.group()}“ kommt noch vor."] = None
    for where, parts in pages.items() if scan is not None else ():      # Werte, die über einen Absatz hinausgehen: umgebrochene IBAN
        for found in scan.details.remaining("\n".join(parts)) if len(parts) > 1 else ():
            hints.setdefault(f"{where}: {found} kommt noch vor.".replace("\n", " "))
    return list(leaks), list(hints)


# ---- Rückweg -------------------------------------------------------------
def restore(files: list[SourceFile], project: Project, folder: Path,
            progress=lambda i: None) -> list[FileResult]:
    """Pseudonyme wieder durch die echten Namen ersetzen (beide Stile)."""
    by_last = project.person_by_fake_last()

    def convert(file: SourceFile, result: FileResult):
        if file.is_pdf:
            raise FileProblem("Geschwärzte PDFs lassen sich nicht zurückübersetzen, der Text darunter "
                              "ist gelöscht. Bitte das Original verwenden. Wer hinter einem Pseudonym "
                              "steht, zeigt „Bekannte Namen“.")

        def text_fn(text: str) -> str:
            spans = project.restore_spans(text)
            result.replaced += len(spans)
            return apply_spans(text, spans) if spans else text

        relative, rows = _out_name(file, text_fn), None
        result.replaced = 0
        if file.blocks is not None:
            spans = {(b.part, b.index): found for b in file.blocks
                     if (found := project.restore_spans(b.text))}
            data, notes = docx.rewrite(file.data, spans, text_fn)
            result.replaced += sum(map(len, spans.values()))
        else:
            data, rows, notes = _apply_tables(file, _first_names(file, by_last), text_fn, {})
        result.hints += notes
        if not result.replaced:
            result.hints.append("Keine Pseudonyme dieses Projekts gefunden.")
        return data, rows, relative

    return _export(files, folder, OWN_FOLDERS[1], progress, convert)


def _first_names(file: SourceFile, by_last: dict[str, tuple[str, Person]]):
    """Getrennte Spalten: Ersatz-Vornamen sind nicht einmalig, daher über den Nachnamen suchen."""
    edits: dict[int, dict[tuple[int, int], str]] = {}
    for n, table in enumerate(file.tables):
        first = next((c.index for c in table.columns if c.kind == FIRST), None)
        last = next((c.index for c in table.columns if c.kind == LAST), None)
        if first is None or last is None:
            continue
        for r in range(table.data_start, len(table.rows)):
            name = parse_name((table.text(r, last) or "") + ",")
            fake_first, person = by_last.get(" ".join(name.last_tokens), ("", None))
            if person and person.first and fold(table.text(r, first) or "") == fold(fake_first):
                edits.setdefault(n, {})[(r, first)] = person.first
    return edits
