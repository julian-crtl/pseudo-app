"""Zerlegen, Vergleichen und Wiederfinden von Personennamen."""
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from functools import cached_property, lru_cache

from rapidfuzz.distance import Levenshtein

_TITLES = {"herr", "herrn", "frau", "hr", "fr", "dr", "prof", "professor", "professorin",
           "doktor", "dipl", "mag", "familie", "fam"}
_SUBTITLES = {"med", "dent", "vet", "rer", "nat", "phil", "jur", "iur", "pol", "habil",
              "ing", "kfm", "inf", "theol", "oec"}
_PARTICLES = {"von", "van", "de", "der", "den", "del", "della", "da", "di", "du", "le", "la",
              "el", "al", "bin", "ibn", "zu", "zur", "zum", "vom", "ten", "ter", "dos", "das", "af", "av"}
_TRAILING_DEGREE = re.compile(
    r"\s*,\s*(?:M\.?\s?A|B\.?\s?A|M\.?\s?Sc|B\.?\s?Sc|MBA|LL\.?\s?M|Ph\.?\s?D)\.?\s*$", re.I)
_PLACEHOLDERS = {"", "na", "ka", "nn", "unbekannt", "keine", "keiner", "keine angabe", "leer",
                 "anonym", "summe", "gesamt", "total", "unknown", "none", "nan"}
_COMPANY = re.compile(r"\b(?:GmbH|AG|KG|OHG|GbR|UG|mbH|SE|e\.\s?V\.|Ltd|Inc)(?=\W|$)")

WORD = re.compile(r"[^\W_]+(?:['’`´][^\W_]+)*")
_SPECIAL = str.maketrans({"ä": "ae", "ö": "oe", "ü": "ue", "ß": "ss", "ø": "o", "ł": "l",
                          "đ": "d", "ð": "d", "æ": "ae", "œ": "oe", "ı": "i", "þ": "th",
                          "'": None, "’": None, "`": None, "´": None})


@lru_cache(maxsize=200_000)
def fold(text: str) -> str:
    """Kleinschreibung ohne Akzente; Umlaute werden zu ae/oe/ue."""
    text = unicodedata.normalize("NFC", text).lower().translate(_SPECIAL)
    text = unicodedata.normalize("NFKD", text)
    return "".join(c for c in text if not unicodedata.combining(c))


def words(text: str) -> list[str]:
    return WORD.findall(unicodedata.normalize("NFC", text))


@dataclass(frozen=True)
class ParsedName:
    first: str          # Anzeigeform, z. B. "Hans-Peter"
    last: str           # Anzeigeform, z. B. "von der Heide"
    gender: str = ""    # nur falls aus der Anrede ableitbar

    @cached_property
    def first_tokens(self) -> tuple[str, ...]:
        return tuple(fold(w) for w in words(self.first))

    @cached_property
    def last_tokens(self) -> tuple[str, ...]:
        return tuple(fold(w) for w in words(self.last))

    @cached_property
    def tokens(self) -> tuple[str, ...]:
        return self.first_tokens + self.last_tokens

    @cached_property
    def key(self) -> str:
        """Vergleichsschlüssel. "Herr Müller" und "Frau Müller" sind verschiedene Angaben."""
        if len(self.tokens) == 1 and self.gender:
            return f"{self.tokens[0]} ({self.gender})"
        return " ".join(self.tokens)

    @cached_property
    def display(self) -> str:
        return f"{self.first} {self.last}".strip()

    @cached_property
    def completeness(self) -> int:
        """0 = nur ein Wort, 1 = abgekürzter Vorname, 2 = voller Name."""
        if len(self.tokens) < 2 or not self.first_tokens:
            return 0
        return 1 if any(len(t) == 1 for t in self.first_tokens) else 2


def strip_titles(text: str) -> tuple[str, str]:
    """Entfernt führende Titel/Anreden. Liefert (Rest, Geschlecht)."""
    gender, seen = "", False
    while True:
        m = WORD.search(text)
        if not m:
            return ("" if seen else text), gender
        token = fold(m.group())
        rest = text[m.end():]
        if token in _TITLES or (seen and token in _SUBTITLES and re.match(r"\s*[.\-)]", rest)):
            if token in ("herr", "herrn", "hr"):
                gender = "m"
            elif token in ("frau", "fr"):
                gender = "f"
            seen = True
            text = rest.lstrip(" .-)")
            continue
        return text, gender


