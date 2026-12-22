"""Ordnet gefundene Namen Personen zu und stellt bei Unklarheit Rückfragen."""
from __future__ import annotations

from collections import Counter, defaultdict
from dataclasses import dataclass

from rapidfuzz import process
from rapidfuzz.distance import Levenshtein

from .names import ParsedName, parse_name, similarity_reason
from .project import Person, Project


@dataclass
class Question:
    raw: str
    count: int
    candidates: list[tuple[Person, str]]    # (Person, Grund)


class Resolver:
    """Arbeitet auf einer Kopie des Projekts; erst `result()` übernimmt der Aufrufer."""

    def __init__(self, project: Project, mentions: Counter[str], genders: dict[str, str]):
        self.project = project.clone()
        self.assignment: dict[str, int] = {}        # Schlüssel -> Person
        self._keys = self.project.key_index()
        self._genders = genders
        self._by_token: dict[str, set[int]] = defaultdict(set)
        for key, pid in self._keys.items():
            self._index(key, pid)
        ignored = set(self.project.ignored)
        order = []
        for pos, (raw, count) in enumerate(mentions.items()):
            name = parse_name(raw)
            if name.key and name.key not in ignored:
                order.append((-name.completeness, -count, pos, raw, name))
        order.sort(key=lambda o: o[:3])
        # Vollständige, häufige Namen zuerst: sie sind der Maßstab für die übrigen.
        self._queue = [(raw, name, -neg) for _, neg, _, raw, name in order]
        self._pos = 0
        self._question: Question | None = None

    def _index(self, key: str, pid: int) -> None:
        for token in key.split():
            if len(token) > 1:
                self._by_token[token].add(pid)

    def _assign(self, raw: str, name: ParsedName, person: Person) -> None:
        self.assignment[name.key] = person.id
        self.project.add_alias(person, raw)
        self._keys.setdefault(name.key, person.id)
        self._index(name.key, person.id)

    def _candidates(self, name: ParsedName) -> list[tuple[Person, str]]:
        ids: set[int] = set()
        for token in name.tokens:
            ids |= self._by_token.get(token, set())
        close = process.extract(name.key, self._keys.keys(), scorer=Levenshtein.distance,
                                score_cutoff=2, limit=20)
        ids |= {self._keys[key] for key, _, _ in close}
        found = []
        for pid in sorted(ids):
            person = self.project.persons[pid]
            for known in [person.name] + [parse_name(a) for a in person.aliases]:
                if reason := similarity_reason(name, known):
                    found.append((person, reason))
                    break
        return found

    def next_question(self) -> Question | None:
        """Ordnet alles Eindeutige zu und hält bei der nächsten offenen Frage an."""
        if self._question:
            return self._question
        while self._pos < len(self._queue):
            raw, name, count = self._queue[self._pos]
            if name.key in self._keys:
                self._assign(raw, name, self.project.persons[self._keys[name.key]])
            elif found := self._candidates(name):
                self._question = Question(raw, count, found)
                return self._question
            else:
                self._new(raw, name)
            self._pos += 1
        return None

    def _new(self, raw: str, name: ParsedName) -> None:
        self._assign(raw, name, self.project.add_person(name, raw, self._genders.get(raw, "")))

    def answer(self, person_id: int | None) -> None:
        """person_id = bestehende Person, None = neue Person."""
        assert self._question is not None
        raw, name, _ = self._queue[self._pos]
        if person_id is None:
            self._new(raw, name)
        else:
            self._assign(raw, name, self.project.persons[person_id])
        self._question = None
        self._pos += 1

    @property
    def remaining(self) -> int:
        return len(self._queue) - self._pos

    def exclude(self, person_ids: set[int], original: Project) -> None:
        """Diese Einträge sind keine Namen: nicht ersetzen und künftig überspringen."""
        for key, pid in list(self.assignment.items()):
            if pid in person_ids:
                del self.assignment[key]
                if key not in self.project.ignored:
                    self.project.ignored.append(key)
        for pid in person_ids:
            if pid not in original.persons:
                self.project.persons.pop(pid, None)
