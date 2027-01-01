"""Personen zusammenlegen und trennen, „Das ist kein Name“. Alles erfunden."""
import pytest
from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import QApplication

from docx import Document

from pseudo_app import engine, history, project as module, ui
from pseudo_app.names import fold, parse_name
from pseudo_app.project import Project, ProjectStore
from pseudo_app.resolver import Mentions, Resolver

from test_files import grid, make, run, undo
from test_questions import PEOPLE, asked, by_raw, line, mentions      # noqa: F401
from test_ui import shot, wait_for, window       # noqa: F401

ROWS = [["Vorname", "Nachname", "Ort"], ["Anna", "Kraus", "Ulm"], ["Hannelore", "Strack", "Jena"], ["Max", "Jost", "Bonn"]]


def done(src, project, results):
    """Wie in der App: Stand der Dateien festhalten."""
    for r in results:
        history.record(project.files, r, engine.load(r.source, r.source, project))


# ---- Zusammenlegen -------------------------------------------------------
@pytest.mark.parametrize("style", ["code", "fake"])
def test_merge_keeps_old_copies_readable(tmp_path, style):
    src = make(tmp_path / "a.xlsx", ROWS)
    project, res = run([src], Project("p"), tmp_path / "a", style)
    done(src, project, res)
    old = project.persons[2].fake_last
    assert project.merge(1, {1, 2}) == 1
    assert sorted(project.persons) == [1, 3] and "Strack, Hannelore" in project.persons[1].aliases
    entry, = project.files.values()
    assert entry.state() == history.OUTDATED and entry.person_ids == [1, 3]
    back = grid(undo(res, project, tmp_path / "b")[0].target)           # altes Pseudonym führt zur gemeinsamen Person
    assert back[2][:2] == ["Anna", "Kraus"] and back[3][:2] == ["Max", "Jost"]
    project, again = run([src], project, tmp_path / "c", style)
    rows = grid(again[0].target)
    assert rows[1][:2] == rows[2][:2] != rows[3][:2] and len(project.persons) == 2
    done(src, project, again)
    assert entry.source in project.files and project.files[entry.source].state() == history.DONE
    new = project.add_person(parse_name("Tim Koch"), "Tim Koch")
    assert new.id == 4 and fold(new.fake_last) != fold(old)
    project.merge(3, {1})                                               # mehrfach hintereinander
    assert {f.person for f in project.former} == {3} and project._current(2).id == 3
    project.forget({3})
    assert not project.former and fold(old) in project.retired


def test_merge_carries_earlier_answers():
    project = Project("p")
    for n in ("Max Jost", "Moritz Jost", "Anna Kraus"):
        project.add_person(parse_name(n), n)
    project.decisions = {"m jost": [2, 1]}
    project.persons[2].births = ["1971-03-04"]
    project.merge(1, {2})
    assert project.decisions == {"m jost": [1]} and project.persons[1].births == ["1971-03-04"]
    r = Resolver(project, mentions("Moritz Jost", "M. Jost"))
    assert r.open_questions() == [] and {x.pid for x in r._queue} == {1}


def test_saved_and_opened_again(tmp_path):
    store = ProjectStore.create("A", "geheim12")
    for n in ("Max Jost", "Moritz Jost"):
        store.project.add_person(parse_name(n), n)
    store.project.merge(1, {2})
    store.save()
    again = ProjectStore.open(store.path, "geheim12").project
    assert again.former == store.project.former and again.restore_spans("Person_002")[0][2] == "Max Jost"


# ---- Trennen -------------------------------------------------------------
def test_split_spellings(tmp_path):
    src = make(tmp_path / "a.xlsx", [["Name"], ["Anna Kraus"], ["Anna Krause"], ["A. Krause"]])
    project, res = run([src], Project("p"), tmp_path / "a")
    done(src, project, res)
    assert len(project.persons) == 1
    new, stale = project.split(1, ["Anna Krause", "A. Krause"], [])
    assert stale == 1 and new.display == "Anna Krause" and project.persons[1].aliases == ["Anna Kraus"] and project.persons[1].display == "Anna Kraus"
    resolver = engine.Scan([engine.load(src, src, project)], project).resolver()
    assert resolver.open_questions() == []                              # keine neue Rückfrage
    assert [by_raw(resolver, n).pid for n in ("Anna Kraus", "Anna Krause", "A. Krause")] == [1, new.id, new.id]


def test_split_namesakes_by_birth():
    project = Project("p")
    p = project.add_person(parse_name("Anna Kraus"), "Anna Kraus")
    p.births = ["1971-03-04", "1990-01-02"]
    assert project.can_split(1)
    new, _ = project.split(1, [], ["1990-01-02"])
    assert p.births == ["1971-03-04"] and new.births == ["1990-01-02"] and new.display == p.display == "Anna Kraus"
    m = Mentions()
    m.add("Anna Kraus", birth="1990-01-02")
    m.add("Anna Kraus", birth="1971-03-04")
    r = Resolver(project, m)
    assert r.open_questions() == [] and {x.birth: x.pid for x in r._queue} == {"1990-01-02": new.id, "1971-03-04": 1}


def test_split_short_form_by_salutation():
    """„Frau Jost“ gehört nicht zu Max Jost, „Herr Jost“ schon."""
    project = Project("p")
    p = project.add_person(parse_name("Max Jost"), "Max Jost")
    project.add_alias(p, "Frau Jost")
    p.gender = "f"
    new, _ = project.split(1, ["Frau Jost"], [])
    assert p.gender == "m" and new.gender == "f"
    r = Resolver(project, mentions("Frau Jost", "Herr Jost"), assume=True)
    assert r.open_questions() == [] and by_raw(r, "Frau Jost").pid == new.id and by_raw(r, "Herr Jost").pid == 1


