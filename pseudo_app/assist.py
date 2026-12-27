"""Entscheidet selbst, was sonst der Nutzer prüfen müsste: Spaltenarten, Firmengruppen, zweifelhafte Namen.

Titelregeln und das kleine Sprachmodell (ner.py) urteilen zuerst, das große (llm.py) entscheidet mit, wenn es da ist.
Nur wenn sie sich widersprechen, bekommt eine Spalte einen Grund in `ask` und erscheint unter „Offene Punkte“.
"""
from __future__ import annotations

import re

from . import companies, custom, details, ner
from .companies import like_person
from .lexicon import first_name_gender
from .llm import assistant
from .names import is_placeholder, locate
from .project import FIRST, FULL, LAST
from .tables import COMPANY, NAMES, NONE, SWAPPED, TEXT, Column, Table

SAMPLES, CHUNK, LOOK = 8, 10, 400               # Beispiele je Spalte, Spalten je Anfrage, geprüfte Werte je Spalte
SURE, MAYBE = 0.8, 0.5

_COLUMNS = """Du prüfst Tabellen für den Datenschutz. Ordne jeder Spalte nach Titel und Beispielen eine Art zu:
full: ganze Namen von Menschen (auch gemischt mit Firmen)
first: nur Vornamen
last: nur Nachnamen
company: nur Firmen als Geschäftspartner oder Arbeitgeber
text: freier Text, in dem mindestens manchmal ein Name eines Menschen vorkommt
none: keine Namen: Nummern, Orte, Produkte, Marken, Hersteller, Diagnosen, Medikamente, Status, Text ohne Namen"""
_HEADER = "\nkopf: Ist die gezeigte erste Zeile eine Überschrift mit Spaltentiteln (true) oder schon ein Datensatz (false)?"
_GROUPS = """Du ordnest Zahlungspartner und Lieferanten aus deutschen Tabellen einer Branche zu. Nutze "Firma", wenn du die Branche
nicht sicher kennst oder es ein Mensch ist. Antworte für jede Nummer."""
_PEOPLE = """Du prüfst Textstellen aus Verträgen, Briefen und Kontoauszügen für den Datenschutz. Was bedeutet der mit » « markierte Text
an dieser Stelle? Antworte für jede Nummer:
mensch: Name eines Menschen, auch nur Vorname, Nachname, Geburtsname, abgekürzt ("G. Lund") oder ausländisch; auch nach Rollen
wie Mieter, Käufer, Kind, Patient und in Unterschriften
tier: Name eines Tieres oder seiner Abstammung
marke: Firma, Marke, Hersteller, Produkt, Medikament
ort: Stadt, Straße, Gegend
fachbegriff: Fachwort aus Recht, Medizin oder Technik, auch nach Personen benannte Tests und Krankheiten
wort: gewöhnliches Wort, Rolle oder Überschrift, zum Beispiel Käufer, Verkäuferin, Mängel, auch falsch geschrieben"""
_MEANING = ["mensch", "tier", "marke", "ort", "fachbegriff", "wort"]
_AGAIN = """In einem Text aus Praxis, Kanzlei oder Hausverwaltung ist eine Stelle mit » « markiert. Seltene und ausländische Nachnamen kennst
du oft nicht, sie können auch wie gewöhnliche Wörter klingen. Entscheide deshalb nur nach dem Satz: Beschreibe zuerst in höchstens zwölf
Wörtern, was die Stelle im Satz bedeutet, und wähle dann:
mensch: jemand, der hier etwas tut, sagt, hat, bekommt, unterschreibt oder angesprochen wird
firma: ein Betrieb oder Hersteller
sache: Gerät, Produkt, Medikament, Tier, Methode, Krankheit oder Ort"""
_FIRMS = """Du prüfst Verträge und Briefe für den Datenschutz. Was bedeutet der mit » « markierte Text an dieser Stelle? Antworte für jede Nummer:
firma: Eigenname eines bestimmten Betriebs, mit dem jemand zu tun hat: Arbeitgeber, Händler, Handwerker, Hausverwaltung, Vermieter, Bank,
Versicherung
einrichtung: Klinik, Praxis, Apotheke, Heim, Pflegedienst, Schule oder Verein mit eigenem Namen, zum Beispiel Klinikum Musterhausen, SV Neudorf
behoerde: Amt, Gericht, Kammer, Berufsgenossenschaft oder Partei
marke: Hersteller oder Marke eines Geräts, Fahrzeugs, Möbels oder Medikaments, auch Software
allgemein: kein Eigenname, sondern ein gewöhnliches Wort, eine Abteilung, Rolle, Überschrift oder ein Fachbegriff aus Recht,
Wirtschaft und Medizin, zum Beispiel Apotheke, Klinik für Kardiologie, Share Deal"""
_KIND = ["firma", "einrichtung", "behoerde", "marke", "allgemein"]


