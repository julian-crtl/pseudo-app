"""Findet Personennamen im Fließtext – offline, mit Sprachmodell und Regeln."""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from functools import lru_cache

from rapidfuzz.distance import Levenshtein

from . import medicine, ner
from .blocks import PURPOSE, Block
from .companies import keyword_group, like_person, listed_group
from .lexicon import AFTER_TITLE_NOT_NAME, ALSO_SURNAMES, NOT_IN_NAMES, ROLE_WORDS, SURNAMES, first_name_gender
from .names import (PhraseIndex, WORD, _PARTICLES, fold, is_placeholder, parse_name, split_people,
                    strip_titles)
from .project import FIRST, FULL, LAST
from .tables import classify_header

# Ein Punkt gehört nur zu Abkürzungen ("M. Müller"), sonst endet dort der Satz
_CAP = r"(?:[A-ZÄÖÜÀ-ÖØ-ÞĀ-Ž]\.|[A-ZÄÖÜÀ-ÖØ-ÞĀ-Ž][^\W\d_]*(?:['’][^\W\d_]+)*(?:-[^\W\d_]+)*)"
_PART = r"(?:von|van|de|der|den|del|della|da|di|du|zu|zur|zum|vom|al|el|bin|ibn|ten|ter|dos)"
_TITLE = r"(?:Herrn?|Frau|Hr\.|Fr\.|Dr\.|Prof\.|Professorin|Professor|Familie|Fam\.|Dipl\.-\w+\.)"
_TITLED = re.compile(rf"\b{_TITLE}(?:\s*(?:Dr\.|Prof\.|med\.|jur\.|rer\.|nat\.|phil\.|h\.\s?c\.|Dipl\.-\w+\.))*"
                     rf"[ \u00a0]+(?P<name>(?:{_PART}[ \u00a0]+)*{_CAP}(?:[ \u00a0]+(?:{_PART}[ \u00a0-]+)*{_CAP}){{0,3}})")
_PAIR = re.compile(rf"(?<![\w-])(?P<name>{_CAP}(?:[ \u00a0]+{_PART})*[ \u00a0-]+{_CAP})(?![\w-])")
# "Patientin Erika Beispiel": gilt auch, wenn der Nachname ein normales Wort ist
_PATIENT = re.compile(rf"\b(?:Patient(?:in)?|Pat\.|Versicherter?|Betrifft|Betreff|Ehemann|Ehefrau|Sohn|Tochter|Mutter|Vater|Bruder)"
                      rf"[ \u00a0]*:?[ \u00a0]+(?P<name>{_CAP}(?:[ \u00a0]+{_CAP})?(?:[ \u00a0]+{_PART})*[ \u00a0]+{_CAP})(?![\w-])")
_LABEL = re.compile(r"^\s*(?P<label>[^:\n\t]{3,40}):[ \t\u00a0]*(?P<value>[^\n\t;]+)")
_GENDER_BEFORE = re.compile(r"\b(Herrn?|Hr\.|Frau|Fr\.)\s+(?:(?:Prof|Dr|Dipl|med|jur|rer|nat|phil)\S*\s+)*$")
_JOB = re.compile(r"\w*(?:therapeut|psycholog|ärztin|arzt|chirurg|pfleger|schwester|helfer|operateur|untersucher)(?:in)?", re.I)
_NURSE = re.compile(rf"\b(?:\w*[Ss]chwester|\w*[Pp]fleger(?:in)?|Hebamme|Psychologin|Psychologe)[ \u00a0]+(?P<name>{_CAP})(?![\w-])")
_TITLE_BEFORE = re.compile(r"\b(?:Herrn?|Frau|Hr\.|Fr\.|Dr\.|Prof\.|Professorin|Professor|med\.|Familie|Fam\.|Patient(?:in)?:?|"
                           r"Schwester|Pfleger|Name:|(?:Ober|Assistenz|Fach|Chef|Haus|Stations)(?:arzt|ärztin))\s+$")
_ORG = re.compile(r"\s*(?:GmbH|AG|KG|OHG|GbR|UG|mbH|SE|e\.\s?V\.|&|Stiftung|Institut|Straße|Str\.|Platz)")

