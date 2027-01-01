"""Projekt = Zuordnung Name <-> Pseudonym, mit Passwort verschlüsselt gespeichert."""
from __future__ import annotations

import base64
import copy
import json
import os
import re
import secrets
import shutil
import sys
from dataclasses import asdict, dataclass, field
from datetime import date
from pathlib import Path

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.scrypt import Scrypt

from . import address, companies, details, fakenames
from .address import Address
from .companies import Company, Rule
from .custom import Field
from .details import Detail
from .history import FileRecord
from .lexicon import first_name_gender
from .names import ParsedName, PhraseIndex, fold, parse_name

STYLE_CODE = "code"
STYLE_FAKE = "fake"
FULL, FIRST, LAST = "full", "first", "last"

_CODE = re.compile(r"(Person|Vorname|Nachname)_(\d{3,})(?!\d)")
_FAKE_WORD = re.compile(r"[^\W\d_]+(?:-[^\W\d_]+)*")
_CODE_PREFIX = {FULL: "Person", FIRST: "Vorname", LAST: "Nachname"}
_DRAFT = b"antworten"
_SCRYPT = {"n": 2 ** 16, "r": 8, "p": 1}


class WrongPassword(Exception):
    pass


@dataclass
class Person:
    id: int
    first: str
    last: str
    gender: str = ""
    fake_first: str = ""
    fake_last: str = ""
    aliases: list[str] = field(default_factory=list)    # Originalschreibweisen
    births: list[str] = field(default_factory=list)     # ISO-Datum, unterscheidet Namensvetter

    @property
    def name(self) -> ParsedName:
        return ParsedName(self.first, self.last)

    @property
    def display(self) -> str:
        return self.name.display


@dataclass
class Former:
    """Pseudonym aus der Zeit vor dem Zusammenlegen. Alte Kopien lassen sich damit weiter zurückübersetzen."""
    id: int
    fake_first: str
    fake_last: str
    person: int             # so heißt die Person jetzt


