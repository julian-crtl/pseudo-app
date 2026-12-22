"""Ablauf: Dateien einlesen -> Namen sammeln -> zuordnen -> Kopien schreiben."""
from __future__ import annotations

import io
import os
import re
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path

from openpyxl.utils import get_column_letter

from . import tables, xlsx_rewrite
from .names import WORD, fold, is_placeholder, parse_name, split_people
from .project import FIRST, FULL, LAST, Project
from .tables import NONE, TABLE_SUFFIXES, Table, classify_header, normalize_header

_GENDERS = {"m": "m", "maennlich": "m", "mann": "m", "herr": "m", "male": "m",
            "w": "f", "weiblich": "f", "frau": "f", "f": "f", "female": "f"}
_CLOUD = re.compile(r"onedrive|dropbox|google ?drive|icloud|com~apple~clouddocs|nextcloud", re.I)


class FileProblem(Exception):
    """Fehler mit einer für Nutzer verständlichen Meldung."""


@dataclass
class SourceFile:
    path: Path
    relative: Path                      # Lage innerhalb des gewählten Ordners
    tables: list[Table] = field(default_factory=list)
    xlsx: bytes = b""
    csv_format: tables.CsvFormat | None = None
    notes: list[str] = field(default_factory=list)


@dataclass
class Segment:
    text: str
    raw: str | None = None              # gesetzt = Name


@dataclass
class CellHit:
    file: SourceFile
    table: Table
    row: int
    col: int
    kind: str
    segments: list[Segment]


@dataclass
class FileResult:
    source: Path
    target: Path | None = None
    replaced: int = 0
    error: str = ""
    leaks: list[str] = field(default_factory=list)      # voller Name noch vorhanden
    hints: list[str] = field(default_factory=list)      # bitte ansehen


def collect_paths(inputs: list[Path]) -> tuple[list[tuple[Path, Path]], list[Path]]:
    """Ordner auflösen. Liefert (unterstützte Dateien mit relativem Pfad, übrige)."""
    good, other, seen = [], [], set()
    for item in inputs:
        files = sorted(p for p in item.rglob("*") if p.is_file()) if item.is_dir() else [item]
        for path in files:
            if path.name.startswith(("~$", ".")) or path.resolve() in seen:
                continue
            seen.add(path.resolve())
            relative = path.relative_to(item.parent) if item.is_dir() else Path(path.name)
            if path.suffix.lower() in TABLE_SUFFIXES:
                good.append((path, relative))
            else:
                other.append(path)
    return good, other


def is_cloud_path(path: Path) -> bool:
    return bool(_CLOUD.search(str(path)))


def load(path: Path, relative: Path, project: Project) -> SourceFile:
    source, suffix = SourceFile(path, relative), path.suffix.lower()
    try:
        if suffix == ".csv":
            table, source.csv_format = tables.read_csv(path)
            source.tables = [table]
        else:
            if suffix == ".xls":
                source.xlsx = tables.xls_to_xlsx(path)
                source.notes.append("Altes .xls-Format: als .xlsx gespeichert. Formeln wurden "
                                    "durch ihre Ergebnisse ersetzt, die Formatierung vereinfacht.")
            else:
                source.xlsx = path.read_bytes()
            source.tables = tables.read_xlsx(io.BytesIO(source.xlsx))
    except PermissionError as e:
        raise FileProblem("Die Datei ist gesperrt. Ist sie noch in Excel geöffnet?") from e
    except Exception as e:
        if source.xlsx[:4] == b"\xd0\xcf\x11\xe0":
            raise FileProblem("Die Datei ist mit einem Passwort geschützt. Bitte zuerst in "
                              "Excel den Schutz entfernen.") from e
        raise FileProblem("Die Datei konnte nicht gelesen werden. Ist sie beschädigt?") from e
    for table in source.tables:
        table.detect(project.column_rules)
    return source


def remember_columns(project: Project, files: list[SourceFile]) -> None:
    """Vom Nutzer geänderte Spaltenentscheidungen für die nächste Datei merken."""
    for file in files:
        for table in file.tables:
            if table.header_row < 0:
                continue
            for col in table.columns:
                key = normalize_header(col.header)
                automatic = classify_header(col.header)
                if key and (automatic not in (FULL, FIRST, LAST) and col.kind != NONE
                            or automatic in (FULL, FIRST, LAST, "maybe") and col.kind == NONE
                            or key in project.column_rules):
                    project.column_rules[key] = col.kind


