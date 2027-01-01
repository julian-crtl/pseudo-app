"""Antworten auf Rückfragen überleben einen Absturz."""
import json

import pytest
from PySide6.QtWidgets import QApplication, QFileDialog, QMessageBox

from pseudo_app import assist, ui
from pseudo_app.project import ProjectStore

from test_assist import Stub
from test_files import grid, make
from test_ui import shot, wait_for, window      # noqa: F401

PAIRS = ["Kraus", "Lorenz", "Martens", "Nolte"]
ROWS = [["Name", "Ort"]] + [[f"Anna {n}{end}", "Ulm"] for n in PAIRS for end in ("", "e")]


def begin(w, out, *paths):
    w.store = ProjectStore.open(next(out.parent.glob("**/*.pseudo")), "geheim123") if list(out.parent.glob("**/*.pseudo")) \
        else ProjectStore.create("Entwurf", "geheim123")
    w.store.project.target_dir = str(out)
    w.show_files()
    w.add_paths(list(paths))
    for r in range(w.file_table.rowCount()):
        w.file_table.item(r, 0)
    w._choose_files(True)
    w.analyze()
    wait_for(QApplication.instance(), lambda: page(w) in ("result", "questions"))


page = lambda w: ui.PAGES[w.stack.currentIndex()]


@pytest.fixture
def run(window, tmp_path, monkeypatch):       # noqa: F811
    """start(*Dateien) beginnt jedes Mal mit einem frischen Fenster, als wäre die App vorher abgestürzt."""
    app, _ = window
    monkeypatch.setattr(assist, "assistant", Stub())
    monkeypatch.setattr(QFileDialog, "getExistingDirectory", lambda *a, **k: pytest.fail("fragt nach Ordner"))
    out, windows = tmp_path / "aus", []
    out.mkdir()

    def start(*paths):
        w = ui.MainWindow()
        w.resize(1240, 800)
        w.show()
        windows.append(w)
        begin(w, out, *paths)
        return w
    yield app, start, out
    for w in windows:
        w.draft_timer.stop()
        w.close()


def saved(app, w):
    """Warten, bis von selbst gesichert wurde: Nach einem Absturz kommt niemand mehr dazu."""
    wait_for(app, lambda: not w.draft_timer.isActive())
    return w.store._draft_path


def test_answers_survive_a_crash(run, tmp_path):
    app, start, out = run
    src = make(tmp_path / "liste.xlsx", ROWS)
    w = start(src)
    assert len(w.questions) == 4 and not w.store._draft_path.exists()
    before = w.store.path.read_bytes()
    w.answer_boxes[0].setCurrentIndex(1)
    w.answer_boxes[1].setCurrentIndex(w.answer_boxes[1].findText(ui.NEW_PERSON))
    w.answer_boxes[2].setCurrentIndex(w.answer_boxes[2].findText(ui.NO_NAME))
    chosen = [b.currentText() for b in w.answer_boxes]
    path = saved(app, w)
    assert w.store.path.read_bytes() == before                      # Projekt und Sicherheitskopie bleiben unberührt
    assert not any(n.encode() in path.read_bytes() for n in ("Anna", "Kraus", "anna", "kraus", "people"))

    w = start(src)                                                  # nach dem Absturz
    assert [b.currentText() for b in w.answer_boxes] == chosen and w._open_rows() == [3]
    assert w.question_info.text().startswith("3 Antworten sind vom letzten Mal noch eingetragen.")
    shot(w, "58_nach_absturz")
    w.answer_boxes[1].setCurrentIndex(0)                            # Zurückgenommenes ist auch im Entwurf weg
    saved(app, w)
    w = start(src)
    assert w._open_rows() == [1, 3]
    w.other_button.click()
    w.questions_done()
    wait_for(app, lambda: page(w) == "result")
    assert not path.exists()                                        # fertig: nichts bleibt liegen
    names = [r[0] for r in grid(out / "liste.xlsx")[1:]]
    assert names[0] == names[1] and names[2] != names[3] and "Anna" in str(names)     # „kein Name“ bleibt stehen


