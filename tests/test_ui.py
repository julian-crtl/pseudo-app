"""Klickt den ganzen Ablauf in der echten Oberfläche durch."""
import os
import struct
import time
from pathlib import Path

import openpyxl
import pytest
from PySide6.QtCore import QPoint, Qt, QTimer
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QFileDialog, QLabel, QMessageBox

from pseudo_app import history, ui
from pseudo_app.project import Person

from conftest import TESTDATEN

FILES = ["01_kunden_einfach.xlsx", "02_mitarbeiter_schreibweisen_Max_Müller.xlsx",
         "03_teilnehmer_international.xlsx", "05_brief.docx", "06_protokoll.docx", "08_scan.pdf"]
SHOTS = os.environ.get("PSEUDO_SHOTS")


def shot(widget, name):
    QApplication.processEvents()                # Anordnung erst fertig berechnen lassen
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
    w.resize(1240, 800)
    w.show()
    yield app, w
    w.close()


def make_open_file(folder):
    path = folder / "Offene_Liste.csv"
    path.write_text("Name;Ort\nTim Beispiel;Ulm\n", encoding="utf-8")
    return path


def states(w):
    return [w.file_table.item(r, 2).text() for r in range(w.file_table.rowCount())]


def test_whole_flow(window, tmp_path, monkeypatch):
    app, w = window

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
    assert ui.PAGES[w.stack.currentIndex()] == "files"
    w.add_paths(sorted(TESTDATEN / n for n in FILES))
    assert w.file_table.rowCount() == 6 and states(w) == ["Noch offen"] * 6
    assert w.next_button.text() == "6 Dateien pseudonymisieren"
    shot(w, "1_dateien")
    w.analyze(auto=False)
    wait_for(app, lambda: ui.PAGES[w.stack.currentIndex()] == "columns")
    shot(w, "2_spalten")

    w.search_names()
    wait_for(app, lambda: ui.PAGES[w.stack.currentIndex()] == "questions")
    total = len(w.questions)
    assert total >= 1 and not w.question_next.isEnabled()
    shot(w, "3_fragen")
    w.answer_boxes[0].setCurrentIndex(1)
    w._back_from_questions()                                # Antwort bleibt beim Zurückgehen erhalten
    assert ui.PAGES[w.stack.currentIndex()] == "columns"
    w.search_names()
    wait_for(app, lambda: ui.PAGES[w.stack.currentIndex()] == "questions")
    assert w.answer_boxes[0].currentIndex() == 1
    while ui.PAGES[w.stack.currentIndex()] == "questions":
        for box in w.answer_boxes:
            box.setCurrentIndex(1)
        assert w.question_next.isEnabled()
        w.questions_done()
    assert ui.PAGES[w.stack.currentIndex()] == "review"
    assert not w.scan.suggestions                           # beide Sprachmodelle sind sich einig: nichts Unsicheres
    w.extra_name.setText("Homburg")                         # fehlender Name: gegebene Antworten bleiben gültig
    w.add_extra()
    wait_for(app, lambda: ui.PAGES[w.stack.currentIndex()] == "review" and any(
        w.review.item(r, 1).text() == "Homburg" for r in range(w.review.rowCount())))
    shot(w, "4_pruefen")
    out = tmp_path / "aus"
    out.mkdir()
    monkeypatch.setattr(QFileDialog, "getExistingDirectory", lambda *a, **k: str(out))
    w.review_done()                                      # PDF dabei: erst die Vorschau
    assert ui.PAGES[w.stack.currentIndex()] == "preview"
    view = w.page_view
    assert len(view.bars) == 5
    z = view.scale

    def drag(a, b):
        a, b = QPoint(round(a[0] * z), round(a[1] * z)), QPoint(round(b[0] * z), round(b[1] * z))
        QTest.mousePress(view, ui.Qt.MouseButton.LeftButton, pos=a)
        QTest.mouseMove(view, b)
        QTest.mouseRelease(view, ui.Qt.MouseButton.LeftButton, pos=b)

    near = lambda rect, want: rect == pytest.approx(want, abs=1.5)
    drag((60, 270), (230, 330))
    drag((300, 600), (350, 640))
    assert len(view.manual) == 2 and view.selected == 1
    assert w.bar_list.count() == 4 + 2                   # vier Namen, zwei eigene Balken
    w._set_tool(False)
    drag((320, 620), (340, 650))                         # verschieben
    assert near(view.manual[1], (320, 630, 370, 670))
    drag((370, 670), (390, 700))                         # an der Ecke größer ziehen
    assert near(view.manual[1], (320, 630, 390, 700))
    w.undo_tool.click()
    assert near(view.manual[1], (320, 630, 370, 670))
    QTest.mouseClick(view, ui.Qt.MouseButton.LeftButton, pos=QPoint(round(340 * z), round(650 * z)))
    QTest.keyClick(view, ui.Qt.Key.Key_Delete)
    assert len(view.manual) == 1
    w.page_view.undo()
    assert len(view.manual) == 2
    w.page_view.remove(1)
    w._zoom(1.25)
    assert view.width() == pytest.approx(595 * z * 1.25, abs=6) and near(view.manual[0], (60, 270, 230, 330))
    w._zoom(0.8)
    w._set_tool(True)
    view.select(0)
    shot(w, "4_vorschau")
    assert w.preview_name.width() >= w.preview_name.sizeHint().width() > 60
    w._turn(1)
    assert not w.page_next.isEnabled() and not view.manual
    w._turn(-1)
    assert len(view.manual) == 1
    w.export()
    wait_for(app, lambda: ui.PAGES[w.stack.currentIndex()] == "result")
    shot(w, "5_ergebnis")
    done = sorted(out.iterdir())
    assert len(done) == 6
    assert openpyxl.load_workbook(done[0]).worksheets[0]["A2"].value == "Person_001"

    # Projekt schließen, mit Passwort öffnen, zurückübersetzen
    w.show_files()
    assert states(w) == ["Pseudonymisiert"] * 6 and not w.next_button.isEnabled()
    assert w.detail_name.text() == FILES[0] and w.detail_people.count() == 7
    w.file_table.selectRow(5)
    assert w.edit_button.text() == "Balken bearbeiten" and w.copy_button.isEnabled()
    w.add_paths([make_open_file(tmp_path)])
    w.file_table.clearSelection()
    w.file_table.selectRow(5)
    app.processEvents()
    shot(w, "6_dateiliste")
    w.file_table.clearSelection()
    w.file_table.selectRow(6)
    w.remove_files()
    w.add_paths([out])                                  # eigene Kopien kommen nicht in die Liste
    assert w.file_table.rowCount() == 6
    w.show_start()
    shot(w, "7_start")
    shown = [b.text() for b in w.project_box.findChildren(ui.QPushButton) if b.isVisible()]
    assert shown == ["Geschäft1", "Neues Projekt"]       # keine alten Knöpfe übrig

    def password():
        d = QApplication.activeModalWidget()
        first = d.error.isHidden()
        d.edit.setText("falsch" if first else "geheim123")
        if not first:
            shot(d, "8_passwort")
        QTimer.singleShot(50 if first else 0, password if first else lambda: None)
        d.accept()

    QTimer.singleShot(50, password)
    w.project_buttons["Geschäft1"].click()
    assert len(w.store.project.persons) == 22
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
    wait_for(app, lambda: ui.PAGES[w.stack.currentIndex()] == "result")
    assert openpyxl.load_workbook(next(back.iterdir())).worksheets[0]["A2"].value == "Max Müller"


