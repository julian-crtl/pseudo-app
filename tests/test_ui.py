"""Klickt den ganzen Ablauf in der echten Oberfläche durch."""
import os
import time
from pathlib import Path

import openpyxl
import pytest
from PySide6.QtCore import QPoint, QTimer
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QFileDialog, QMessageBox

from pseudo_app import ui

from conftest import TESTDATEN

FILES = ["01_kunden_einfach.xlsx", "02_mitarbeiter_schreibweisen_Max_Müller.xlsx",
         "03_teilnehmer_international.xlsx", "05_brief.docx", "06_protokoll.docx", "08_scan.pdf"]
SHOTS = os.environ.get("PSEUDO_SHOTS")


def shot(widget, name):
    if SHOTS:
        widget.grab().save(str(Path(SHOTS) / f"{name}.png"))


def wait_for(app, condition, seconds=20):
    end = time.time() + seconds
    while not condition():
        assert time.time() < end, "Zeitüberschreitung"
        app.processEvents()
        time.sleep(0.01)


@pytest.fixture
def window(monkeypatch):
    app = ui.make_app()
    for kind in ("information", "warning", "critical"):
        monkeypatch.setattr(QMessageBox, kind, lambda *a, **k: pytest.fail(f"Meldung: {a[1:]}"))
    w = ui.MainWindow()
    w.show()
    yield app, w
    w.close()


def states(w):
    return [w.file_table.item(r, 2).text() for r in range(w.file_table.rowCount())]


def test_whole_flow(window, tmp_path, monkeypatch):
    app, w = window
    questions = []

    def fill_project():
        d = QApplication.activeModalWidget()
        d.name.setText("Geschäft1")
        d.pw1.setText("geheim123")
        d.pw2.setText("geheim12")
        d.check()
        assert not d.error.isHidden()
        d.pw2.setText("geheim123")
        shot(d, "0_neu")
        d.check()

    QTimer.singleShot(50, fill_project)
    w.new_project()
    assert w.stack.currentIndex() == 1
    w.add_paths(sorted(TESTDATEN / n for n in FILES))
    assert w.file_table.rowCount() == 6 and states(w) == ["Noch offen"] * 6
    assert w.next_button.text() == "6 Dateien pseudonymisieren"
    shot(w, "1_dateien")
    w.analyze()
    wait_for(app, lambda: w.stack.currentIndex() == 2)
    shot(w, "2_spalten")

    def answer():
        d = QApplication.activeModalWidget()
        if isinstance(d, ui.QuestionDialog):
            assert not d.ok.isEnabled()
            d.group.buttons()[0].click()
            shot(d, f"3_frage{len(questions)}")
            questions.append(d)
            d.ok.click()

    timer = QTimer(interval=50)
    timer.timeout.connect(answer)
    timer.start()
    w.search_names()
    wait_for(app, lambda: w.stack.currentIndex() == 3)
    assert [w.suggest.item(r, 1).text() for r in range(w.suggest.rowCount())] == ["Klein", "Koch"]
    w.extra_name.setText("Homburg")
    w.add_extra()
    wait_for(app, lambda: "Homburg" in w.sure_list.text())
    w.suggest.item(1, 0).setCheckState(ui.Qt.CheckState.Unchecked)
    shot(w, "3_vorschlaege")
    w.suggestions_done()
    wait_for(app, lambda: w.stack.currentIndex() == 4)
    timer.stop()
    assert len(questions) >= 3 and w.review.rowCount() == 21
    assert "koch" in w.resolver.project.ignored
    shot(w, "4_pruefen")
    out = tmp_path / "aus"
    out.mkdir()
    monkeypatch.setattr(QFileDialog, "getExistingDirectory", lambda *a, **k: str(out))
    w.review_done()                                      # PDF dabei: erst die Vorschau
    assert w.stack.currentIndex() == 5
    view = w.page_view
    assert len(view.bars) == 5
    for a, b in (((90, 400), (360, 500)), ((400, 600), (450, 640))):
        QTest.mousePress(view, ui.Qt.MouseButton.LeftButton, pos=QPoint(*a))
        QTest.mouseMove(view, QPoint(*b))
        QTest.mouseRelease(view, ui.Qt.MouseButton.LeftButton, pos=QPoint(*b))
    QTest.mouseClick(view, ui.Qt.MouseButton.LeftButton, pos=QPoint(420, 620))
    assert len(view.manual) == 1                         # zweiter Balken wieder entfernt
    shot(w, "4_vorschau")
    w._turn(1)
    assert not w.page_next.isEnabled() and not view.manual
    w._turn(-1)
    assert len(view.manual) == 1
    w.export()
    wait_for(app, lambda: w.stack.currentIndex() == 6)
    shot(w, "5_ergebnis")
    done = sorted(out.iterdir())
    assert len(done) == 6
    assert openpyxl.load_workbook(done[0]).worksheets[0]["A2"].value == "Person_001"

    # Projekt schließen, mit Passwort öffnen, zurückübersetzen
    w.show_files()
    assert states(w) == ["Pseudonymisiert"] * 6 and not w.next_button.isEnabled()
    shot(w, "6_dateiliste")
    w.add_paths([out])                                  # eigene Kopien kommen nicht in die Liste
    assert w.file_table.rowCount() == 6
    w.show_start()

    def password():
        d = QApplication.activeModalWidget()
        d.edit.setText("geheim123")
        d.accept()

    QTimer.singleShot(50, password)
    w.open_project()
    assert len(w.store.project.persons) == 21
    w.show_files()
    assert states(w) == ["Pseudonymisiert"] * 6         # Stand ist gespeichert

    def choose():
        d = QApplication.activeModalWidget()
        d.add([done[0]])
        d.accept()

    QTimer.singleShot(50, choose)
    back = tmp_path / "zurueck"
    back.mkdir()
    monkeypatch.setattr(QFileDialog, "getExistingDirectory", lambda *a, **k: str(back))
    w.restore_files()
    wait_for(app, lambda: w.stack.currentIndex() == 6)
    assert openpyxl.load_workbook(next(back.iterdir())).worksheets[0]["A2"].value == "Max Müller"


def test_cloud_folder_warning(window, monkeypatch):
    from pseudo_app.engine import is_cloud_path
    assert is_cloud_path(Path("C:/Users/x/OneDrive/Dokumente"))
    assert not is_cloud_path(Path("C:/Users/x/Documents"))
