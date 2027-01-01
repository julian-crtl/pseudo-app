"""Tabellen einlesen (xlsx, xls, csv) und Namensspalten am Titel erkennen."""
from __future__ import annotations

import csv
import io
import re
from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path

import openpyxl
import xlrd
from openpyxl.utils import get_column_letter

from . import nameorder
from .names import fold, is_placeholder, words
from .project import FIRST, FULL, LAST

NONE = "none"
SWAPPED = "swapped"         # ganzer Name, Nachname steht ohne Komma vorn: "Müller Max"
TEXT = "text"               # Freitext, in dem nach Namen gesucht wird
COMPANY = "company"         # jeder Eintrag ist eine Firma
REMOVE = "remove"           # Inhalt der Spalte wird geleert
NAMES = (FULL, SWAPPED, FIRST, LAST)
TABLE_SUFFIXES = {".xlsx", ".xls", ".csv"}

_FULL = {"name", "namen", "vollername", "vollstaendigername", "vorundnachname", "vorundzuname",
         "vornameundnachname", "vornamenachname", "vornamename", "namevorname", "nachnamevorname",
         "nameundvorname", "nachnameundvorname", "nachundvorname", "personenname", "kundenname",
         "mitarbeitername", "patientenname", "teilnehmername", "fullname", "nameperson"}
_FIRST = {"vorname", "vornamen", "rufname", "firstname"}
_LAST = {"nachname", "nachnamen", "familienname", "zuname", "lastname", "surname"}
_ROLE = re.compile(
    r"(?:kund|mitarbeiter|teilnehmer|patient|klient|mandant|ansprechpartner|person|bewerber|"
    r"betreuer|sachbearbeiter|vertreter|angestellte|schueler|mitglied|mieter|inhaber|"
    r"geschaeftsfuehrer|kontaktperson|versicherte|proband|empfaenger|auftraggeber|bearbeiter)"
    r"(?:e|er|in|innen|n|en|r)*")
_BIRTH = re.compile(r"geb(?:urts)?(?:datum|tag|dat|tage)?|geboren(?:am)?|dob|birthday|dateofbirth")
# Adressspalten: Titel -> Art
_ADDRESS = {**dict.fromkeys(("strasse", "strassehausnummer", "strassehausnr", "strassenr", "strasseundhausnummer",
                             "strasseundnr", "strassenname"), "street"),
            **dict.fromkeys(("hausnummer", "hausnr", "hnr"), "house"), **dict.fromkeys(("plz", "postleitzahl"), "plz"),
            **dict.fromkeys(("ort", "wohnort", "stadt"), "city"), **dict.fromkeys(("plzort", "plzundort", "plzwohnort"), "place"),
            **dict.fromkeys(("adresse", "anschrift", "wohnadresse", "wohnanschrift", "postanschrift", "privatadresse",
                             "privatanschrift"), "full")}
_PHONE = re.compile(r"(?:tel|telefon|fon|mobil|mobiltelefon|mobilfunk|handy|fax|telefax|festnetz|rufnummer|durchwahl)"
                    r"(?:nr|nummer|privat|dienstlich|mobil|festnetz)*")
_INSURANCE = re.compile(r"(?:versicherten|(?:kranken|sozial|renten)?versicherungs|mitglieds|vers|kv|sv|rv)(?:nr|nummer)|kvnr|rvnr|svnr|vnr")
_ACCOUNT = re.compile(r".*iban.*|(?:ag|qk|gegen|auftraggeber|empfaenger)?(?:konto|kto)(?:nr|nummer)?|kreditkarte(?:nnummer)?")
_BANK = re.compile(r"(?:ag|qk)?(?:blz|bic|bankleitzahl)|bicswift(?:code)?|swift(?:code|bic)?")
_CREDITOR = re.compile(r"glaeubiger(?:id|identifikation(?:snummer)?)?|creditorid")
_MANDATE = re.compile(r"mandats?(?:referenz|ref|nr|nummer)")
_PURPOSE_LIKE = re.compile(r".*(?:vwz|verwendungszweck).*|kommentar|notiz|bemerkung")
_COUNTERPARTY = re.compile(r"(?:splittbuchung)?(?:ag|auftraggeber|empfaenger|beguenstigter?|zahlungs(?:pflichtiger?|empfaenger(?:in)?|beteiligter?))+(?:in)?(?:name)?|"
                           r"name(?:auftraggeber|empfaenger|zahlungsbeteiligter|gegenkonto|beguenstigter?|zahlungspflichtiger?)+")