_OWN = """Du liest einen Text Satz für Satz und sammelst alle Stellen, die eine der gesuchten Angaben enthalten, damit sie für den Datenschutz ersetzt
werden können. Gib jede Stelle in der Reihenfolge des Textes zurück: "stelle" wörtlich wie im Text und ohne Beschriftung (aus "Nr. A-17" wird
"A-17"), dazu die passende "art". Achte auf jede Person und jeden Satz, auch auf Nebensätze und frühere Zeiten. Ist die Angabe nur umschrieben
("er reitet gern"), nimm das entscheidende Wort. Ähnlich aussehende Nummern und Werte gehören nicht dazu."""
_OWN_FIRST = """
Entscheide zuerst bei "vorhanden", ob überhaupt eine der Angaben vorkommt. Wenn nicht, bleibt die Liste leer."""
_OWN_CHECK = """In einem Text ist eine Stelle mit » « markiert. Beschreibe zuerst in höchstens zehn Wörtern, was die markierte Stelle dort bedeutet.
Antworte dann mit ja, wenn sie die genannte Art von Angabe ist, sonst mit nein."""
_OWN_CHECK_FORM = {"type": "object", "properties": {"was": {"type": "string", "maxLength": 100}, "passt": {"type": "string", "enum": ["ja", "nein"]}},
                   "required": ["was", "passt"], "additionalProperties": False}
_OWN_COLUMNS = """Du bekommst Spalten einer Tabelle mit Beispielwerten. Welche der genannten Angaben enthält jede Spalte? Wähle "nichts", wenn keine
genau passt."""


_READ = """Du liest einen Text für den Datenschutz. Schreibe alle Namen und Anschriften heraus, wörtlich und vollständig wie im Text:
menschen: jeder Mensch, auch nur Vorname oder Nachname, ohne Anrede und Titel
firmen: Betriebe, Praxen, Vereine mit eigenem Namen, immer der ganze Name mit allen Zusätzen, zum Beispiel "Huber Bau GmbH", auch wenn ein Nachname darin steht
anschriften: Straße mit Hausnummer, Postleitzahl und Ort zusammen
Keine Marken, Medikamente, Behörden, Krankheiten, Rollen und gewöhnlichen Wörter. Durch Zeilenumbruch getrennte Wörter wie "Bewilli- gung" sind keine Namen.
Was nicht vorkommt, bleibt eine leere Liste."""
PEOPLE, FIRMS, PLACES = "menschen", "firmen", "anschriften"
_READ_FORM = {"type": "object", "properties": {k: {"type": "array", "maxItems": 25, "items": {"type": "string", "maxLength": 120}} for k in (PEOPLE, FIRMS, PLACES)},
              "required": [PEOPLE, FIRMS, PLACES], "additionalProperties": False}


def _starting(status) -> None:
    if getattr(assistant, "process", True) is None and assistant.available():
        status("Das große Sprachmodell wird gestartet, das kann eine Minute dauern …")


def _short(text: str, limit: int = 70) -> str:
    text = re.sub(r"\s+", " ", text).strip()
    return text if len(text) <= limit else text[:limit - 1] + "…"


