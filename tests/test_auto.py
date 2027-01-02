"""Automatischer Ablauf: ein Klick, angehalten wird nur bei Unsicherheit."""
import csv
import threading
import time
from pathlib import Path

import pytest
from docx import Document
from PySide6.QtWidgets import QFileDialog

from pseudo_app import assist, ui
from pseudo_app.project import ProjectStore

from conftest import TESTDATEN
from test_assist import NAMES, Stub
from test_companies import HEAD, ROWS
from test_files import grid, make
from test_ui import shot, wait_for, window      # noqa: F401


@pytest.fixture
def start(window, tmp_path, monkeypatch):       # noqa: F811
    app, w = window
    out = tmp_path / "aus"
    out.mkdir()
    monkeypatch.setattr(QFileDialog, "getExistingDirectory", lambda *a, **k: pytest.fail("fragt nach Ordner"))
    w.store = ProjectStore.create("Auto", "geheim123")
    w.store.project.target_dir = str(out)
    w.show_files()

    def go(*paths):
        w.add_paths(list(paths))
        visited.clear()
        w.analyze()
        wait_for(app, lambda: page() in ("result", "questions", "preview"))
        return out
    page = lambda: ui.PAGES[w.stack.currentIndex()]
    visited = []
    w.stack.currentChanged.connect(lambda i: visited.append(ui.PAGES[i]) if ui.PAGES[i] != "work" else None)
    go.page, go.visited = page, visited
    return app, w, go


def test_nothing_to_ask(start, tmp_path, monkeypatch):
    app, w, go = start
    monkeypatch.setattr(assist, "assistant", Stub({"Betreuung": "full", "Vermerk": "text"}))
    src = make(tmp_path / "plan.xlsx", [["Betreuung", "Vermerk", "Nr"]] + [[n, "Rückruf Birgit Holm", "12"] for n in NAMES] + [["E. Wiebe", "", "3"]])
    out = go(src)
    assert go.visited == ["result"]                         # keine Seite dazwischen
    rows = grid(out / "plan.xlsx")
    assert rows[0] == ["Betreuung", "Vermerk", "Nr"] and all(r[0].startswith("Person_") for r in rows[1:])
    assert rows[5][0] == rows[2][0] and len({r[0] for r in rows[1:]}) == 4
    assert "Birgit" not in str(rows)
    shown = [w.result_tree.topLevelItem(1).child(i).text(1) for i in range(w.result_tree.topLevelItem(1).childCount())]
    assert "Betreuung (Ganzer Name)" in shown[0] and shown[1].endswith("durchsucht: Nr") and any("E. Wiebe" in t for t in shown)
    shot(w, "30_auto_ergebnis")

    # Doch anders entscheiden: Die Kopie wird ersetzt, frühere Zuordnungen bleiben bis dahin gesichert
    known = set(w.store.project.persons)
    w.change_decisions()
    assert go.page() == "columns"
    box = w.kind_boxes[id(w.files[0].tables[0].columns[0])]
    box.setCurrentIndex(box.findData(ui.NONE))
    w._save_list()
    assert set(ProjectStore.open(w.store.path, "geheim123").project.persons) == known
    w._columns_done()
    wait_for(app, lambda: go.page() == "review")
    w.review_done()
    wait_for(app, lambda: go.page() == "result")
    rows = grid(out / "plan.xlsx")
    assert rows[1][0] == NAMES[0] and "Birgit" not in str(rows) and [p.name for p in out.iterdir()] == ["plan.xlsx"]
    assert [p.display for p in w.store.project.persons.values()] == ["Birgit Holm"]     # Übrige sind wieder vergessen
    assert w.store.project.column_rules["betreuung"] == ui.NONE
    w.show_files()
    assert w.base is None and len(w.store.project.files) == 1


def test_open_points(start, tmp_path, monkeypatch):
    app, w, go = start
    monkeypatch.setattr(assist, "assistant", Stub())
    src = make(tmp_path / "lager.xlsx", [["Name", "Preis"], ["Schrauben M6", "2 EUR"], ["Kabeltrommel", "9 EUR"]])
    names = make(tmp_path / "leute.xlsx", [["Vorname", "Nachname"], ["Anna", "Kraus"], ["Anna", "Krause"]])
    out = go(src, names)
    assert go.page() == "questions" and w.question_title.text() == "Offene Punkte"
    assert len(w.points) == 1 and len(w.questions) == 1 and not w.question_next.isEnabled()
    shot(w, "31_offene_punkte")
    column, person = w.answer_boxes
    assert column.currentText() == "Ganzer Name"
    column.setCurrentIndex(column.findData(ui.NONE))
    person.setCurrentIndex(person.findText(ui.NEW_PERSON))
    w.questions_done()
    wait_for(app, lambda: go.page() == "result")
    assert go.visited == ["questions", "result"]            # keine zweite Runde
    assert grid(out / "lager.xlsx")[1][0] == "Schrauben M6" and len(w.store.project.persons) == 2