_STREET = re.compile(r"(?:weg|platz|allee|gasse|ring|damm|ufer)$", re.I)

_SMALL_WORDS = {"an", "herrn", "herr", "frau", "von", "für", "fuer", "und", "der", "die", "das", "in", "im", "zu", "mit", "bei", "dr", "familie"}
CONTEXT = 38
NAME_KINDS = (FULL, FIRST, LAST)


@dataclass
class Hit:
    block: Block
    start: int
    end: int
    raw: str
    sure: bool
    kind: str = FULL
    gender: str = ""
    ref: object = None              # NameRef, setzt engine
    prio: int = 9                   # Quelle: 0 Tabelle, 1 bekannt, 2 Titel/Sprachmodell, ab 4 Hinweise
    titled: bool = False            # steht hinter "Herr", "Dr." usw.
    term: bool = False              # medizinischer Fachbegriff, bleibt stehen
    model: bool = False             # nur die Sprachmodelle sind sicher, kein Titel oder bekannter Name
    likely: bool = True             # unsicher, aber im Zweifel ersetzen
    score: float = 0.0              # Einschätzung des zweiten Sprachmodells: Mensch (0–1)
    read: bool = False              # erst in der Kontrolllesung des großen Sprachmodells gefunden

    @property
    def key(self) -> str:
        return parse_name(self.raw).key


@dataclass
class Suggestion:
    """Unsicherer Fund, über den der Mensch entscheidet (gilt für alle gleichen Stellen)."""
    raw: str
    count: int = 0
    contexts: list[str] = field(default_factory=list)
    accepted: bool = True           # im Zweifel wird ersetzt
    settled: bool = False           # vom großen Sprachmodell oder vom Nutzer entschieden
    chosen: bool = False            # vom Nutzer entschieden: gilt auch für spätere Dateien
    strong: bool = False            # bekannter Vorname und Sprachmodell stimmen überein: wird immer ersetzt
    score: float = 0.0              # höchste Einschätzung des kleinen Sprachmodells
    passage: str = ""               # eine Fundstelle mit mehr Text darum herum
    meaning: str = ""               # was das große Sprachmodell darin sieht, siehe assist.py


@dataclass
class FirmHit:
    """Mögliche Firma im Fließtext."""
    block: Block
    start: int
    end: int
    score: float = 1.0
    sure: bool = False              # so genannt: "Fa. Steinbeißer", "Ihr Einkauf bei …"

    @property
    def raw(self) -> str:
        return re.sub(r"\s+", " ", self.block.text[self.start:self.end])


@lru_cache(maxsize=1)
def model():
    import de_core_news_lg
    return de_core_news_lg.load(disable=["parser", "lemmatizer", "attribute_ruler"])


def readable(text: str) -> float | None:
    """Anteil echter Wörter (0–1), None bei zu wenig Text. Erkennt Zeichensalat."""
    found = [w for w in re.findall(r"[^\W\d_]{3,}", text)]
    if len(found) < 5:
        return None
    vocab = model().vocab
    return sum(vocab.has_vector(w) or vocab.has_vector(w.lower()) for w in found) / len(found)


