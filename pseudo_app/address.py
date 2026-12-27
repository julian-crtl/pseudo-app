"""Postadressen finden und auf Wunsch pseudonymisieren oder schwärzen."""
from __future__ import annotations

import re
import secrets
from dataclasses import dataclass, field

from . import fakenames, medicine
from .names import find_known, fold, key

KEEP, CODE, BLACK = "keep", "code", "black"         # Einstellung im Projekt
BAR = "█████"                                       # feste Länge, verrät nichts

_CAP = r"[A-ZÄÖÜ][\w.'’]*(?:-[\w.'’]+)*"
_NUM = r"\d{1,4}(?:\s?[a-zA-Z](?!\w))?(?:\s?[-–/+]\s?\d{1,4}(?:\s?[a-z](?!\w))?)?"
_KIND = (r"(?i:straße|strasse|str\.|str|weg|platz|allee|gasse|ring|damm|ufer|chaussee|promenade|stieg|steig|pfad|"
         r"graben|wall|twiete|stiege)")
_ALONE = r"(?:Straße|Strasse|Str\.|Weg|Platz|Allee|Gasse|Ring|Damm|Ufer|Chaussee|Promenade|Markt|Hof|Berg)"
_LEAD = r"(?:(?:Alte[rs]?|Neue[rs]?|Obere[rs]?|Untere[rs]?|Große[rs]?|Kleine[rs]?|Am|An der|An den|Im|In der|Zum|Zur|Sankt|St\.)[ \u00a0])"
# Nach der Hausnummer darf keine Maßeinheit, Uhrzeit oder Kommazahl folgen
_NO_UNIT = (r"(?![\d]|[.,:]\d|\s?(?:mm|cm|dm|m|km|mg|µg|g|kg|ml|l|min|Min|h|Uhr|%|€|Euro|EUR|IE|x|°|Jahre?|Tage?|Wochen?|Monate?|"
            r"Stunden?|Punkte?|Patienten|Stück)(?!\w))")
_STREET = re.compile(
    rf"(?<![\w-])(?P<s>(?:{_LEAD}?[A-ZÄÖÜ][\w'’-]*?{_KIND}|(?:{_CAP}[ \u00a0]){{1,2}}{_ALONE}|Straße des 17\. Juni)"
    rf"[ \u00a0]{_NUM}){_NO_UNIT}")
_WATER = (r"Main|Rhein|Neckar|Inn|Lech|Oder|Elbe|Donau|Weser|Ruhr|Saale|Taunus|Breisgau|Allgäu|Harz|Odenwald|Schwarzwald|"
          r"Ostsee|Nordsee|Bodensee|Chiemsee|Ammersee|See|Höhe|Wald|Tauber|Mosel|Lahn|Isar|Spree|Havel|Aller|Leine|Rems")
_CITY = (rf"[A-ZÄÖÜ][a-zäöüßéèA-ZÄÖÜ.'-]+(?:/[A-ZÄÖÜ]\w+)?"
         rf"(?:(?<=Bad)[ ]{_CAP}|(?<=Sankt)[ ]{_CAP}|(?<=St\.)[ ]{_CAP}|(?<=Markt)[ ]{_CAP})?"
         rf"(?:[ ](?:am|an der|im|in der|vor der|ob der|bei|a\.|a\.\s?d\.|i\.)[ ]?(?:{_WATER})(?!\w)|[ ]\([\w. ]+\)|"
         rf"[ ][A-ZÄÖÜ][\w-]+(?=[ \t]*(?:$|[,;\n\t)])))?")
_PLACE = re.compile(rf"(?<![\w.,-])(?P<plz>(?:D[-–\s]\s?)?\d{{5}}|(?:A|CH)[-–\s]\s?\d{{4}})[ \u00a0]{{1,3}}(?P<city>{_CITY})")
_PLACE4 = re.compile(rf"(?P<plz>(?!(?:19|20)\d\d)\d{{4}})[ \u00a0](?P<city>{_CITY})(?=[ \t]*(?:$|[,;.\n\t)]))")
# "wohnhaft Bült 3": was vor Postleitzahl und Ort steht und mit einer Hausnummer endet, ist die Straße
_NEAR = re.compile(rf"(?:^|[\s,;:|(])(?P<s>(?:(?:{_LEAD}|(?:Auf|Hinter|Vor|Bei|Unter|Über|In|An|Zu|Beim|Vorm|Hinterm)[ \u00a0](?:de[mnr][ \u00a0])?)?{_CAP}(?:[ \u00a0]{_CAP})?)[ \u00a0]{_NUM})$")
_LOOSE = re.compile(rf"(?:^|(?<=[\n\t,;:|]))[ \u00a0]*(?P<s>[A-ZÄÖÜ][^\n\t,;:|\d]{{1,45}}?[ \u00a0]{_NUM}|[A-Z]\d{{1,2}}[ ,]+{_NUM}|"
                    rf"Postfach[ ]\d[\d ]{{1,9}}\d)[ \u00a0]*$")