def test_bank_file_asks_once_about_accounts(start, tmp_path, monkeypatch):
    app, w, go = start
    monkeypatch.setattr(assist, "assistant", Stub({"Lindqvist": "Steuerberater"}))
    path = tmp_path / "umsaetze.csv"
    path.write_text("\r\n".join(";".join(f'"{x}"' for x in r) for r in [HEAD] + ROWS), "cp1252", newline="")
    out = go(path)
    assert go.page() == "questions" and [p.raw for p in w.points] == ["IBAN und Kontonummern"] and w.question_next.isEnabled()
    w.questions_done()
    wait_for(app, lambda: go.page() == "result")
    rows = list(csv.reader((out / "umsaetze.csv").read_text("cp1252").splitlines(), delimiter=";"))
    assert rows[1][0].startswith("Konto_") and rows[6][1] == "Steuerberater_001"
    w.show_files()
    w._choose_files(True)
    go()
    assert go.page() == "result" and go.visited == ["result"]                # zweites Mal ohne Frage


def test_doubtful_names_without_model(start, tmp_path, monkeypatch):
    """Ohne großes Modell fragt die App, statt still zu entscheiden; die Antwort gilt weiter."""
    app, w, go = start
    from pseudo_app import detect
    real = detect.suggestions
    monkeypatch.setattr(detect, "suggestions", lambda hits, ignored: real(hits, ignored) + (
        [detect.Suggestion("Donati", 1, ["Naht nach »Donati«"], accepted=False)] if "donati" not in ignored else []))
    d = Document()
    d.add_paragraph("Frau Hannelore Strack kam zur Kontrolle, Naht nach Donati.")
    d.save(tmp_path / "brief.docx")
    go(tmp_path / "brief.docx")
    assert go.page() == "questions" and [p.raw for p in w.points] == ["Donati"]
    assert w.answer_boxes[0].currentText() == "Stehen lassen"
    w.questions_done()
    wait_for(app, lambda: go.page() == "result")
    assert "donati" in w.store.project.ignored


def test_scans_are_shown_digital_pdfs_not(start):
    app, w, go = start
    go(TESTDATEN / "07_rechnung.pdf")
    assert go.page() == "result"
    w.show_files()
    go(TESTDATEN / "08_scan.pdf")
    assert go.page() == "preview"


def test_cancelled_folder_loses_nothing(start, tmp_path, monkeypatch):
    app, w, go = start
    w.store.project.target_dir = ""
    monkeypatch.setattr(QFileDialog, "getExistingDirectory", lambda *a, **k: "")
    w.add_paths([make(tmp_path / "a.xlsx", [["Name"], [NAMES[0]]])])
    w.analyze()                                             # der Ordner wird vorher gefragt: nichts gestartet
    assert go.page() == "files" and not w.running


class Slow(Stub):
    """Braucht für jede Antwort so lange, bis der Test sie freigibt."""

    def __init__(self):
        super().__init__({"Betreuung": "full"})
        self.gate, self.asked = threading.Event(), threading.Event()

    def ask(self, *a, **k):
        self.asked.set()
        assert self.gate.wait(20)
        return super().ask(*a, **k)

    def fresh(self): ...

    def ready(self):
        return True

    def stop(self):
        self.gate.set()


def test_work_page_stays_until_done_and_can_be_cancelled(start, tmp_path, monkeypatch):
    """Früher verschwand die Anzeige nach dem Einlesen, obwohl das große Modell noch rechnete."""
    app, w, go = start
    slow = Slow()
    monkeypatch.setattr(assist, "assistant", slow)
    monkeypatch.setattr(ui, "assistant", slow)
    w.add_paths([make(tmp_path / "plan.xlsx", [["Betreuung", "Name"]] + [[n, NAMES[0]] for n in NAMES])])
    w.analyze()
    wait_for(app, slow.asked.is_set)
    for _ in range(40):
        app.processEvents()
        time.sleep(0.01)
    assert go.page() == "work" and w.running and w.work_step == ui.UNDERSTAND and "arbeitet" in w.windowTitle()
    assert w.work_bar.maximum() == 0 and "Tabelle 1 von 1" in w.work_detail.text() and "Läuft seit" in w.work_time.text()
    assert w.shield.isHidden() and w.cancel_button.isEnabled()
    shot(w, "32_arbeitet")
    assert step_names(w) == ["✓   Dateien lesen", "●   Spalten verstehen", "○   Namen und andere Angaben suchen", "○   Ersetzen, prüfen und speichern"]
    w.cancel_button.click()
    wait_for(app, lambda: go.page() == "files")
    assert "Abgebrochen" in w.files_info.text() and not list((tmp_path / "aus").iterdir()) and not w.running
    assert w.windowTitle() == ui.APP_NAME and not w.store.project.persons
    shot(w, "33_abgebrochen")
    w.analyze()                                             # danach geht es ganz normal wieder
    wait_for(app, lambda: go.page() == "result")
    assert w.result_title.text() == "Fertig: 1 Datei pseudonymisiert" and "Abgebrochen" not in w.notice