class _Finder:
    """Sammelt überlappende Funde eines Absatzes; der verlässlichste gewinnt."""

    def __init__(self, block: Block):
        self.block, self.found = block, []

    def add(self, start: int, end: int, sure: bool, prio: int, kind: str = FULL,
            raw: str | None = None) -> None:
        text = self.block.text
        while start < end and not text[start].isalnum():
            start += 1
        while end > start and not (text[end - 1].isalnum() or text[end - 1] == "."):
            end -= 1
        piece = text[start:end]
        if piece.lower().startswith("beispiel") and re.search(r"\bzum\s+$", text[:start], re.I):
            return
        # Titel und Rollenwörter gehören nicht zum Namen
        rest, _ = strip_titles(piece)
        start += len(piece) - len(rest)
        while (m := re.match(r"([^\W\d_]+)\s+(?=\S)", text[start:end])) and (
                m.group(1).lower() in ROLE_WORDS or _JOB.fullmatch(m.group(1))):
            start += m.end()
        rest, _ = strip_titles(text[start:end])             # "Operateur Dr. Weber"
        start = end - len(rest)
        piece = text[start:end]
        if piece.endswith(".") and not re.search(r"\b\w\.$", piece):
            end, piece = end - 1, piece[:-1]
        if {w.lower() for w in WORD.findall(piece)} <= _SMALL_WORDS:
            return                                                  # "An Herrn"
        digits = sum(c.isdigit() for c in piece)
        misread = self.block.ocr and digits * 3 <= len(piece)       # "Mü1ler"
        if len(piece) < 2 or is_placeholder(piece) or digits and not misread \
                or piece.lower() in ROLE_WORDS:
            return
        if prio >= 2 and self.block.part.startswith("Tabelle"):     # Buchungstext: "Jonas Februar"
            found = list(WORD.finditer(text, start, end))
            while found and found[0].group().lower() in NOT_IN_NAMES:
                found.pop(0)
            while found and found[-1].group().lower() in NOT_IN_NAMES - ALSO_SURNAMES:
                found.pop()
            if not found:
                return
            start, end = found[0].start(), end if text[end - 1] == "." and found[-1].end() == end - 1 else found[-1].end()
            piece = text[start:end]
        if prio >= 2 and re.search(r"stra(?:ß|ss)e$|str\.?$", piece, re.I) \
                or prio >= 2 and _STREET.search(piece) and re.match(r"\s+\d", text[end:]):
            return                                                  # "Schäferstraße", "Lindenweg 3"
        before = _GENDER_BEFORE.search(text[:start])
        gender = "" if not before else "m" if before.group(1).startswith("H") else "f"
        self.found.append((prio, start - end, Hit(self.block, start, end, raw or piece, sure, kind, gender,
                                                     prio=prio, titled=bool(_TITLE_BEFORE.search(text[:start])))))

    def result(self) -> list[Hit]:
        chosen: list[Hit] = []
        for _, _, hit in sorted(self.found, key=lambda f: f[:2]):
            clash = next((h for h in chosen if h.start < hit.end and hit.start < h.end), None)
            if clash is None:
                chosen.append(hit)
            elif clash.start == hit.start and hit.end <= clash.end:
                clash.sure = clash.sure or hit.sure     # "Dr. Mohammed" + "Mohammed al-Farsi"
                clash.gender = clash.gender or hit.gender
        return sorted(chosen, key=lambda h: h.start)


def _good_name(text: str) -> bool:
    """Mehrteilig und mit einem bekannten Vornamen beginnend."""
    name = parse_name(text)
    return bool(name.completeness == 2 and len(name.last.strip(".")) > 1 and name.last.split()[-1][0].isupper()
                and first_name_gender(name.first.split()[0]) is not None)


_JOINED = re.compile(r"\s*\./\.\s*|\s+(?:und|u\.|&|\+|sowie)\s+|\s*/\s*|(?<=[^\W\d_]{2})(?<!\bdr)(?<!\bmed)(?<!\bprof)(?<!\bdipl)(?<!\bst)\.\s+", re.I)
_SIGNED = re.compile(r"(?:gez\.\s*)?(?:i\.\s?[AV]\.\s*|ppa\.\s*)", re.I)
_PERSON, _DOUBT = 0.5, 0.1
# Hier steht fast immer ein Mensch: "Laut Umberath nimmt er …", "Rücksprache mit Ohlendiek"
_SPOKE = re.compile(r"\b(?:laut|lt\.|(?:rücksprache|telefonat|gespräch|absprache|besprechung) mit|anruf von)\s+$", re.I)
_MAIDEN = re.compile(rf"\b[A-ZÄÖÜ][\w-]+,?\s+\(?(?P<how>geb\.|geborene[rn]?)\s+(?P<name>(?:{_PART}\s+)*{_CAP})")
_ARTICLE = re.compile(r"\b(?:d(?:er|ie|as|en|em|es)|(?:k?ein|dies|jed)(?:e[rnms]?)?|vom|zu[mr]|beim|ins?|am)\s+(?P<noun>[^\W\d_]{3,})(?![\w-])", re.I)


