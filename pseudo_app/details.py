"""Geburtsdaten, Telefon- und Versichertennummern finden und auf Wunsch ersetzen oder schwärzen."""
from __future__ import annotations

import re
from dataclasses import dataclass, field

from .address import BAR, BLACK, CODE, KEEP, joined

BIRTH, PHONE, INSURANCE = "birth", "phone", "insurance"
KINDS = (BIRTH, PHONE, INSURANCE)
YEAR = "year"           # nur Geburtsdaten: vom Datum bleibt das Jahr, nicht wiederherstellbar
PREFIX = {BIRTH: "Geburtsdatum", PHONE: "Telefon", INSURANCE: "Versichertennr"}
TITLES = {BIRTH: "Geburtsdaten", PHONE: "Telefonnummern", INSURANCE: "Versichertennummern"}

_MONTHS = ["januar", "februar", "märz", "april", "mai", "juni", "juli", "august", "september", "oktober", "november", "dezember"]
_DATE = re.compile(
    r"(?<![\w.,/-])(?:(?P<y1>(?:19|20)\d\d)-(?P<m1>\d\d)-(?P<d1>\d\d)(?=T00:00|\D|$)|"
    r"(?P<d2>\d{1,2})\s?[./-]\s?(?P<m2>\d{1,2})\s?[./-]\s?(?P<y2>(?:19|20)\d\d|\d\d)(?![\w/-]|[.,]\d)|"
    rf"(?P<d3>\d{{1,2}})\.?\s(?P<m3>{'|'.join(_MONTHS)}|jan|feb|mär|apr|jun|jul|aug|sept?|okt|nov|dez)\.?\s(?P<y3>(?:19|20)\d\d)(?!\w))", re.I)
_BORN = re.compile(r"(?:\bgeb(?:oren(?:e[rn]?)?)?\b\.?(?:\s*am)?|\bgeburts(?:datum|tag)|\bgeb\.?-?\s?dat(?:um)?\b\.?|\bgebdat\b\.?|"
                   r"\bdate of birth|\bDOB\b|(?:^|[\s(,])\*)\s*[:.]?\s*$", re.I)
_PHONE_LABEL = (r"(?:\b(?:Tel(?:efon|efax)?|Fon|Fax|Mobil(?:funk|telefon)?|Handy|Festnetz|Durchwahl|Rufnummer|Phone|Privat|Dienstlich)"
                r"(?:-?\s?(?:Nr|nummer)\b)?\.?(?:\s?\((?:privat|dienstlich|mobil)\))?|☎|✆)\s*[:.]?\s*-?")
_LABELED_PHONE = re.compile(rf"{_PHONE_LABEL}(?P<v>(?:\+|\(?\d)[\d()]*(?:[ \u00a0]?[-–/.()]{{0,2}}[ \u00a0]?\d+)*)", re.I)
_BARE_PHONE = re.compile(
    r"(?<![\w{.,/+-])(?P<v>(?:\+|00)[1-9]\d{0,2}[ \u00a0]?(?:\(0\)[ \u00a0]?)?\d{2,5}(?:[ \u00a0]?[-–/]?[ \u00a0]?\d{2,}){1,5}|"
    r"\(?0[1-9]\d{1,4}\)?[ \u00a0]?[-–/]?[ \u00a0]?\d{3,}(?:[ \u00a0-]\d{1,}){0,4})(?![\w}/-]|[.,]\d|\s?Uhr)")
_NOT_PHONE = re.compile(r"(?:PZN|Fall|Akte|Aktenzeichen|AZ|Az\.|Rechnung|Auftrag|Kunden|Patienten|Bestell|Vorgang|Labor|Proben?|IK|IBAN|BLZ|"
                        r"Konto|LANR|BSNR|Charge|ID)[\w.-]*\s*[:.#]?\s*$", re.I)
_INSURANCE_LABEL = (r"(?:\b(?:(?:Kranken|Sozial|Renten|Pflege)?-?versicherungs|Versicherten|Mitglieds|Vers\.|KV|SV|RV|eGK)[- ]?\s?(?:nummer|nr)\b\.?|"
                    r"\bKVNR\b|\bRVNR\b|\bSVNR\b|\bVNR\b|\bKVNr\b\.?)\s*[:.]?\s*")