def test_cloud_folder_warning(window, monkeypatch):
    from pseudo_app.engine import is_cloud_path
    assert is_cloud_path(Path("C:/Users/x/OneDrive/Dokumente"))
    assert not is_cloud_path(Path("C:/Users/x/Documents"))


def test_fits_small_laptop(window):
    """1366 x 768 bei 125 % Skalierung lässt etwa 1090 x 570 Punkte übrig."""
    app, w = window
    from pseudo_app.project import ProjectStore
    w.store = ProjectStore.create("Klein", "geheim123")
    w.show_files()
    w.add_paths([TESTDATEN / n for n in FILES])
    w.resize(1000, 560)
    app.processEvents()
    assert (w.width(), w.height()) == (1000, 560)
    shot(w, "9_klein")
    assert w.details.mapTo(w, w.details.rect().bottomRight()).x() < 1000
    for item in (w.next_button, w.edit_button, w.remove_button, w.project_actions[1]):
        assert item.isVisible() and item.width() >= item.sizeHint().width() - 2, item.text()
    assert w.file_table.columnWidth(1) > 200
    assert not w.drop.isVisible() and w.file_table.viewport().height() >= 3 * 52      # mindestens drei Dateien
    w.files = [ui.engine.load(TESTDATEN / FILES[1], Path(FILES[1]), w.store.project)]
    w.show_columns()
    app.processEvents()
    assert w.tree.columnWidth(1) > 200 and w.tree.columnWidth(2) == 208


def test_source_and_target_folder(window, tmp_path, monkeypatch):
    app, w = window
    from pseudo_app.project import ProjectStore
    from test_files import make
    source, target = tmp_path / "Eingang", tmp_path / "Ausgang"
    source.mkdir()
    target.mkdir()
    make(source / "a.xlsx", [["Name"], ["Max Müller"]])
    w.store = ProjectStore.create("Ordner", "geheim123")
    w.show_files()                                          # erste Suche läuft hier noch
    idle = lambda: wait_for(app, lambda: not w.scanning)
    choose = lambda p: monkeypatch.setattr(QFileDialog, "getExistingDirectory", lambda *a, **k: str(p))
    choose(source)
    w.choose_source()
    wait_for(app, lambda: w.file_table.rowCount() == 1)
    warned = []
    monkeypatch.setattr(QMessageBox, "warning", lambda *a, **k: warned.append(a[2]))
    w.choose_target()                                       # derselbe Ordner: abgelehnt
    assert len(warned) == 1 and not w.store.project.target_dir
    choose(target)
    w.choose_target()
    idle()
    monkeypatch.setattr(QFileDialog, "getExistingDirectory", lambda *a, **k: pytest.fail("fragt nach Ordner"))

    # Neue Datei erscheint beim Zurückkehren von selbst, eigene Häkchen bleiben
    w.file_table.item(0, 0).setCheckState(ui.Qt.CheckState.Unchecked)
    make(source / "b.xlsx", [["Name"], ["Eva Lang"]])
    w.refresh_files()
    wait_for(app, lambda: w.file_table.rowCount() == 2)
    assert w.next_button.text() == "1 Datei pseudonymisieren"
    shot(w, "10_ordner")
    for item in (w.source_button, w.target_button):
        assert item.height() >= 56 and item._path.height() >= item._path.sizeHint().height()
    for r in range(2):
        w.file_table.item(r, 0).setCheckState(ui.Qt.CheckState.Checked)
    idle()
    w.analyze(auto=False)
    wait_for(app, lambda: ui.PAGES[w.stack.currentIndex()] == "columns")
    w.search_names()
    wait_for(app, lambda: ui.PAGES[w.stack.currentIndex()] == "review")
    assert w.review_next.text() == "Kopien speichern"
    w.review_done()
    wait_for(app, lambda: ui.PAGES[w.stack.currentIndex()] == "result")
    assert sorted(p.name for p in target.iterdir()) == ["a.xlsx", "b.xlsx"]
    w.show_files()
    idle()
    assert states(w) == ["Pseudonymisiert"] * 2

    # Entfernte Datei kommt nicht zurück; fehlender Ordner wird angezeigt
    w.file_table.clearSelection()
    w.file_table.selectRow(0)
    w.remove_files()
    w.refresh_files()
    idle()
    app.processEvents()
    assert w.file_table.rowCount() == 1
    source.rename(tmp_path / "umbenannt")
    w.refresh_files()
    wait_for(app, lambda: w.source_button.problem)
    assert states(w) == ["Original nicht gefunden"]


