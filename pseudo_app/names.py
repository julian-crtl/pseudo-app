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


def _strip_titles(text: str) -> tuple[str, str]:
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
        last, g1 = _strip_titles(last.strip())
        first, g2 = _strip_titles(first.strip())
        return ParsedName(first.strip(" ,"), last.strip(), g1 or g2)
    text, gender = _strip_titles(text)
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


_SPLIT = re.compile(r"(\s*[;/\n&+]\s*|\s+(?:und|u\.|and)\s+)")


def split_people(text: str) -> list[tuple[bool, str]]:
    """Teilt "Anna Schmidt und Peter Wagner" in Namen und Trennzeichen.

    Liefert Paare (ist_name, text). "Max und Anna Müller" ergibt zweimal Müller.
    """
    if _COMPANY.search(text):
        return [(True, text)]
    pieces = _SPLIT.split(text)
    names = pieces[::2]
    if len(names) > 1 and all(n.strip() for n in names):
        following = parse_name(names[-1])
        if following.first and "," not in names[-1]:
            names = [f"{n} {following.last}" if len(words(parse_name(n).display)) == 1 else n
                     for n in names]
    out: list[tuple[bool, str]] = []
    for i, name in enumerate(names):
        if name:
            out.append((not is_placeholder(name), name))
        if 2 * i + 1 < len(pieces):
            out.append((False, pieces[2 * i + 1]))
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
            if x.tokens[0] == y.first_tokens[0]:
                return "Es ist nur der Vorname angegeben"
            if x.tokens[0] in y.last_tokens:
                return "Es ist nur ein Teil des Nachnamens angegeben"
    if a.first_tokens and a.first_tokens == b.first_tokens:
        sa, sb = set(a.last_tokens) - _PARTICLES, set(b.last_tokens) - _PARTICLES
        if sa and sb and (sa < sb or sb < sa):
            return "Der Nachname ist nur teilweise gleich (Doppelname?)"
    longest = max(len(a.key), len(b.key))
    distance = Levenshtein.distance(a.key, b.key, score_cutoff=2)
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
        self._entries: dict[str, object] = {}
        self._max = 0

    def add(self, tokens: tuple[str, ...], value: object) -> None:
        if len(tokens) < 2 or sum(map(len, tokens)) < 4:
            return
        key = " ".join(tokens)
        if self._entries.setdefault(key, value) != value:
            self._entries[key] = None       # mehrdeutig: nicht automatisch ersetzen
        self._max = max(self._max, len(tokens))

    def add_name(self, name: ParsedName, value: object) -> None:
        self.add(name.first_tokens + name.last_tokens, value)
        self.add(name.last_tokens + name.first_tokens, value)

    def find(self, text: str):
        """Liefert (start, ende, wert, endung) ohne Überlappungen."""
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
                phrase = " ".join(run)
                value = self._entries.get(phrase)
                if value is not None:
                    hit = (j, spans[j][1], value, "")
                elif phrase.endswith("s") and text[spans[j][1] - 1] == "s":
                    value = self._entries.get(phrase[:-1])      # Genitiv: "Max Müllers"
                    if value is not None:
                        hit = (j, spans[j][1], value, "s")
            if hit:
                yield spans[i][0], hit[1], hit[2], hit[3]
                i = hit[0] + 1
            else:
                i += 1

    def replace(self, text: str, render) -> str:
        out, pos = [], 0
        for start, end, value, suffix in self.find(text):
            new = render(value)
            if not re.search(r"\s", text[start:end]):   # Dateiname, E-Mail o. Ä.
                new = new.replace(" ", "_")
            out += [text[pos:start], new, suffix]
            pos = end
        return "".join(out) + text[pos:] if out else text
