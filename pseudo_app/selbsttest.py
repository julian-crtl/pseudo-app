"""Vollständiger Durchlauf ohne Zuschauer, vom Build genutzt: `--selbsttest-ablauf <Ordner> <Sekunden>`.

Die fertige App bearbeitet erfundene Dateien so, wie ein Nutzer es täte. Der Build zeichnet währenddessen alle Verbindungen auf
(werkzeug_netz.ps1). `Sekunden`: So lange läuft die App danach weiter, denn manche Bibliotheken melden sich erst später.
"""
from __future__ import annotations

import os
import shutil
import time
from pathlib import Path

from PySide6.QtWidgets import QMessageBox

from . import address, details, engine, llm
from .project import STYLE_FAKE, ProjectStore

LIMIT = 1500            # Sekunden für alles zusammen
BANK = ('"Buchungstag";"Auftraggeber/Empfänger";"IBAN";"Verwendungszweck";"Betrag"\r\n'
        '"02.01.2026";"Hannelore Strack";"DE02120300000000202051";"Miete Januar Hannelore Strack";"850,00"\r\n'
        '"03.01.2026";"Schreinerei Holzwurm";"DE02500105170137075030";"Rechnung 4711 Egon Wiebe";"-120,50"\r\n')


class Failed(Exception):
    pass


def run(app, window, source: Path, stay: float) -> int:
    """0 = alles hat geklappt. Ablauf und Fehler stehen in selbsttest-ablauf.txt im aktuellen Ordner."""
    from .ui import PAGES
    lines, begin = [], time.monotonic()
    folder = Path("selbsttest-ablauf").resolve()
    shutil.rmtree(folder, ignore_errors=True)
    for name in ("original", "kopien"):
        (folder / name).mkdir(parents=True)
    os.environ["PSEUDO_DATA_DIR"] = str(folder / "projekte")
    llm.BUDGET = 240                                            # das große Sprachmodell soll mitlaufen, aber nicht ewig
    page = lambda: PAGES[window.stack.currentIndex()]

    def say(text: str) -> None:
        lines.append(f"{time.monotonic() - begin:6.0f} s  {text}")

    def message(*args, **_):
        raise Failed(f"Meldung: {args[1:]}")

    def work() -> None:
        while window.running or page() == "work":
            app.processEvents()
            time.sleep(0.01)
            if time.monotonic() - begin > LIMIT:
                raise Failed("Zeit abgelaufen")

    def check(results: list[engine.FileResult], count: int) -> None:
        bad = [f"{r.source.name}: {r.error}" for r in results if r.error]
        if bad or len(results) != count:
            raise Failed(f"{len(results)} von {count} Dateien, Fehler: {bad}")

    boxes = {kind: getattr(QMessageBox, kind) for kind in ("information", "warning", "critical")}
    try:
        for kind in boxes:
            setattr(QMessageBox, kind, message)
        files = [p for p in sorted(source.iterdir()) if p.suffix in (".xlsx", ".docx", ".pdf")]
        for path in files:
            shutil.copy(path, folder / "original")
        (folder / "original" / "umsaetze.csv").write_text(BANK, "cp1252", newline="")
        count = len(files) + 1
        window.store = ProjectStore.create("Selbsttest", "selbsttest")
        project = window.store.project
        project.target_dir, project.style, project.address_mode = str(folder / "kopien"), STYLE_FAKE, address.CODE
        project.detail_modes = {kind: details.CODE for kind in details.KINDS}
        window.show_files()
        window.add_paths([folder / "original"])
        window._choose_files(True)
        window.analyze()
        work()
        while page() != "result":
            say(f"{page()}: {len(window.questions)} Rückfragen, {len(window.points)} offene Punkte")
            if page() == "questions":
                window.other_button.click()
                window.questions_done()
            elif page() == "review":
                window.review_done()
            elif page() == "preview":
                window.export()
            else:
                raise Failed(f"Unerwartete Seite {page()}")
            work()
        check(window.last_results, count)
        say(f"{count} Dateien pseudonymisiert, {len(window.store.project.persons)} Personen, {llm.assistant.used:.0f} s großes Sprachmodell")
        copies = [Path(r.target) for r in window.last_results]
        window.folder_choice = folder / "kopien"
        window._read_files([(p, Path(p.name)) for p in copies if p.suffix != ".pdf"], restoring=True)
        work()
        check(window.last_results, sum(p.suffix != ".pdf" for p in copies))
        say("Echte Namen wiederhergestellt")
        end = time.monotonic() + stay
        while time.monotonic() < end:
            app.processEvents()
            time.sleep(0.05)
        say(f"{stay:.0f} s weitergelaufen")
        return 0
    except Exception as e:
        say(f"FEHLER {type(e).__name__}: {e}")
        return 10
    finally:
        for kind, real in boxes.items():
            setattr(QMessageBox, kind, real)
        llm.assistant.stop()
        Path("selbsttest-ablauf.txt").write_text("\n".join(lines), "utf-8")
