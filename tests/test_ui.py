"""Klickt den ganzen Ablauf in der echten Oberfläche durch."""
import os
import time
from pathlib import Path

import openpyxl
import pytest
from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication, QFileDialog, QMessageBox

from pseudo_app import ui

from conftest import TESTDATEN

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
    w.add_paths(sorted(TESTDATEN.glob("*.xlsx")))
    assert w.file_list.count() == 3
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
    w.columns_done()
    wait_for(app, lambda: w.stack.currentIndex() == 3)
    timer.stop()
    assert len(questions) == 3 and w.review.rowCount() == 16
    shot(w, "4_pruefen")
    out = tmp_path / "aus"
    out.mkdir()
    monkeypatch.setattr(QFileDialog, "getExistingDirectory", lambda *a, **k: str(out))
    w.export()
    wait_for(app, lambda: w.stack.currentIndex() == 4)
    shot(w, "5_ergebnis")
    done = sorted(out.glob("*.xlsx"))
    assert len(done) == 3
    assert openpyxl.load_workbook(done[0]).worksheets[0]["A2"].value == "Person_001"

    # Projekt schließen, mit Passwort öffnen, zurückübersetzen
    w.show_start()

    def password():
        d = QApplication.activeModalWidget()
        d.edit.setText("geheim123")
        d.accept()

    QTimer.singleShot(50, password)
    w.open_project()
    assert len(w.store.project.persons) == 16
    w.mode_undo.setChecked(True)
    w.add_paths([done[0]])
    back = tmp_path / "zurueck"
    back.mkdir()
    monkeypatch.setattr(QFileDialog, "getExistingDirectory", lambda *a, **k: str(back))
    w.analyze()
    wait_for(app, lambda: w.stack.currentIndex() == 4)
    assert openpyxl.load_workbook(next(back.iterdir())).worksheets[0]["A2"].value == "Max Müller"


def test_cloud_folder_warning(window, monkeypatch):
    from pseudo_app.engine import is_cloud_path
    assert is_cloud_path(Path("C:/Users/x/OneDrive/Dokumente"))
    assert not is_cloud_path(Path("C:/Users/x/Documents"))