@lru_cache(maxsize=100_000)
def parse_name(raw: str) -> ParsedName:
    text = re.sub(r"\s+", " ", unicodedata.normalize("NFC", raw)).strip()
    text = _TRAILING_DEGREE.sub("", text)
    text = re.sub(r"\bh\.\s?c\.\s?", "", text)      # "Dr. h. c."
    text = re.sub(r"\(.*?\)|\bgeb(?:orene?r?|\.)\s.*$", " ", text).strip(" ,") or text
    if "," in text:
        last, first = text.split(",", 1)
        last, g1 = strip_titles(last.strip())
        first, g2 = strip_titles(first.strip())
        return ParsedName(first.strip(" ,"), last.strip(), g1 or g2)
    text, gender = strip_titles(text)
    parts = text.split()
    if len(parts) < 2:
        return ParsedName("", text.strip(), gender)
    cut = len(parts) - 1
    for i in range(1, len(parts) - 1):
        if fold(parts[i]).strip(".") in _PARTICLES:
            cut = i
            break
    return ParsedName(" ".join(parts[:cut]), " ".join(parts[cut:]), gender)


def is_placeholder(text: str) -> bool:
    folded = " ".join(fold(w) for w in words(text))
    return folded.replace(" ", "") in _PLACEHOLDERS or folded in _PLACEHOLDERS \
        or not any(c.isalpha() for c in text)


_SPLIT = re.compile(r"(\s*[;/\n&+]\s*|\s+(?:und|u\.|and|UND|U\.|AND)\s+)")