_GAP = r"\s*(?:[,;|/·•–-]|\bin\b)?\s*"
_NOT_CITY = {"euro", "eur", "einheiten", "ie", "schritte", "zellen", "patienten", "stück", "uhr", "jahre", "tage", "mal",
             "teilnehmer", "einwohner", "personen", "fälle", "kopien", "copies", "dollar", "franken", "liter", "meter"}
_NOT_STREET = {"arbeitsplatz", "spielplatz", "rückweg", "hinweg", "atemweg", "harnweg", "infektionsweg", "zugangsweg",
               "schwimmring", "liegeplatz", "bettplatz", "parkplatz", "sitzplatz", "stellplatz", "lösungsweg", "rang", "platz",
               "übertragungsweg", "behandlungsweg", "ausweg", "umweg", "therapieplatz", "studienplatz", "bauchring", "leistenring"}
_INSIDE = {"am", "an", "auf", "bei", "beim", "der", "die", "das", "dem", "den", "des", "hinter", "im", "in", "unter", "und", "über", "vom", "von", "vor", "vorm", "zu", "zum", "zur"}
_BEFORE_STREET = {"patient", "patientin", "adresse", "anschrift", "wohnhaft", "herr", "herrn", "frau", "familie", "kunde",
                  "kundin", "betreff", "von", "in", "wohnort", "praxis", "klinik", "tel", "telefon", "seine", "ihre", "die", "der"}


@dataclass
class Found:
    """Eine gefundene Adresse; Lage von Straße und Ort im Text (oder None)."""
    street: tuple[int, int] | None
    place: tuple[int, int] | None
    street_text: str = ""
    plz: str = ""
    city: str = ""


@dataclass
class Address:
    id: int
    street: str = ""
    plz: str = ""
    city: str = ""
    fake_street: str = ""
    fake_city: str = ""

    @property
    def place(self) -> str:
        return f"{self.plz} {self.city}".strip()

    @property
    def display(self) -> str:
        return ", ".join(x for x in (self.street, self.place) if x)

    @property
    def fake_place(self) -> str:
        return f"{self.id:05d} {self.fake_city}"        # Postleitzahlen mit 00 gibt es nicht

    @property
    def keys(self) -> tuple[str, str]:
        return street_key(self.street), place_key(self.plz, self.city)

    @property
    def key(self) -> str:
        return "|".join(self.keys)


def street_key(text: str) -> str:
    text = re.sub(r"strasse|str\.|str(?=\s|\d|$)", "str", fold(text))
    return re.sub(r"[\W_]+", "", text)


def place_key(plz: str, city: str) -> str:
    return re.sub(r"\D", "", plz) + re.sub(r"[\W\d_]+", "", fold(city))


def _city_ok(city: str) -> bool:
    first = re.split(r"[ /(]", city)[0].rstrip(".")
    return first.lower() not in _NOT_CITY and medicine._kind(first) != "klar"


def _street_match(text: str, start: int, end: int) -> tuple[int, int] | None:
    """Vorangestellte Wörter abschneiden, die nicht zur Straße gehören."""
    while (m := re.match(r"([\w.]+)[ \u00a0]+(?=\D)", text[start:end])) and m.group(1).lower().rstrip(".:") in _BEFORE_STREET:
        start += m.end()
    for m in list(re.finditer(r"(?<![\w-])([a-zäöüß]+)[ \u00a0]+(?=\S+[ \u00a0])", text[start:end]))[::-1]:       # "Unfallort war Bült 3"
        before = text[start:start + m.start()].split()
        if m[1] not in _INSIDE and not (before and before[-1].lower() in _INSIDE):      # aber "An der alten Mühle 4"
            start += m.end()
            break
    if re.search(r"\b(?:Nr\.?|Nummer|Raum|Zimmer|Etage|Seite|Uhr)\s\S+$|\b(?:Januar|Februar|März|April|Mai|Juni|Juli|August|September|Oktober|November|Dezember)\s(?:19|20)\d\d$",
                 text[start:end]):
        return None
    word = re.match(r"[^\W\d_]+", text[start:end])
    if word and (word.group().lower() in _NOT_STREET or re.search(rf"^{_ALONE}\s\d", text[start:end])):
        return None
    return start, end