def test_medical_terms_are_shown(window):
    app, w = window
    from pseudo_app.project import ProjectStore
    name = "09_arztbrief.docx"
    w.store = ProjectStore.create("Praxis", "geheim123")
    w.show_files()
    w.files = [ui.engine.load(TESTDATEN / name, Path(name), w.store.project)]
    w._searched(ui.engine.Scan(w.files, w.store.project))
    wait_for(app, lambda: ui.PAGES[w.stack.currentIndex()] == "review")
    shot(w, "11_arztbrief")
    assert w.term_button.isVisible() and "Clexane" in w.scan.terms

    def terms():
        d = QApplication.activeModalWidget()
        shot(d, "11_fachbegriffe")
        d.accept()

    QTimer.singleShot(50, terms)
    w.show_terms()
    w.resize(1000, 560)
    app.processEvents()
    assert w.extra_name.isVisible() and w.extra_name.mapTo(w, w.extra_name.rect().bottomLeft()).y() < 560


def test_address_option(window, tmp_path, monkeypatch):
    app, w = window
    from pseudo_app import address
    from pseudo_app.project import ProjectStore
    w.store = ProjectStore.create("Adressen", "geheim123")
    w.show_files()
    w.add_paths([TESTDATEN / "07_rechnung.pdf"])

    def choose():
        d = QApplication.activeModalWidget()
        d.address_box.setCurrentIndex(d.address_box.findData(address.CODE))
        d.detail_boxes["birth"].setCurrentIndex(d.detail_boxes["birth"].findData("year"))
        shot(d, "16_jahr")
        assert len(d.detail_boxes) == 4 and d.detail_boxes["phone"].findData("year") == -1       # gibt es nur beim Geburtsdatum
        d.detail_boxes["birth"].setCurrentIndex(d.detail_boxes["birth"].findData(address.BLACK))
        assert d.sizeHint().height() < 540          # passt auf kleine Laptops
        d.meta_box.setChecked(True)
        shot(d, "12_optionen")
        d.accept()

    QTimer.singleShot(50, choose)
    w.edit_options()
    assert w.store.project.strip_metadata and "Metadaten entfernen" in w.option_button.toolTip()
    assert w.store.project.address_mode == address.CODE and w.profile_button.text() == "Kein Profil"
    w.analyze(auto=False)
    wait_for(app, lambda: ui.PAGES[w.stack.currentIndex()] == "review")
    last = w.review.rowCount() - 1 - 3                      # danach drei Geburtsdaten
    assert w.review.item(last + 1, 3).text() == "geschwärzt" and "3 weitere Angaben" in w.review_info.text()
    assert w.review.item(last, 1).text() == "Schäferstraße 12, 61348 Bad Homburg"
    assert w.review.item(last, 3).text() == "Straße_001, Ort_001"
    shot(w, "13_adressen")
    w.review_done()
    labels = {t for _, t, _ in w.page_view.bars}
    assert {"Straße_001", "Ort_001"} <= labels
    shot(w, "14_adressen_pdf")
    w._go("review")
    w.review.item(last, 0).setCheckState(ui.Qt.CheckState.Unchecked)
    w.review_done()
    assert sum(t == address.BAR for _, t, _ in w.page_view.bars) == 3
    assert not {"Straße_001", "Ort_001"} & {t for _, t, _ in w.page_view.bars}


def test_choose_all_or_none(window, tmp_path):
    app, w = window
    from pseudo_app.project import ProjectStore
    from test_files import make
    w.store = ProjectStore.create("Auswahl", "geheim123")
    w.show_files()
    assert not w.choice_row.isVisible()                     # leere Liste: nichts auszuwählen
    files = [make(tmp_path / f"{n}.xlsx", [["Name"], ["Max Müller"]]) for n in "abc"]
    w.add_paths(files)
    assert w.next_button.text() == "3 Dateien pseudonymisieren" and not w.all_button.isEnabled()
    wait_for(app, lambda: not w.scanning)
    for _ in range(3):
        app.processEvents()
    for b in w.project_buttons.values():
        assert b.isVisible() and b.height() > 20 and b.width() > 100
    w.none_button.click()
    assert not w._chosen() and not w.next_button.isEnabled() and not w.none_button.isEnabled()
    w.file_table.item(1, 0).setCheckState(ui.Qt.CheckState.Checked)
    assert w.all_button.isEnabled() and w.none_button.isEnabled()
    shot(w, "15_auswahl")
    files[2].unlink()                                       # fehlendes Original wird nicht mitgewählt
    w._update_files()
    w.all_button.click()
    assert len(w._chosen()) == 2 and w.next_button.text() == "2 Dateien pseudonymisieren"


def test_drop_anywhere(window, tmp_path):
    app, w = window
    from PySide6.QtCore import QMimeData, QPointF, QUrl
    from PySide6.QtGui import QDragEnterEvent, QDropEvent
    from pseudo_app.project import ProjectStore
    from test_files import make
    data = QMimeData()
    data.setUrls([QUrl.fromLocalFile(str(make(tmp_path / "a.xlsx", [["Name"], ["Max Müller"]])))])
    copy, left, none = ui.Qt.DropAction.CopyAction, ui.Qt.MouseButton.LeftButton, ui.Qt.KeyboardModifier.NoModifier
    enter = lambda: QDragEnterEvent(QPoint(400, 300), copy, data, left, none)
    event = enter()
    event.ignore()
    w.dragEnterEvent(event)
    assert not event.isAccepted()                           # ohne Projekt: nichts annehmen
    w.store = ProjectStore.create("Ablage", "geheim123")
    w.show_files()
    event = enter()
    w.dragEnterEvent(event)
    assert event.isAccepted()
    w.dropEvent(QDropEvent(QPointF(400, 300), copy, data, left, none))
    assert w.file_table.rowCount() == 1


