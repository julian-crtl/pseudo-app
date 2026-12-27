"""Geburtsdaten, Telefon-, Versicherten- und Kontonummern finden und auf Wunsch ersetzen oder schwärzen."""
from __future__ import annotations

import re
from dataclasses import dataclass, field

from . import custom
from .address import BAR, BLACK, CODE, KEEP, joined, place_span

BIRTH, PHONE, INSURANCE, ACCOUNT = "birth", "phone", "insurance", "account"
BANK, CREDITOR, MANDATE = "bank", "creditor", "mandate"
KINDS = (BIRTH, PHONE, INSURANCE, ACCOUNT)      # einzeln einstellbar
GROUP = {BANK: ACCOUNT, CREDITOR: ACCOUNT, MANDATE: ACCOUNT}    # folgen der Einstellung für Bankverbindungen
YEAR = "year"           # nur Geburtsdaten: vom Datum bleibt das Jahr, nicht wiederherstellbar
PREFIX = {BIRTH: "Geburtsdatum", PHONE: "Telefon", INSURANCE: "Versichertennr", ACCOUNT: "Konto", BANK: "Bank",
          CREDITOR: "Glaeubiger", MANDATE: "Mandat"}
NAMES = {BIRTH: "Geburtsdatum", PHONE: "Telefonnummer", INSURANCE: "Versichertennummer", ACCOUNT: "Konto", BANK: "Bank",
         CREDITOR: "Gläubiger-ID", MANDATE: "Mandatsreferenz"}
TITLES = {BIRTH: "Geburtsdaten", PHONE: "Telefonnummern", INSURANCE: "Versichertennummern", ACCOUNT: "Bankverbindungen"}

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
    r"(?<![\w{.,/+-])(?<!\d[ \u00a0])(?P<v>(?:\+|00)[1-9]\d{0,2}[ \u00a0]?(?:\(0\)[ \u00a0]?)?\d{2,5}(?:[ \u00a0]?[-–/]?[ \u00a0]?\d{2,}){1,5}|"
    r"\(?0[1-9]\d{1,4}\)?[ \u00a0]?[-–/]?[ \u00a0]?\d{3,}(?:[ \u00a0-]\d{1,}){0,4})(?![\w}/-]|[.,]\d|\s?Uhr)")
_NOT_PHONE = re.compile(r"(?:PZN|Fall|Akte|Aktenzeichen|AZ|Az\.|Rechnung|Auftrag|Kunden|Patienten|Bestell|Vorgang|Labor|Proben?|IK|IBAN|BLZ|"
                        r"Konto|LANR|BSNR|Charge|ID)[\w.-]*\s*[:.#]?\s*$", re.I)
_INSURANCE_LABEL = (r"(?:\b(?:(?:Kranken|Sozial|Renten|Pflege)?-?versicherungs|Versicherten|Mitglieds|Vers\.|KV|SV|RV|eGK)[- ]?\s?(?:nummer|nr)\b\.?|"
                    r"\bKVNR\b|\bRVNR\b|\bSVNR\b|\bVNR\b|\bKVNr\b\.?)\s*[:.]?\s*")
_LABELED_INSURANCE = re.compile(rf"{_INSURANCE_LABEL}(?P<v>[A-Z]?\d[\dA-Z]*(?:[ \u00a0/-]?[\dA-Z]*\d[\dA-Z]*|[ \u00a0][A-Z](?=[ \u00a0]\d))*)", re.I)
_KVNR = re.compile(r"(?<![\w-])(?P<v>[A-Z][ \u00a0]?\d{3}[ \u00a0]?\d{3}[ \u00a0]?\d{3})(?![\w-])")
_RVNR = re.compile(r"(?<![\w-])(?P<v>\d{2}[ \u00a0]?(?:0[1-9]|[12]\d|3[01])(?:0[1-9]|1[0-2])\d{2}[ \u00a0]?[A-Z][ \u00a0]?\d{3})(?![\w-])")


# Länge der IBAN je Land; ohne sie ließe sich das Ende im Fließtext nicht bestimmen
_IBAN_LENGTH = dict(AD=24, AE=23, AL=28, AT=20, AZ=28, BA=20, BE=16, BG=22, BH=22, BY=28, CH=21, CR=22, CY=28, CZ=24, DE=22, DK=18,
                    EE=20, EG=29, ES=24, FI=18, FO=18, FR=27, GB=22, GE=22, GI=23, GL=18, GR=27, HR=21, HU=28, IE=22, IL=23, IS=26,
                    IT=27, JO=30, KW=30, KZ=20, LB=28, LI=21, LT=20, LU=20, LV=21, MC=27, MD=24, ME=22, MK=19, MT=31, NL=18, NO=15,
                    PL=28, PT=25, QA=29, RO=24, RS=22, SA=24, SE=24, SI=19, SK=24, SM=27, TN=24, TR=26, UA=29, VA=22, XK=20)