_AMOUNT = re.compile(r"betrag.*|umsatz.*|origbtg|soll|haben")
_PURPOSE = {"vwz", "verwendungszweck", "verwendungszweckzeile"}
_GENDER = {"geschlecht", "gender", "sex", "anrede"}
_OTHER = re.compile(r"(?:geb|geburt|datum|adresse|strasse|ort|plz|telefon|tel|mail|email|betrag|"
                    r"nr|nummer|id|bemerkung|notiz|status|alter|preis|summe|land|stadt).*")
_NOT_PERSON = re.compile(r"(?:firm|datei|produkt|projekt|strass|orts|artikel|kurs|blatt|marke|"
                         r"unternehmen|abteilung|bank|stadt|land).*")


def normalize_header(text) -> str:
    return "".join(w for w in words(fold(str(text))) if not w.isdigit()) if text is not None else ""


def classify_header(text) -> str | None:
    """full/first/last, "gender", "birth", "maybe" (unsicher), "other" (bekannt, kein Name) oder None."""
    h = normalize_header(text)
    if not h or len(h) > 40:
        return None
    if h in _FULL:
        return FULL
    if h in _FIRST:
        return FIRST
    if h in _LAST:
        return LAST
    if h in _GENDER:
        return "gender"
    if _BIRTH.fullmatch(h):
        return "birth"
    if _ROLE.fullmatch(h):
        return FULL
    if "name" in h and not _NOT_PERSON.match(h):
        return "maybe"
    if _OTHER.fullmatch(h):
        return "other"
    return None


def iso_date(value) -> str:
    if isinstance(value, (date, datetime)):
        return value.strftime("%Y-%m-%d")
    if isinstance(value, str):
        if m := re.match(r"\s*(\d{4})-(\d{2})-(\d{2})", value):
            return "-".join(m.groups())
        if m := re.fullmatch(r"\s*(\d{1,2})[./](\d{1,2})[./](\d{2}|\d{4})\s*", value):
            day, month, year = map(int, m.groups())
            if year < 100:
                year += 2000 if year <= date.today().year % 100 else 1900
            try:
                return date(year, month, day).isoformat()
            except ValueError:
                return ""
    return ""


def looks_like_names(values: list[str]) -> bool:
    """Grober Hinweis: überwiegend 2–4 großgeschriebene Wörter ohne Ziffern."""
    texts = [v for v in values if v.strip()][:200]
    if len(texts) < 2:
        return False
    good = 0
    for t in texts:
        w = words(t)
        if 2 <= len(w) <= 4 and not any(c.isdigit() for c in t) and w[0][0].isupper() \
                and w[-1][0].isupper():
            good += 1
    return good / len(texts) >= 0.7


@dataclass
class Column:
    index: int              # 0-basiert
    header: str
    kind: str               # full / first / last / none
    sure: bool
    examples: list[str]
    note: str = ""
    ordered: bool = False   # Reihenfolge ist durch die Namen der Spalte belegt
    mixed: bool = False     # Reihenfolge von Vor- und Nachname wechselt innerhalb der Spalte
    known: bool = False     # Der Titel ist bekannt und meint keinen Namen ("Ort", "Status")
    remembered: bool = False    # in diesem Projekt schon einmal festgelegt
    judged: bool = False    # von assist.py entschieden, nicht vom Nutzer
    chosen: bool = False    # vom Nutzer umgestellt: gilt auch für die nächste Datei
    ask: str = ""           # Grund für eine Rückfrage