def test_profiles(window, tmp_path, monkeypatch):
    app, w = window
    from pseudo_app import address, profiles, widgets
    from pseudo_app.project import ProjectStore
    w.store = ProjectStore.create("Eins", "geheim123")
    w.show_files()
    assert w.profile_button.text() == "Kein Profil"
    assert [a.text() for a in w._build_profile_menu().actions() if a.text()] == ["Vorlagen", "Immobilien", "Arztpraxis", "Finanzen", "Profile verwalten …"]

    # Aus den Optionen heraus speichern
    def name_it():
        d = QApplication.activeModalWidget()
        d.edit.setText("Arztbrief")
        d.accept()

    def options():
        d = QApplication.activeModalWidget()
        d.address_box.setCurrentIndex(d.address_box.findData(address.CODE))
        d.meta_box.setChecked(True)
        QTimer.singleShot(50, name_it)
        d.save_as_profile()
        shot(d, "17_optionen_profil")
        assert d.sizeHint().height() < 540
        d.accept()

    QTimer.singleShot(50, options)
    w.edit_options()
    letter = profiles.by_name("Arztbrief")
    assert w.store.project.profile == letter.id and w.profile_button.text() == "Profil: Arztbrief"

    # In einem zweiten Projekt anwenden, danach abweichen
    w.store = ProjectStore.create("Zwei", "geheim123")
    w.show_files()
    action = w._build_profile_menu().actions()[0]
    assert action.text() == "Arztbrief" and not action.isChecked()
    w.apply_profile(letter)
    assert w.store.project.address_mode == address.CODE and w.store.project.strip_metadata
    assert w._build_profile_menu().actions()[0].isChecked()
    w.store.project.strip_metadata = False
    w._show_options()
    assert "angepasst" in w.profile_button.toolTip()
    assert ProjectStore.open(w.store.path, "geheim123").project.profile == letter.id

    # Verwalten: neu, exportieren, ändern, importieren, löschen
    d = widgets.ProfilesDialog(w)
    d.show()

    def new():
        o = QApplication.activeModalWidget()
        o._save_profile()
        assert not o.error.isHidden()                       # ohne Namen geht es nicht
        o.name_edit.setText("Weitergabe streng")
        o.address_box.setCurrentIndex(o.address_box.findData(address.BLACK))
        shot(o, "18_profil_neu")
        assert o.sizeHint().height() < 540
        o._save_profile()

    QTimer.singleShot(50, new)
    d.new()
    assert d.list.count() == 2 and d.current().name == "Weitergabe streng"
    shot(d, "19_profile")
    file = tmp_path / "streng"
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *a, **k: (str(file), ""))
    d.export()
    file = file.with_suffix(".pseudoprofil")
    strict = d.current()
    profiles.save(strict.name, profiles.Settings(), strict.id)
    monkeypatch.setattr(QFileDialog, "getOpenFileName", lambda *a, **k: (str(file), ""))
    monkeypatch.setattr(widgets, "ask", lambda *a: False)
    d.load_file()                                           # beide behalten
    assert sorted(p.name for p in profiles.load()) == ["Arztbrief", "Weitergabe streng", "Weitergabe streng (2)"]
    monkeypatch.setattr(widgets, "ask", lambda *a: True)
    d.load_file()                                           # ersetzen
    assert profiles.get(strict.id).settings.address_mode == address.BLACK and len(profiles.load()) == 3
    d.delete()
    assert len(profiles.load()) == 2
    d.close()

    # Neues Projekt: nur Name und Passwort, das Profil danach
    def create():
        n = QApplication.activeModalWidget()
        n.name.setText("Drei")
        n.pw1.setText("geheim123")
        n.pw2.setText("geheim123")
        assert not hasattr(n, "style_box") and not n.findChildren(widgets.QComboBox)
        shot(n, "20_neues_projekt")
        n.check()

    QTimer.singleShot(50, create)
    w.new_project()
    assert not w.store.project.profile and w.store.project.address_mode == address.KEEP
    w.apply_profile(profiles.get(letter.id))
    assert w.store.project.strip_metadata and w.profile_button.text() == "Profil: Arztbrief"
    shot(w, "21_mit_profil")


def test_many_questions_at_once(window, tmp_path):
    """Große Tabelle mit Abkürzungen: gleichartige Fragen mit einem Klick beantworten."""
    app, w = window
    from pseudo_app.project import ProjectStore
    from test_files import make
    last = ["Aichinger", "Brandstetter", "Cordes", "Dorfner", "Eberle", "Forstner", "Gruber", "Huber", "Ilgner", "Jost"]
    rows = [["Name"]] + [[f"Max {n}"] for n in last] + [["Moritz Jost"], ["Anna Kraus"], ["Anna Krause"]] + [[f"M. {n}"] for n in last]
    path = make(tmp_path / "a.xlsx", rows)
    w.store = ProjectStore.create("Viele", "geheim123")
    w.show_files()
    w.files = [ui.engine.load(path, Path("a.xlsx"), w.store.project)]
    w.show_columns()
    w.search_names()
    wait_for(app, lambda: ui.PAGES[w.stack.currentIndex()] == "questions")
    assert len(w.questions) == 11
    w.kind_box.setCurrentIndex(w.kind_box.findData("Der Vorname ist abgekürzt"))
    w.same_button.click()
    assert "2 von 11 offen, davon 1 nicht eindeutig" in w.question_left.text()     # Jost und Kraus/Krause
    shot(w, "22_viele_fragen")
    w.kind_box.setCurrentIndex(0)
    for q, box in zip(w.questions, w.answer_boxes):
        if box.currentIndex() == 0:
            box.setCurrentIndex(box.findText("Das ist Max Jost") if "Jost" in q.raw else box.findText(ui.NEW_PERSON))
    w.questions_done()
    assert ui.PAGES[w.stack.currentIndex()] == "review" and w.review.rowCount() == 13


