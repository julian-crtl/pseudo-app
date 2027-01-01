"""Rückfragen: beide Personen nebeneinander, und jede bekannte Person lässt sich wählen."""
from pathlib import Path

import pytest
from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication

from docx import Document

from pseudo_app import engine, ui
from pseudo_app.names import parse_name
from pseudo_app.project import Project, ProjectStore
from pseudo_app.resolver import Mentions, Resolver, Spot

from test_files import make
from test_ui import shot, wait_for, window       # noqa: F401

PEOPLE = [["Name", "Geburtsdatum", "Ort", "Telefon", "Status"],
          ["Anna Kraus", "04.03.1971", "Ulm", "0731 555010", "aktiv"],
          ["Anna Krause", "", "Kiel", "0431 555020", "aktiv"],
          ["Max Jost", "", "Bonn", "", "ruht"],
          ["Moritz Jost", "", "Trier", "", "aktiv"],
          ["M. Jost", "", "Trier", "", "aktiv"],
          ["Hannelore Strack", "", "Jena", "", "aktiv"]]


def mentions(*names):
    m = Mentions()
    for n in names:
        m.add(n)
    return m


def by_raw(resolver, raw):
    return next(r for r in resolver._queue if r.raw == raw)


# ---- Zuordnung -----------------------------------------------------------
def test_same_as_a_name_that_is_still_open():
    """Anna Kraus/Krause und Tim Koch/Kock sind offen; der Nutzer verbindet zwei davon."""
    r = Resolver(Project("p"), mentions("Anna Kraus", "Anna Kraus", "Anna Krause", "Tim Kochs", "Tim Kochs", "Tim Koch"))
    questions = {q.raw: q for q in r.open_questions()}
    assert set(questions) == {"Anna Krause", "Tim Koch"}
    r.answer_same(questions["Tim Koch"].ref, questions["Anna Krause"])
    r.answer(None, questions["Tim Koch"])
    assert r.open_questions() == []
    assert by_raw(r, "Anna Krause").pid == by_raw(r, "Tim Koch").pid
    assert len(r.project.persons) == 3


def test_mutual_links_become_one_new_person():
    r = Resolver(Project("p"), mentions("Anna Kraus", "Anna Kraus", "Anna Krause", "Tim Kochs", "Tim Kochs", "Tim Koch"))
    a, b = r.open_questions()
    r.answer_same(b.ref, a)
    r.answer_same(a.ref, b)
    assert r.open_questions() == [] and a.ref.pid == b.ref.pid and len(r.project.persons) == 3


def test_link_to_a_name_that_waits_for_the_answer():
    """„Anna Krausen“ wartet auf die Antwort zu „Anna Krause“. Wird beides verbunden, bleibt keine Sackgasse."""
    r = Resolver(Project("p"), mentions("Anna Kraus", "Anna Kraus", "Anna Krause", "Anna Krausen"))
    first, = r.open_questions()
    waiting = by_raw(r, "Anna Krausen")
    assert waiting in r.pending()
    r.answer_same(waiting, first)
    rounds = 0
    while questions := r.open_questions():
        rounds += 1
        assert rounds < 4
        for q in questions:
            r.answer(None, q)
    assert waiting.pid is not None and first.ref.pid == waiting.pid


def test_chosen_person_is_remembered():
    project = Project("p")
    strack = project.add_person(parse_name("Hannelore Strack"), "Hannelore Strack")
    project.add_person(parse_name("Anna Kraus"), "Anna Kraus")
    r = Resolver(project, mentions("Anna Krause"))
    q, = r.open_questions()
    assert [p.display for p, _ in q.candidates] == ["Anna Kraus"]
    r.answer(strack.id, q)
    again = Resolver(r.project, mentions("Anna Krause"))
    assert again.open_questions() == [] and by_raw(again, "Anna Krause").pid == strack.id


# ---- Fundstellen ---------------------------------------------------------
def test_spots_from_tables_and_letters(tmp_path):
    d = Document()
    d.add_paragraph("Am Montag rief Frau Hannelore Strack wegen der Heizung an.")
    d.save(tmp_path / "brief.docx")
    project = Project("p")
    files = [engine.load(make(tmp_path / "leute.xlsx", PEOPLE), Path("leute.xlsx"), project),
             engine.load(tmp_path / "brief.docx", Path("brief.docx"), project)]
    r = engine.Scan(files, project).resolver()
    q = next(q for q in r.open_questions() if q.raw == "Anna Krause")
    spot, = q.ref.spots
    assert spot.place.startswith("leute.xlsx") and spot.place.endswith("Zeile 3")
    assert "Ort: Kiel" in spot.text and "Telefon: 0431 555020" in spot.text and "Krause" not in spot.text
    strack = next(p for p in r.project.persons.values() if p.last == "Strack")
    spots = r.spots(strack)
    assert [s.file for s in spots] == ["leute.xlsx", "brief.docx"] and "wegen der Heizung" in spots[1].text


def test_spots_are_limited_and_do_not_pile_up():
    m = Mentions()
    for _ in range(2):
        for n in range(20):
            ref = m.add("Anna Kraus", "a.docx", spot=Spot("a.docx", f"Satz {n}"))
    assert len(ref.spots) == 3


