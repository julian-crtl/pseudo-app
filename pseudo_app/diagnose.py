"""Fehlerbericht ohne persönliche Daten.

Es werden nur Zahlen, Einstellungen und Programmstellen gesammelt. Dateinamen, Ordner, Namen, Texte und Fehlermeldungen (sie
können Inhalte enthalten) kommen nie hinein. Nichts wird verschickt: Der Nutzer sieht den Bericht und speichert ihn selbst.
"""
from __future__ import annotations

import platform
import sys
import traceback
from collections import Counter
from datetime import datetime
from pathlib import Path

from . import __version__, details, llm

_errors: list[str] = []
_steps: dict[str, float] = {}


def record(error: BaseException) -> None:
    """Fehler merken: nur Art und Programmstellen, nie die Meldung."""
    places = [f"{Path(f.filename).name}:{f.lineno} {f.name}" for f in traceback.extract_tb(error.__traceback__)][-8:]
    cause = f" (Ursache {type(error.__cause__).__name__})" if error.__cause__ else ""
    _errors.append(f"{datetime.now():%H:%M} {type(error).__name__}{cause}\n    " + "\n    ".join(places))
    del _errors[:-5]


def step(name: str, seconds: float) -> None:
    """Dauer eines Arbeitsschritts des letzten Durchlaufs."""
    _steps[name] = _steps.get(name, 0.0) + seconds


def begin() -> None:
    _steps.clear()


def _size(n: int) -> str:
    return "unter 100 KB" if n < 100_000 else "unter 1 MB" if n < 1_000_000 else f"etwa {round(n / 1_000_000)} MB"


def report(project=None, scan=None, results=(), level: str = "", note: str = "") -> str:
    total, free = llm.memory()
    out = [f"Pseudonymisierer {__version__}, Fehlerbericht vom {datetime.now():%d.%m.%Y %H:%M}",
           "Enthält keine Namen, Texte, Dateinamen oder Ordner.", "", "Computer",
           f"  System: {platform.system()} {platform.release()} ({platform.machine()})", f"  Arbeitsspeicher: {total / 2 ** 30:.0f} GB, davon frei {free / 2 ** 30:.0f} GB",
           f"  {llm.state()}, Rechenzeit im letzten Durchlauf {llm.assistant.used:.0f} s" + (", abgebrochen nach Fehler" if llm.assistant.broken else "")]
    if project is not None:
        modes = [f"Namen {project.style}", f"Firmen {project.company_mode}", f"Adressen {project.address_mode}"]
        modes += [f"{details.TITLES[k]} {project.detail_modes.get(k, details.KEEP)}" for k in details.KINDS]
        out += ["", "Einstellungen", "  " + ", ".join(modes),
                f"  Eigene Angaben: {len(project.custom)}, davon Nummern {sum(f.numeric for f in project.custom)}, mit Beispielen {sum(bool(f.examples) for f in project.custom)}",
                f"  Eigene Regeln: {len(project.rules)}, bekannte Personen: {len(project.persons)}, Firmen: {len(project.companies)}"]
    if scan is not None:
        out += ["", "Letzter Durchlauf"]
        for n, f in enumerate(scan.files, 1):
            blocks = f.blocks or []
            what = f"{len(blocks)} Absätze, {sum(len(b.text) for b in blocks)} Zeichen, {'aus Bildern gelesen' if any(b.ocr for b in blocks) else 'digital'}" if f.blocks is not None \
                else ", ".join(f"Tabelle mit {len(t.rows)} Zeilen und {max((len(r) for r in t.rows), default=0)} Spalten" + (" (Bankdatei)" if t.bank else "") for t in f.tables)
            out.append(f"  Datei {n}: {f.path.suffix.lower()}, {_size(len(f.data))}, {what}")
        kinds = Counter(d.kind if d.kind in details.PREFIX else "eigene Angabe" for name, d in scan.details.entries.items() if name in scan.details.counts)
        out += [f"  Gefunden: {sum(h.sure for _, h in scan.hits)} sichere Namensstellen, {len(scan.suggestions)} Zweifelsfälle, {len(scan.firm_hits)} Firmenstellen, "
                f"{len(scan.book.counts)} Adressen, " + (", ".join(f"{k} {v}" for k, v in sorted(kinds.items())) or "keine weiteren Angaben"),
                f"  Nicht gelesen: {scan.unread} Abschnitte, bei eigenen Angaben {scan.own_unread}"]
        for n, r in enumerate(results, 1):
            out.append(f"  Ergebnis {n}: {'nicht verarbeitet' if r.error else f'{r.replaced} Stellen ersetzt'}, Warnungen {len(r.leaks)}, Hinweise {len(r.hints)}")
        if level:
            out.append(f"  Ampel: {level}")
    if _steps:
        out.append("  Dauer: " + ", ".join(f"{k} {v:.0f} s" for k, v in _steps.items()))
    out += ["", "Fehler seit dem Start"] + (["  " + e for e in _errors] or ["  keine"])
    if note.strip():
        out += ["", "Beschreibung des Nutzers", "  " + note.strip().replace("\n", "\n  ")]
    return "\n".join(out) + "\n"