def find(text: str) -> list[Found]:
    """Alle Adressen. Zeilenumbrüche dürfen auch mitten in Postleitzahl und Ort oder im Straßennamen stehen."""
    out = _find(text)
    if "\n" not in text:
        return out
    crosses = lambda where: where is not None and "\n" in text[slice(*where)]
    for f in _find(text.replace("\n", " ")):
        same = [g for g in out if any(a and b and a[0] < b[1] and b[0] < a[1] for a in (f.street, f.place) for b in (g.street, g.place))]
        if crosses(f.place) and not any(g.place for g in same):             # "48143 / Münster"
            street = next((g for g in same if g.street), None)
            if crosses(f.street) and street:
                f.street, f.street_text = street.street, street.street_text
        elif not (crosses(f.street) and f.place and same and all(g.street is None for g in same)):      # "Am Alten / Markt 12"
            continue
        out = [g for g in out if g not in same] + [f]
    return sorted(out, key=lambda f: (f.street or f.place)[0])


def _find(text: str) -> list[Found]:
    if not re.search(r"\d", text):
        return []
    streets = [s for m in _STREET.finditer(text) if (s := _street_match(text, *m.span("s")))]
    places = []
    for m in _PLACE.finditer(text):
        city = m["city"].rstrip(" .-'")                 # Satzende gehört nicht zum Ort
        if _city_ok(city):
            places.append(((m.start(), m.start("city") + len(city)), m["plz"], city))
    out, used = [], set()
    for (start, end), plz, city in places:
        # Vor "50667 Köln" darf auch eine Straße ohne typische Endung stehen ("Lindenhof 3")
        street = next((s for s in streets if s[1] <= start and re.fullmatch(_GAP, text[s[1]:start])), None)
        before = text[:start]
        if street is None:
            line = re.sub(_GAP + "$", "", before)
            if (m := _LOOSE.search(line)) and "\n\n" not in before[len(line):]:
                street = _street_match(text, *m.span("s"))
            elif m := _NEAR.search(line):
                street = _street_match(text, *m.span("s"))
        alone = re.search(r"(?:^|[\n\t,;:(])\s*$|\b(?:in|aus|nach)\s$", before) and re.match(r"\s*(?:$|[\n\t,;.)])", text[end:])
        if street is None and not alone:
            continue                                    # "12345 Schritte": keine Adresse
        used.add(street)
        out.append(Found(street, (start, end), text[slice(*street)] if street else "", plz, city))
    for s in streets:
        if s in used or any(f.street and f.street[0] < s[1] and s[0] < f.street[1] for f in out):
            continue
        gap = re.match(_GAP, text[s[1]:]).end()
        if m := _PLACE4.match(text, s[1] + gap):        # Österreich, Schweiz
            city = m["city"].rstrip(" .-'")
            out.append(Found(s, (m.start(), m.start("city") + len(city)), text[slice(*s)], m["plz"], city))
        else:
            out.append(Found(s, None, text[slice(*s)]))
    return sorted(out, key=lambda f: (f.street or f.place)[0])


# ---- Zuordnung -----------------------------------------------------------
_CODE = re.compile(r"(Straße|Ort|PLZ|Stadt|Adresse)_(\d{3,})(?!\d)")


