"""Automatischer Ablauf: ein Klick, angehalten wird nur bei Unsicherheit."""
import csv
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
    w.stack.currentChanged.connect(lambda i: visited.append(ui.PAGES[i]))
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
    person.setCurrentIndex(person.count() - 1)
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
    w.analyze()
    wait_for(app, lambda: go.page() == "review")
    assert w.review.rowCount() == 1
