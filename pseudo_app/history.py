"""Dateiliste eines Projekts: Was ist schon pseudonymisiert, was noch offen?"""
from __future__ import annotations

import hashlib
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

OPEN, DONE, CHANGED, LEAK, FAILED, NO_SOURCE, NO_COPY, OUTDATED = (
    "open", "done", "changed", "leak", "failed", "no_source", "no_copy", "outdated")

LABELS = {OPEN: "Noch offen", DONE: "Pseudonymisiert", CHANGED: "Original geändert",
          LEAK: "Enthält noch echte Namen", FAILED: "Nicht verarbeitet",
          NO_SOURCE: "Original nicht gefunden", NO_COPY: "Kopie nicht gefunden",
          OUTDATED: "Zuordnung geändert"}
# Diese Zustände brauchen (noch einmal) einen Durchlauf
PENDING = {OPEN, CHANGED, LEAK, FAILED, NO_COPY, OUTDATED}


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


@dataclass
class FileRecord:
    source: str
    relative: str                   # Lage im gewählten Ordner
    digest: str = ""                # Prüfsumme des verarbeiteten Originals
    size: int = -1
    modified: int = -1
    target: str = ""
    target_digest: str = ""         # Prüfsumme der Kopie, erkennt spätere Bearbeitung
    done_at: str = ""               # ISO-Zeit, leer = noch offen
    persons: int = 0
    person_ids: list[int] = field(default_factory=list)
    leaks: int = 0
    problem: str = ""
    outdated: bool = False          # Personen wurden zusammengelegt oder getrennt: In der Kopie steht noch das alte Pseudonym
    manual: dict[str, list] = field(default_factory=dict)   # selbst gezogene PDF-Balken je Seite

    def state(self) -> str:
        source = Path(self.source)
        try:
            info = source.stat()
        except OSError:
            return NO_SOURCE
        if self.problem:
            return FAILED
        if not self.done_at:
            return OPEN
        if (info.st_size, info.st_mtime_ns) != (self.size, self.modified):
            try:
                if info.st_size != self.size or digest(source.read_bytes()) != self.digest:
                    return CHANGED
            except OSError:
                return CHANGED
            self.modified = info.st_mtime_ns        # nur neu gespeichert oder kopiert, Inhalt gleich
        if not Path(self.target).exists():
            return NO_COPY
        return LEAK if self.leaks else OUTDATED if self.outdated else DONE

    @property
    def when(self) -> str:
        return datetime.fromisoformat(self.done_at).strftime("%d.%m.%Y, %H:%M") if self.done_at else ""


def key(path: Path) -> str:
    return str(path.resolve())


def add(files: dict[str, FileRecord], found: list[tuple[Path, Path]], excluded: list[str] = ()) -> int:
    """Neue Dateien aufnehmen. Eigene Kopien aus früheren Läufen werden übersprungen."""
    skip = {key(Path(r.target)) for r in files.values() if r.target} | set(excluded)
    before = len(files)
    for path, relative in found:
        if key(path) not in skip:
            files.setdefault(key(path), FileRecord(str(path), str(relative)))
    return len(files) - before


def own_copy(entry: FileRecord | None, path: Path) -> bool:
    """Ist `path` die unveränderte Kopie aus dem letzten Lauf? Nur dann darf sie ersetzt werden."""
    if entry is None or not entry.target_digest or key(Path(entry.target)) != key(path):
        return False
    try:
        return digest(path.read_bytes()) == entry.target_digest
    except OSError:
        return False


def record(files: dict[str, FileRecord], result, source=None) -> None:
    """Ergebnis eines Durchlaufs eintragen. `source` ist die gelesene SourceFile, falls vorhanden."""
    entry = files.setdefault(key(result.source), FileRecord(str(result.source), result.source.name))
    entry.problem = result.error
    if result.error or source is None:
        return
    entry.digest, entry.size, entry.modified = source.digest, source.size, source.modified
    entry.target, entry.done_at = str(result.target), datetime.now().isoformat(timespec="seconds")
    entry.target_digest, entry.outdated = result.target_digest, False
    entry.person_ids, entry.leaks = sorted(result.person_ids), len(result.leaks)
    entry.persons = len(entry.person_ids)
    entry.manual = {str(page): [list(r) for r in bars] for page, bars in source.manual.items() if bars}