@dataclass
class Book:
    """Alle Adressen eines Durchlaufs. Im Modus CODE liegen sie im (kopierten) Projekt."""
    project: object
    mode: str
    entries: dict[int, Address] = field(default_factory=dict)
    counts: dict[int, int] = field(default_factory=dict)
    skipped: set[int] = field(default_factory=set)      # vom Nutzer abgewählt
    known: set[int] = field(default_factory=set)        # schon vor diesem Durchlauf vergeben

    def __post_init__(self) -> None:
        if self.mode == CODE:
            self.entries = self.project.addresses
            self.known = set(self.entries)
        self._fakes = {k for a in self.entries.values() for k in (street_key(a.fake_street), place_key("", a.fake_city)) if k}

    def _match(self, street: str, plz: str, city: str) -> Address | None:
        sk, pk = street_key(street), place_key(plz, city)
        for a in self.entries.values():
            own_street, own_place = a.keys
            if sk == own_street and (pk == own_place or sk and (not pk or not own_place)):
                return a
        return None

    def _is_fake(self, street: str, city: str) -> bool:
        return bool(street) and street_key(street) in self._fakes or bool(city) and place_key("", city) in self._fakes

    def lookup(self, street: str, plz: str, city: str) -> Address | None:
        return None if self._is_fake(street, city) else self._match(street, plz, city)

    def learn(self, street: str, plz: str = "", city: str = "") -> Address | None:
        if self.mode == KEEP or self._is_fake(street, city):
            return None
        entry = self._match(street, plz, city)
        if entry is None:
            entry = Address(self.project.next_address if self.mode == CODE else len(self.entries) + 1, street, plz, city)
            if self.mode == CODE:
                self.project.next_address += 1
                self._invent(entry)
            self.entries[entry.id] = entry
        elif not entry.city and city:
            entry.plz, entry.city = plz, city
        if entry.key in self.project.ignored_addresses:
            self.skipped.add(entry.id)
        self.counts[entry.id] = self.counts.get(entry.id, 0) + 1
        return entry

    def _invent(self, entry: Address) -> None:
        taken = {k for a in self.entries.values() for k in a.keys} | self._fakes | {fold(n) for n in fakenames.LAST}
        real = {re.sub(r"\d+", "", street_key(a.street)).strip() for a in self.entries.values()} | {re.sub(r"\d+", "", street_key(entry.street)).strip()}
        while not entry.fake_street:
            street = secrets.choice(fakenames.FRONT) + secrets.choice(("weg", "allee", "gasse", "ring", "pfad", "straße")) \
                + f" {secrets.randbelow(98) + 1}"
            if street_key(street) not in taken and re.sub(r"\d+", "", street_key(street)).strip() not in real:
                entry.fake_street = street
        attempts = 0
        while not entry.fake_city:
            attempts += 1
            city = secrets.choice(fakenames.FRONT) + ("er " + secrets.choice(fakenames.FRONT) if attempts > 60 else "") \
                + secrets.choice(("hausen", "dorf", "stadt", "heide", "kirchen", "leben"))
            if place_key("", city) not in taken:
                entry.fake_city = city
        self._fakes |= {street_key(entry.fake_street), place_key("", entry.fake_city)}

    def learn_whole(self, text: str) -> None:
        """Anschrift, die das große Sprachmodell als Ganzes erkannt hat: "Bült 3, 48143 Münster"."""
        text = re.sub(r"\s+", " ", re.sub(r"\s*\([^)]*\)", "", text)).strip(" ,;.")            # "Zum Wasserturm 3 (Hinterhaus), …"
        if whole := [f for f in find(text) if f.street and f.place]:
            for f in whole:
                self.learn(f.street_text, f.plz, f.city)
            return
        m = re.fullmatch(rf"(?P<s>[^\W\d_].{{1,60}}?[ ]?{_NUM})?(?:{_GAP}(?<!\d)(?P<plz>(?:D[- ])?\d{{5}}|(?:A|CH)[- ]\d{{4}})[ ](?P<city>[^\d,;]{{2,50}}))?", text)
        if m and (m["s"] or m["plz"]):
            self.learn(m["s"] or "", m["plz"] or "", (m["city"] or "").strip())

    def learn_text(self, text: str) -> None:
        for f in find(text):
            self.learn(f.street_text, f.plz, f.city)

    def active(self, entry: Address | None) -> bool:
        return entry is not None and entry.id not in self.skipped

    def render(self, entry: Address, kind: str) -> str:
        """kind: Straße, Ort (mit PLZ), PLZ, Stadt oder Adresse"""
        if self.mode == BLACK:
            return BAR
        if self.project.style == "fake":
            return {"Straße": entry.fake_street, "Ort": entry.fake_place, "PLZ": f"{entry.id:05d}", "Stadt": entry.fake_city,
                    "Adresse": f"{entry.fake_street}, {entry.fake_place}"}[kind]
        return f"{kind}_{entry.id:03d}"

    def spans(self, text: str) -> list[tuple[int, int, str]]:
        if self.mode == KEEP or not self.entries:
            return []
        out = []
        for f in find(text):
            entry = self._match(f.street_text, f.plz, f.city)
            if self.active(entry):
                out += [(*where, self.render(entry, kind)) for where, kind in ((f.street, "Straße"), (f.place, "Ort")) if where]
        # Bekannte Straßen auch dort, wo Postleitzahl und Ort fehlen oder die Schreibweise ungewöhnlich ist
        known = {key(a.street): (a, "Straße") for a in self.entries.values() if re.search(r"[^\W\d_]{3}.*\d", a.street)}
        known |= {key(a.place): (a, "Ort") for a in self.entries.values() if a.plz and a.city}
        for start, end, found in find_known(text, known):
            entry, kind = known[found]
            if self.active(entry) and not re.match(r"[-/]?\d|[.,]\d", text[end:]) and not any(s < end and start < e for s, e, _ in out):
                out.append((start, end, self.render(entry, kind)))
        return out

    def block_spans(self, blocks: list) -> dict[tuple[str, int], list[tuple[int, int, str]]]:
        """Wie spans(), aber über Absätze hinweg: Straße und Ort stehen oft untereinander."""
        out: dict[tuple[str, int], list] = {}
        for text, places in joined(blocks):
            for span in self.spans(text):
                place_span(out, places, *span)
        return out

    def remaining(self, text: str) -> list[str]:
        """Adressen, die in der fertigen Datei noch stehen und nicht abgewählt sind."""
        if self.mode == KEEP:
            return []
        # Straße und Ort können in getrennten Absätzen stehen: jeder Teil zählt für sich
        kept = {k for n in self.skipped if n in self.entries for k in self.entries[n].keys if k}
        out = []
        for f in find(text):
            parts = {street_key(f.street_text), place_key(f.plz, f.city)} - {""}
            if not self._is_fake(f.street_text, f.city) and not parts <= kept:
                out.append(text[(f.street or f.place)[0]:(f.place or f.street)[1]].replace("\n", ", "))
        return out

    def finish(self, skipped: set[int]) -> None:
        """Auswahl des Nutzers übernehmen und für das nächste Mal merken."""
        self.skipped = set(skipped)
        ignored = set(self.project.ignored_addresses)
        for number in self.counts:
            entry = self.entries[number]
            (ignored.add if number in skipped else ignored.discard)(entry.key)
        self.project.ignored_addresses = sorted(ignored)