_LABELED_INSURANCE = re.compile(rf"{_INSURANCE_LABEL}(?P<v>[A-Z]?\d[\dA-Z]*(?:[ \u00a0/-]?[\dA-Z]*\d[\dA-Z]*|[ \u00a0][A-Z](?=[ \u00a0]\d))*)", re.I)
_KVNR = re.compile(r"(?<![\w-])(?P<v>[A-Z][ \u00a0]?\d{3}[ \u00a0]?\d{3}[ \u00a0]?\d{3})(?![\w-])")
_RVNR = re.compile(r"(?<![\w-])(?P<v>\d{2}[ \u00a0]?(?:0[1-9]|[12]\d|3[01])(?:0[1-9]|1[0-2])\d{2}[ \u00a0]?[A-Z][ \u00a0]?\d{3})(?![\w-])")


def parse_date(match: re.Match) -> str:
    """ISO-Datum oder "" bei unmöglichen Angaben."""
    from .tables import iso_date
    g = match.groupdict()
    if g["y1"]:
        return iso_date(f"{g['d1']}.{g['m1']}.{g['y1']}")
    if g["y2"]:
        return iso_date(f"{g['d2']}.{g['m2']}.{g['y2']}")
    short = g["m3"].lower()[:3]
    month = next(i for i, m in enumerate(_MONTHS, 1) if m.startswith(short))
    return iso_date(f"{g['d3']}.{month}.{g['y3']}")


def valid_kvnr(text: str) -> bool:
    """Prüfziffer der Krankenversichertennummer: unterscheidet sie von beliebigen Codes."""
    code = re.sub(r"\s", "", text)
    digits = f"{ord(code[0]) - 64:02d}{code[1:9]}"
    total = sum(sum(divmod(int(d) * (1 + i % 2), 10)) for i, d in enumerate(digits))
    return total % 10 == int(code[9])


def normal(kind: str, value: str) -> str:
    if kind == BIRTH:
        m = _DATE.search(value)
        return parse_date(m) if m else ""
    if kind == INSURANCE:
        return re.sub(r"[\W_]", "", value).upper()
    text = re.sub(r"\(0\)", "", value)
    digits = re.sub(r"\D", "", text)
    if text.strip().startswith("+"):
        digits = "00" + digits
    return "0" + digits[4:] if digits.startswith("0049") else digits


def find(text: str, births: set[str] = frozenset(), kind_hint: str | None = None) -> list[tuple[int, int, str, str]]:
    """Fundstellen als (start, ende, Art, Schlüssel).

    `births`: bekannte Geburtsdaten, zählen auch ohne "geb." davor. `kind_hint`: Art laut Tabellenspalte.
    """
    if not re.search(r"\d", text):
        return []
    out: list[tuple[int, int, str, str]] = []

    def add(start: int, end: int, kind: str, key: str) -> None:
        if key and not any(s < end and start < e for s, e, _, _ in out):
            out.append((start, end, kind, key))

    for m in _DATE.finditer(text):
        key = parse_date(m)
        if key and (key in births or kind_hint == BIRTH or _BORN.search(text[max(0, m.start() - 30):m.start()])):
            add(*m.span(), BIRTH, key)
    for pattern in (_LABELED_INSURANCE, _KVNR, _RVNR):
        for m in pattern.finditer(text):
            value = m["v"]
            if pattern is _LABELED_INSURANCE and sum(c.isdigit() for c in value) < 6 \
                    or pattern is _KVNR and not valid_kvnr(value):
                continue
            add(*m.span("v"), INSURANCE, normal(INSURANCE, value))
    for pattern in (_LABELED_PHONE, _BARE_PHONE):
        for m in pattern.finditer(text):
            count = sum(c.isdigit() for c in m["v"])
            if not (4 if pattern is _LABELED_PHONE else 8) <= count <= 16:
                continue
            if pattern is _BARE_PHONE and _NOT_PHONE.search(text[max(0, m.start() - 24):m.start()]):
                continue
            start, end = m.span("v")
            if text[start:end].count(")") > text[start:end].count("("):
                end = start + text[start:end].rindex(")")
            add(start, end, PHONE, normal(PHONE, m["v"]))
    return sorted(out)


@dataclass
class Detail:
    kind: str
    number: int
    value: str              # Schreibweise des ersten Fundes
    key: str

    @property
    def code(self) -> str:
        return f"{PREFIX[self.kind]}_{self.number:03d}"