def _entity_spans(text: str, start: int, end: int) -> list[tuple[int, int]]:
    """Das zweite Modell nimmt in Stichworten gern Nachbarwörter mit: "Miete Maerz Oma Hiltrud" -> "Hiltrud"."""
    if m := _SIGNED.match(text, start, end):
        start = m.end()                                     # "i. A. M. Oberhuber"
    out, pos = [], start
    cuts = list(_JOINED.finditer(text, start, end))
    commas = list(re.finditer(r"\s*,\s*", text[start:end]))
    first = WORD.findall(text[start:start + commas[0].start()]) if commas else []
    second = WORD.findall(text[start + commas[0].end():end])[:1] if commas else []
    if len(commas) > 1 or first and (len(first) > 1 or first_name_gender(first[0]) is not None) \
            or second and second[0].lower() in SURNAMES and first_name_gender(second[0]) is None:
        cuts = sorted([*cuts, *re.compile(r"\s*,\s*").finditer(text, start, end)], key=lambda m: m.start())    # Aufzählung, kein "Osterkamp, Thilo"
    for m in [*cuts, None]:
        a, b, pos = pos, m.start() if m else end, m.end() if m else end
        found = [w for w in WORD.finditer(text, a, b)]
        def aside(w) -> bool:
            low = w.group().lower()
            return low in NOT_IN_NAMES or w.group()[0].islower() and low not in _PARTICLES or low in ROLE_WORDS or w.group().isdigit()
        while found and aside(found[0]):
            found.pop(0)
        while found and aside(found[-1]) and found[-1].group().lower() not in ALSO_SURNAMES:
            found.pop()
        for i, w in enumerate(found):                       # "Aylin Demirtas Rechnung 3": beim ersten fremden Wort ist Schluss
            if i and w.group().lower() in NOT_IN_NAMES - ALSO_SURNAMES:
                found = found[:i]
                break
        if found:
            a, b = found[0].start(), found[-1].end()
            if len(found[-1].group()) == 1 and text[b:b + 1] == ".":
                b += 1                                      # "Svetlana M."
            out.append((a, b))
    return out


def _name_words(text: str) -> bool:
    return any(first_name_gender(w) is not None or w.lower() in SURNAMES for w in WORD.findall(text))


def _second_opinion(finder: "_Finder", entities: list) -> None:
    """Funde des zweiten Modells ergänzen und unsichere Funde des ersten bestätigen oder verwerfen."""
    text = finder.block.text
    people = [(a, b, e) for e in entities if e.is_person for a, b in _entity_spans(text, e.start, e.end)]
    agreed = []
    for prio, length, hit in finder.found:
        near = [e for a, b, e in people if a < hit.end and hit.start < b]
        score = max((e.person for e in near), default=0.0)
        hit.score = score
        if not hit.sure:
            firm = [e for e in entities if not e.is_person and e.company >= 0.6 and e.start < hit.end and hit.start < e.end]
            if firm and score < _PERSON and not _good_name(hit.raw):
                continue                                    # "Sanitätshaus Streifeneder"
            if score >= _PERSON and _name_words(hit.raw) and not medicine.eponym(hit.raw):
                hit.sure = hit.model = True
            # Was nur das erste Modell meint, braucht ein bekanntes Namenswort: "Grundbuchstand", "Force Majeure"
            hit.likely = score >= _DOUBT and "," not in hit.raw or (score >= _DOUBT or prio < 5) and _name_words(hit.raw)
        agreed.append((prio, length, hit))
    finder.found = agreed
    for a, b, e in people:
        if e.person < _DOUBT or any(h.start <= a and b <= h.end for _, _, h in finder.found):
            continue
        before = len(finder.found)
        finder.add(a, b, e.person >= _PERSON and _good_name(text[a:b]) or e.person >= 0.9 and _name_words(text[a:b]), 2)
        for _, _, hit in finder.found[before:]:
            hit.model, hit.score = True, e.person
            hit.likely = _name_words(hit.raw) or e.person >= 0.3 and "," not in hit.raw     # "Olumiant, Kevzara"
            hit.sure = hit.sure and not medicine.eponym(hit.raw)


