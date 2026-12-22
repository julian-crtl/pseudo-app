"""Ordnet gefundene Namen Personen zu und stellt bei Unklarheit Rückfragen."""
from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field

from rapidfuzz import process
from rapidfuzz.distance import Levenshtein

from .lexicon import first_name_gender
from .names import ParsedName, parse_name, similarity_reason
from .project import Person, Project


@dataclass(eq=False)
class NameRef:
    """Eine Namensangabe, die überall dieselbe Person meint. `pid` setzt der Resolver."""
    raw: str
    name: ParsedName
    gender: str = ""
    birth: str = ""                 # ISO-Datum
    prose_file: str = ""            # Kurzform im Fließtext: gilt nur in dieser Datei
    files: set[str] = field(default_factory=set)
    count: int = 0
    pid: int | None = None
    context: str = ""               # Beispielsatz für die Rückfrage

    @property
    def key(self) -> str:
        """Wie name.key, aber "Müller" aus "Herr Müller" bleibt von "Frau Müller" getrennt."""
        short = self.name.completeness == 0 and self.gender
        return f"{' '.join(self.name.tokens)} ({self.gender})" if short else self.name.key

    @property
    def shown(self) -> str:
        if self.name.completeness == 0 and self.gender and not self.name.gender:
            return f"{'Herr' if self.gender == 'm' else 'Frau'} {self.raw}"
        return self.raw


def guessed_gender(person: Person) -> str:
    """Eingetragenes Geschlecht, sonst Vermutung aus dem Vornamen."""
    first = person.first.split()
    return person.gender or (first_name_gender(first[0]) or "" if first else "")


class Mentions:
    """Sammelt Namensangaben und fasst gleichbedeutende zusammen."""

    def __init__(self) -> None:
        self.refs: dict[tuple, NameRef] = {}

    def add(self, raw: str, file: str = "", prose: bool = False, gender: str = "",
            birth: str = "", context: str = "") -> NameRef:
        name = parse_name(raw)
        gender = name.gender or gender
        scope, group_gender = "", ""
        if name.completeness == 0:
            group_gender = gender
            scope = file if prose else ""
        ref = self.refs.setdefault((name.key, birth, group_gender, scope),
                                   NameRef(raw, name, gender, birth, scope))
        ref.count += 1
        ref.files.add(file)
        ref.gender = ref.gender or gender
        ref.context = ref.context or context
        return ref


@dataclass
class Question:
    raw: str
    text: str
    candidates: list[tuple[Person, str]]    # (Person, Grund)
    same_name: bool = False                 # gleicher Name, anderes Geburtsdatum


def german_date(iso: str) -> str:
    return ".".join(reversed(iso.split("-")))