_CODE = re.compile(rf"({'|'.join(PREFIX.values())})_(\d{{3,}})(?!\d)")


@dataclass
class DetailBook:
    """Alle Angaben eines Durchlaufs, Gegenstück zu address.Book."""
    project: object
    entries: dict[str, Detail] = field(default_factory=dict)    # "Art|Schlüssel" -> Angabe
    counts: dict[str, int] = field(default_factory=dict)
    skipped: set[str] = field(default_factory=set)

    def __post_init__(self) -> None:
        for d in self.project.details:
            if self.mode(d.kind) == CODE:
                self.entries[f"{d.kind}|{d.key}"] = d
        self.births = {d.key for d in self.entries.values() if d.kind == BIRTH}

    def mode(self, kind: str) -> str:
        return self.project.detail_modes.get(kind, KEEP)

    @property
    def on(self) -> bool:
        return any(self.mode(k) != KEEP for k in KINDS)

    def learn(self, kind: str, value: str, key: str) -> None:
        if self.mode(kind) == KEEP or not key:
            return
        name = f"{kind}|{key}"
        if name not in self.entries:
            stored = [d for d in self.project.details if d.kind == kind] if self.mode(kind) == CODE else []
            entry = Detail(kind, max((d.number for d in stored), default=0) + 1, value, key)
            self.entries[name] = entry
            if self.mode(kind) == CODE:
                self.project.details.append(entry)
            if kind == BIRTH:
                self.births.add(key)
        if name in self.project.ignored_details:
            self.skipped.add(name)
        self.counts[name] = self.counts.get(name, 0) + 1

    def learn_text(self, text: str, hint: str | None = None) -> None:
        if self.on:
            for start, end, kind, key in find(text, kind_hint=hint):
                self.learn(kind, text[start:end], key)

    def render(self, name: str) -> str:
        entry = self.entries[name]
        mode = self.mode(entry.kind)
        return BAR if mode == BLACK else entry.key[:4] if mode == YEAR else entry.code

    def replacement(self, kind: str, key: str) -> str | None:
        name = f"{kind}|{key}"
        return self.render(name) if name in self.entries and name not in self.skipped else None

    def spans(self, text: str, hint: str | None = None) -> list[tuple[int, int, str]]:
        if not self.entries:
            return []
        return [(s, e, new) for s, e, kind, key in find(text, self.births, hint) if (new := self.replacement(kind, key))]

    def block_spans(self, blocks: list) -> dict[tuple[str, int], list[tuple[int, int, str]]]:
        out: dict[tuple[str, int], list] = {}
        if not self.entries:
            return out
        for text, places in joined(blocks):             # "Geburtsdatum" und Datum oft in getrennten Absätzen
            for start, end, new in self.spans(text):
                for offset, block in places:
                    if offset <= start and end <= offset + len(block.text):
                        out.setdefault((block.part, block.index), []).append((start - offset, end - offset, new))
        for block in blocks:
            if block.kind == BIRTH and (block.part, block.index) not in out and (found := self.spans(block.text, BIRTH)):
                out[(block.part, block.index)] = found
        return out

    def learn_blocks(self, blocks: list) -> None:
        for text, _ in joined(blocks):
            self.learn_text(text)
        for block in blocks:
            if block.kind == BIRTH:
                self.learn_text(block.text, BIRTH)

    def remaining(self, text: str) -> list[str]:
        if not self.on:
            return []
        return [f"{PREFIX[kind]} „{text[s:e]}“" for s, e, kind, key in find(text, self.births)
                if self.mode(kind) != KEEP and f"{kind}|{key}" not in self.skipped]

    def finish(self, skipped: set[str]) -> None:
        self.skipped = set(skipped)
        ignored = set(self.project.ignored_details)
        for name in self.counts:
            (ignored.add if name in skipped else ignored.discard)(name)
        self.project.ignored_details = sorted(ignored)


def restore_spans(entries: list[Detail], text: str) -> list[tuple[int, int, str]]:
    if "_" not in text or not entries:
        return []
    known = {d.code: d.value for d in entries}
    return [(*m.span(), known[code]) for m in _CODE.finditer(text) if (code := f"{m[1]}_{int(m[2]):03d}") in known]