@dataclass
class Table:
    """Ein Tabellenblatt (oder eine CSV-Datei)."""
    name: str
    rows: list[list]
    hidden: bool = False
    header_row: int = -1    # -1 = keine Kopfzeile erkannt
    columns: list[Column] = field(default_factory=list)
    gender_col: int | None = None
    birth_col: int | None = None
    address_cols: dict[str, int] = field(default_factory=dict)      # Art -> Spalte
    purpose_cols: list[int] = field(default_factory=list)       # Verwendungszweck, von Banksoftware in Stücke geteilt
    bank: bool = False      # Umsatzliste einer Bank oder Banksoftware
    category_col: int | None = None
    firms: set[str] = field(default_factory=set)        # Einträge in Namensspalten, die laut großem Sprachmodell Firmen sind
    detail_cols: dict[int, str] = field(default_factory=dict)       # Spalte -> Art (Geburt, Telefon, Versicherung)

    @property
    def data_start(self) -> int:
        return self.header_row + 1

    def text(self, row: int, col: int) -> str | None:
        cells = self.rows[row]
        value = cells[col] if col < len(cells) else None
        return value if isinstance(value, str) else None

    def shown(self, row: int, col: int) -> str | None:
        """Wie `text`, aber auch für Zahlen: Kundennummer 4711 statt Firmenname."""
        value = self.rows[row][col] if col < len(self.rows[row]) else None
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            return str(int(value) if value == int(value) else value)
        return self.text(row, col)

    def about(self, row: int, skip: set[int] = frozenset(), limit: int = 4) -> list[str]:
        """Was sonst noch in der Zeile steht ("Ort: Ulm"), damit man Menschen auseinanderhalten kann. Persönliches zuerst."""
        header = self.rows[self.header_row] if self.header_row >= 0 else []
        telling = {*self.detail_cols, *self.address_cols.values()}
        found = []
        for c, value in enumerate(self.rows[row]):
            if c in skip or c == self.birth_col or value is None or isinstance(value, bool):
                continue
            shown = value.strftime("%d.%m.%Y") if isinstance(value, (date, datetime)) else self.shown(row, c) or ""
            shown = re.sub(r"\s+", " ", shown).strip()
            if shown:
                title = str(header[c]).strip() if c < len(header) and header[c] is not None else ""
                found.append((c not in telling, c, (f"{title}: " if title else "") + (shown if len(shown) <= 60 else shown[:59] + "…")))
        return [text for _, c, text in sorted(sorted(found)[:limit], key=lambda f: f[1])]

    def purposes(self, row: int) -> list[tuple[str, list[tuple[int, int, int]]]]:
        """Beide Lesarten: Ein Leerzeichen genau an der Trennstelle geht beim Export verloren."""
        tight, loose = self.purpose(row), self.purpose(row, loose=True)
        return [tight, loose] if loose[0] != tight[0] else [tight]

    def purpose(self, row: int, loose: bool = False) -> tuple[str, list[tuple[int, int, int]]]:
        """Zerteilten Verwendungszweck einer Zeile zusammensetzen: (Text, [(Spalte, Anfang, Ende)]).

        StarMoney trennt nach 27 Zeichen mitten im Wort. Kürzere Stücke enden an einer Wortgrenze.
        """
        cols = [c for c in self.purpose_cols if c not in self.removed]
        if len(cols) < 2:
            return "", []
        text, places = "", []
        for c in cols:
            if part := self.text(row, c):
                if places and (loose or places[-1][2] - places[-1][1] < 27) and not text.endswith(" "):
                    text += " "
                places.append((c, len(text), len(text) + len(part)))
                text += part
        return text, places

    @property
    def removed(self) -> set[int]:
        return {c.index for c in self.columns if c.kind == REMOVE}

    def rule_key(self, header: str) -> str:
        """Merkname einer Spaltenentscheidung. "Kommentar" in Bankdateien ist etwas anderes als anderswo."""
        return ("bank:" if self.bank else "") + normalize_header(header)

    def birth(self, row: int) -> str:
        """Geburtsdatum der Zeile als ISO-Datum oder ""."""
        if self.birth_col is None or self.birth_col >= len(self.rows[row]):
            return ""
        return iso_date(self.rows[row][self.birth_col])

    def set_kind(self, col: Column, kind: str) -> None:
        """Art einer Spalte festlegen; bei ganzen Namen gleich die Reihenfolge bestimmen."""
        col.kind, col.mixed, col.ordered = kind, False, False
        if kind == FULL:
            values = [v for r in range(self.data_start, len(self.rows)) if (v := self.text(r, col.index)) and v.strip()]
            order = nameorder.column_order(values, normalize_header(col.header))
            col.kind, col.mixed = SWAPPED if order == nameorder.LAST_FIRST else FULL, order is None
            col.ordered = order is not None and any(map(nameorder.vote, values))

    def detect(self, rules: dict[str, str], header_row: int | None = None) -> None:
        """`header_row`: Überschrift, die keine der Regeln erkannt hat."""
        best = 0
        self.columns, self.detail_cols, self.address_cols, self.purpose_cols = [], {}, {}, []
        self.gender_col = self.birth_col = None
        self.header_row = -1 if header_row is None else header_row
        for r, cells in enumerate(self.rows[:30] if header_row is None else []):
            score = sum(1 for c in cells if isinstance(c, str)
                        and (classify_header(c) or normalize_header(c) in rules))
            if score > best:
                best, self.header_row = score, r
        header = self.rows[self.header_row] if self.header_row >= 0 else []
        width = max((len(r) for r in self.rows), default=0)
        plain = [re.sub(r"\d", "", normalize_header(h)) for h in header]
        self.bank = any(h in _PURPOSE for h in plain) and any(_AMOUNT.fullmatch(h) for h in plain)
        self.category_col = plain.index("kategorie") if "kategorie" in plain else None
        for c in range(width):
            title = header[c] if c < len(header) and header[c] is not None else ""
            values = [v for r in range(self.data_start, len(self.rows))
                      if (v := self.text(r, c)) and v.strip()]
            found = classify_header(title)
            if found == "birth":
                self.detail_cols[c] = "birth"
            elif _PHONE.fullmatch(normalize_header(title)):
                self.detail_cols[c] = "phone"
            elif _INSURANCE.fullmatch(normalize_header(title)):
                self.detail_cols[c] = "insurance"
            for pattern, kind in ((_BANK, "bank"), (_ACCOUNT, "account"), (_CREDITOR, "creditor"), (_MANDATE, "mandate")):
                if c not in self.detail_cols and pattern.fullmatch(normalize_header(title)):
                    self.detail_cols[c] = kind
            if re.sub(r"\d", "", normalize_header(title)) in _PURPOSE:
                self.purpose_cols.append(c)
            if kind := _ADDRESS.get(normalize_header(title)):
                self.address_cols.setdefault(kind, c)
            if found == "gender" and self.gender_col is None:
                self.gender_col = c
            if found == "birth" and self.birth_col is None:
                self.birth_col = c
            if not values:
                continue
            col = Column(c, str(title).strip() or f"Spalte {get_column_letter(c + 1)}",
                         NONE, True, list(dict.fromkeys(values))[:3], known=found == "other")
            remembered = rules.get(self.rule_key(title)) if title else None
            if remembered:
                col.kind, col.note, col.remembered = remembered, "wie zuletzt gewählt", True
            elif self.bank and _COUNTERPARTY.fullmatch(plain[c] if c < len(plain) else ""):
                col.kind = FULL
            elif self.bank and _PURPOSE_LIKE.fullmatch(plain[c] if c < len(plain) else ""):
                if re.search("vwz|verwendungszweck", plain[c]):
                    col.kind, col.note = TEXT, "Namen und Firmen darin werden ersetzt"
                else:
                    col.kind, col.note = REMOVE, "enthält oft Namen, wird geleert"
            elif found in (FULL, FIRST, LAST):
                col.kind = found
            elif found == "maybe":
                col.sure = False
                col.kind = FULL if looks_like_names(values) else NONE
                col.note = "Titel klingt nach einem Namen – bitte prüfen"
            elif found is None and looks_like_names(values):
                col.sure = False
                col.note = "Inhalt sieht nach Namen aus – bitte prüfen"
            if col.kind in (FULL, SWAPPED):
                self.set_kind(col, FULL)
            self.columns.append(col)
        if not {"street", "plz", "place"} & self.address_cols.keys():
            self.address_cols.pop("city", None)     # "Ort" allein kann auch ein Filialort sein
        # Üblich im Deutschen: "Name" neben "Vorname" meint den Nachnamen.
        kinds = {c.kind for c in self.columns}
        if FIRST in kinds and LAST not in kinds:
            for col in self.columns:
                if normalize_header(col.header) in ("name", "namen") and not col.note:
                    col.kind = LAST