def test_bank_export_in_the_interface(window, tmp_path):
    app, w = window
    from pseudo_app.companies import Rule
    from pseudo_app.project import ProjectStore
    from test_companies import HEAD, ROWS
    path = tmp_path / "umsaetze.csv"
    path.write_text("\r\n".join(";".join(f'"{x}"' for x in r) for r in [HEAD] + ROWS), "cp1252", newline="")
    w.store = ProjectStore.create("Bank", "geheim123")
    w.show_files()

    def rules():
        d = QApplication.activeModalWidget()
        d.add(Rule("group", "Lindqvist", "Beratung"))
        d.add(Rule("remove", "Aktenzeichen"))
        d.add(Rule("group", "ohne Gruppe"))                 # unvollständig: wird nicht übernommen
        shot(d, "23_regeln")
        d.accept()

    def options():
        d = QApplication.activeModalWidget()
        QTimer.singleShot(50, rules)
        d.edit_rules()
        shot(d, "24_optionen_firmen")
        assert "(2)" in d.rules_button.text() and d.sizeHint().height() <= 540
        d.accept()

    QTimer.singleShot(50, options)
    w.edit_options()
    assert w.store.project.rules == [Rule("group", "Lindqvist", "Beratung"), Rule("remove", "Aktenzeichen")]
    w.files = [ui.engine.load(path, Path(path.name), w.store.project)]
    w.show_columns()
    table = w.files[0].tables[0]
    kinds = lambda: {c.header: c.kind for c in table.columns}
    assert kinds()["VWZ1"] == ui.TEXT and kinds()["Kommentar"] == ui.REMOVE
    app.processEvents()
    assert w.bank_warning.isVisible()                        # IBANs würden stehen bleiben
    shot(w, "25_bank_spalten")
    w._protect_accounts()
    assert not w.bank_warning.isVisible() and w.store.project.detail_modes["account"] == "code"
    first = next(c for c in table.columns if c.header == "VWZ1")
    box = w.kind_boxes[id(first)]
    box.setCurrentIndex(box.findData(ui.REMOVE))             # ein Teil umgestellt: alle Teile folgen
    assert kinds()["VWZ2"] == kinds()["Kommentar"] == ui.REMOVE
    box.setCurrentIndex(box.findData(ui.TEXT))
    w.search_names()
    wait_for(app, lambda: ui.PAGES[w.stack.currentIndex()] in ("questions", "review"))
    assert ui.PAGES[w.stack.currentIndex()] == "review"
    codes = [w.review.item(r, 3).text() for r in range(w.review.rowCount())]
    assert "Stromanbieter_001" in codes and "Beratung_001" in codes
    r = codes.index("Stromanbieter_001")
    shot(w, "26_firmen")
    group = w.review.cellWidget(r, 2).layout().itemAt(0).widget()
    group.setCurrentText("Energie")
    group.lineEdit().editingFinished.emit()
    assert w.review.item(r, 3).text() == "Energie_001"
    assert any(x.group == "Energie" for x in w.resolver.project.rules)


def test_unsure_names_and_corrections(window, tmp_path, monkeypatch):
    """Unsicheres wird im Zweifel ersetzt, lässt sich abwählen; Mensch und Firma lassen sich tauschen."""
    app, w = window
    from docx import Document
    from pseudo_app.detect import Suggestion
    from pseudo_app.project import ProjectStore
    from test_companies import HEAD, booking
    path = tmp_path / "umsaetze.csv"
    rows = [booking("Annegret Kessler", "1,00", "Miete"), booking("Osterloh Consulting GmbH", "2,00", "Kauf"), booking("Tim Osterloh", "3,00", "Miete")]
    path.write_text("\r\n".join(";".join(f'"{x}"' for x in r) for r in [HEAD] + rows), "cp1252", newline="")
    letter = tmp_path / "brief.docx"
    d = Document()
    d.add_paragraph("Frau Tietjen kam mit Zwackelmann zur Kontrolle.")
    d.save(letter)
    w.store = ProjectStore.create("Bank", "geheim123")
    w.show_files()
    w.paths = [(p, Path(p.name)) for p in (path, letter)]
    w.files = [ui.engine.load(p, Path(p.name), w.store.project) for p in (path, letter)]
    scan = ui.engine.Scan(w.files, w.store.project)
    hit = next(h for _, h in scan.hits if h.raw == "Zwackelmann")
    hit.sure = False                                        # unabhängig davon, wie sicher sich das Modell gerade ist
    scan.suggestions = [Suggestion("Zwackelmann", 1, ["kam mit »Zwackelmann« zur"])]
    monkeypatch.setattr(scan, "scan_documents", lambda: None)
    w._searched(scan)
    review = lambda: ui.PAGES[w.stack.currentIndex()] == "review"
    wait_for(app, review)
    codes = lambda: {w.review.item(r, 1).text(): w.review.item(r, 3).text() for r in range(w.review.rowCount())}
    shot(w, "27_unsicher")
    assert w.review.item(0, 1).text() == "Zwackelmann" and codes()["Zwackelmann"].startswith("Person_")
    assert codes()["Osterloh Consulting GmbH"] == "Firma_001"
    w.review.item(0, 0).setCheckState(ui.Qt.CheckState.Unchecked)
    assert codes()["Zwackelmann"] == "bleibt stehen"

    def combo(name):
        r = list(codes()).index(name)
        return w.review.cellWidget(r, 2).layout().itemAt(0).widget()
    person = next(n for n in codes() if "Kessler" in n)
    box = combo(person)                                     # Mensch -> Firma
    box.setCurrentText("Handwerker")
    box.activated.emit(box.currentIndex())
    wait_for(app, lambda: review() and "Handwerker_001" in codes().values())
    box = combo("Osterloh Consulting GmbH")                 # Firma -> Mensch
    box.setCurrentText(ui.IS_PERSON)
    box.activated.emit(box.currentIndex())
    wait_for(app, lambda: review() and "Firma_001" not in codes().values())
    assert {(r.action, r.text) for r in w.store.project.rules} == {("group", "Annegret Kessler"), ("person", "Osterloh Consulting GmbH")}
    out = tmp_path / "aus"
    out.mkdir()
    monkeypatch.setattr(QFileDialog, "getExistingDirectory", lambda *a, **k: str(out))
    w.review_done()
    wait_for(app, lambda: ui.PAGES[w.stack.currentIndex()] == "result")
    text = (out / "umsaetze.csv").read_text("cp1252")
    assert "Handwerker_001" in text and "Osterloh" not in text and "Kessler" not in text