def test_split_needs_something_on_both_sides():
    project = Project("p")
    p = project.add_person(parse_name("Anna Kraus"), "Anna Kraus")
    p.births = ["1971-03-04"]
    for spellings, births in ((["Anna Kraus"], []), ([], ["1971-03-04"]), ([], [])):
        with pytest.raises(ValueError):
            project.split(1, spellings, births)
    assert len(project.persons) == 1 and not project.can_split(1)


# ---- Kein Name -----------------------------------------------------------
def test_no_name_stays_and_is_not_asked_again(tmp_path):
    project = Project("p")
    for n in ("Max Winter", "Anna Kraus"):
        project.add_person(parse_name(n), n)
    r = Resolver(project, mentions("Winter", "Anna Krause"))
    for q in r.open_questions():
        assert q.may_be_no_name
        r.answer_no_name(q)
    assert r.open_questions() == [] and all(x.pid is None for x in r._queue) and len(r.project.persons) == 2
    again = Resolver(r.project, mentions("Winter", "Anna Krause", "Herr Winter"), assume=True)
    assert again.open_questions() == [] and [x.raw for x in again._queue] == ["Herr Winter"]       # die Anrede macht es zum Namen
    assert by_raw(again, "Herr Winter").pid == 1


def test_no_name_is_not_offered_for_known_names():
    """Wer genauso heißt wie eine bekannte Person, würde trotzdem ersetzt."""
    project = Project("p")
    project.add_person(parse_name("Walter Martin"), "Walter Martin")
    q, = Resolver(project, mentions("Martin Walter")).open_questions()
    assert not q.may_be_no_name


def test_no_name_in_the_interface(asked, tmp_path):
    app, w = asked
    r, jost = line(w, "Anna Krause"), line(w, "M. Jost")
    w.answer_boxes[r].setCurrentIndex(w.answer_boxes[r].findText(ui.NO_NAME))
    assert "Bleibt stehen" in w.question_cells[r][2].text()
    shot(w, "54_kein_name")
    w._back_from_questions()
    w.search_names()
    wait_for(app, lambda: ui.PAGES[w.stack.currentIndex()] == "questions")
    assert w.answer_boxes[line(w, "Anna Krause")].currentText() == ui.NO_NAME
    jost = line(w, "M. Jost")
    w.answer_boxes[jost].setCurrentIndex(1)
    w.questions_done()
    assert ui.PAGES[w.stack.currentIndex()] == "review"
    assert "anna krause" in w.resolver.project.ignored and not w.store.project.ignored       # gilt erst mit dem Speichern
    results = engine.pseudonymize(w.scan, w.resolver.project, tmp_path / "aus")
    rows = grid(results[0].target)
    assert rows[2][0] == "Anna Krause" and rows[1][0].startswith("Person_") and not results[0].leaks


# ---- Bekannte Namen ------------------------------------------------------
def test_regroup_in_the_interface(window, tmp_path):       # noqa: F811
    app, w = window
    src = make(tmp_path / "a.xlsx", ROWS)
    project, res = run([src], Project("Gruppen"), tmp_path / "a")
    done(src, project, res)
    w.store = ProjectStore.create("Gruppen", "geheim123")
    w.store.project = project
    w.store.save()
    w.show_files()
    assert states(w) == ["Pseudonymisiert"]
    seen = []

    def use():
        d = QApplication.activeModalWidget()
        assert not d.merge_button.isEnabled() and not d.split_button.isEnabled()
        d.table.selectRow(0)
        assert not d.merge_button.isEnabled() and not d.split_button.isEnabled()         # nur eine Schreibweise
        d.table.selectAll()
        d.search.setText("a")                                       # Kraus, Strack und Max
        d.search.setText("kraus")
        assert not d.merge_button.isEnabled()                       # Ausgeblendetes zählt nicht
        d.search.clear()
        d.table.clearSelection()
        for r in (0, 1):
            d.table.selectionModel().select(d.table.model().index(r, 0), d.table.selectionModel().SelectionFlag.Select | d.table.selectionModel().SelectionFlag.Rows)
        QTimer.singleShot(50, merge)
        d.merge_button.click()
        assert sorted(w.store.project.persons) == [2, 3] and "neu pseudonymisieren" in d.hint.text()
        row = next(r for r in range(d.table.rowCount()) if d.table.item(r, 2).text() == "Person_002")
        d.table.selectRow(row)
        shot(d, "56_bekannte_namen")
        QTimer.singleShot(50, split)
        d.split_button.click()
        assert sorted(w.store.project.persons) == [2, 3, 4]
        seen.append(True)
        d.accept()

    def merge():
        m = QApplication.activeModalWidget()
        m.options[2].setChecked(True)
        shot(m, "55_zusammenlegen")
        m.accept()

    def split():
        s = QApplication.activeModalWidget()
        assert not s.ok.isEnabled()
        items = [s.list.item(i) for i in range(s.list.count())]
        for i in items:
            i.setCheckState(Qt.CheckState.Checked)
        assert not s.ok.isEnabled()
        items[0].setCheckState(Qt.CheckState.Unchecked)
        assert s.ok.isEnabled() and "Neue Person: " in s.result_text.text()
        shot(s, "57_trennen")
        s.accept()

    QTimer.singleShot(50, use)
    w.show_names()
    assert seen and states(w) == ["Zuordnung geändert"] and w._chosen()
    shot(w, "58_dateiliste")
    assert sorted(ProjectStore.open(w.store.path, "geheim123").project.persons) == [2, 3, 4]


def states(w):
    return [w.file_table.item(r, 2).text() for r in range(w.file_table.rowCount())]