_IBAN_START = re.compile(r"(?<![A-Za-z0-9])[A-Z]{2}\s?\d\s?\d")
_IBAN_LOOK = re.compile(r"DE\d\d(?:\s?\d{4}){4}\s?\d\d")        # sieht wie eine deutsche IBAN aus, auch mit Tippfehler
_BIC = r"[A-Z]{4}[A-Z]{2}[A-Z0-9]{2}(?:[A-Z0-9]{3})?"
_LABELED_BIC = re.compile(rf"\b(?:BIC|SWIFT)(?:[ -]?Code)?(?:\s*/\s*SWIFT(?:-Code)?)?\s*[:+]?\s*(?P<v>{_BIC})(?![A-Za-z0-9])")
_AFTER_IBAN = re.compile(rf"[\s,;/|]{{1,3}}(?P<v>{_BIC})(?![A-Za-z0-9])")
_LABELED_ACCOUNT = re.compile(r"\b(?:Konto|Kto)(?:[ .-]*(?:nummer|Nr))?\.?\s*[:.]?\s*(?P<v>\d(?:[ \u00a0]?\d){5,9})(?!\d|[ .,]\d)", re.I)
_LABELED_BLZ = re.compile(r"\b(?:BLZ|Bankleitzahl)\s*[:.]?\s*(?P<v>\d{3}[ \u00a0]?\d{3}[ \u00a0]?\d{2})(?!\d)", re.I)
_CARD = re.compile(r"(?<![\w-])(?P<v>[3-6]\d{3}([ \u00a0-]?)\d{4}\2\d{4}\2\d{4})(?![\w-])")
_CREDITOR = re.compile(r"(?<![A-Za-z0-9])(?P<v>[A-Z]{2}\d{2}[ ]?[A-Z0-9]{3}[ ]?0\d(?:[ ]?\d){9})(?!\d)")
_MANDATE = re.compile(r"(?:(?<![A-Za-z])MREF\s*[+:]\s*|\bMandats?(?:referenz|ref\.?|-?Nr\.?|nummer)\s*[:+]?\s*)(?P<v>[A-Z0-9][A-Z0-9/.-]{3,34}?)"
                      r"(?=(?:EREF|KREF|CRED|DEBT|SVWZ|ABWA|ABWE|IBAN|BIC)\s?\+|[^A-Z0-9/.-]|$)", re.I)


def _mod97(code: str) -> bool:
    return int("".join(str(int(c, 36)) for c in code[4:] + code[:4])) % 97 == 1


def find_iban(text: str, start: int) -> tuple[int, str] | None:
    """Ab `start` eine vollständige IBAN lesen, Leerzeichen und Umbrüche dürfen überall stehen. Liefert (Ende, IBAN)."""
    code, pos = "", start
    length = _IBAN_LENGTH.get(text[start:start + 2])
    while length and pos < len(text) and len(code) < length:
        c = text[pos]
        if c.isascii() and (c.isdigit() or c.isupper()):
            code += c
        elif c not in " \u00a0\n\r\t\u2009\u202f-":
            return None
        pos += 1
    if not length or len(code) < length or text[pos:pos + 1].isalnum():
        return None
    labeled = re.search(r"IBAN\W{0,4}$", text[max(0, start - 10):start])      # mit Tipp- oder Lesefehler
    return (pos, code) if _mod97(code) or labeled or _IBAN_LOOK.fullmatch(text[start:pos]) else None


def account_key(blz: str, number: str) -> str:
    """Kontonummer und Bankleitzahl ergeben denselben Schlüssel wie die passende deutsche IBAN."""
    blz, number = re.sub(r"\D", "", blz), re.sub(r"\D", "", number)
    return f"DE{blz}{number.zfill(10)}" if len(blz) == 8 and len(number) <= 10 else number.lstrip("0")