@dataclass
class Project:
    name: str
    style: str = STYLE_CODE
    next_id: int = 1
    persons: dict[int, Person] = field(default_factory=dict)
    ignored: list[str] = field(default_factory=list)            # Schlüssel, die keine Namen sind
    column_rules: dict[str, str] = field(default_factory=dict)  # gemerkte Spaltenentscheidungen
    decisions: dict[str, list[int]] = field(default_factory=dict)   # Schlüssel -> [gewählt, Alternativen]
    files: dict[str, FileRecord] = field(default_factory=dict)      # Dateiliste mit Stand
    address_mode: str = "keep"      # Adressen: "keep" stehen lassen, "code" ersetzen, "black" schwärzen
    addresses: dict[int, Address] = field(default_factory=dict)
    next_address: int = 1
    ignored_addresses: list[str] = field(default_factory=list)      # bleiben auf Wunsch stehen
    strip_metadata: bool = False    # alle Dokumenteigenschaften entfernen, nicht nur Autor und Firma
    profile: str = ""               # Kennung des zuletzt angewendeten Bearbeitungsprofils
    company_mode: str = "auto"      # Firmen in Namensspalten, siehe companies.py
    companies: list[Company] = field(default_factory=list)
    ignored_companies: list[str] = field(default_factory=list)
    rules: list[Rule] = field(default_factory=list)     # eigene Regeln: Gruppen und zu entfernende Texte
    detail_modes: dict[str, str] = field(default_factory=dict)      # Geburtsdaten, Telefon, Versicherung
    details: list[Detail] = field(default_factory=list)
    custom: list[Field] = field(default_factory=list)   # eigene Angaben des Nutzers, siehe custom.py
    ignored_details: list[str] = field(default_factory=list)
    last_output: str = ""
    source_dir: str = ""            # neue Dateien von hier erscheinen von selbst in der Liste
    target_dir: str = ""            # Kopien landen ohne Nachfrage hier
    excluded: list[str] = field(default_factory=list)   # im Quellordner, aber bewusst entfernt
    retired: list[str] = field(default_factory=list)    # Ersatznamen entfernter Personen: nie neu vergeben, sonst träfen alte Kopien den Falschen
    former: list[Former] = field(default_factory=list)
    floors: dict[str, int] = field(default_factory=dict)        # höchste Nummer entfernter Firmen und Angaben, aus demselben Grund
    last_backup: str = ""           # ISO-Datum der letzten Projektsicherung
    revision: int = 2               # 2: Verwendungszweck wird durchsucht statt geleert
    keep_accounts: bool = False     # Rückfrage beantwortet: IBANs in Bankdateien bleiben stehen

    # ---- Personen -------------------------------------------------------
    def key_index(self) -> dict[str, set[int]]:
        index: dict[str, set[int]] = {}
        for person in self.persons.values():
            for key in [person.name.key] + [parse_name(a).key for a in person.aliases]:
                index.setdefault(key, set()).add(person.id)
        return index

    def add_person(self, name: ParsedName, raw: str, gender: str = "") -> Person:
        person = Person(self.next_id, name.first, name.last, gender or name.gender)
        guess = first_name_gender(name.first.split()[0]) or "" if name.first else ""
        person.fake_first, person.fake_last = self._new_fake(person.gender or guess, name)
        self.next_id += 1
        self.__dict__.pop("_fake_cache", None)
        self.persons[person.id] = person
        self.add_alias(person, raw)
        return person

    def add_alias(self, person: Person, raw: str) -> None:
        if raw not in person.aliases:
            person.aliases.append(raw)
        name = parse_name(raw)
        # Ein vollständigerer Name wird zur Hauptschreibweise ("M. Müller" -> "Max Müller").
        if name.completeness > person.name.completeness:
            person.first, person.last = name.first, name.last

    # ---- Entfernen --------------------------------------------------------
    def forget(self, person_ids: set[int]) -> None:
        """Personen aus dem Projekt löschen. Ihre Nummern und Ersatznamen werden nicht wieder vergeben."""
        gone = [self.persons.pop(p) for p in person_ids if p in self.persons]
        keys = {k for p in gone for k in [p.name.key] + [parse_name(a).key for a in p.aliases]}
        self.retired = sorted(set(self.retired) | {fold(p.fake_last) for p in gone} | {fold(f.fake_last) for f in self.former if f.person in person_ids})
        self.former = [f for f in self.former if f.person not in person_ids]
        self.decisions = {k: v for k, v in self.decisions.items() if k not in keys and not set(v) & person_ids}
        self._clear_caches()

    def _clear_caches(self) -> None:
        for cache in ("_taken_cache", "_fake_cache"):
            self.__dict__.pop(cache, None)

    # ---- Zusammenlegen und Trennen ----------------------------------------
    def files_with(self, person_ids: set[int]) -> list[FileRecord]:
        return [f for f in self.files.values() if f.done_at and person_ids & set(f.person_ids)]

    def merge(self, keep: int, others: set[int]) -> int:
        """`others` sind derselbe Mensch wie `keep` und bekommen dessen Pseudonym. Liefert die Zahl veralteter Kopien."""
        others = {p for p in others if p in self.persons} - {keep}
        person, stale = self.persons[keep], self.files_with(others)
        for other in (self.persons[p] for p in sorted(others)):
            for raw in other.aliases:
                self.add_alias(person, raw)
            person.births += [b for b in other.births if b not in person.births]
            person.gender = person.gender or other.gender
            self.former.append(Former(other.id, other.fake_first, other.fake_last, keep))
            del self.persons[other.id]
        for f in self.former:
            f.person = keep if f.person in others else f.person
        now = lambda ids: list(dict.fromkeys(keep if p in others else p for p in ids))
        self.decisions = {k: now(v) for k, v in self.decisions.items()}
        for f in self.files.values():
            if others & set(f.person_ids):
                f.person_ids = sorted(now(f.person_ids))
                f.persons = len(f.person_ids)
        return self._outdate(stale)

    def can_split(self, pid: int) -> bool:
        return len(self.persons[pid].aliases) > 1 or len(self.persons[pid].births) > 1

    def split(self, pid: int, spellings: list[str], births: list[str]) -> tuple[Person, int]:
        """Schreibweisen und Geburtsdaten, die zu einem anderen Menschen gehören, in eine neue Person verschieben."""
        old = self.persons[pid]
        rest = [a for a in old.aliases if a not in spellings]
        rest_births = [b for b in old.births if b not in births]
        if not rest or not spellings and (not births or not rest_births):
            raise ValueError("Auf beiden Seiten muss etwas übrig bleiben")

        def best(raws: list[str]) -> ParsedName:
            """Die vollständigste Schreibweise. Die bisherige Reihenfolge von Vor- und Nachname gilt weiter."""
            name = max(map(parse_name, raws), key=lambda n: n.completeness)
            return old.name if any(sorted(parse_name(r).tokens) == sorted(old.name.tokens) for r in raws) else name
        moved = spellings or [old.display]              # Namensvetter: gleicher Name, nur das Geburtsdatum trennt sie
        name, left = best(moved), best(rest)
        new = self.add_person(name, moved[0])
        for raw in moved[1:]:
            self.add_alias(new, raw)
        new.births = list(births)
        guess = first_name_gender(left.first.split()[0]) if left.first else None
        old.first, old.last, old.aliases, old.births, old.gender = left.first, left.last, rest, rest_births, guess or old.gender
        for raws, one, two in ((spellings, new.id, pid), (rest if spellings else [], pid, new.id)):
            for name in map(parse_name, raws):          # Kurzformen: nicht noch einmal fragen
                short = {g: f"{' '.join(name.tokens)} ({g})" for g in "mf"}
                keys = [short[name.gender]] if name.gender else [name.key, *(k for k in short.values() if k in self.decisions)]
                for key in keys if name.completeness < 2 else ():
                    self.decisions[key] = [one, two, *(p for p in self.decisions.get(key, ()) if p not in (one, two))]
        self._clear_caches()
        return new, self._outdate(self.files_with({pid}))

    def _outdate(self, files: list[FileRecord]) -> int:
        for f in files:
            f.outdated = True
        self._clear_caches()
        return len(files)

    def _current(self, number: int) -> Person | None:
        """Person zu einer Nummer, auch wenn sie inzwischen zusammengelegt wurde."""
        return self.persons.get(number) or next((self.persons.get(f.person) for f in self.former if f.id == number), None)

    def forget_other(self) -> None:
        """Firmen, Adressen und weitere Angaben löschen, auch die abgewählten."""
        for entry in self.companies + self.details:
            prefix = entry.code.rpartition("_")[0]
            self.floors[prefix] = max(self.floors.get(prefix, 0), entry.number)
        self.companies, self.details, self.addresses = [], [], {}
        self.ignored_companies, self.ignored_details, self.ignored_addresses = [], [], []

    def _taken(self) -> tuple[set[str], set[str]]:
        """(vergebene Ersatz-Nachnamen, echte Namensteile), einmal berechnet und dann ergänzt."""
        if "_taken_cache" not in self.__dict__:
            used = {fold(p.fake_last) for p in [*self.persons.values(), *self.former]} | set(self.retired)
            real = {t for p in self.persons.values() for t in p.name.tokens}
            self.__dict__["_taken_cache"] = (used, real)
        return self.__dict__["_taken_cache"]

    def _new_fake(self, gender: str, name: ParsedName) -> tuple[str, str]:
        used, real = self._taken()
        real.update(name.tokens)
        pool = {"m": fakenames.MALE, "f": fakenames.FEMALE}.get(gender, fakenames.NEUTRAL)
        first = secrets.choice([f for f in pool if fold(f) not in real] or pool)
        # Der Ersatz-Nachname ist je Projekt einmalig, sonst wäre er nicht umkehrbar.
        free = [n for n in fakenames.LAST if fold(n) not in used and fold(n) not in real]
        last = secrets.choice(free) if free else ""
        attempts = 0
        while not last:
            attempts += 1
            parts = [secrets.choice(fakenames.FRONT) + secrets.choice(fakenames.BACK)
                     for _ in range(1 + attempts // 20)]    # wird es eng: Doppelnamen
            if fold("-".join(parts)) not in used and not any(fold(p) in real for p in parts):
                last = "-".join(parts)
        used.add(fold(last))
        return first, last

    # ---- Ersetzen und Zurückübersetzen ----------------------------------
    def pseudonyms(self, pids: tuple[int, ...]) -> str:
        """Für Textstellen; bei Namensvettern "Person_001 oder Person_017"."""
        return " oder ".join(self.pseudonym(p) for p in pids)

    def pseudonym(self, pid: int, kind: str = FULL, style: str | None = None) -> str:
        person = self.persons[pid]
        if (style or self.style) == STYLE_CODE:
            return f"{_CODE_PREFIX[kind]}_{pid:03d}"
        return {FULL: f"{person.fake_first} {person.fake_last}",
                FIRST: person.fake_first, LAST: person.fake_last}[kind]

    def real_index(self) -> PhraseIndex:
        """Alle bekannten echten Namen (nur mehrteilige, einzelne Wörter sind zu unsicher)."""
        index = PhraseIndex()
        for person in self.persons.values():
            for name in [person.name] + [parse_name(a) for a in person.aliases]:
                if name.first_tokens:
                    index.add_name(name, person.id)
        return index

    def fake_index(self) -> PhraseIndex:
        index = PhraseIndex()
        for person in self.persons.values():
            index.add_name(ParsedName(person.fake_first, person.fake_last), person.id)
        for f in self.former:
            index.add_name(ParsedName(f.fake_first, f.fake_last), f.person)
        return index

    def person_by_fake_last(self) -> dict[str, tuple[str, Person]]:
        """Ersatz-Nachname -> (Ersatz-Vorname, Person)."""
        found = {f.fake_last: (f.fake_first, self.persons[f.person]) for f in self.former} | {p.fake_last: (p.fake_first, p) for p in self.persons.values()}
        return {" ".join(ParsedName("", last).tokens): v for last, v in found.items()}

    def restore_spans(self, text: str) -> list[tuple[int, int, str]]:
        """Alle Pseudonyme (beide Stile) in einem Text samt echtem Namen."""
        spans = []
        if "_" in text:
            for m in _CODE.finditer(text):
                if person := self._current(int(m.group(2))):
                    spans.append((*m.span(), {"Person": person.display, "Vorname": person.first,
                                              "Nachname": person.last}[m.group(1)]))
        full, single = self._fake_lookup()
        spans += full.spans(text, lambda pids: self.persons[pids[0]].display)
        spans += details.restore_spans(self.details, text) + companies.restore_spans(self.companies, text)
        spans += [s for s in address.restore_spans(self.addresses, text)
                  if not any(b < s[1] and s[0] < e for b, e, _ in spans)]
        taken = [(s, e) for s, e, _ in spans]
        for m in _FAKE_WORD.finditer(text):         # "Frau Winterfeld"
            word, tail = fold(m.group()), ""
            if word not in single and word.endswith("s"):
                word, tail = word[:-1], "s"
            if word in single and m.group()[0].isupper() \
                    and not any(s < m.end() and m.start() < e for s, e in taken):
                spans.append((*m.span(), self.persons[single[word]].last + tail))
        return spans

    def _fake_lookup(self) -> tuple[PhraseIndex, dict[str, int]]:
        if "_fake_cache" not in self.__dict__:
            self.__dict__["_fake_cache"] = (
                self.fake_index(), {fold(f.fake_last): f.person for f in self.former} | {fold(p.fake_last): p.id for p in self.persons.values()})
        return self.__dict__["_fake_cache"]

    @staticmethod
    def is_code(text: str) -> bool:
        """Schon ein Pseudonym ("Person_001", "Stromanbieter_002")."""
        return bool(re.fullmatch(r"[^\W\d_][\w-]*_\d{3,}", text.strip()))

    def clone(self) -> "Project":
        return copy.deepcopy(self)


# ---- Speicherung ---------------------------------------------------------
def data_dir() -> Path:
    """Lokaler Programmordner. Bewusst nicht "Dokumente": der liegt oft in OneDrive."""
    override = os.environ.get("PSEUDO_DATA_DIR")
    if override:
        base = Path(override)
    elif sys.platform == "win32":
        base = Path(os.environ.get("LOCALAPPDATA", str(Path.home()))) / "Pseudonymisierer"
    elif sys.platform == "darwin":
        base = Path.home() / "Library" / "Application Support" / "Pseudonymisierer"
    else:
        base = Path.home() / ".pseudonymisierer"
    base.mkdir(parents=True, exist_ok=True)
    return base


class ProjectStore:
    """Eine Projektdatei: offener Kopf (Name, Salz), Inhalt mit AES-256-GCM verschlüsselt."""

    def __init__(self, path: Path, project: Project, key: bytes, head: dict):
        self.path, self.project, self._key, self._head = path, project, key, head

    @staticmethod
    def _derive(password: str, head: dict) -> bytes:
        return Scrypt(salt=base64.b64decode(head["salt"]), length=32,
                      n=head["n"], r=head["r"], p=head["p"]).derive(password.encode("utf-8"))

    @classmethod
    def create(cls, name: str, password: str, style: str = STYLE_CODE) -> "ProjectStore":
        safe = re.sub(r"[^\w\- ]", "_", name).strip() or "Projekt"
        path, n = data_dir() / f"{safe}.pseudo", 2
        while path.exists():
            path, n = data_dir() / f"{safe} ({n}).pseudo", n + 1
        head = {"format": 1, "name": name,
                "salt": base64.b64encode(secrets.token_bytes(16)).decode(), **_SCRYPT}
        store = cls(path, Project(name, style), cls._derive(password, head), head)
        store.save()
        return store

    @classmethod
    def open(cls, path: Path, password: str) -> "ProjectStore":
        doc = json.loads(path.read_text("utf-8"))
        head = doc["head"]
        key = cls._derive(password, head)
        try:
            plain = AESGCM(key).decrypt(base64.b64decode(doc["nonce"]),
                                        base64.b64decode(doc["data"]), cls._aad(head))
        except InvalidTag:
            raise WrongPassword from None
        data = json.loads(plain)
        data["persons"] = {int(k): Person(**v) for k, v in data["persons"].items()}
        data["addresses"] = {int(k): Address(**v) for k, v in data.get("addresses", {}).items()}
        data["details"] = [Detail(**d) for d in data.get("details", [])]
        data["companies"] = [Company(**c) for c in data.get("companies", [])]
        data["custom"] = [Field(**f) for f in data.get("custom", [])]
        data["former"] = [Former(**f) for f in data.get("former", [])]
        data["rules"] = [Rule(**r) for r in data.get("rules", [])]
        data["files"] = {k: FileRecord(**v) for k, v in data.get("files", {}).items()}
        if data.setdefault("revision", 1) < 2:          # die alte Voreinstellung wurde wie eine Entscheidung gemerkt
            data["column_rules"] = {k: v for k, v in data.get("column_rules", {}).items()
                                    if not (v == "remove" and k.startswith("bank:") and re.search("vwz|verwendungszweck", k))}
            data["revision"] = 2
        return cls(path, Project(**data), key, head)

    @staticmethod
    def _aad(head: dict) -> bytes:
        return json.dumps(head, sort_keys=True).encode()

    def save(self) -> None:
        nonce = secrets.token_bytes(12)
        plain = json.dumps(asdict(self.project), ensure_ascii=False).encode("utf-8")
        data = AESGCM(self._key).encrypt(nonce, plain, self._aad(self._head))
        doc = {"head": self._head, "nonce": base64.b64encode(nonce).decode(),
               "data": base64.b64encode(data).decode()}
        tmp = self.path.with_suffix(".tmp")
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(doc, f)
            f.flush()
            os.fsync(f.fileno())
        if self.path.exists():      # letzte Fassung als Sicherheitskopie behalten
            shutil.copy2(self.path, self.path.with_suffix(".bak"))
        os.replace(tmp, self.path)

    # ---- Antworten eines noch nicht fertigen Durchlaufs, verschlüsselt neben dem Projekt
    @property
    def _draft_path(self) -> Path:
        return self.path.with_suffix(".antworten")

    def _drafts(self) -> dict[str, dict]:
        """Dateien (Prüfsumme) -> Antworten. Nicht lesbar = keine: Dann wird eben noch einmal gefragt."""
        try:
            doc = json.loads(self._draft_path.read_text("utf-8"))
            found = json.loads(AESGCM(self._key).decrypt(base64.b64decode(doc["nonce"]), base64.b64decode(doc["data"]), _DRAFT))
            return found if isinstance(found, dict) else {}
        except (OSError, ValueError, KeyError, TypeError, InvalidTag):
            return {}

    def draft(self, files: str) -> dict:
        return self._drafts().get(files, {})

    def save_draft(self, files: str, answers: dict) -> None:
        """Leere `answers` löschen den Eintrag. Die Projektdatei und ihre Sicherheitskopie bleiben unberührt."""
        drafts = self._drafts()
        drafts.pop(files, None)
        if answers:
            drafts[files] = answers
        if not drafts:
            self.forget_drafts()
            return
        nonce = secrets.token_bytes(12)
        plain = json.dumps(dict(list(drafts.items())[-5:]), ensure_ascii=False).encode("utf-8")
        data = AESGCM(self._key).encrypt(nonce, plain, _DRAFT)
        tmp = self.path.with_suffix(".antworten.tmp")
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump({"nonce": base64.b64encode(nonce).decode(), "data": base64.b64encode(data).decode()}, f)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, self._draft_path)

    def forget_drafts(self) -> None:
        self._draft_path.unlink(missing_ok=True)


# ---- Sicherung -----------------------------------------------------------
BACKUP = ".pseudosicherung"


def back_up(store: ProjectStore, target: Path) -> None:
    """Das Projekt als eine verschlüsselte Datei sichern. Zum Laden braucht man dasselbe Passwort."""
    before = store.project.last_backup
    store.project.last_backup = date.today().isoformat()
    tmp = target.with_name(target.name + ".teil")
    try:
        store.save()
        shutil.copyfile(store.path, tmp)
        if tmp.read_bytes() != store.path.read_bytes():
            raise OSError("Die Sicherung ist unvollständig")
        os.replace(tmp, target)
    except OSError:
        store.project.last_backup = before
        raise
    finally:
        tmp.unlink(missing_ok=True)


def backup_name(path: Path) -> str:
    """Projektname in einer Sicherung, ohne Passwort lesbar. ValueError, wenn es keine ist."""
    try:
        doc = json.loads(path.read_text("utf-8"))
        name, _ = doc["head"]["name"], (doc["head"]["salt"], doc["nonce"], doc["data"])
    except (OSError, ValueError, KeyError, TypeError) as e:
        raise ValueError("Das ist keine Projektsicherung.") from e
    return str(name)


def load_backup(path: Path, password: str, replace: bool) -> ProjectStore:
    """Sicherung einspielen. `replace`: gleichnamiges Projekt ersetzen (bleibt als .bak liegen), sonst als weiteres Projekt anlegen."""
    store = ProjectStore.open(path, password)
    known = {name.casefold(): p for name, p in list_projects()}
    name, n = store.project.name, 2
    if name.casefold() in known and replace:
        store.path = known[name.casefold()]
    else:
        while name.casefold() in known:
            name, n = f"{store.project.name} ({n})", n + 1
        store.project.name, store._head = name, {**store._head, "name": name}
        safe, n = re.sub(r"[^\w\- ()]", "_", name).strip() or "Projekt", 2
        store.path = data_dir() / f"{safe}.pseudo"
        while store.path.exists():
            store.path, n = data_dir() / f"{safe} ({n}).pseudo", n + 1
    store.save()
    return store


def list_projects() -> list[tuple[str, Path]]:
    found = []
    for path in sorted(data_dir().glob("*.pseudo")):
        try:
            found.append((json.loads(path.read_text("utf-8"))["head"]["name"], path))
        except (ValueError, KeyError, OSError):
            continue
    return found