def name_cells(texts: list[list[str]]) -> dict[tuple[int, int], tuple[str, str | None]]:
    """Namenszellen einer Tabelle in einem Dokument: (Zeile, Spalte) -> (Art, ganzer Name).

    Erkennt Listen mit Kopfzeile ("Name | Ort") und Formulare ("Name: | Max Müller").
    """
    out: dict[tuple[int, int], tuple[str, str | None]] = {}
    kinds_of_name = (FULL, FIRST, LAST)
    if not texts:
        return out

    def mark(cells: dict[str, tuple[int, int]]) -> None:
        """cells: Art -> Zelle, alle zu einer Person"""
        text = lambda kind: texts[cells[kind][0]][cells[kind][1]].strip()
        pair = FIRST in cells and LAST in cells and FULL not in cells
        raw = f"{text(LAST)}, {text(FIRST)}" if pair else None
        for kind, cell in cells.items():
            out[cell] = (kind, raw)

    def kinds_of(labels: list[str]) -> list[str | None]:
        kinds = [classify_header(t) for t in labels]
        if FIRST in kinds and LAST not in kinds:
            kinds = [LAST if normalize_header(t) == "name" else k for t, k in zip(labels, kinds)]
        return kinds

    left = [r[0] if r else "" for r in texts]
    is_list = sum(classify_header(t) is not None for t in texts[0]) >= 2
    if not is_list and sum(classify_header(t) is not None for t in left) >= 2:      # Formular
        person: dict[str, tuple[int, int]] = {}
        for r, kind in enumerate(kinds_of(left)):
            if kind in kinds_of_name and len(texts[r]) > 1 and not is_placeholder(texts[r][1]):
                if kind in person:
                    mark(person)
                    person = {}
                person[kind] = (r, 1)
        mark(person)
        for r, kind in enumerate(kinds_of(left)):
            if kind == "birth" and len(texts[r]) > 1:
                out[(r, 1)] = ("birth", None)
        return out
    kinds = kinds_of(texts[0])                                          # Liste
    for r, cells in enumerate(texts[1:], 1):
        mark({k: (r, c) for c, (k, text) in enumerate(zip(kinds, cells))
              if k in kinds_of_name and not is_placeholder(text)})
        for c, kind in enumerate(kinds[:len(cells)]):
            if kind == "birth" and any(x.isdigit() for x in cells[c]):
                out[(r, c)] = ("birth", None)
    return out