def detect(blocks: list[Block], known: PhraseIndex, extra: tuple[str, ...] = ()) -> list[Hit]:
    """Alle Namen eines Dokuments.

    `known` enthält bekannte Namen mit ihrer Hauptschreibweise als Wert, `extra` vom
    Nutzer ergänzte Namen.
    """
    extra_index = PhraseIndex()
    extra_words = set()
    for raw in extra:
        name = parse_name(raw)
        extra_index.add_name(name, raw)
        if len(name.tokens) == 1:
            extra_words.add(name.tokens[0])

    finders, docs = [], list(model().pipe(b.text for b in blocks))
    second = ner.cached([b.text for b in blocks], 0.05) if ner.available() else [[] for _ in blocks]
    for block, doc, entities in zip(blocks, docs, second):
        text, f = block.text, _Finder(block)
        finders.append(f)
        if block.kind in NAME_KINDS:                        # Namensspalte in einer Word-Tabelle
            pos = 0
            for name, piece in split_people(text):
                if name:
                    f.add(pos, pos + len(piece), True, 0, block.kind, block.raw or name)
                pos += len(piece)
            continue
        for index in (extra_index, known):
            for start, end, values, suffix in index.find(text):
                # "mueller.max@…" zählt als Angabe "Max Müller"
                f.add(start, end - len(suffix), True, 1, raw=values[0] if len(values) == 1 else None)
        for m in WORD.finditer(text):
            if fold(m.group()) in extra_words and m.group()[0].isupper():
                f.add(*m.span(), True, 1)
        pos = 0
        while m := _TITLED.search(text, pos):
            pos = m.end()
            if m.group("name").split()[0].lower() in AFTER_TITLE_NOT_NAME:
                pos = m.start("name")                       # "Frau Kollegin Dr. Brandstetter"
            else:
                start, end = m.span("name")
                # "Frau Schmidt Bescheid geben": nur Wörter, die Eigennamen sein können
                for token in reversed(doc[:]):
                    if start < token.idx < end and token.idx + len(token) == end \
                            and token.pos_ == "NOUN" and token.ent_type_ != "PER":
                        end = token.idx
                f.add(start, end, True, 2)
        for m in _PATIENT.finditer(text):
            if _good_name(m.group("name")):
                words = m.group("name").split()             # "Patient Tim Lang Aufnahme": drittes Wort nur als Name
                end = m.end("name")
                if len(words) == 3 and words[1].lower() in SURNAMES:
                    end = m.start("name") + m.group("name").index(words[1]) + len(words[1])
                f.add(m.start("name"), end, True, 3)
        for m in _MAIDEN.finditer(text):                    # "Hannelore Uhde geb. Strack", aber nicht "geb. Dezember 1950"
            if m.group("name").lower() not in NOT_IN_NAMES and not re.match(r"\s*\d", text[m.end():]):
                f.add(*m.span("name"), m.group("how") == "geb.", 3)
        for m in _NURSE.finditer(text):                     # "Schwester Marit"
            if first_name_gender(m.group("name")) is not None:
                f.add(*m.span("name"), False, 4)
        for ent in doc.ents:
            if ent.label_ != "PER":
                continue
            offset = ent.start_char
            for line in ent.text.split("\n"):
                company = _ORG.match(text, offset + len(line))
                f.add(offset, offset + len(line), _good_name(line) and not company, 2)
                offset += len(line) + 1
        if m := _LABEL.match(text):
            if classify_header(m.group("label")) in ("full", "first", "last"):
                value = m.group("value")
                name = re.match(rf"(?:{_CAP}(?:\s+{_PART})*\s*,\s*{_CAP}(?=\s*$))|(?:{_CAP}(?:\s+{_PART})*(?:\s+{_CAP}){{0,3}})",
                                value)
                if name:
                    start = m.start("value")
                    f.add(start, start + name.end(), _good_name(name.group()), 4)
        for m in _PAIR.finditer(text):                      # vom Modell übersehen?
            words = m.group("name").split()
            if first_name_gender(words[0]) is not None and not _ORG.match(text, m.end()):
                last = doc.char_span(*m.span(), alignment_mode="expand")
                # In Buchungstexten fehlt der Satzbau, da lieber einmal zu viel vorschlagen
                if last is not None and (last[-1].pos_ == "PROPN" or block.part.startswith("Tabelle")):
                    f.add(*m.span(), False, 5)
        if entities or ner.available():
            _second_opinion(f, entities)

    # Zweiter Durchgang: einzelne Namensteile, die im selben Dokument schon voll vorkommen
    full = [parse_name(h.raw) for f in finders for h in f.result() if h.sure]
    titled = {parse_name(h.raw).last_tokens for f in finders for h in f.result() if h.titled and h.sure}
    for f in finders:                   # "Frau Beispiel" im Text macht auch "Erika Beispiel" sicher
        for m in _PAIR.finditer(f.block.text) if f.block.kind not in NAME_KINDS else ():
            if _good_name(m.group("name")) and parse_name(m.group("name")).last_tokens in titled:
                f.add(*m.span(), True, 3)
    parts = {t for n in full if n.completeness for t in n.tokens if len(t) > 2 and t not in _PARTICLES}
    for f, doc in zip(finders, docs):
        if f.block.kind in NAME_KINDS:
            continue
        text = f.block.text
        for m in WORD.finditer(text):
            word = fold(m.group())
            joined = text[m.start() - 1:m.start()] in ("-", "@", ".", "_") and m.start() \
                or text[m.end():m.end() + 1] in ("-", "@", "_")
            if not m.group()[0].isupper() or joined:
                continue
            end = m.end()
            if word not in parts and word.endswith("s") and word[:-1] in parts:
                word, end = word[:-1], end - 1              # "Müllers Antrag"
            token = doc.char_span(m.start(), m.end(), alignment_mode="expand")
            proper = token is not None and token[0].pos_ == "PROPN"
            if word in parts:
                f.add(m.start(), end, proper, 6)
            elif f.block.ocr and len(word) >= 5 and any(
                    abs(len(p) - len(word)) < 2 and Levenshtein.distance(p, word, score_cutoff=1) == 1
                    for p in parts):
                f.add(m.start(), end, False, 7)             # vermutlich nur falsch gelesen
            elif proper and m.group().lower() in SURNAMES and token[0].ent_type_ != "LOC":
                f.add(m.start(), end, False, 7)

    hits = [h for f in finders for h in f.result()]
    # Genitiv und Sicherheit im Zusammenhang des ganzen Dokuments bestimmen
    for hit in hits:
        name = parse_name(hit.raw)
        if len(name.tokens) == 1:
            token = name.tokens[0]
            if token.endswith("s") and token not in parts and token[:-1] in parts:
                hit.raw, hit.end, token = hit.raw[:-1], hit.end - 1, token[:-1]
            hit.sure = hit.sure or bool(hit.gender) or token in parts and hit.kind == FULL and hit.sure
    for hit in hits:                    # was nur die Modelle meinen, wird am Fachwortschatz geprüft
        if hit.model and hit.sure and not hit.titled and medicine.is_term(hit.block.text, hit.start, hit.end):
            hit.sure = False
    nouns = {fold(m.group("noun")) for b in blocks for m in _ARTICLE.finditer(b.text)}
    for hit in list(hits):              # "der Käufer", "das Headshaking": steht anderswo mit Artikel, also ein gewöhnliches Wort
        if not hit.sure and not hit.titled and fold(hit.raw) in nouns and not _name_words(hit.raw):
            hit.likely = False
            if hit.score < _DOUBT:
                hits.remove(hit)
    sure_keys = {h.key for h in hits if h.sure}
    for hit in hits:
        span = (hit.block.text, hit.start, hit.end)
        if hit.prio >= 2 and not hit.titled:
            # Bekannte und angeredete Personen bleiben immer Personen
            hit.term = medicine.overrides_name(*span) or \
                not hit.sure and hit.key not in sure_keys and medicine.is_term(*span)
        hit.sure = not hit.term and (hit.sure or hit.key in sure_keys)
    return hits