def place_span(out: dict[tuple[str, int], list], places: list, start: int, end: int, new: str) -> None:
    """Fundstelle aus joined() auf ihre Absätze verteilen. Geht sie über einen Umbruch, steht das Pseudonym nur im ersten Teil."""
    for offset, block in places:
        a, b = max(start, offset), min(end, offset + len(block.text))
        if a < b:
            out.setdefault((block.part, block.index), []).append((a - offset, b - offset, new if a == start else ""))


def joined(blocks: list):
    """Absätze eines Dokumentteils aneinanderhängen: (Text, [(Anfang, Block)])."""
    parts: dict[tuple, list] = {}
    for block in blocks:
        parts.setdefault((block.part, block.ocr), []).append(block)
    for group in parts.values():
        text, places = "", []
        for block in group:
            places.append((len(text), block))
            text += block.text + "\n"
        yield text, places


def restore_spans(addresses: dict[int, Address], text: str) -> list[tuple[int, int, str]]:
    """Pseudonyme beider Stile zurück in echte Adressen."""
    spans = []
    if not addresses:
        return spans
    real = lambda a: {"Straße": a.street, "Ort": a.place, "PLZ": a.plz, "Stadt": a.city, "Adresse": a.display}
    if "_" in text:
        spans += [(*m.span(), real(a)[m[1]]) for m in _CODE.finditer(text) if (a := addresses.get(int(m[2])))]
    if re.fullmatch(r"\s*00\d{3}\s*", text) and (a := addresses.get(int(text))):
        return [(0, len(text), a.plz)]
    for a in addresses.values():
        for fake, original in ((a.fake_street, a.street), (a.fake_place, a.place), (a.fake_city, a.city)):
            pos = text.find(fake) if fake else -1
            while pos >= 0:
                end = pos + len(fake)
                clear = not text[pos - 1:pos].isalnum() if pos else True
                if clear and not text[end:end + 1].isalnum() and not any(s < end and pos < e for s, e, _ in spans):
                    spans.append((pos, end, original))
                pos = text.find(fake, end)
    return spans