# ---- Oberfläche ----------------------------------------------------------
@pytest.fixture
def asked(window, tmp_path):       # noqa: F811
    app, w = window
    path = make(tmp_path / "leute.xlsx", PEOPLE)
    w.store = ProjectStore.create("Fragen", "geheim123")
    w.show_files()
    w.files = [engine.load(path, Path("leute.xlsx"), w.store.project)]
    w.show_columns()
    w.search_names()
    wait_for(app, lambda: ui.PAGES[w.stack.currentIndex()] == "questions")
    return app, w


def line(w, raw):
    return next(r for r, q in enumerate(w.questions) if q.raw == raw)


def pick(app, w, r, search, accept=True):
    """Im Auswahlfeld „Andere bekannte Person“ wählen und im Fenster danach suchen."""
    seen = []

    def act():
        d = QApplication.activeModalWidget()
        shot(d, "51_person_waehlen")
        d.search.setText(search)
        seen.append([d.table.item(i, 0).text() for i in d._shown()])
        d._done() if accept and seen[-1] else d.reject()
    box = w.answer_boxes[r]
    QTimer.singleShot(150, act)
    box.setCurrentIndex(box.findText(ui.PICK_PERSON))
    wait_for(app, lambda: seen and QApplication.activeModalWidget() is None)
    return seen[0]


def test_both_people_side_by_side(asked):
    app, w = asked
    r = line(w, "Anna Krause")
    left, right, why = (c.text() for c in w.question_cells[r])
    assert "Krause" in left and "Ort: Kiel" in left and "Zeile 3" in left
    assert "Kraus<" in right and "04.03.1971" in right and "Ort: Ulm" in right and "Tippfehler" in why
    assert w.answer_boxes[r].currentIndex() == 0            # nichts ist vorentschieden
    both = w.question_cells[line(w, "M. Jost")][1].text()
    assert "Max" in both and "Moritz" in both and "Ort: Trier" in both
    shot(w, "50_gegenueber")
    for r, cells in enumerate(w.question_cells):            # nichts ist abgeschnitten
        for c in (0, 1):
            assert cells[c].height() >= cells[c].heightForWidth(cells[c].width()), (r, c)
    w.resize(1000, 700)
    for _ in range(5):
        app.processEvents()
    shot(w, "52_schmal")
    for r, cells in enumerate(w.question_cells):
        for c in (0, 1):
            assert cells[c].height() >= cells[c].heightForWidth(cells[c].width()), (r, c)


def test_choose_somebody_else(asked):
    app, w = asked
    r = line(w, "Anna Krause")
    assert pick(app, w, r, "strack jena") == []             # gesucht wird in Name, Datum und Datei
    assert w.answer_boxes[r].currentIndex() == 0
    assert pick(app, w, r, "strack", accept=False) == ["Hannelore Strack"]
    assert w.answer_boxes[r].currentIndex() == 0            # abgebrochen: nichts geändert
    pick(app, w, r, "strack")
    assert w.answer_boxes[r].currentText() == "Das ist Hannelore Strack"
    assert "Strack" in w.question_cells[r][1].text() and w.question_cells[r][2].text() == "Von dir ausgewählt"
    shot(w, "53_gewaehlt")

    jost = line(w, "M. Jost")
    w.answer_boxes[jost].setCurrentIndex(w.answer_boxes[jost].findText(ui.NEW_PERSON))
    w._back_from_questions()                                # die Wahl bleibt beim Zurückgehen erhalten
    w.search_names()
    wait_for(app, lambda: ui.PAGES[w.stack.currentIndex()] == "review")
    names = {r.raw: r.pid for r in w.resolver._queue}
    assert names["Anna Krause"] == names["Hannelore Strack"] != names["Anna Kraus"]
    assert len({names["M. Jost"], names["Max Jost"], names["Moritz Jost"]}) == 3
    w._back_from_review()                                   # und wird wieder angezeigt
    wait_for(app, lambda: ui.PAGES[w.stack.currentIndex()] == "questions")
    assert w.answer_boxes[line(w, "Anna Krause")].currentText() == "Das ist Hannelore Strack"


def test_choose_an_open_name(asked):
    app, w = asked
    krause, jost = line(w, "Anna Krause"), line(w, "M. Jost")
    assert pick(app, w, krause, "M. Jost") == ["M. Jost"]
    assert w.answer_boxes[krause].currentText() == "Das ist M. Jost"
    w.answer_boxes[jost].setCurrentIndex(w.answer_boxes[jost].findText("Das ist Moritz Jost"))
    w.questions_done()
    assert ui.PAGES[w.stack.currentIndex()] == "review"
    names = {r.raw: r.pid for r in w.resolver._queue}
    assert names["Anna Krause"] == names["M. Jost"] == names["Moritz Jost"]


def test_marked_differences():
    from pseudo_app.widgets import _marked
    assert _marked("Anna Krause", "Anna Kraus").startswith("Anna <span") and "<span" not in _marked("Frau Müller", "Max Müller")
    assert "<span" not in _marked("MÜLLER, Max", "Max Mueller")


def test_names_are_shown_as_text(window):       # noqa: F811
    from pseudo_app.widgets import person_html
    shown = person_html("Anna <b>Kraus", [], ["a & b"], [Spot("x<y.docx", "Herr »Kraus« <i>")], "Anna Krause")
    assert "<b>Kraus</b>" in shown and "<i>" not in shown and "Anna &lt;" in shown and "x&lt;y.docx" in shown and "a &amp; b" in shown
