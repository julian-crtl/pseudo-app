"""Eigene Angaben: Der Nutzer benennt, was außerdem ersetzt werden soll ("Kundennummer", "Beruf").

Gefunden werden sie über passende Spalten, über Beschriftungen und Beispiele und mit dem großen Sprachmodell (assist.py).
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from functools import lru_cache

from .address import BLACK, CODE
from .companies import clean_group
from .names import find_known, fold, is_placeholder, key

PREFIX = "eigen:"           # Art einer Spalte oder Angabe: "eigen:Kundennummer"
MAX_FIELDS = 12
# Übliche Kurzformen: Bezeichnungen in einer Zeile bedeuten dasselbe
_SAME = [set(line.split()) for line in (
    "bankleitzahl blz", "autokennzeichen kfzkennzeichen kennzeichen amtlkennzeichen amtlicheskennzeichen kfzkz", "kundennr kdnr kndnr", "aktenzeichen az aktennr",
    "fahrgestellnr fin fahrzeugidentnr fahrzeugidentifikationsnr", "email mail emailadresse mailadresse", "rechnungsnr renr rgnr rechnungnr",
    "vertragsnr vertragnr", "personalnr persnr", "steuernr stnr", "steuerid steueridentifikationsnr steueridnr identifikationsnr idnr", "patientennr patnr patientenid",
    "mitgliedsnr mitgliednr", "urkundennr urkundenrollennr urkundenrolle urnr", "chargennr charge chb chnr lotnr", "energieausweisnr registriernr",
    "bsnr betriebsstaettennr", "lanr arztnr lebenslangearztnr", "ustidnr ustid umsatzsteueridentifikationsnr umsatzsteuerid", "personalausweisnr ausweisnr",
    "grundbuchblatt blatt blattnr", "flurstueck flurstuecknr flst flstnr", "policennr versicherungsscheinnr versicherungsschein policenr", "wohnungsnr whgnr",
    "darlehensnr kreditnr darlehenskontonr", "depotnr depotkontonr", "mietvertragsnr mietvertragnr", "krankenkasse kostentraeger", "gehalt lohn arbeitsentgelt", "bestellnr auftragsnr", "beruf berufsbezeichnung taetigkeit")]
_NUMBER_NAME = re.compile(r".*(?:nr|zahl|zeichen|code|id|iban|bic|blz|kennung|ziffer|pin)$")


@dataclass
class Field:
    name: str
    examples: str = ""          # mit Strichpunkt getrennt
    mode: str = CODE            # CODE oder BLACK
    learned: list[str] = field(default_factory=list)    # vom Nutzer ergänzte echte Werte. Bleiben im Projekt, nie in einem Profil
    wrong: list[str] = field(default_factory=list)      # vom Nutzer abgelehnte Funde, ebenso

    @property
    def kind(self) -> str:
        return PREFIX + clean_group(self.name)

    @property
    def samples(self) -> list[str]:
        return list(dict.fromkeys([e.strip() for e in self.examples.split(";") if e.strip()] + self.learned))

    def teach(self, value: str) -> None:
        """Wert, den die App übersehen hat: gilt ab jetzt überall und als Beispiel."""
        value = re.sub(r"\s+", " ", value).strip()
        self.wrong = [w for w in self.wrong if key(w) != key(value)]
        if key(value) not in map(key, self.learned):
            self.learned.append(value)

    def reject(self, value: str) -> None:
        self.learned = [v for v in self.learned if key(v) != key(value)]
        if key(value) not in map(key, self.wrong):
            self.wrong.append(value)

    @property
    def exact(self) -> bool:
        """Immer am Aufbau zu erkennen: dafür braucht es kein Sprachmodell."""
        return plain(self.name) in ("mail", "email", "mailadresse", "emailadresse", "emailadr")

    @property
    def numeric(self) -> bool:
        """Enthält jeder Wert eine Ziffer?"""
        return all(re.search(r"\d", e) for e in self.samples) if self.samples else bool(_NUMBER_NAME.fullmatch(plain(self.name)))


def _empty(value: str) -> bool:
    return is_placeholder(value) and not any(c.isdigit() for c in value)


def shared(fields: list[Field]) -> list[Field]:
    """Ohne alles, was aus Dokumenten stammt: für Profile."""
    return [Field(f.name, f.examples, f.mode) for f in fields]


def is_custom(kind: str | None) -> bool:
    return bool(kind) and kind.startswith(PREFIX)


def title(kind: str) -> str:
    return kind.removeprefix(PREFIX).replace("_", " ")


def checked(data: object) -> list[Field]:
    """Aus einer Profildatei: nur gültige Einträge, sonst ValueError."""
    if not isinstance(data, list) or len(data) > MAX_FIELDS:
        raise ValueError
    out = []
    for d in data:
        if not isinstance(d, dict) or set(d) - {"name", "examples", "mode"} or not all(isinstance(v, str) for v in d.values()) \
                or d.get("mode", CODE) not in (CODE, BLACK) or not re.search(r"[^\W\d_]", d.get("name", "")):
            raise ValueError
        out.append(Field(d["name"].strip()[:40], d.get("examples", "")[:200], d.get("mode", CODE)))
    return out


def plain(text: str) -> str:
    """"Kunden-Nr." und "Kundennummer" werden gleich."""
    text = re.sub(r"[\W\d_]", "", fold(text))
    return re.sub(r"(?:nummer|nummern|no)$", "nr", text)


def _names(name: str) -> set[str]:
    base = plain(name)
    return {base} | {w for group in _SAME if base in group for w in group}


def _same(name: str, title_: str, loose: bool = False) -> bool:
    """`loose`: auch "Handelsregister" für Handelsregisternummer. Nur, wo der Wert daneben noch geprüft wird."""
    wanted, found = _names(name), plain(title_)
    if any(len(w) > 4 and found.endswith(w) for w in wanted) or loose and any(w.endswith("nr") and len(w) > 7 and found == w[:-2] for w in wanted):
        return True                                         # "Bruttogehalt", "Nettokaltmiete"
    return bool(found) and any(found == w or len(w) > 4 and found in (w + "e", w + "n", w + "en", w + "s") for w in wanted)


def for_header(fields: list[Field], header: str, loose: bool = False) -> Field | None:
    """Eigene Angabe, die eine Spalte laut Titel enthält: "Kunden-Nr. (alt)" -> Kundennummer."""
    parts = [header, *re.split(r"[/|(),:\n]", header)]
    return next((f for f in fields if any(_same(f.name, p, loose) for p in parts)), None)


def spreads(value: str) -> bool:
    """Eindeutig genug, um überall ersetzt zu werden? "7" oder "ja" gelten nur, wo sie gefunden wurden."""
    k = key(value)
    return len(k) >= (5 if any(c.isdigit() for c in k) else 4)


@lru_cache(maxsize=64)
def _label(name: str) -> re.Pattern:
    """Beschriftung im Text: "Kundennummer:", "Kunden-Nr."."""
    options = []
    for word in sorted(_names(name), key=len, reverse=True):
        stem = word.removesuffix("nr")
        letters = r"[-\s]?".join(stem) if len(stem) < 4 else _unfold(stem)
        options.append(letters + (r"s?[-.\s]{0,2}(?:nummer|nr\b\.?|no\b\.?)" if word.endswith("nr") else r"\b\.?"))
    first = re.sub(r"\s+", r"[-\\s]+", re.escape(name.strip()).replace(r"\ ", " "))
    return re.compile(rf"(?<![^\W_])(?:{first}|{'|'.join(options)}|[^\W\d_]*(?:{first}|{'|'.join(options)})(?=\s*:|\t))(?:e?n|[es])?(?!\w)", re.I)


def _unfold(word: str) -> str:
    """Muster, das auch Umlaute trifft: "taetigkeit" -> "t(?:ae|ä)tigkeit"."""
    return re.sub("ae|oe|ue|ss|e", lambda m: f"(?:{m[0]}|{dict(ae='ä', oe='ö', ue='ü', ss='ß', e='[éèê]')[m[0]]})", word)


_CODE_VALUE = re.compile(r"\s*(?:lautet|ist|war)?\s*[:=#]?\s*(?P<v>(?=[^\s,;]*\d|[A-ZÄÖÜ]{1,4}[- ][^\s,;]*\d)[^\W_](?:[^\W_]|[./-](?=[^\W_])|(?<=\d) (?=\d{2,}(?!\w|[.,/]\d))|(?<=[A-Z]) (?=\d))*)")
_WORD_VALUE = re.compile(r"\s*(?:[:=][ \t]*|\t\s*)(?P<v>[^\s,;:|](?:[^,;:|\n\t]|(?<=\d),(?=\d)){1,60}?)(?=\s*(?:,(?!\d)|[;|\n\t]|\.\s|\.?$))")
_AMOUNT = r"\d{1,3}(?:[.\s\u00a0]?\d{3})*(?:,\d\d|,-+)?(?:[ \u00a0]?(?:€|EUR|Euro|CHF|USD|%|‰|(?:kg|g|mg|m|cm|mm|km|m²|qm|kWh|l|ml|h)(?![\w²])))"
_AMOUNT_VALUE = re.compile(rf"\s*(?::|=|von|beträgt|betrug|ist|war|in Höhe von|[ \t])*\s*(?P<v>{_AMOUNT}|\d{{1,3}}(?:\.\d{{3}})*,\d\d)(?![\w])")
_IS_AMOUNT = re.compile(rf"(?:{_AMOUNT}|\d{{1,3}}(?:\.\d{{3}})*,\d\d)")         # Beträge und Messwerte


@lru_cache(maxsize=64)
def _shape(samples: tuple[str, ...]) -> re.Pattern | None:
    """Muster aus den Beispielen: "MS-AB 123" -> ein bis drei Großbuchstaben, Trenner, … Nur wenn Buchstaben und Ziffern vorkommen."""
    options = []
    for sample in samples:
        parts = re.findall(r"\d+|[^\W\d_]+|[\W_]+", sample)
        digits = sum(map(str.isdigit, sample))
        if digits >= 7 and not any(p.isalpha() for p in parts) and sum(p.strip() != "" and not p.isdigit() for p in parts) > 1:
            options.append("".join(rf"\d{{{len(p)}}}" if p.isdigit() else r"\s?" + re.escape(p.strip()) + r"\s?" for p in parts))     # "118/442/907-1"
            continue
        if not digits or not any(p.isalpha() for p in parts) or sum(map(str.isalnum, sample)) < 4:
            continue
        out = ""
        for p in parts:
            alike = {m for s in samples for m in re.findall(r"^[^\W\d_]+", s)}
            if p.isdigit():
                out += rf"\d{{1,{max(4, len(p) + 2)}}}" if any(not x.isalnum() for x in parts) else rf"\d{{{len(p)}}}"
            elif p.isalpha():
                fixed = len(samples) > 1 and alike == {p} and parts[0] == p
                out += re.escape(p) if fixed or not p.isupper() else rf"[A-ZÄÖÜ]{{1,{max(3, len(p))}}}" if len(p) <= 3 else rf"[A-ZÄÖÜ]{{{len(p)}}}"
            else:
                out += r"[-\s]\s?" if set(p) <= set("- ") else re.escape(p)
        options.append(out)
    return re.compile(rf"(?<![\w-])(?:{'|'.join(options)})(?![\w-]|[.,/]\d)") if options else None


def fits(field: Field, value: str) -> bool:
    """Sieht der Wert aus wie die Beispiele?"""
    shape = _shape(tuple(field.samples))
    return bool(shape and shape.fullmatch(value.strip()))


# Dafür kennt die App schon genaue Regeln samt Prüfziffer, siehe details.py
_BUILT_IN = {"account": "iban konto kontonr bankkonto bankverbindung kontoverbindung kreditkarte kreditkartennr", "bank": "bankleitzahl blz bic swift",
             "phone": "telefon telefonnr handy handynr mobilnr mobil fax faxnr rufnr", "birth": "geburtsdatum geburtstag geburtsdat",
             "insurance": "versichertennr krankenversichertennr versicherungsnr krankenversicherungsnr sozialversicherungsnr rentenversicherungsnr"}


@lru_cache(maxsize=64)
def _built_in(name: str) -> str | None:
    base = plain(name).removesuffix("en").removesuffix("s") if plain(name) not in " ".join(_BUILT_IN.values()).split() else plain(name)
    return next((kind for kind, names in _BUILT_IN.items() if base in names.split()), None)


@lru_cache(maxsize=64)
def _long_code(samples: tuple[str, ...]) -> re.Pattern | None:
    """Lange Codes aus Buchstaben und Ziffern wie IBAN oder Fahrgestellnummer: gleicher Aufbau, Leerzeichen und Umbrüche beliebig."""
    options = {r"[\s./-]{0,2}".join(r"\d" if c.isdigit() else "[A-ZÄÖÜ]" if c.isupper() else "[a-zäöüß]" for c in s if c.isalnum())
               for s in samples if len(key(s)) >= 10 and sum(c.isdigit() for c in s) >= 5 and any(c.isalpha() for c in s)}
    return re.compile(rf"(?<![\w-])(?:{'|'.join(options)})(?!\w)") if options else None


_MAIL = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")


def find(text: str, fields: list[Field]) -> list[tuple[int, int, str]]:
    """Ohne Sprachmodell: beschriftete Werte und solche, die wie die Beispiele aussehen. [(Anfang, Ende, Art)]"""
    out = _find(text, fields)
    if "\n" not in text:
        return out
    least = {f.kind: min((len(key(s)) for s in f.samples), default=0) for f in fields}
    kept = [i for i, c in enumerate(text) if c != "\n"] + [len(text)]
    tight = [(kept[a], kept[b - 1] + 1, k) for a, b, k in _find(text.replace("\n", ""), fields)]        # "MV-2024-" + "118"
    for start, end, kind in [*_find(text.replace("\n", " "), fields), *tight]:     # der Wert geht in der nächsten Zeile weiter
        same = [h for h in out if h[0] < end and start < h[1]]
        if "\n" in text[start:end] and all(h[2] == kind and len(key(text[h[0]:h[1]])) < least[kind] for h in same):
            out = [h for h in out if h not in same] + [(start, end, kind)]
    return sorted(out)


def _find(text: str, fields: list[Field]) -> list[tuple[int, int, str]]:
    from . import details
    out: list[tuple[int, int, str]] = []

    def add(start: int, end: int, kind: str) -> None:
        if key(text[start:end]) and not any(s < end and start < e for s, e, _ in out):
            out.append((start, end, kind))
    given = {key(s): f.kind for f in fields for s in f.samples if spreads(s) or s in f.learned}
    for start, end, found in find_known(text, given) if given else ():     # Beispiele sind oft echte Werte aus dem Dokument
        add(start, end, given[found])
    exact = {built: f.kind for f in fields if (built := _built_in(f.name))}
    for start, end, built, _ in details.find(text) if exact else ():
        if built in exact:
            add(start, end, exact[built])
    for f in fields:
        if f.exact:
            for m in _MAIL.finditer(text):
                add(*m.span(), f.kind)
    for f in fields:
        if code := _long_code(tuple(f.samples)):
            for m in code.finditer(text):
                add(*m.span(), f.kind)
    for f in fields:
        pattern = _CODE_VALUE if f.numeric else _WORD_VALUE
        amount = any(_IS_AMOUNT.fullmatch(s) for s in f.samples) or not f.samples and not _NUMBER_NAME.fullmatch(plain(f.name))
        for m in _label(f.name).finditer(text):
            if amount and (v := _AMOUNT_VALUE.match(text, m.end())):
                add(*v.span("v"), f.kind)
            elif (v := pattern.match(text, m.end())) and not _empty(v["v"]) and (not f.numeric or any(c.isdigit() for c in v["v"])) \
                    and not re.match(r"[\w-]*_\d{3}", text[v.start("v"):]):          # "Kundennummer: Kundennummer_001"
                add(*v.span("v"), f.kind)
        if shape := _shape(tuple(f.samples)):
            for m in shape.finditer(text):
                add(*m.span(), f.kind)
    return sorted(out)


def find_cells(blocks: list, fields: list[Field]) -> list[tuple[object, int, int, str]]:
    """Werte aus Tabellen und Formularen, deren Titel oder Beschriftung passt: [(Absatz, Anfang, Ende, Art)]."""
    from .tables import classify_header
    out = []

    def add(block, start: int, end: int, title_: str) -> bool:
        value = block.text[start:end].strip()
        field = for_header(fields, title_.strip(" :"), loose=True) if len(title_) < 50 else None
        if not field or not possible(field, value) or len(value) > 60 or value.endswith(":") or re.search(r"_\d{3}$", value) \
                or any(plain(value) in _names(f.name) or _label(f.name).match(value) for f in fields) or not any(c.isdigit() for c in value) and classify_header(value) not in (None, "maybe"):
            return False
        start += len(block.text[start:end]) - len(block.text[start:end].lstrip())
        out.append((block, start, start + len(value), field.kind))
        return True
    lines = []                                              # (Absatz, Anfang, Ende) außerhalb von Tabellen
    for block in blocks:
        for start, end, left, top, width in block.cells:
            if top and add(block, start, end, top):
                continue
            # Oberste Zeile einer breiten Tabelle: rechts neben "Beruf" steht der nächste Titel, kein Wert
            title_row = not top and width > 2 and not left.rstrip().endswith(":") and not any(c.isdigit() for c in block.text[start:end])
            if left and not title_row:
                add(block, start, end, left)
        if not block.cells:
            lines += [(block, m.start(), m.end()) for m in re.finditer(r"[^\n]+", block.text) if m.group().strip()]
    for (a, s1, e1), (b, s2, e2) in zip(lines, lines[1:]):      # "Beruf" und darunter "Altenpflegerin"
        alone = any(_same(f.name, a.text[s1:e1].strip(" :"), loose=True) for f in fields)     # nur die Beschriftung, nicht "Beruf: Maurer"
        if a.part == b.part and alone and not re.search(r"[.!?]\s*$|\t", b.text[s2:e2]):
            add(b, s2, e2, a.text[s1:e1])
    return out


def trimmed(field: Field, value: str) -> str:
    """Beschriftung vom Fund des Sprachmodells abschneiden: "BLZ 370 400 44" -> "370 400 44"."""
    if m := _label(field.name).match(value.strip()):
        rest = value.strip()[m.end():].lstrip(" :.#-\u00a0")
        if key(rest):
            return rest
    return value.strip().strip(".,;:()„“\"")


def odd(field: Field, value: str) -> bool:
    """Auffälliger Fund: passt nicht zu Bezeichnung oder Beispielen und wird deshalb einzeln nachgeprüft."""
    digits = any(c.isdigit() for c in value)
    if fits(field, value):
        return False
    if field.samples:
        return digits != any(any(c.isdigit() for c in s) for s in field.samples) or digits
    return digits


def similar(field: Field, value: str) -> bool:
    """Ein Code wie die Beispiele, nur etwas anders aufgebaut: "C4F7HK219" neben "C01X00T47"."""
    mixed = lambda s: any(c.isdigit() for c in s) and any(c.isalpha() for c in s)
    return mixed(value) and any(mixed(s) and abs(len(key(s)) - len(key(value))) < 2 and len(key(s)) > 5 for s in field.samples)


def possible(field: Field, value: str) -> bool:
    if field.numeric and field.samples and 2 * len(key(value)) < min(len(key(s)) for s in field.samples):
        return False                                    # "L5" ist kein "MS-AB 123"
    return bool(key(value)) and len(value) <= 80 and (not field.numeric or any(c.isdigit() for c in value)) and not _empty(value)


def assign(table, fields: list[Field]) -> None:
    """Spalten, deren Titel oder Inhalt zu einer eigenen Angabe passt. `table`: tables.Table nach detect()."""
    from .tables import NONE, Column
    kinds = {f.kind for f in fields}
    for col in table.columns:
        if is_custom(col.kind) and col.kind not in kinds:       # Angabe gibt es nicht mehr
            col.kind, col.remembered, col.note = NONE, False, ""
    if not fields:
        return
    there = {c.index: c for c in table.columns}
    header = table.rows[table.header_row] if table.header_row >= 0 else []
    for c in range(max((len(r) for r in table.rows), default=0)):
        name = str(header[c]) if c < len(header) and header[c] is not None else ""
        field = for_header(fields, name)
        if not field and (c not in there or there[c].kind == NONE):
            values = list(dict.fromkeys(v.strip() for r in range(table.data_start, len(table.rows)) if (v := table.text(r, c)) and not _empty(v)))
            field = next((f for f in fields if len(values) > 1 and sum(fits(f, v) for v in values) >= 0.8 * len(values)), None)
        if field:
            set_column(table, c, field)


def set_column(table, index: int, field: Field) -> None:
    from openpyxl.utils import get_column_letter
    from .tables import Column
    col = next((c for c in table.columns if c.index == index), None)
    if col is None:                                             # reine Zahlenspalte
        header = table.rows[table.header_row] if table.header_row >= 0 else []
        name = str(header[index]).strip() if index < len(header) and header[index] is not None else ""
        shown = [v for r in range(table.data_start, len(table.rows)) if (v := table.shown(r, index))]
        col = Column(index, name or f"Spalte {get_column_letter(index + 1)}", field.kind, True, list(dict.fromkeys(shown))[:3])
        table.columns.append(col)
        table.columns.sort(key=lambda c: c.index)
    col.kind, col.sure, col.note, col.ask = field.kind, True, "eigene Angabe", ""