def find_names(files: list[SourceFile], project: Project):
    """Namen aus den gewählten Spalten. Liefert (Treffer, Häufigkeit, Geschlechter)."""
    hits: list[CellHit] = []
    mentions: Counter[str] = Counter()
    genders: dict[str, str] = {}
    for file in files:
        for table in file.tables:
            by_kind = {k: [c.index for c in table.columns if c.kind == k] for k in (FULL, FIRST, LAST)}
            pair = (by_kind[FIRST][0], by_kind[LAST][0]) if by_kind[FIRST] and by_kind[LAST] else None
            singles = [c for k in by_kind for c in by_kind[k] if not pair or c not in pair]
            for r in range(table.data_start, len(table.rows)):
                gender = ""
                if table.gender_col is not None:
                    gender = _GENDERS.get(fold((table.text(r, table.gender_col) or "").strip()), "")

                def note(raw: str) -> None:
                    mentions[raw] += 1
                    if gender:
                        genders.setdefault(raw, gender)

                if pair:
                    first, last = ((table.text(r, c) or "").strip() for c in pair)
                    first = "" if is_placeholder(first) else first
                    last = "" if is_placeholder(last) else last
                    if (first or last) and not project.is_code(first) and not project.is_code(last) \
                            and classify_header(last or first) not in (FIRST, LAST, FULL):
                        raw = f"{last}, {first}" if last and first else last or first
                        note(raw)
                        for c, kind, text in ((pair[0], FIRST, first), (pair[1], LAST, last)):
                            if text:
                                hits.append(CellHit(file, table, r, c, kind, [Segment(text, raw)]))
                for c in singles:
                    text = table.text(r, c)
                    if not text or is_placeholder(text) or project.is_code(text) \
                            or normalize_header(text) in ("name", "vorname", "nachname"):
                        continue
                    segments = []
                    for is_name, piece in split_people(text):
                        if is_name and parse_name(piece).key and not project.is_code(piece):
                            raw = piece.strip()
                            note(raw)
                            segments.append(Segment(piece, raw))
                        else:
                            segments.append(Segment(piece))
                    if any(s.raw for s in segments):
                        hits.append(CellHit(file, table, r, c, FULL, segments))
    return hits, mentions, genders


# ---- Schreiben -----------------------------------------------------------
def _free_target(folder: Path, relative: Path) -> Path:
    target, n = folder / relative, 2
    while target.exists():
        target, n = folder / relative.with_name(f"{relative.stem} ({n}){relative.suffix}"), n + 1
    target.parent.mkdir(parents=True, exist_ok=True)
    return target


def _write(target: Path, file: SourceFile, xlsx: bytes, rows: list[list] | None) -> None:
    tmp = target.with_name(target.name + ".teil")
    try:
        if file.csv_format:
            tables.write_csv(tmp, rows or [], file.csv_format)
        else:
            tmp.write_bytes(xlsx)
        os.replace(tmp, target)
    finally:
        tmp.unlink(missing_ok=True)


def _out_name(file: SourceFile, text_fn) -> Path:
    parts = [text_fn(p) for p in file.relative.parts[:-1]]
    suffix = file.path.suffix if file.path.suffix.lower() != ".xls" else ".xlsx"
    return Path(*parts, text_fn(file.relative.stem) + suffix)


def _apply(file: SourceFile, edits: dict[int, dict[tuple[int, int], str]], text_fn,
           value_map: dict[str, str]) -> tuple[bytes, list[list] | None, list[str]]:
    """edits: Tabellennummer -> {(Zeile, Spalte): Text}"""
    if file.csv_format:
        cells = edits.get(0, {})
        rows = [[cells.get((r, c)) or text_fn(v) for c, v in enumerate(row)]
                for r, row in enumerate(file.tables[0].rows)]
        return b"", rows, []
    named = {file.tables[i].name: {f"{get_column_letter(c + 1)}{r + 1}": t
                                   for (r, c), t in cells.items()} for i, cells in edits.items()}
    data, notes = xlsx_rewrite.rewrite(file.xlsx, named, text_fn, value_map)
    return data, None, notes


def pseudonymize(files: list[SourceFile], hits: list[CellHit], project: Project,
                 assignment: dict[str, int], folder: Path, progress=lambda i: None) -> list[FileResult]:
    index = project.real_index()
    text_fn = lambda text: index.replace(text, lambda pid: project.pseudonym(pid))
    results = []
    for i, file in enumerate(files):
        result = FileResult(file.path)
        edits: dict[int, dict[tuple[int, int], str]] = {}
        value_map: dict[str, str] = {}
        table_no = {id(t): n for n, t in enumerate(file.tables)}
        for hit in (h for h in hits if h.file is file):
            out, changed = "", False
            for seg in hit.segments:
                pid = assignment.get(parse_name(seg.raw).key) if seg.raw else None
                if pid is None:
                    out += seg.text
                else:
                    lead = seg.text[:len(seg.text) - len(seg.text.lstrip())]
                    trail = seg.text[len(seg.text.rstrip()):]
                    out += lead + project.pseudonym(pid, hit.kind) + trail
                    changed, result.replaced = True, result.replaced + 1
            if changed:
                edits.setdefault(table_no[id(hit.table)], {})[(hit.row, hit.col)] = out
                original = hit.table.text(hit.row, hit.col) or ""
                if value_map.setdefault(original, out) != out:
                    value_map[original] = "Person"      # mehrdeutig, z. B. nur Vorname
        try:
            data, rows, notes = _apply(file, edits, text_fn, value_map)
            relative = _out_name(file, text_fn)
            result.leaks, result.hints = check(data, rows, relative, project)
            result.hints += file.notes + notes
            target = _free_target(folder, relative)
            _write(target, file, data, rows)
            result.target = target
        except OSError as e:
            result.error = f"Konnte nicht gespeichert werden: {e.strerror or e}"
        except Exception as e:
            result.error = f"Unerwarteter Fehler ({type(e).__name__}). Es wurde nichts gespeichert."
        results.append(result)
        progress(i + 1)
    return results