def test_company_column_in_the_interface(window, tmp_path):
    """Spalte auf „Firma“ stellen; ein einzelner Eintrag lässt sich zum Menschen machen und zurück."""
    app, w = window
    from pseudo_app.project import ProjectStore
    path = tmp_path / "liste.csv"
    path.write_text("Firma;Ort\nLindqvist;Ulm\nPeter Osterloh;Ulm\n", encoding="utf-8")
    w.store = ProjectStore.create("Büro", "geheim123")
    w.show_files()
    w.files = [ui.engine.load(path, Path(path.name), w.store.project)]
    w.show_columns()
    box = w.kind_boxes[id(w.files[0].tables[0].columns[0])]
    assert box.currentText() == "Kein Name"
    box.setCurrentIndex(box.findText("Firma"))
    assert w.column_warning.isHidden()
    shot(w, "28_firmenspalte")
    w.search_names()
    review = lambda: ui.PAGES[w.stack.currentIndex()] == "review"
    codes = lambda: {w.review.item(r, 1).text(): w.review.item(r, 3).text() for r in range(w.review.rowCount())}

    def choose(name, text):
        box = w.review.cellWidget(list(codes()).index(name), 2).layout().itemAt(0).widget()
        box.setCurrentText(text)
        box.activated.emit(box.currentIndex())

    wait_for(app, review)
    shot(w, "29_firmenspalte_pruefen")
    assert codes() == {"Lindqvist": "Firma_001", "Peter Osterloh": "Firma_002"}
    choose("Peter Osterloh", ui.IS_PERSON)
    wait_for(app, lambda: review() and codes().get("Peter Osterloh") == "Person_001")
    choose("Peter Osterloh", "Handwerker")
    wait_for(app, lambda: review() and codes().get("Peter Osterloh") == "Handwerker_001")


def test_own_fields(window, tmp_path):
    """Eigene Angabe anlegen, Datei verarbeiten, auf der Ergebnisseite sehen, was gefunden wurde."""
    app, w = window
    from pseudo_app import address
    from pseudo_app.custom import Field
    from pseudo_app.project import ProjectStore
    path = tmp_path / "kunden.csv"
    path.write_text("Name;Kunden-Nr.;Notiz\nMax Aichinger;K-44812;ruhig\nEva Lang;K-44813;eilig\n", "utf-8")
    w.store = ProjectStore.create("Eigene", "geheim123")
    seen = {}

    def fields():
        d = QApplication.activeModalWidget()
        name, _, _ = (d.table.cellWidget(0, c).layout().itemAt(0).widget() for c in range(3))
        name.setText("Kundennummer")
        d.add(Field("kundennummer"))
        d._done()
        seen["twice"] = d.isVisible() and "doppelt" in d.error.text()
        d._remove(d.table.cellWidget(1, 3).layout().itemAt(0).widget())
        d.add(Field("Beruf", "Lehrer", address.BLACK))
        shot(d, "30_eigene_angaben")
        d._done()

    def options():
        d = QApplication.activeModalWidget()
        QTimer.singleShot(50, fields)
        d.custom_button.click()
        seen["button"], seen["height"] = d.custom_button.text(), d.sizeHint().height()
        shot(d, "31_optionen_eigene")
        d.accept()

    QTimer.singleShot(50, options)
    w.edit_options()
    assert seen["twice"] and seen["button"].startswith("Kundennummer, Beruf") and seen["height"] < 540
    assert w.store.project.custom == [Field("Kundennummer"), Field("Beruf", "Lehrer", address.BLACK)]
    assert "Kundennummer pseudonymisieren" in w.option_button.toolTip()
    w.files = [ui.engine.load(path, Path(path.name), w.store.project)]
    w.show_columns()
    assert [w.kind_boxes[id(c)].currentText() for c in w.files[0].tables[0].columns] == ["Ganzer Name", "Kundennummer", "Kein Name"]
    w.show_files()
    w.add_paths([path])
    w._set_folder("target", str(tmp_path / "aus"))
    (tmp_path / "aus").mkdir()
    w.analyze()
    wait_for(app, lambda: ui.PAGES[w.stack.currentIndex()] == "result")
    shown = dict(w._decisions())
    assert shown["Eigene Angabe „Kundennummer“"] == "K-44812 = Kundennummer_001, K-44813 = Kundennummer_002"
    assert shown["Eigene Angabe „Beruf“"] == "nichts gefunden"
    text = next((tmp_path / "aus").rglob("*.csv")).read_text("utf-8")
    assert "K-448" not in text and "Kundennummer_002;eilig" in text
    shot(w, "32_ergebnis_eigene")