def _values(table: Table, col: Column) -> list[str]:
    seen = dict.fromkeys(t.strip() for r in range(table.data_start, len(table.rows)) if (t := table.text(r, col.index)))
    return [v for v in seen if not is_placeholder(v)]


def _people(values: list[str]) -> list[tuple[float, bool]]:
    """Wie sicher enthält jeder Wert einen Menschen, und besteht er nur aus dem Namen? Meinung des kleinen Sprachmodells."""
    if not values or not ner.available():
        return [(0.0, False)] * len(values)
    from .engine import _readable_case
    texts = [_readable_case(v[:600]) for v in values]
    out = []
    for text, found in zip(texts, ner.cached(texts, 0.3)):
        best = [e for e in found if e.is_person and e.person >= MAYBE]
        out.append((max((e.person for e in found if e.is_person), default=0.0),
                    sum(e.end - e.start for e in best) >= 0.7 * len(text)))
    return out


def _samples(values: list[str], people: list[tuple[float, bool]]) -> list[str]:
    """Die verdächtigsten Werte und dazu einige gleichmäßig verteilte."""
    ranked = [v for (p, _), v in sorted(zip(people, values), key=lambda x: -x[0][0]) if p >= MAYBE][:SAMPLES // 2]
    rest = [v for v in values if v not in ranked]
    step = max(1, len(rest) // (SAMPLES - len(ranked)))
    return ranked + rest[::step][:SAMPLES - len(ranked)]


def _name_kind(guess: str, values: list[str]) -> str:
    """Vorname, Nachname oder beides? Das verrät die Zahl der Wörter besser als ein Sprachmodell."""
    single = [v for v in values if len(v.split()) == 1]
    if len(single) < 0.7 * len(values):
        return FULL
    if guess in (FIRST, LAST):
        return guess
    known = sum(first_name_gender(v) is not None for v in single)
    return FIRST if known > len(single) / 2 else LAST


def _ask_model(name: str, table: Table, cols: list[tuple[Column, list[str]]]) -> tuple[dict[int, str], bool]:
    """(Spalte -> Art, erste Zeile ist eine Überschrift)."""
    out, header = {}, False
    kinds = {"type": "string", "enum": [FULL, FIRST, LAST, COMPANY, TEXT, NONE]}
    titles = ", ".join(_short(c.header, 30) for c in table.columns[:60])
    for at in range(0, len(cols), CHUNK):
        part = cols[at:at + CHUNK]
        question = at == 0 and table.header_row < 0 and len(table.rows) > 1
        fields = ({"kopf": {"type": "boolean"}} if question else {}) | {f"s{c.index}": kinds for c, _ in part}
        lines = [f"Tabelle „{_short(name, 60)}“. Alle Spalten: {titles}"]
        if question:
            lines = [f"Tabelle „{_short(name, 60)}“ ohne bekannte Titel.", "Erste Zeile: " + " | ".join(_short(str(v), 40) for v in table.rows[0][:30] if v is not None)]
        lines += [f"s{c.index} „{_short(c.header, 40)}“: " + " | ".join(map(_short, values)) for c, values in part]
        answer = assistant.ask(_COLUMNS + (_HEADER if question else ""), "\n".join(lines),
                               {"type": "object", "properties": fields, "required": list(fields), "additionalProperties": False}, 60 + 12 * len(part))
        if answer:
            header = header or answer.get("kopf") is True
            out |= {c.index: answer[f"s{c.index}"] for c, _ in part if answer.get(f"s{c.index}") in kinds["enum"]}
    return out, header


def _decide(col: Column, guess: str | None, values: list[str], people: list[tuple[float, bool]], firms: bool) -> tuple[str, str]:
    """(Art, Grund für eine Rückfrage). `guess` ist die Meinung des großen Modells, None = nicht gefragt."""
    share = sum(p >= MAYBE for p, _ in people) / len(people)
    whole = sum(w for _, w in people) / len(people)
    if col.kind in NAMES and col.sure:
        if guess == NONE and share < 0.3:
            return col.kind, "Der Titel klingt nach Namen, der Inhalt nicht."
        return col.kind, ""
    if guess in (FULL, FIRST, LAST):
        kind = _name_kind(guess, values)
        # Titel wie „Ort“ oder „Notiz“ und kaum Namen: nur durchsuchen statt jeden Eintrag zu ersetzen
        return TEXT if col.known and whole < 0.3 or share >= 0.5 and whole < 0.2 else kind, ""
    if guess == COMPANY:
        if sum(map(like_person, values)) >= 0.3 * len(values):                                # auch Menschen dabei: jeder Eintrag wird einzeln beurteilt
            return FULL, ""
        return (COMPANY if firms else TEXT if share else NONE), ""
    if guess == TEXT:
        return TEXT, ""                                 # wird durchsucht, ersetzt werden nur gefundene Namen
    clear = any(p >= SURE and like_person(v) for (p, _), v in zip(people, values))
    if guess == NONE:
        return (TEXT if clear and share < 0.7 else NONE), ""
    # Ohne großes Modell: das kleine urteilt mit, bei Widerspruch wird gefragt
    if whole >= 0.7:
        kind = _name_kind("", values)                   # einzelne Wörter können auch Medikamente oder Orte sein
        return kind, "" if kind == FULL and not col.known else "Der Inhalt sieht nach Namen aus, der Titel ist unklar."
    if not col.sure:
        return (col.kind if col.kind != NONE or whole < 0.3 else FULL), "Die App ist sich nicht sicher, ob hier Namen stehen."
    return (TEXT if any(p >= 0.6 for p, _ in people) else NONE), ""


def judge(files, project, status=lambda text: None) -> None:
    """Arten aller Spalten festlegen, die nicht schon bekannt sind."""
    tables = [(f, t) for f in files for t in f.tables]
    firms_wanted = project.company_mode not in (companies.KEEP, companies.AS_PERSON)
    if tables:
        _starting(status)
    for number, (file, table) in enumerate(tables, 1):
        status(f"Spalten werden verstanden: Tabelle {number} von {len(tables)}")
        name = file.path.stem if file.csv_format else f"{file.path.stem}, {table.name}"
        for attempt in range(2):
            special = set(table.detail_cols) | set(table.address_cols.values())
            todo = []
            for col in table.columns:
                values = [] if col.remembered or custom.is_custom(col.kind) or col.index in special or table.bank and col.kind != NONE else _values(table, col)[:LOOK]
                if values and any(sum(c.isalpha() for c in v) > 1 for v in values):
                    todo.append((col, values, _people(values)))
            answers, header = _ask_model(name, table, [(c, _samples(v, p)) for c, v, p in todo]) if todo and assistant.available() else ({}, False)
            if header and attempt == 0:                 # Titel, die keine Regel kennt: noch einmal mit Überschrift
                table.detect(project.column_rules, header_row=0)
                custom.assign(table, project.custom)
                continue
            break
        for col, values, people in todo:
            kind, col.ask = _decide(col, answers.get(col.index), values, people, firms_wanted)
            col.judged = True
            if kind != col.kind and not (kind == FULL and col.kind == SWAPPED):
                table.set_kind(col, kind)
            if col.ask:
                col.sure, col.note = False, col.ask
            elif not col.sure:
                col.sure, col.note = True, ""
        own_columns(table, project, status)
        if firms_wanted:
            _firms_among_names(table, status)


def groups(names: list[str], status=lambda text: None) -> dict[str, str]:
    """Branche unbekannter Firmen. Ist das große Modell nicht da, bleibt es bei „Firma“."""
    out: dict[str, str] = {}
    size = 15
    if names:
        _starting(status)
    for at in range(0, len(names), size):
        if not assistant.available():
            break
        status(f"Firmen werden zugeordnet: {at + 1} bis {min(at + size, len(names))} von {len(names)}")
        part = names[at:at + size]
        kind = {"type": "string", "enum": list(companies.GROUP_NAMES)}
        fields = {f"n{n}": kind for n in range(1, len(part) + 1)}
        answer = assistant.ask(_GROUPS + "\nBranchen: " + ", ".join(companies.GROUP_NAMES),
                               "\n".join(f"n{n}: {_short(name)}" for n, name in enumerate(part, 1)),
                               {"type": "object", "properties": fields, "required": list(fields), "additionalProperties": False}, 40 + 16 * len(part))
        out |= {name: answer[f"n{n}"] for n, name in enumerate(part, 1) if answer and answer.get(f"n{n}") in companies.GROUP_NAMES}
    return out


def settle(suggestions, status=lambda text: None) -> None:
    """Zweifelhafte Funde: Das große Modell liest die Stellen und entscheidet, ob ein Mensch gemeint ist."""
    todo = [s for s in suggestions if not s.settled and not s.strong]
    size = 10
    if todo:
        _starting(status)
    for at in range(0, len(todo), size):
        if not assistant.available():
            break
        status(f"Zweifelhafte Namen werden geprüft: {at + 1} bis {min(at + size, len(todo))} von {len(todo)}")
        part = todo[at:at + size]
        fields = {f"n{n}": {"type": "string", "enum": _MEANING} for n in range(1, len(part) + 1)}
        answer = assistant.ask(_PEOPLE, "\n".join(f"n{n}: {' / '.join(s.contexts[:2])}" for n, s in enumerate(part, 1)),
                               {"type": "object", "properties": fields, "required": list(fields), "additionalProperties": False}, 30 + 8 * len(part))
        for n, s in enumerate(part, 1):
            if answer and answer.get(f"n{n}") in _MEANING:
                meaning = answer[f"n{n}"]
                # „Irgendein Wort“ ist kein Gegenbeweis, wenn das kleine Modell einen Menschen erkennt: im Zweifel ersetzen
                s.accepted, s.settled, s.meaning = meaning == "mensch" or meaning == "wort" and s.score >= MAYBE, True, meaning
    # Seltene Namen hält das große Modell gern für Marken oder Fachwörter: Bei Widerspruch noch einmal fragen, einzeln und mit ganzem Satz
    torn = [s for s in todo if s.settled and not s.accepted and s.score >= MAYBE]
    for number, s in enumerate(torn, 1):
        status(f"Widersprüche werden geklärt: {number} von {len(torn)}")
        answer = assistant.ask(_AGAIN, s.passage or s.contexts[0], _AGAIN_FORM, 90) if assistant.available() else None
        s.meaning = (answer or {}).get("art", "mensch")     # ohne Antwort im Zweifel ersetzen
        s.accepted = s.meaning == "mensch"


_AGAIN_FORM = {"type": "object", "properties": {"grund": {"type": "string", "maxLength": 120}, "art": {"type": "string", "enum": ["mensch", "firma", "sache"]}},
               "required": ["grund", "art"], "additionalProperties": False}


def firms(places: dict[str, list[str]], status=lambda text: None) -> dict[str, bool]:
    """Ist es der Name einer bestimmten Firma? `places`: Name -> Fundstellen. Ohne Antwort fehlt der Name im Ergebnis."""
    out: dict[str, bool] = {}
    names, size = list(places), 10
    if names:
        _starting(status)
    for at in range(0, len(names), size):
        if not assistant.available():
            break
        status(f"Firmen in Texten werden geprüft: {at + 1} bis {min(at + size, len(names))} von {len(names)}")
        part = names[at:at + size]
        fields = {f"n{n}": {"type": "string", "enum": _KIND} for n in range(1, len(part) + 1)}
        answer = assistant.ask(_FIRMS, "\n".join(f"n{n}: {' / '.join(places[name][:2])}" for n, name in enumerate(part, 1)),
                               {"type": "object", "properties": fields, "required": list(fields), "additionalProperties": False}, 30 + 8 * len(part))
        out |= {name: answer[f"n{n}"] in ("firma", "einrichtung") for n, name in enumerate(part, 1) if answer and answer.get(f"n{n}") in _KIND}
    return out


def reread(texts: list[str], status=lambda text: None) -> tuple[dict[str, dict[str, list[str]]], int]:
    """Kontrolllesung: Das große Modell nennt selbst alle Menschen, Firmen und Anschriften. ({Abschnitt: Funde}, nicht gelesene Abschnitte)."""
    passages, out = own_passages(texts), {}
    if passages:
        _starting(status)
    for number, passage in enumerate(passages, 1):
        if not assistant.available():
            break
        status(f"Kontrolllesung: Abschnitt {number} von {len(passages)}")
        if answer := assistant.ask(_READ, "Text:\n" + passage, _READ_FORM, 900):
            found = out[passage] = {k: [at for v in answer.get(k, []) if isinstance(v, str) and (at := locate(passage, v))] for k in (PEOPLE, FIRMS, PLACES)}
            for i, name in enumerate(found[FIRMS]):
                name = re.sub(r"^(?:Firma|Fa\.?)\s+", "", name)
                head, _, rest = name.partition(",")             # "Meier Immobilien, Inh. Klaus Meier"
                found[FIRMS][i] = head if any(p in rest for p in found[PEOPLE]) else name
    return out, len(passages) - len(out)


def meaning(passage: str) -> str:
    """Einzelne Nachfrage zu einer mit » « markierten Stelle: "mensch", "firma" oder "sache". Ohne Antwort im Zweifel ein Mensch."""
    answer = assistant.ask(_AGAIN, passage, _AGAIN_FORM, 90) if assistant.available() else None
    return (answer or {}).get("art", "mensch")


def _firms_among_names(table: Table, status) -> None:
    """ "Fischer Umzüge" in einer Namensspalte: Einträge ohne bekannten Vornamen einzeln beurteilen."""
    names = {}
    for col in table.columns:
        if col.kind in (FULL, SWAPPED) and not table.bank:
            for v in _values(table, col):
                if len(v.split()) > 1 and "," not in v and not companies.is_company(v) and not like_person(v) \
                        and not any(first_name_gender(w) is not None for w in re.findall(r"[^\W\d_]+", v)):
                    names.setdefault(v, [f"Eintrag in der Spalte „{_short(col.header, 30)}“: »{v}«"])
    table.firms = {name for name, yes in firms(dict(list(names.items())[:200]), status).items() if yes}


def _described(fields: list[custom.Field]) -> str:
    return "\n".join(f"- {f.name}" + (f" (zum Beispiel {', '.join(f.samples[:3])})" if f.samples else "")
                     + (f" (nicht gemeint: {', '.join(f.wrong[-4:])})" if f.wrong else "") for f in fields)


def own_columns(table: Table, project, status=lambda text: None) -> None:
    """Spalten, die laut Inhalt eine eigene Angabe enthalten, obwohl der Titel anders heißt."""
    if not project.custom or not assistant.available():
        return
    done = {c.kind for c in table.columns}
    fields = [f for f in project.custom if f.kind not in done]
    book = details.DetailBook(project)
    busy = {c for c, kind in table.detail_cols.items() if book.mode(kind) != details.KEEP} | set(table.purpose_cols) \
        | {c.index for c in table.columns if c.kind != NONE or c.chosen}
    todo = []
    for c in range(max((len(r) for r in table.rows), default=0)):
        values = list(dict.fromkeys(v.strip() for r in range(table.data_start, min(len(table.rows), 400)) if (v := table.shown(r, c)) and v.strip()))
        if c not in busy and values and sum(map(len, values)) < 60 * len(values):
            head = table.rows[table.header_row] if table.header_row >= 0 else []
            todo.append((c, str(head[c]) if c < len(head) and head[c] is not None else "ohne Titel", values[:: max(1, len(values) // 5)][:5]))
    if fields and todo:
        _starting(status)
    for at in range(0, len(todo) if fields else 0, CHUNK):
        part = todo[at:at + CHUNK]
        kind = {"type": "string", "enum": [f.name for f in fields] + ["nichts"]}
        form = {f"s{c}": kind for c, _, _ in part}
        answer = assistant.ask(_OWN_COLUMNS, "Angaben:\n" + _described(fields) + "\n\nSpalten:\n" + "\n".join(
            f"s{c} „{_short(title, 40)}“: " + " | ".join(map(_short, values)) for c, title, values in part),
            {"type": "object", "properties": form, "required": list(form), "additionalProperties": False}, 40 + 16 * len(part)) or {}
        for c, _, values in part:
            field = next((f for f in fields if f.name == answer.get(f"s{c}")), None)
            if field and sum(custom.possible(field, v) for v in values) > len(values) / 2:
                custom.set_column(table, c, field)


PASSAGE = 600       # so viele Zeichen liest das große Modell bei der Suche nach eigenen Angaben auf einmal


def own_passages(texts: list[str]) -> list[str]:
    """Absätze zu handlichen Abschnitten verbinden, lange an Satzenden teilen."""
    pieces = []
    for text in dict.fromkeys(texts):
        while len(text) > 2 * PASSAGE:
            cut = max(text.rfind(mark, PASSAGE // 2, PASSAGE * 3 // 2) for mark in (". ", "\n", "; "))
            cut = cut + 1 if cut > 0 else max(text.rfind(" ", PASSAGE // 2, PASSAGE * 3 // 2), 0) or PASSAGE
            pieces.append(text[:cut])
            text = text[cut:]
        pieces.append(text)
    out = []
    for piece in pieces:
        if sum(c.isalnum() for c in piece) < 3:
            continue
        if out and len(out[-1]) + len(piece) < PASSAGE:
            out[-1] += "\n" + piece
        else:
            out.append(piece)
    return out


def own_texts(texts: list[str], fields: list[custom.Field], status=lambda text: None, unsure: list | None = None) -> tuple[list[tuple[custom.Field, str, str]], int]:
    """Eigene Angaben im Fließtext: ([(Angabe, Fundstelle, Abschnitt)], Zahl der nicht gelesenen Abschnitte)."""
    if not fields:
        return [], 0
    passages, found, verdicts, unread = own_passages(texts), [], {}, 0
    if passages and assistant.available():
        _starting(status)
        assistant.extend()
    # Nummern lassen sich gemeinsam suchen; "Beruf" und "Hobby" findet das Modell einzeln zuverlässiger
    together = [f for f in fields if f.numeric]
    rounds = ([together] if together else []) + [[f] for f in fields if not f.numeric]
    for number, passage in enumerate(passages, 1):
        status(f"Eigene Angaben werden gesucht: Abschnitt {number} von {len(passages)}")
        missed = False
        for wanted in rounds:
            if wanted is together and not any(c.isdigit() for c in passage):
                continue
            hits = _own_hits(passage, wanted)
            missed = missed or hits is None
            labelled = {(kind, passage[a:b]) for a, b, kind in custom.find(passage, wanted)} if hits else set()
            for field, value in hits or ():
                if custom.odd(field, value) and (field.kind, value) not in verdicts and (field.kind, value) not in labelled:
                    verdicts[field.kind, value] = _own_fits(field, value, passage)
                if verdicts.get((field.kind, value), True):
                    found.append((field, value, passage))
                elif unsure is not None and custom.similar(field, value):       # sieht aus wie die Beispiele: lieber fragen
                    unsure.append((field, value, next((s for s in sentences(passage) if value in s), value)))
        unread += missed
    return found, unread


def _own_hits(passage: str, wanted: list[custom.Field]) -> list[tuple[custom.Field, str]] | None:
    """Fundstellen in einem Abschnitt, None ohne Antwort."""
    item = {"type": "object", "properties": {"stelle": {"type": "string", "maxLength": 80}, "art": {"type": "string", "enum": [f.name for f in wanted]}},
            "required": ["stelle", "art"], "additionalProperties": False}
    first = not any(f.numeric for f in wanted)          # bei Nummern verneint das Modell zu schnell, dafür werden sie nachgeprüft
    answer = assistant.ask(_OWN + _OWN_FIRST * first, "Gesucht:\n" + _described(wanted) + "\n\nText:\n" + passage,
                           {"type": "object", "properties": ({"vorhanden": {"type": "boolean"}} if first else {}) | {"funde": {"type": "array", "maxItems": 25, "items": item}},
                            "required": ["vorhanden"] * first + ["funde"], "additionalProperties": False}, 1200) if assistant.available() else None
    if answer is None:
        return None
    out = []
    for hit in answer.get("funde", []) if answer.get("vorhanden", True) else ():
        field = next((f for f in wanted if f.name == hit.get("art")), None)
        value = locate(passage, custom.trimmed(field, str(hit.get("stelle", "")))) if field else ""
        if field and value and custom.possible(field, value):
            out.append((field, value))
    return out


def _own_fits(field: custom.Field, value: str, passage: str) -> bool:
    """Auffälligen Fund einzeln nachprüfen. Ohne Antwort im Zweifel ersetzen."""
    at = passage.index(value)
    marked = passage[max(0, at - 160):at] + f"»{value}«" + passage[at + len(value):at + len(value) + 100]
    answer = assistant.ask(_OWN_CHECK, f"Art der Angabe: {_described([field])[2:]}\nText: " + marked.replace("\n", " "), _OWN_CHECK_FORM, 90)
    return (answer or {}).get("passt", "ja") == "ja"


_OWN_SENTENCES = """Du prüfst Sätze für den Datenschutz. Sage zu jedem Satz, ob darin eine Angabe der genannten Art vorkommt, auch umschrieben, nebenbei oder ohne Beschriftung.
ja: der Satz verrät für jemanden oder etwas einen konkreten Wert dieser Art
nein: der Satz handelt nicht davon oder nennt nur die Art ohne Wert"""
_OWN_PLACES = """In dem Satz steckt eine Angabe der genannten Art. Gib jede Stelle wörtlich zurück, nur die entscheidenden Wörter ohne Beschriftung und Anrede."""
_YES = {"type": "string", "enum": ["ja", "nein"]}


def sentences(text: str) -> list[str]:
    return [s.strip() for line in text.split("\n") for s in re.split(r"(?<=[a-zäöüß\d)][.!?])\s+(?=[A-ZÄÖÜ])", line) if len(s.strip()) > 3]


def own_control(texts: list[str], fields: list[custom.Field], done, status=lambda text: None) -> tuple[list[tuple[custom.Field, str, str]], int]:
    """Nachkontrolle: In welchen Sätzen steckt noch eine Angabe, obwohl dort nichts ersetzt wird?

    `done(Angabe, Satz)` sagt, ob in dem Satz schon etwas gefunden wurde. Ergebnis: ([(Angabe, Fundstelle, Satz)], nicht geprüfte Abschnitte).
    """
    passages, found, unread = own_passages(texts), [], 0
    for number, passage in enumerate(passages, 1):
        status(f"Eigene Angaben werden nachkontrolliert: Abschnitt {number} von {len(passages)}")
        for field in fields:
            left = [s for s in sentences(passage) if not done(field, s) and (not field.numeric or any(c.isdigit() for c in s))]
            if not left:
                continue
            keys = {f"s{n}": s for n, s in enumerate(left, 1)}
            answer = assistant.ask(_OWN_SENTENCES, f"Art: {_described([field])[2:]}\n\n" + "\n".join(f"{k}: {s}" for k, s in keys.items()),
                                   {"type": "object", "properties": {k: _YES for k in keys}, "required": list(keys), "additionalProperties": False},
                                   40 + 12 * len(keys)) if assistant.available() else None
            unread += answer is None
            for sentence in (s for k, s in keys.items() if (answer or {}).get(k) == "ja"):
                places = assistant.ask(_OWN_PLACES, f"Art: {_described([field])[2:]}\nSatz: {sentence}", {
                    "type": "object", "properties": {"stellen": {"type": "array", "maxItems": 6, "items": {"type": "string", "maxLength": 80}}},
                    "required": ["stellen"], "additionalProperties": False}, 200) or {}
                for value in places.get("stellen", []):
                    value = locate(sentence, custom.trimmed(field, str(value)))
                    if value and len(value) < 0.7 * len(sentence) and custom.possible(field, value):
                        found.append((field, value, sentence))
    return found, unread