class Resolver:
    """Arbeitet auf einer Kopie des Projekts. Der Aufrufer übernimmt sie erst am Schluss."""

    def __init__(self, project: Project, mentions: Mentions):
        self.project = project.clone()
        self._keys = self.project.key_index()
        self._by_token: dict[str, set[int]] = defaultdict(set)
        for person in self.project.persons.values():
            for name in self._names(person):
                self._index(name, person.id)
        self._in_file: dict[str, set[int]] = defaultdict(set)
        ignored = set(self.project.ignored)
        # Vollständige, häufige Namen zuerst: sie sind der Maßstab für die übrigen.
        self._queue = sorted((r for r in mentions.refs.values()
                              if r.name.key and r.name.key not in ignored),
                             key=lambda r: (-r.name.completeness, not r.birth, -r.count))
        self._pos = 0
        self._question: Question | None = None

    @staticmethod
    def _names(person: Person) -> list[ParsedName]:
        # Kürzel nicht vergleichen: "M. Müller" = Max sagt nichts über "Moritz Müller".
        aliases = (parse_name(a) for a in person.aliases)
        return [person.name] + [a for a in aliases if a.completeness >= person.name.completeness]

    def _index(self, name: ParsedName, pid: int) -> None:
        for token in name.tokens:
            if len(token) > 1:
                self._by_token[token].add(pid)

    def _assign(self, ref: NameRef, person: Person) -> None:
        ref.pid = person.id
        self.project.add_alias(person, ref.raw)
        if ref.birth and ref.birth not in person.births:
            person.births.append(ref.birth)
        person.gender = person.gender or ref.gender
        self._keys.setdefault(ref.name.key, set()).add(person.id)
        self._index(ref.name, person.id)
        for file in ref.files:
            self._in_file[file].add(person.id)

    def _similar(self, ref: NameRef) -> list[tuple[Person, str]]:
        """Personen, die gemeint sein könnten. Widersprüche schließen aus."""
        ids: set[int] = set()
        for token in ref.name.tokens:
            ids |= self._by_token.get(token, set())
        for key, _, _ in process.extract(ref.name.key, self._keys.keys(), limit=20,
                                         scorer=Levenshtein.distance, score_cutoff=2):
            ids |= self._keys[key]
        found = []
        for pid in sorted(ids):
            person = self.project.persons[pid]
            if ref.birth and person.births and ref.birth not in person.births:
                continue
            if ref.name.completeness == 0 and ref.gender and person.gender \
                    and ref.gender != person.gender:
                continue
            for known in self._names(person):
                if reason := similarity_reason(ref.name, known):
                    if ref.birth and ref.birth in person.births:
                        reason += " – gleiches Geburtsdatum"
                    found.append((person, reason))
                    break
        if ref.name.completeness == 0 and ref.gender:
            # Der Vorname ist nur ein Indiz: er grenzt ein, schließt aber nie alle aus.
            likely = [f for f in found if guessed_gender(f[0]) in ("", ref.gender)]
            found = likely or found
        return found

    def _decide(self, ref: NameRef) -> Person | Question | None:
        """Person = eindeutig, Question = nachfragen, None = neue Person."""
        times = "einmal" if ref.count == 1 else f"{ref.count}-mal"
        exact = [self.project.persons[p] for p in sorted(self._keys.get(ref.name.key, ()))]
        if ref.name.completeness == 2 and exact:
            if ref.birth:
                for person in exact:
                    if ref.birth in person.births:
                        return person
            if len(exact) == 1 and not (ref.birth and exact[0].births):
                return exact[0]
            known = [(p, "Geburtsdatum bisher: " + (", ".join(map(german_date, p.births)) or "unbekannt"))
                     for p in exact]
            text = (f"Der Name kommt {times} mit dem Geburtsdatum {german_date(ref.birth)} vor. "
                    "Bekannt ist er mit einem anderen Geburtsdatum." if ref.birth else
                    f"Es gibt mehrere Personen mit diesem Namen. Hier ({times}) steht kein Geburtsdatum.")
            return Question(ref.shown, text, known, same_name=True)
        found = self._similar(ref)
        if ref.prose_file:                  # "Herr Müller", und im Text kommt nur ein Müller vor
            here = [p for p, _ in found if p.id in self._in_file[ref.prose_file]]
            if len(here) == 1:
                return here[0]
        if not found:
            return None
        # Frühere Antwort gilt weiter, solange keine neue Möglichkeit dazugekommen ist.
        if earlier := self.project.decisions.get(ref.key):
            if earlier[0] in self.project.persons and {p.id for p, _ in found} <= set(earlier):
                return self.project.persons[earlier[0]]
        place = f" im Dokument „{ref.prose_file}“" if ref.prose_file else ""
        sentence = f"\n\n{ref.context}" if ref.context else ""
        return Question(ref.shown, f"Der Name kommt {times}{place} vor und ähnelt einem bekannten "
                                   f"Namen.{sentence}", found)

    def next_question(self) -> Question | None:
        """Ordnet alles Eindeutige zu und hält bei der nächsten offenen Frage an."""
        while self._question is None and self._pos < len(self._queue):
            ref = self._queue[self._pos]
            decision = self._decide(ref)
            if isinstance(decision, Question):
                self._question = decision
                break
            self._assign(ref, decision or self._new(ref))
            self._pos += 1
        return self._question

    def _new(self, ref: NameRef) -> Person:
        return self.project.add_person(ref.name, ref.raw, ref.gender)

    def answer(self, person_id: int | None) -> None:
        """person_id = bestehende Person, None = neue Person."""
        assert self._question is not None
        ref = self._queue[self._pos]
        person = self._new(ref) if person_id is None else self.project.persons[person_id]
        self._assign(ref, person)
        if not self._question.same_name:
            options = {p.id for p, _ in self._question.candidates} - {person.id}
            self.project.decisions[ref.key] = [person.id, *sorted(options)]
        self._question = None
        self._pos += 1

    def exclude(self, person_ids: set[int]) -> None:
        """Diese neuen Einträge sind keine Namen: nicht ersetzen, künftig überspringen."""
        for ref in self._queue:
            if ref.pid in person_ids:
                ref.pid = None
                if ref.name.key not in self.project.ignored:
                    self.project.ignored.append(ref.name.key)
        for pid in person_ids:
            self.project.persons.pop(pid, None)