def test_logo(window):
    app, w = window
    assert not w.windowIcon().isNull() and w.windowIcon().actualSize(ui.QSize(64, 64)).width() == 64
    data = (Path(__file__).parent.parent / "logo.ico").read_bytes()
    assert data[:4] == b"\x00\x00\x01\x00" and data[4] == 9
    entries = [struct.unpack("<BBBBHHII", data[6 + 16 * n:22 + 16 * n]) for n in range(9)]
    for size, *_, length, offset in entries:                # nur 256 (steht als 0) darf PNG sein, sonst fehlt es auf dem Desktop
        assert data[offset:offset + 4] == (b"\x89PNG" if size == 0 else struct.pack("<I", 40)) and offset + length <= len(data)
    installer = (Path(__file__).parent.parent / "installer.iss").read_text("utf-8-sig")
    assert installer.count('AppUserModelID: "Pseudonymisierer.App"') == 2 and '"Pseudonymisierer.App"' in Path(ui.__file__).read_text("utf-8")


def test_forget_names(window, tmp_path, monkeypatch):
    app, w = window
    from pseudo_app import companies, widgets
    from pseudo_app.names import parse_name
    from pseudo_app.project import ProjectStore
    w.store = ProjectStore.create("Entfernen", "geheim123")
    for name in ("Max Aichinger", "Erika Sommerfeld", "Tim Kessler", "Eva Lang"):
        w.store.project.add_person(parse_name(name), name)
    w.store.project.companies.append(companies.Company("Firma", 1, "Lindqvist KG", "lindqvist"))
    w.store.save()
    w.show_files()
    left = lambda: [p.display for p in w.store.project.persons.values()]
    seen, answers = [], []

    def confirm(parent, title, text, details_, option=""):
        seen.append((text, option))
        return answers.pop(0)
    monkeypatch.setattr(widgets, "confirm", confirm)

    def use():
        d = QApplication.activeModalWidget()
        assert not d.remove_button.isEnabled()
        d.table.selectRow(0)
        shot(d, "33_namen_entfernen")
        answers.append((False, False))
        d.remove_button.click()
        assert len(left()) == 4                                 # abgebrochen
        answers.append((True, False))
        d.remove_button.click()
        assert left() == ["Erika Sommerfeld", "Tim Kessler", "Eva Lang"] and d.table.rowCount() == 3
        d.table.selectAll()
        d.search.setText("kessler")                             # Ausgeblendetes wird nicht mitgelöscht
        assert d.selected() == {3}
        answers.append((True, False))
        d.remove_button.click()
        assert left() == ["Erika Sommerfeld", "Eva Lang"]
        answers.append((True, True))
        d.all_button.click()
        assert "ausgeblendet" in seen[-1][0] and "(1)" in seen[-1][1]
        assert not left() and not w.store.project.companies and not d.all_button.isEnabled()
        d.accept()

    QTimer.singleShot(50, use)
    w.show_names()
    for path in (w.store.path, w.store.path.with_suffix(".bak")):       # auch die Sicherungskopie ist leer
        other = path.with_name("pruefung.pseudo")
        other.write_bytes(path.read_bytes())
        assert not ProjectStore.open(other, "geheim123").project.persons
    w._go("review")                                             # mitten in der Bearbeitung nur ansehen

    def look():
        d = QApplication.activeModalWidget()
        seen.append(d.forget is None and not d.all_button.isEnabled())
        d.accept()
    QTimer.singleShot(50, look)
    w.show_names()
    assert seen[-1] is True


def test_try_out_own_fields(window, tmp_path, monkeypatch):
    app, w = window
    from docx import Document

    from pseudo_app import widgets
    from pseudo_app.custom import Field
    path = tmp_path / "probe.docx"
    d = Document()
    for text in ("Beruf: Lehrer", "Beruf: unterwegs", "Der Vater war Köhler im Harz."):
        d.add_paragraph(text)
    d.save(path)
    monkeypatch.setattr(widgets.QFileDialog, "getOpenFileName", lambda *a, **k: (str(path), ""))
    dialog = widgets.CustomDialog(w, [Field("Beruf")])

    def trial():
        t = QApplication.activeModalWidget()
        wait_for(app, lambda: t.ok.isEnabled())
        assert [v for _, v in t.rows] == ["Lehrer", "unterwegs"]
        t.table.item(1, 0).setCheckState(ui.Qt.CheckState.Unchecked)
        for text, bad in (("Kö", True), ("Bäcker", True), ("Köhler", False)):
            t.missing.setText(text)
            t.add_missing()
            assert t.error.isHidden() is not bad
        shot(t, "35_ausprobieren")
        t.save()

    QTimer.singleShot(50, trial)
    dialog.try_out()
    assert dialog.fields() == [Field("Beruf", learned=["Köhler"], wrong=["unterwegs"])]
    dialog.table.cellWidget(0, 0).layout().itemAt(0).widget().setText("Hobby")     # andere Angabe: Gelerntes gilt nicht mehr
    assert dialog.fields() == [Field("Hobby")]