def context(hit: Hit | FirmHit, size: int = CONTEXT) -> str:
    text = hit.block.text
    left, right = text[max(0, hit.start - size):hit.start], text[hit.end:hit.end + size]
    return re.sub(r"\s+", " ", ("…" if hit.start > size else "") + left + "»" + text[hit.start:hit.end]
                  + "«" + right + ("…" if hit.end + size < len(text) else "")).strip()


_FORM = r"(?:g?GmbH(?:\s*&\s*Co\.?\s*KG(?:aA)?)?|mbH|AG|KG(?:aA)?|OHG|GbR|UG|SE|eG|e\.\s?K\.|e\.\s?V\.|e\.\s?G\.|PartG(?:\s?mbB)?)"
# "Krautwald Metallbau GmbH", falls das Sprachmodell den Namen übersieht
_WITH_FORM = re.compile(rf"(?<![\w-])[A-ZÄÖÜ0-9][\w.'’-]*(?:[ \u00a0](?:&|\+|und|für|[A-ZÄÖÜ0-9][\w.'’-]*)){{0,5}}[ \u00a0]{_FORM}(?!\w)")
# "Tierklinik Wesenbach", "Rosen-Apotheke": geprüft wird das nur mit großem Sprachmodell
_PLACE = (r"(?:klinik|klinikum|krankenhaus|hospital|praxis|apotheke|haus|kanzlei|hausverwaltung|heim|stift|residenz|pflegedienst|sozialstation|kita|"
          r"kindergarten|schule|gymnasium|verein|bäckerei|metzgerei|schreinerei|tischlerei|zimmerei|schlosserei|gärtnerei|druckerei|brauerei|spedition|"
          r"studio|werkstatt|immobilien|gartenbau|holzbau|metallbau|werke|bank|sparkasse|reisebüro|fahrschule|ingenieurbüro|architekturbüro|steuerbüro)")