# ---- Lesen ---------------------------------------------------------------
def read_xlsx(source) -> list[Table]:
    book = openpyxl.load_workbook(source, data_only=True)
    try:
        return [Table(ws.title, [list(r) for r in ws.iter_rows(values_only=True, min_row=1, min_col=1)],
                      hidden=ws.sheet_state != "visible") for ws in book.worksheets]
    finally:
        book.close()


def xls_to_xlsx(path: Path) -> bytes:
    """Altes .xls in .xlsx umwandeln (Werte, Datumsformate, Spaltenbreiten)."""
    old = xlrd.open_workbook(str(path), formatting_info=True)
    new = openpyxl.Workbook()
    new.remove(new.active)
    for sheet in old.sheets():
        ws = new.create_sheet(sheet.name)
        if sheet.visibility:
            ws.sheet_state = "hidden"
        for c, info in sheet.colinfo_map.items():
            if c < 256 and info.width:
                ws.column_dimensions[get_column_letter(c + 1)].width = info.width / 256
        for r in range(sheet.nrows):
            for c in range(sheet.ncols):
                cell = sheet.cell(r, c)
                if cell.ctype in (xlrd.XL_CELL_EMPTY, xlrd.XL_CELL_BLANK):
                    continue
                value, fmt = cell.value, None
                if cell.ctype == xlrd.XL_CELL_DATE:
                    try:
                        value = datetime(*xlrd.xldate_as_tuple(value, old.datemode))
                        fmt = "DD.MM.YYYY" if value.time().isoformat() == "00:00:00" \
                            else "DD.MM.YYYY HH:MM"
                    except (ValueError, xlrd.XLDateError):
                        pass
                elif cell.ctype == xlrd.XL_CELL_BOOLEAN:
                    value = bool(value)
                elif cell.ctype == xlrd.XL_CELL_ERROR:
                    value = xlrd.error_text_from_code.get(value, "#WERT!")
                target = ws.cell(r + 1, c + 1, value)
                if isinstance(value, str) and value.startswith("="):
                    target.data_type = "s"
                if fmt:
                    target.number_format = fmt
                font = old.font_list[old.xf_list[cell.xf_index].font_index]
                if font.bold:
                    target.font = openpyxl.styles.Font(bold=True)
    out = io.BytesIO()
    new.save(out)
    return out.getvalue()


