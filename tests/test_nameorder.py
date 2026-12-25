"""Reihenfolge von Vor- und Nachname, eindeutige Fälle ohne Rückfrage."""
import openpyxl
import pytest

from pseudo_app import engine
from pseudo_app.nameorder import FIRST_LAST, LAST_FIRST, column_order, vote, with_comma
from pseudo_app.project import Project
from pseudo_app.tables import SWAPPED

from test_files import grid, make, run
from test_names import born, resolve


@pytest.mark.parametrize("raw,want", [
    ("Max Aichinger", FIRST_LAST), ("Aichinger Max", LAST_FIRST), ("MÜLLER Max", LAST_FIRST), ("Max MÜLLER", FIRST_LAST),
    ("Walter Martin", None), ("von der Heide Karl", LAST_FIRST), ("M. Müller", FIRST_LAST), ("Müller M.", LAST_FIRST),
    ("Müller, Max", None), ("Dr. Aichinger Max", LAST_FIRST)])
def test_vote(raw, want):
    assert vote(raw) == want


@pytest.mark.parametrize("raw,want", [
    ("Müller Max", "Müller, Max"), ("Müller Anna Maria", "Müller, Anna Maria"), ("von der Heide Karl", "von der Heide, Karl"),
    ("García López José", "García López, José"), ("Müller, Max", "Müller, Max"), ("Müller", "Müller")])
def test_with_comma(raw, want):
    assert with_comma(raw) == want


def test_column_order():
    assert column_order(["Aichinger Max", "Walter Martin", "Huber Anna"], "name") == LAST_FIRST
    assert column_order(["Max Aichinger", "Walter Martin"], "name") == FIRST_LAST
    assert column_order(["Walter Martin"], "namevorname") == LAST_FIRST
    assert column_order(["Max Aichinger", "Huber Anna"], "name") is None


def test_sheets_with_different_formats(tmp_path):
    """Der gemeldete Fall: jedes Blatt schreibt Namen anders. Keine einzige Rückfrage."""
    people = [("Max", "Aichinger"), ("Anna", "Huber"), ("Walter", "Martin"), ("Martin", "Walter"), ("Karl", "von der Heide")]
    wb = openpyxl.Workbook()
    wb.remove(wb.active)
    for title, form in (("A", "{n}, {v}"), ("B", "{v} {n}"), ("C", "{n} {v}"), ("D", "Dr. {v} {n}")):
        ws = wb.create_sheet(title)
        ws.append(["Name"])
        for v, n in people:
            ws.append([form.format(v=v, n=n)])
    ws = wb.create_sheet("E")
    ws.append(["Vorname", "Nachname"])
    for person in people:
        ws.append(person)
    wb.save(tmp_path / "a.xlsx")
    project = Project("p")
    file = engine.load(tmp_path / "a.xlsx", tmp_path / "a.xlsx", project)
    assert [t.columns[0].kind for t in file.tables[:4]] == ["full", "full", SWAPPED, "full"]
    scan = engine.Scan([file], project)
    resolver = scan.resolver()
    assert resolver.open_questions() == [] and len(resolver.project.persons) == 5
    assert {p.display for p in resolver.project.persons.values()} == {f"{v} {n}" for v, n in people}
    res = engine.pseudonymize(scan, resolver.project, tmp_path / "aus")[0]
    first = [r[0] for r in grid(res.target, 0)[1:]]
    assert not res.leaks and not res.hints and len(set(first)) == 5
    for sheet in (1, 2):
        assert [r[0] for r in grid(res.target, sheet)[1:]] == first
    assert [r[0] for r in grid(res.target, 3)[1:]] == first
    assert [r[1].replace("Nachname", "Person") for r in grid(res.target, 4)[1:]] == first


def test_mixed_column(tmp_path):
    rows = [["Name"]] + [[n] for n in ("Max Aichinger", "Aichinger Max", "Huber Anna", "Anna Huber")]
    project, res = run([make(tmp_path / "a.xlsx", rows)], Project("p"), tmp_path / "aus")
    out = [r[0] for r in grid(res[0].target)[1:]]
    assert len(project.persons) == 2 and out[0] == out[1] and out[2] == out[3]


def test_user_choice_wins(tmp_path):
    file = engine.load(make(tmp_path / "a.xlsx", [["Name"], ["Walter Martin"]]), tmp_path / "a.xlsx", Project("p"))
    file.tables[0].columns[0].kind = SWAPPED
    resolver = engine.Scan([file], Project("p")).resolver()
    assert not resolver.open_questions() and resolver.project.persons[1].display == "Martin Walter"


def test_turned_names_need_no_question():
    assert len(resolve(Project("p"), "Max Aichinger", "Aichinger Max").project.persons) == 1
    r = resolve(Project("p"), "Walter Martin", "Martin Walter", answers=[None])      # könnten zwei Menschen sein
    assert len(r.project.persons) == 2
    day = "1950-01-02"
    assert len(resolve(Project("p"), born("Walter Martin", day), born("Martin Walter", day)).project.persons) == 1


def test_birthday_settles_it():
    day = "1950-01-02"
    for other in ("Max Mülller", "M. Müller", "Müller"):
        assert len(resolve(Project("p"), born("Max Müller", day), born(other, day)).project.persons) == 1, other
    # Zwillinge: gleicher Nachname, gleicher Tag, ähnlicher Vorname -> weiterhin fragen
    assert len(resolve(Project("p"), born("Tim Koch", day), born("Tom Koch", day), answers=[None]).project.persons) == 2


def test_questions_in_rounds():
    """Was von einer offenen Frage abhängt, wird nicht vorschnell als neue Person angelegt."""
    from pseudo_app.resolver import Mentions, Resolver
    mentions = Mentions()
    for raw in ("Anna Kraus", "Anna Kraus", "Anna Krause", "Anna Krausen"):
        mentions.add(raw)
    r = Resolver(Project("p"), mentions)
    first = r.open_questions()
    assert [q.raw for q in first] == ["Anna Krause"]
    r.answer(None, first[0])
    second = r.open_questions()                             # könnte auch Krause sein, die gab es eben noch nicht
    assert [q.raw for q in second] == ["Anna Krausen"] and second[0].candidates[0][0].display == "Anna Krause"
    r.answer(second[0].candidates[0][0].id, second[0])
    assert r.open_questions() == [] and len(r.project.persons) == 2


def test_capitals_are_not_the_main_spelling():
    r = resolve(Project("p"), "MÜLLER, Max", "Max Müller")
    assert r.project.persons[1].display == "Max Müller"