def _luhn(number: str) -> bool:
    digits = [int(c) for c in number if c.isdigit()]
    return sum(d if i % 2 else sum(divmod(d * 2, 10)) for i, d in enumerate(digits)) % 10 == 0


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
    if kind == ACCOUNT:
        code = re.sub(r"[\W_]", "", value).upper()
        if re.match(r"[A-Z]{2}\d{2}", code):
            return "DE" + code[4:] if code.startswith("DE") else code      # ohne Prüfziffer, passend zu account_key
        return account_key("", code)
    if kind == BANK:
        code = re.sub(r"[\W_]", "", value).upper()
        return code + "XXX" if len(code) == 8 and not code.isdigit() else code
    if kind in (CREDITOR, MANDATE):
        return re.sub(r"\s", "", value).upper()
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
    out = _find(text, births, kind_hint)
    if "\n" in text:                                # "Tel. 0251 44 / 5566": Rest steht in der nächsten Zeile
        for hit in _find(text.replace("\n", " "), births, kind_hint):
            first = text[hit[0]:hit[1]].partition("\n")[0]
            if "\n" in text[hit[0]:hit[1]] and (hit[2] != ACCOUNT or sum(c.isdigit() for c in first) > 2) and not any(s < hit[1] and hit[0] < e for s, e, _, _ in out):
                out.append(hit)
    return sorted(out)


def _find(text: str, births: set[str] = frozenset(), kind_hint: str | None = None) -> list[tuple[int, int, str, str]]:
    if not re.search(r"\d", text):
        return []
    out: list[tuple[int, int, str, str]] = []

    def add(start: int, end: int, kind: str, key: str) -> None:
        if key and not any(s < end and start < e for s, e, _, _ in out):
            out.append((start, end, kind, key))

    for m in _IBAN_START.finditer(text):
        if hit := find_iban(text, m.start()):
            add(m.start(), hit[0], ACCOUNT, normal(ACCOUNT, hit[1]))
            if bic := _AFTER_IBAN.match(text, hit[0]):
                add(*bic.span("v"), BANK, normal(BANK, bic["v"]))
    for m in _CREDITOR.finditer(text):
        code = re.sub(r"\s", "", m["v"])
        if _mod97(code[:4] + code[7:]):
            add(*m.span("v"), CREDITOR, normal(CREDITOR, code))
    for pattern, kind in ((_LABELED_BIC, BANK), (_LABELED_BLZ, BANK), (_LABELED_ACCOUNT, ACCOUNT), (_CARD, ACCOUNT), (_MANDATE, MANDATE)):
        for m in pattern.finditer(text):
            if (pattern is not _CARD or _luhn(m["v"])) and (kind != MANDATE or any(c.isdigit() for c in m["v"])):
                add(*m.span("v"), kind, normal(kind, m["v"]))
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


def prefix(kind: str) -> str:
    return PREFIX.get(kind) or kind.removeprefix(custom.PREFIX)


def name_of(kind: str) -> str:
    return NAMES.get(kind) or custom.title(kind)


def order(kind: str) -> tuple:
    """Reihenfolge in Listen: erst die eingebauten Arten, dann die eigenen."""
    return (list(PREFIX).index(kind), "") if kind in PREFIX else (len(PREFIX), kind.casefold())


@dataclass
class Detail:
    kind: str
    number: int
    value: str              # Schreibweise des ersten Fundes
    key: str

    @property
    def code(self) -> str:
        return f"{prefix(self.kind)}_{self.number:03d}"