@dataclass
class CsvFormat:
    encoding: str
    delimiter: str
    newline: str
    quoted: bool = False    # alle Felder in Anführungszeichen


def read_csv(path: Path) -> tuple[Table, CsvFormat]:
    data = path.read_bytes()
    if data[:2] in (b"\xff\xfe", b"\xfe\xff"):
        encoding = "utf-16"
    elif data[:3] == b"\xef\xbb\xbf":
        encoding = "utf-8-sig"
    else:
        try:
            data.decode("utf-8")
            encoding = "utf-8"
        except UnicodeDecodeError:
            encoding = "cp1252"
    text = data.decode(encoding, errors="strict" if encoding != "cp1252" else "replace")
    sample = [line for line in text.splitlines()[:20] if line.strip()]
    # Trennzeichen: das, welches in den meisten Zeilen gleich oft vorkommt.
    def score(d: str) -> tuple[int, int]:
        counts = [len(next(csv.reader([line], delimiter=d))) - 1 for line in sample]
        top = max(counts, default=0)
        return (counts.count(top) if top else 0, top)
    delimiter = max(";\t,|", key=score)
    rows = [list(r) for r in csv.reader(io.StringIO(text, newline=""), delimiter=delimiter)]
    return Table(path.name, rows), CsvFormat(
        encoding, delimiter, "\r\n" if "\r\n" in text else "\n",
        bool(sample) and all(line.startswith('"') and line.count(f'"{delimiter}"') == line.count(delimiter) > 0 for line in sample[:5]))


def write_csv(path: Path, rows: list[list], fmt: CsvFormat) -> None:
    try:        # ältere Zeichensätze kennen den schwarzen Balken nicht
        "█".encode(fmt.encoding)
    except UnicodeEncodeError:
        rows = [[v.replace("█", "X") if isinstance(v, str) else v for v in row] for row in rows]
    with open(path, "w", encoding=fmt.encoding, newline="", errors="replace") as f:
        csv.writer(f, delimiter=fmt.delimiter, lineterminator=fmt.newline,
                   quoting=csv.QUOTE_ALL if fmt.quoted else csv.QUOTE_MINIMAL).writerows(rows)