def test_everything_answered_then_frozen(run, tmp_path):
    """Der echte Fall: alles beantwortet, „Weiter“, eingefroren, beendet."""
    app, start, out = run
    src = make(tmp_path / "liste.xlsx", ROWS)
    w = start(src)
    for box in w.answer_boxes:
        box.setCurrentIndex(1)
    w._ask_open = lambda: None                                      # ab hier passiert nichts mehr
    w.questions_done()
    assert w.store._draft_path.exists()                             # sofort gesichert, ohne auf die Uhr zu warten
    w = start(src)
    assert page(w) == "result"                                      # keine einzige Frage noch einmal
    assert len({r[0] for r in grid(out / "liste.xlsx")[1:]}) == 4
    tree = w.result_tree
    lines = [tree.topLevelItem(i).child(k).text(1) for i in range(tree.topLevelItemCount()) for k in range(tree.topLevelItem(i).childCount())]
    assert "4 Antworten" in lines


def test_other_or_changed_files_are_asked_again(run, tmp_path):
    app, start, _ = run
    src = make(tmp_path / "liste.xlsx", ROWS)
    w = start(src)
    w.same_button.click()
    saved(app, w)
    make(src, ROWS + [["Bernd Neu", "Kiel"]])
    w = start(src)
    assert w._open_rows() == [0, 1, 2, 3] and not w.restored


def test_open_points_are_kept(run, tmp_path):
    app, start, _ = run
    src = make(tmp_path / "lager.xlsx", [["Name", "Preis"], ["Schrauben M6", "2 EUR"], ["Kabeltrommel", "9 EUR"]])
    w = start(src)
    assert len(w.points) == 1
    w.answer_boxes[0].setCurrentIndex(w.answer_boxes[0].findData(ui.NONE))
    saved(app, w)
    w = start(src)
    assert w.answer_boxes[0].currentData() == ui.NONE


def test_damaged_or_foreign_drafts_are_ignored(run, tmp_path):
    app, start, _ = run
    src = make(tmp_path / "liste.xlsx", ROWS)
    w = start(src)
    w.same_button.click()
    path = saved(app, w)
    doc = json.loads(path.read_text("utf-8"))
    for bad in ("", "{}", "[]", json.dumps({**doc, "nonce": doc["nonce"][::-1]})):
        path.write_text(bad, "utf-8")
        assert w.store.draft(w.draft_key) == {}
    w.store.save_draft("a", {"points": [[["x", "y"], True]]})
    assert w.store.draft("a") == {"points": [[["x", "y"], True]]}
    other = ProjectStore.create("Anderes", "geheim123")
    other._draft_path.write_bytes(path.read_bytes())
    assert other.draft("a") == {}                                   # anderer Schlüssel
    assert len(w.store._drafts()) == 1
    for n in range(8):
        w.store.save_draft(str(n), {"people": [1]})
    assert list(w.store._drafts()) == ["3", "4", "5", "6", "7"]     # wächst nicht endlos


def test_forgetting_names_clears_the_draft(run, tmp_path):
    app, start, _ = run
    w = start(make(tmp_path / "liste.xlsx", ROWS))
    w.same_button.click()
    path = saved(app, w)
    assert path.exists() and w._forget(set(), False) and not path.exists()


def test_full_disk_is_reported_once(run, tmp_path, monkeypatch):
    app, start, _ = run
    w = start(make(tmp_path / "liste.xlsx", ROWS))
    told = []
    monkeypatch.setattr(QMessageBox, "warning", lambda *a, **k: told.append(a[2]))
    monkeypatch.setattr(ProjectStore, "save_draft", lambda *a: (_ for _ in ()).throw(OSError(28, "Kein Platz")))
    for box in w.answer_boxes:
        box.setCurrentIndex(1)
        wait_for(app, lambda: not w.draft_timer.isActive())
    assert len(told) == 1 and "zwischengespeichert" in told[0]
    w.questions_done()
    wait_for(app, lambda: page(w) == "result")