@pytest.mark.parametrize("value,kind", [("Köhler", "eigen:Beruf"), ("Köhler", "menschen"), ("Grubenhof Süd", "firmen")])
def test_add_what_is_missing(window, tmp_path, value, kind):
    app, w = window
    from docx import Document

    from pseudo_app.custom import Field
    from pseudo_app.project import ProjectStore
    path = tmp_path / "brief.docx"
    d = Document()
    for text in ("Beruf: Lehrer", "Dort war köhler tätig, dann Köhler am Grubenhof Süd."):
        d.add_paragraph(text)
    d.save(path)
    w.store = ProjectStore.create("Fehlt", "geheim123")
    w.store.project.custom = [Field("Beruf")]
    w.show_files()
    w.add_paths([path])
    (tmp_path / "aus").mkdir()
    w._set_folder("target", str(tmp_path / "aus"))
    w.analyze()
    wait_for(app, lambda: ui.PAGES[w.stack.currentIndex()] in ("result", "questions"))
    if ui.PAGES[w.stack.currentIndex()] == "questions":
        w.questions_done()
        wait_for(app, lambda: ui.PAGES[w.stack.currentIndex()] == "result")
    assert w.missing_button.isVisible()

    def fill():
        m = QApplication.activeModalWidget()
        m.value.setText("Xaver")
        m.check()
        assert "kommt so nicht vor" in m.error.text()
        m.value.setText(value)
        m.kind.setCurrentIndex(m.kind.findData(kind))
        shot(m, "36_fehlt_noch")
        m.check()
    QTimer.singleShot(50, fill)
    w.add_missing()
    app.processEvents()
    wait_for(app, lambda: not w.running and ui.PAGES[w.stack.currentIndex()] == "result")
    out = [p for p in (tmp_path / "aus").rglob("*.docx")]
    text = "\n".join(p.text for p in Document(out[0]).paragraphs)
    assert len(out) == 1 and value not in text and "Lehrer" not in text        # dieselbe Kopie, neu gespeichert
    if kind.startswith("eigen"):
        assert ProjectStore.open(w.store.path, "geheim123").project.custom[0].learned == [value]


def test_help_report_and_backup(window, tmp_path, monkeypatch):
    app, w = window
    from pseudo_app import project, widgets
    from pseudo_app.project import ProjectStore
    seen = {}

    def read():
        d = QApplication.activeModalWidget()
        shot(d, "40_anleitung")
        texts = []
        for r in range(d.list.count()):
            d.list.setCurrentRow(r)
            texts.append(d.view.toPlainText())
        seen["help"] = d.list.count() == 9 and all(len(t) > 100 and "**" not in t for t in texts)
        d.accept()
    QTimer.singleShot(50, read)
    next(b for b in w.sidebar.findChildren(widgets.QPushButton) if b.text() == "Anleitung").click()
    assert seen["help"]
    for size in ((1240, 800), (960, 540)):                  # nicht abgeschnitten
        w.resize(*size)
        app.processEvents()
        assert all(b.width() >= b.sizeHint().width() for b in w.help_buttons), size
    w.resize(1240, 800)

    def report():
        d = QApplication.activeModalWidget()
        d.note.setPlainText("Balken fehlte")
        assert "Balken fehlte" in d.view.toPlainText() and "Computer" in d.view.toPlainText()
        shot(d, "41_problem")
        d.save()
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *a, **k: (str(tmp_path / "bericht.txt"), ""))
    QTimer.singleShot(50, report)
    w.report_problem()
    assert "Balken fehlte" in (tmp_path / "bericht.txt").read_text("utf-8")

    w.store = ProjectStore.create("Sicher", "geheim123")
    w.show_files()
    assert "noch nie" in w.project_actions[2].toolTip()
    shot(w, "42_seitenleiste")
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *a, **k: (str(tmp_path / "sicher"), ""))
    monkeypatch.setattr(QMessageBox, "information", lambda *a: seen.setdefault("saved", True))
    w.back_up()
    copy = tmp_path / "sicher.pseudosicherung"
    assert copy.exists() and seen["saved"] and "Zuletzt gesichert" in w.project_actions[2].toolTip()
    w.show_start()
    shot(w, "43_start")
    monkeypatch.setattr(QFileDialog, "getOpenFileName", lambda *a, **k: (str(copy), ""))
    monkeypatch.setattr(ui, "choose", lambda *a: 0)

    def password():
        d = QApplication.activeModalWidget()
        d.edit.setText("geheim123")
        d.accept()
    QTimer.singleShot(50, password)
    w.load_backup()
    assert w.store.project.name == "Sicher (2)" and ui.PAGES[w.stack.currentIndex()] == "files"
    menu = w._build_profile_menu()
    template = next(a for a in menu.actions() if a.text() == "Immobilien")
    template.trigger()
    assert w.store.project.address_mode == "code" and "Immobilien" in w.profile_button.text() + w.profile_button.accessibleName()


def test_file_with_thousands_of_people_opens_at_once(window, tmp_path):
    """Eigene Bedienelemente je Person ließen das Fenster bei 4000 Personen etwa eine Minute stehen."""
    app, w = window
    w.store = ui.ProjectStore.create("Groß", "geheim123")
    project = w.store.project
    for i in range(1, 4001):
        project.persons[i] = Person(i, f"Vor{i}", f"Erfunden{i}")
    for name, ids in (("gross.csv", list(range(1, 4001))), ("klein.csv", [1, 2, 9999])):
        path = tmp_path / name
        path.write_text("Name\n", encoding="utf-8")
        project.files[history.key(path)] = history.FileRecord(
            str(path), name, target=str(path), done_at="2027-01-02T10:00:00", persons=len(ids), person_ids=ids)
    w.show_files()
    w.file_table.selectRow(1)
    assert w.detail_people.count() == 2         # gelöschte Personen fehlen
    start = time.perf_counter()
    w.file_table.selectRow(0)
    shot(w, "gross")
    assert time.perf_counter() - start < 3
    people = w.detail_people
    assert people.count() == 4000 and not people.findChildren(QLabel)
    assert people.item(3999).toolTip() == "Vor4000 Erfunden4000" and people.item(3999).data(Qt.ItemDataRole.UserRole) == "Person_4000"
    assert w.copy_button.isEnabled()