def step_names(w):
    return [w.step_box.itemAt(i).widget().text() for i in range(w.step_box.count())]


def test_no_column_step_without_tables(start, monkeypatch):
    """Word und PDF haben keine Spalten: Der Punkt wäre sofort abgehakt, ohne dass etwas geschah."""
    app, w, go = start
    seen, real = [], w._set_step
    monkeypatch.setattr(w, "_set_step", lambda step: (real(step), seen.append((step, step_names(w)))))
    go(TESTDATEN / "05_brief.docx")
    assert ui.UNDERSTAND not in [step for step, _ in seen]
    assert seen[0][1] == ["●   Dateien lesen", "○   Namen und andere Angaben suchen", "○   Ersetzen, prüfen und speichern"]
    assert "●   Namen und andere Angaben suchen" in next(names for step, names in seen if step == ui.SEARCH)
    shot(w, "35_ohne_spalten")


def test_failure_is_reported(start, tmp_path):
    app, w, go = start
    bad = tmp_path / "kaputt.xlsx"
    bad.write_bytes(b"nichts")
    go(bad)
    assert w.result_title.text() == "Nicht geklappt: Die Datei wurde nicht pseudonymisiert"
    w.show_files()
    go(make(tmp_path / "gut.xlsx", [["Name"], [NAMES[0]]]))
    assert w.result_title.text() == "Fertig: 1 von 2 Dateien pseudonymisiert"


def test_wrong_bar_is_removed_with_one_click(start, monkeypatch):
    """„Kein Name“ in der PDF-Ansicht gibt das Wort überall frei und merkt es sich."""
    app, w, go = start
    go(TESTDATEN / "08_scan.pdf")
    assert go.page() == "preview"
    texts = {t for _, t, _ in w.page_view.bars}
    code = next(t for t in sorted(texts) if w._review_rows(t))
    shot(w, "34_kein_name")
    w._no_name(code)
    for _ in range(5):
        app.processEvents()
    wait_for(app, lambda: go.page() == "preview" and not w.running)
    assert code not in {t for _, t, _ in w.page_view.bars} and len(texts) > 1
    assert not w.store.project.ignored
    w.export()
    wait_for(app, lambda: go.page() == "result")
    assert w.store.project.ignored


def test_companies_in_text_are_listed_and_can_be_changed(start, tmp_path, monkeypatch):
    """Ergebnisseite nennt ersetzte und stehen gelassene Firmen; „Ist ein Mensch“ macht daraus eine Person."""
    app, w, go = start
    monkeypatch.setattr(assist, "assistant", Stub({"Tessmark": ("firma", "Firma"), "Hilti": "marke"}))
    d = Document()
    d.add_paragraph("Er war bis 2021 bei Tessmark beschäftigt.")
    d.add_paragraph("Der Verkäufer übergibt die Bohrmaschine von Hilti und den Rasenmäher.")
    d.save(tmp_path / "vertrag.docx")
    out = go(tmp_path / "vertrag.docx")
    assert go.page() == "result"
    told = dict(w._decisions())
    assert told["Firmen in Texten"] == "Tessmark = Firma_001" and "Hilti" in " ".join(v for k, v in told.items() if k.startswith("Bleibt stehen"))
    shot(w, "35_firmen_im_text")
    copy = next(out.rglob("*.docx"))
    assert "bei Firma_001 beschäftigt" in Document(copy).paragraphs[0].text
    w.change_decisions()
    wait_for(app, lambda: go.page() == "review" and not w.running)
    w._reclassify("person", "Tessmark")
    for _ in range(5):
        app.processEvents()
    wait_for(app, lambda: go.page() == "review" and not w.running)
    assert not w.scan.firms.counts and [p.display for p in w.resolver.project.persons.values()] == ["Tessmark"]