@dataclass
class DetailBook:
    """Alle Angaben eines Durchlaufs, Gegenstück zu address.Book."""
    project: object
    entries: dict[str, Detail] = field(default_factory=dict)    # "Art|Schlüssel" -> Angabe
    counts: dict[str, int] = field(default_factory=dict)
    skipped: set[str] = field(default_factory=set)
    places: dict[str, set[str]] = field(default_factory=dict)   # eigene Angaben: "Art|Schlüssel" -> Texte, in denen sie gefunden wurden

    def __post_init__(self) -> None:
        self.fields = {f.kind: f for f in self.project.custom}
        self._known: dict[str, str] | None = None
        for d in self.project.details:
            if self.mode(d.kind) == CODE:
                self.entries[f"{d.kind}|{d.key}"] = d
        self.births = {d.key for d in self.entries.values() if d.kind == BIRTH}

    def mode(self, kind: str) -> str:
        if custom.is_custom(kind):
            return self.fields[kind].mode if kind in self.fields else KEEP
        return self.project.detail_modes.get(GROUP.get(kind, kind), KEEP)

    @property
    def on(self) -> bool:
        return bool(self.fields) or any(self.mode(k) != KEEP for k in KINDS)

    def learn(self, kind: str, value: str, key: str) -> None:
        if self.mode(kind) == KEEP or not key or kind in self.fields and key in map(custom.key, self.fields[kind].wrong):
            return
        name = f"{kind}|{key}"
        if name not in self.entries:
            stored = [d for d in self.project.details if d.kind == kind] if self.mode(kind) == CODE else []
            number = max([self.project.floors.get(prefix(kind), 0)] + [d.number for d in stored]) + 1
            while custom.is_custom(kind) and any(c.code == f"{prefix(kind)}_{number:03d}" for c in self.project.companies):
                number += 1                                 # eigene Angabe "Verein" neben Firmengruppe "Verein"
            entry = Detail(kind, number, value, key)
            self._known = None
            self.entries[name] = entry
            if self.mode(kind) == CODE:
                self.project.details.append(entry)
            if kind == BIRTH:
                self.births.add(key)
        if name in self.project.ignored_details:
            self.skipped.add(name)
        self.counts[name] = self.counts.get(name, 0) + 1

    def learn_custom(self, kind: str, value: str, text: str) -> None:
        """Eigene Angabe `value`, gefunden in `text`."""
        key = custom.key(value)
        self.learn(kind, re.sub(r"\s+", " ", value).strip(), key)
        self.places.setdefault(f"{kind}|{key}", set()).add(text)

    def _custom_spans(self, text: str) -> list[tuple[int, int, str]]:
        """Bekannte eigene Angaben im Text: [(Anfang, Ende, Name des Eintrags)]."""
        if not self.fields:
            return []
        if self._known is None:
            self._known = {}
            for name, d in self.entries.items():
                if d.kind in self.fields:
                    self._known.setdefault(d.key, name)
        return [(s, e, name) for s, e, key in custom.find_known(text, self._known)
                if (name := self._known[key]) not in self.skipped and (custom.spreads(key) or text in self.places.get(name, ()))]

    def learn_text(self, text: str, hint: str | None = None) -> None:
        for start, end, kind in custom.find(text, self.project.custom) if self.fields else ():
            self.learn_custom(kind, text[start:end], text)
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
        own = [(s, e, self.render(name)) for s, e, name in self._custom_spans(text)]
        found = [(s, e, new) for s, e, kind, key in find(text, self.births, hint) if (new := self.replacement(kind, key))]
        return found + [s for s in own if not any(s[0] < e and b < s[1] for b, e, _ in found)]

    def block_spans(self, blocks: list) -> dict[tuple[str, int], list[tuple[int, int, str]]]:
        out: dict[tuple[str, int], list] = {}
        if not self.entries:
            return out
        for text, places in joined(blocks):             # "Geburtsdatum" und Datum oft in getrennten Absätzen
            for span in self.spans(text):
                place_span(out, places, *span)
        for block in blocks:
            place = (block.part, block.index)
            if block.kind == BIRTH and place not in out and (found := self.spans(block.text, BIRTH)):
                out[place] = found
            for start, end, name in self._custom_spans(block.text):     # gilt nur, wo der ganze Absatz bekannt ist
                if not any(start < e and s < end for s, e, _ in out.get(place, ())):
                    out.setdefault(place, []).append((start, end, self.render(name)))
        return out

    def learn_blocks(self, blocks: list) -> None:
        for text, _ in joined(blocks):
            self.learn_text(text)
        for block, start, end, kind in custom.find_cells(blocks, self.project.custom) if self.fields else ():
            self.learn_custom(kind, block.text[start:end], block.text)
        for block in blocks:
            if block.kind == BIRTH:
                self.learn_text(block.text, BIRTH)
            for start, end, kind in custom.find(block.text, self.project.custom) if self.fields else ():
                self.learn_custom(kind, block.text[start:end], block.text)

    def remaining(self, text: str) -> list[str]:
        if not self.on:
            return []
        return [f"{PREFIX[kind]} „{text[s:e]}“" for s, e, kind, key in find(text, self.births)
                if self.mode(kind) != KEEP and f"{kind}|{key}" not in self.skipped] \
            + [f"{name_of(self.entries[name].kind)} „{text[s:e]}“" for s, e, name in self._custom_spans(text)]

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
    names = "|".join(re.escape(p) for p in sorted({prefix(d.kind) for d in entries}, key=len, reverse=True))
    return [(*m.span(), known[code]) for m in re.compile(rf"({names})_(\d{{3,}})(?!\d)").finditer(text) if (code := f"{m[1]}_{int(m[2]):03d}") in known]