_PLACE_WORD = re.compile(rf"(?:[A-ZÄÖÜ][^\W\d_]*)?{_PLACE}", re.I)
_NO_PLACE = re.compile(r"(?:wohn|einfamilien|mehrfamilien|reihen|ferien|garten|gewächs|treppen|bauern|fach|kranken|gast|eltern|rat)haus|haus|heim", re.I)
_WITH_KIND = re.compile(rf"(?<![\w-])(?P<kind>(?=[A-ZÄÖÜ])(?i:[^\W\d_]*{_PLACE}))[ \u00a0](?!{_FORM}(?!\w))[A-ZÄÖÜ][^\W\d_]{{2,}}(?![\w-])"
                        rf"|(?<![\w-])[A-ZÄÖÜ][\w-]*-(?P<end>[A-ZÄÖÜ][^\W\d_]+)(?![\w-])")
_FORM_AFTER = re.compile(rf",?\s*{_FORM}(?!\w)")
_CALLED_FIRM = re.compile(r"\b(?:Fa\.?|Firma)[ \u00a0]+(?P<name>[A-ZÄÖÜ][\w-]{2,}(?:[ \u00a0](?:&[ \u00a0])?[A-ZÄÖÜ][\w-]{2,})?)")    # im Verwendungszweck
_BOUGHT = re.compile(r"\bIhr Einkauf bei[ \u00a0]+(?P<name>[^\W_][^,;/+]{2,60})", re.I)       # PayPal
_BEFORE_FIRM = {"firma", "fa", "firmen", "der", "die", "das", "dem", "den", "des", "bei", "beim", "an", "für", "von", "vom", "durch", "zwischen", "und", "mit",
                "ein", "eine", "einer", "einem", "im", "in", "auf", "über", "arbeitgeber", "arbeitgeberin", "hersteller", "lieferant", "händler"}


def _place(word: str) -> bool:
    return bool(_PLACE_WORD.fullmatch(word)) and (not _NO_PLACE.fullmatch(word) or word.lower() == "krankenhaus")