def split_people(text: str) -> list[tuple[str | None, str]]:
    """Teilt "Anna Schmidt und Peter Wagner" in Namen und Trennzeichen.

    Liefert Paare (Name oder None, Originaltext). Bei "Max und Anna Müller" gehört
    zum Text "Max" der Name "Max Müller".
    """
    if _COMPANY.search(text):
        return [(text.strip(), text)]
    pieces = _SPLIT.split(text)
    names = [p.strip() for p in pieces[::2]]
    if len(names) > 1 and all(names):
        following = parse_name(names[-1])
        if following.first and "," not in names[-1]:
            names = [f"{n} {following.last}" if len(words(parse_name(n).display)) == 1 else n
                     for n in names]
    out: list[tuple[str | None, str]] = []
    for i, piece in enumerate(pieces):
        if piece:
            name = names[i // 2] if i % 2 == 0 else None
            out.append((name if name and not is_placeholder(name) else None, piece))
    return out


def similarity_reason(a: ParsedName, b: ParsedName) -> str | None:
    """Grund, warum a und b dieselbe Person sein KÖNNTEN – oder None."""
    ta, tb = a.tokens, b.tokens
    if not ta or not tb:
        return None
    if ta != tb and sorted(ta) == sorted(tb):
        return "Vor- und Nachname sind vertauscht"
    if a.last_tokens == b.last_tokens:
        if not a.first_tokens or not b.first_tokens:
            return "Es ist nur der Nachname angegeben"
        if all(x == y or (min(len(x), len(y)) == 1 and x[0] == y[0])
               for x, y in zip(a.first_tokens, b.first_tokens)):
            if len(a.first_tokens) != len(b.first_tokens):
                return "Ein weiterer Vorname kommt dazu oder fehlt"
            return "Der Vorname ist abgekürzt"
    for x, y in ((a, b), (b, a)):
        if len(x.tokens) == 1 and len(y.tokens) > 1:
            if x.tokens[0] in y.first_tokens[:1]:       # leer bei "Müller-Schmidt" ohne Vornamen
                return "Es ist nur der Vorname angegeben"
            if x.tokens[0] in y.last_tokens:
                return "Es ist nur ein Teil des Nachnamens angegeben"
    if a.first_tokens and a.first_tokens == b.first_tokens:
        sa, sb = set(a.last_tokens) - _PARTICLES, set(b.last_tokens) - _PARTICLES
        if sa and sb and (sa < sb or sb < sa):
            return "Der Nachname ist nur teilweise gleich (Doppelname?)"
    ka, kb = " ".join(ta), " ".join(tb)
    longest = max(len(ka), len(kb))
    distance = Levenshtein.distance(ka, kb, score_cutoff=2)
    if distance == 1 and longest >= 6:
        return "Die Schreibweise unterscheidet sich minimal (Tippfehler?)"
    if distance == 2 and longest >= 14 and (
            a.first_tokens == b.first_tokens or a.last_tokens == b.last_tokens):
        return "Die Schreibweise unterscheidet sich leicht (Tippfehler?)"
    return None


class PhraseIndex:
    """Findet bekannte, mehrteilige Namen in beliebigem Text.

    Vergleicht Wortfolgen statt Zeichenketten. Deshalb werden auch
    "Müller, Max", "max.mueller@…" und "Akte_Max_Müller" erkannt.
    """
    _GAP = re.compile(r"[\s,.\-_\u2010-\u2015]{1,3}")

    def __init__(self) -> None:
        self._entries: dict[str, tuple] = {}        # "max mueller"
        self._swapped: dict[str, tuple] = {}        # "mueller max", nachrangig
        self._max = 0

    def _add(self, table: dict[str, tuple], tokens: tuple[str, ...], value) -> None:
        if len(tokens) < 2 or sum(map(len, tokens)) < 4:
            return
        known = table.setdefault(" ".join(tokens), (value,))
        if value not in known:                      # Namensvetter: beide merken
            table[" ".join(tokens)] = (*known, value)
        self._max = max(self._max, len(tokens))

    def add_phrase(self, tokens: tuple[str, ...], value) -> None:
        self._add(self._entries, tokens, value)

    def add_name(self, name: ParsedName, value) -> None:
        self._add(self._entries, name.first_tokens + name.last_tokens, value)
        self._add(self._swapped, name.last_tokens + name.first_tokens, value)

    def _lookup(self, phrase: str) -> tuple | None:
        return self._entries.get(phrase) or self._swapped.get(phrase)

    def find(self, text: str):
        """Liefert (start, ende, werte, endung) ohne Überlappungen.

        `werte` hat mehr als einen Eintrag, wenn mehrere Personen so heißen.
        """
        if self._max == 0 or len(text) < 4:
            return
        spans = [(m.start(), m.end(), fold(m.group())) for m in WORD.finditer(text)]
        i = 0
        while i < len(spans):
            hit = None
            run = [spans[i][2]]
            for j in range(i + 1, min(i + self._max, len(spans))):
                if not self._GAP.fullmatch(text[spans[j - 1][1]:spans[j][0]]):
                    break
                run.append(spans[j][2])
                if self._double_name(text, spans[j - 1][1], spans[j][0], spans[j][1]):
                    continue
                phrase = " ".join(run)
                value = self._lookup(phrase)
                if value is not None:
                    hit = (j, spans[j][1], value, "")
                elif phrase.endswith("s") and text[spans[j][1] - 1] == "s":
                    value = self._lookup(phrase[:-1])      # Genitiv: "Max Müllers"
                    if value is not None:
                        hit = (j, spans[j][1], value, "s")
            if hit:
                yield spans[i][0], hit[1], hit[2], hit[3]
                i = hit[0] + 1
            else:
                i += 1

    @staticmethod
    def _double_name(text: str, gap_start: int, gap_end: int, end: int) -> bool:
        """"Anna Müller" darf nicht in "Anna Müller-Schmidt" gefunden werden."""
        return "-" not in text[gap_start:gap_end] and "_" not in text[gap_start:gap_end] \
            and text[end:end + 1] == "-" and text[end + 1:end + 2].isupper()

    def spans(self, text: str, render) -> list[tuple[int, int, str]]:
        """Ersetzungen als (start, ende, neuer Text)."""
        out = []
        for start, end, values, suffix in self.find(text):
            new = render(values)
            if not re.search(r"\s", text[start:end]):   # Dateiname, E-Mail o. Ä.
                new = new.replace(" ", "_")
            out.append((start, end, new + suffix))
        return out

    def replace(self, text: str, render) -> str:
        return apply_spans(text, self.spans(text, render))


def apply_spans(text: str, spans: list[tuple[int, int, str]]) -> str:
    out, pos = [], 0
    for start, end, new in sorted(spans):
        out += [text[pos:start], new]
        pos = end
    return "".join(out) + text[pos:]


# ---- Feste Werte im Text -------------------------------------------------
def locate(text: str, value: str) -> str:
    """`value` so, wie es wirklich im Text steht: Das Sprachmodell gibt Zeilenumbrüche als Leerzeichen wieder. "" = nicht im Text."""
    value = value.strip()
    if not value or value in text:
        return value
    if m := re.search(r"\s+".join(map(re.escape, value.split())), text):
        return m.group()
    found = find_known(text, {key(value): None}) if key(value) else []
    return text[found[0][0]:found[0][1]] if found else ""


RUN = re.compile(r"[^\W_]+")


def key(value: str) -> str:
    """"MS-XY 443" und "MS XY 443" sind dasselbe."""
    return "".join(RUN.findall(value)).casefold()


def find_known(text: str, known: dict[str, object]) -> list[tuple[int, int, str]]:
    """Bekannte Werte (Schlüssel aus key()) im Text: [(Anfang, Ende, Schlüssel)], der längste gewinnt.

    Leerzeichen, Striche und Zeilenumbrüche dürfen anders stehen als beim ersten Fund.
    """
    longest = max(map(len, known), default=0)
    runs = [m.span() for m in RUN.finditer(text)]
    out, i = [], 0
    while i < len(runs):
        joined, best = "", None
        for j in range(i, len(runs)):
            if j > i and (runs[j][0] - runs[j - 1][1] > 3 or "_" in text[runs[j - 1][1]:runs[j][0]]):
                break
            joined += text[slice(*runs[j])].casefold()
            if len(joined) > longest:
                break
            if joined in known and text[runs[j][1]:runs[j][1] + 1] != "_" and text[max(0, runs[i][0] - 1):runs[i][0]] != "_":
                best = j
        if best is None:
            i += 1
        else:
            start, end = runs[i][0], runs[best][1]
            out.append((start, end, "".join(RUN.findall(text[start:end])).casefold()))
            i = best + 1
    return out