def check(data: bytes, rows: list[list] | None, relative: Path,
          project: Project) -> tuple[list[str], list[str]]:
    """Endkontrolle der fertigen Datei: Sind noch echte Namen darin?"""
    index, fakes = project.real_index(), project.fake_index()
    ignored = set(project.ignored)
    single: dict[str, str] = {}
    for person in project.persons.values():
        for name in [person.name] + [parse_name(a) for a in person.aliases]:
            for shown in re.split(r"[\s\-]+", name.last):
                token = fold(shown)
                if len(token) > 2 and token not in ("von", "van", "der", "den", "del", "zur", "zum"):
                    single[token] = shown

    def sources():
        yield "Dateiname", str(relative)
        if rows is not None:
            for r, row in enumerate(rows):
                for c, value in enumerate(row):
                    yield f"Zeile {r + 1}, Spalte {c + 1}", value
        else:
            yield from xlsx_rewrite.all_texts(data)

    leaks: dict[str, None] = {}
    hints: dict[str, None] = {}
    for where, text in sources():
        if not text or len(text) < 3:
            continue
        for start, end, _, _ in index.find(text):
            leaks[f"{where}: „{text[start:end]}“"] = None
        rest = fakes.replace(text, lambda _: "")
        if parse_name(rest).key in ignored:
            continue
        for match in WORD.finditer(rest):
            word = fold(match.group())
            hit = single.get(word) or (single.get(word[:-1]) if word.endswith("s") else None)
            # Kleingeschriebenes ("klein", "lang") nur in E-Mail-Adressen beachten
            if hit and (match.group()[0].isupper() or "@" in rest):
                hints[f"{where}: Nachname „{match.group()}“ kommt noch vor."] = None
    return list(leaks), list(hints)


# ---- Rückweg -------------------------------------------------------------
def restore(files: list[SourceFile], project: Project, folder: Path,
            progress=lambda i: None) -> list[FileResult]:
    """Pseudonyme wieder durch die echten Namen ersetzen (beide Stile)."""
    fakes = project.fake_index()
    by_last = project.person_by_fake_last()
    counter = [0]

    def text_fn(text: str) -> str:
        new = project.restore_codes(text)
        new = fakes.replace(new, lambda pid: project.persons[pid].display)
        counter[0] += new != text
        return new

    results = []
    for i, file in enumerate(files):
        result, counter[0] = FileResult(file.path), 0
        edits: dict[int, dict[tuple[int, int], str]] = {}
        # Getrennte Spalten Vorname/Nachname: Person über den eindeutigen Ersatz-Nachnamen finden
        for n, table in enumerate(file.tables):
            first = next((c.index for c in table.columns if c.kind == FIRST), None)
            last = next((c.index for c in table.columns if c.kind == LAST), None)
            if last is None:
                continue
            for r in range(table.data_start, len(table.rows)):
                name = parse_name((table.text(r, last) or "") + ",")
                person = by_last.get(" ".join(name.last_tokens))
                if person is None:
                    continue
                cells = edits.setdefault(n, {})
                if person.last:
                    cells[(r, last)] = person.last
                if first is not None and person.first \
                        and fold(table.text(r, first) or "") == fold(person.fake_first):
                    cells[(r, first)] = person.first
                counter[0] += 1
        try:
            data, rows, notes = _apply(file, edits, text_fn, {})
            target = _free_target(folder, _out_name(file, text_fn))
            _write(target, file, data, rows)
            result.target, result.replaced, result.hints = target, counter[0], notes
            if not counter[0]:
                result.hints.append("Keine Pseudonyme dieses Projekts gefunden.")
        except OSError as e:
            result.error = f"Konnte nicht gespeichert werden: {e.strerror or e}"
        except Exception as e:
            result.error = f"Unerwarteter Fehler ({type(e).__name__}). Es wurde nichts gespeichert."
        results.append(result)
        progress(i + 1)
    return results