def firm_hits(blocks: list[Block]) -> list[FirmHit]:
    """Was in Briefen und Verträgen eine Firma sein könnte. Ob es eine ist, entscheidet assist.firms()."""
    out = []
    second = ner.cached([b.text for b in blocks], 0.05) if ner.available() else [[] for _ in blocks]
    for block, entities in zip(blocks, second):
        if block.kind in NAME_KINDS:
            continue
        text, spans = block.text, []
        found = [(e.start, e.end, e.company) for e in entities if not e.is_person and e.company >= _PERSON]
        found += [(*m.span(), 1.0) for m in _WITH_FORM.finditer(text)]
        found += [(*m.span(), 0.0) for m in _WITH_KIND.finditer(text) if _place(m.group("kind") or m.group("end"))
                  and not any(a < m.end() and m.start() < b for a, b, _ in found)]
        called = []
        for m in [*_CALLED_FIRM.finditer(text), *_BOUGHT.finditer(text)] if block.kind == PURPOSE else ():
            end = m.end("name")
            while (last := text.rfind(" ", m.start("name"), end)) > 0 and text[last + 1:end].lower() in NOT_IN_NAMES:
                end = last                                  # "Fa. Steinbeißer Rechnung"
            called.append((m.start("name"), end))
        found = [f for f in found if not any(a < f[1] and f[0] < b for a, b in called)] + [(a, b, 1.0) for a, b in called]
        for start, end, score in found:
            if (m := re.search(r"([^\W\d_][\w-]+)[ \u00a0]+$", text[:start])) and m.group(1)[0].isupper() \
                    and m.group(1).lower() not in _BEFORE_FIRM | ROLE_WORDS and _place(m.group(1)):
                start = m.start()                           # "Hausverwaltung" vor "Lindner"
            if m := re.match(r".*\bNr\.?[ \u00a0]+\S+[ \u00a0]+", text[start:end]):
                start += m.end()                            # "Kaufvertrag Nr. K-209 Küchenstudio Brandl e.K."
            while (m := re.match(r"([\w.]+?)\.?[ \u00a0]+(?=\S)", text[start:end])) and m.group(1).lower() in _BEFORE_FIRM | ROLE_WORDS:
                start += m.end()
            while (m := re.compile(r"[ \u00a0]([A-ZÄÖÜ][^\W\d_]{3,})(?![\w-])").match(text, end)) and score == 0 and _place(m.group(1)):
                end = m.end()                               # "Hausverwaltung Grothe Immobilien"
            if m := _FORM_AFTER.match(text, end):
                end = m.end()
            if block.kind == PURPOSE and (start, end) not in called:         # "Lohn Januar Mandant Wiesenhütter KG"
                for w in list(WORD.finditer(text, start, end))[:-1]:
                    if w.group()[0].isupper() and w.group().lower() in NOT_IN_NAMES | ROLE_WORDS and re.search(r"[^\W\d_]{3}", text[w.end():end]):
                        start = w.end() + len(text[w.end():end]) - len(text[w.end():end].lstrip(" \u00a0.,:-"))
            while end > start and not (text[end - 1].isalnum() or text[end - 1] == "."):
                end -= 1
            name = text[start:end]
            if len(name) < (3 if block.kind == PURPOSE else 2) or not any(c.isupper() for c in name) or name.lower() in ROLE_WORDS | _BEFORE_FIRM or re.fullmatch(_FORM, name):
                continue
            spans.append((start, end, score))
        for start, end, score in sorted(spans, key=lambda s: s[0] - s[1]):      # das längste zählt
            if not any(h.block is block and h.start < end and start < h.end for h in out):
                out.append(FirmHit(block, start, end, score, any(a <= start and end <= b for a, b in called)))
    return out


def suggestions(hits: list[Hit], ignored: set[str]) -> list[Suggestion]:
    found: dict[str, Suggestion] = {}
    for hit in hits:
        if hit.sure or hit.term or hit.key in ignored:
            continue
        item = found.setdefault(hit.key, Suggestion(hit.raw, accepted=False))
        item.count += 1
        item.accepted = item.accepted or hit.likely
        item.score = max(item.score, hit.score)
        item.passage = item.passage or context(hit, 160)
        item.strong = item.strong or hit.score >= _PERSON and like_person(hit.raw) \
            or hit.score >= 0.9 and (hit.block.kind == PURPOSE or hit.likely and bool(_SPOKE.search(hit.block.text[:hit.start]))) and not (listed_group(hit.raw) or keyword_group(hit.raw))
        if len(item.contexts) < 3:
            item.contexts.append(context(hit))
    return sorted(found.values(), key=lambda s: -s.count)
