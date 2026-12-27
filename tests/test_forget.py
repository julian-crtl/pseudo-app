"""Bekannte Namen wieder aus dem Projekt entfernen. Alles erfunden."""
from pseudo_app import project as module
from pseudo_app.address import CODE
from pseudo_app.custom import Field
from pseudo_app.names import fold, parse_name
from pseudo_app.project import Project, ProjectStore

from test_files import grid, make, run, undo

ROWS = [["Name", "Straße", "PLZ", "Ort", "Kundennummer"], ["Max Aichinger", "Musterweg 5", "48143", "Münster", "K-44812"],
        ["Erika Sommerfeld", "Kirchplatz 9", "48143", "Münster", "K-44813"], ["Lindqvist Consulting KG", "Am Markt 1", "48143", "Münster", "K-44814"]]


def filled(tmp_path):
    src = make(tmp_path / "a.xlsx", ROWS)
    project, res = run([src], Project("p", address_mode=CODE, custom=[Field("Kundennummer")]), tmp_path / "a")
    return src, project, res


def test_one_person(tmp_path):
    src, project, res = filled(tmp_path)
    fake = project.persons[1].fake_last
    project.decisions = {parse_name("Max Aichinger").key: [2, 2], "x": [1, 2], "y": [2]}
    project.forget({1})
    assert [p.display for p in project.persons.values()] == ["Erika Sommerfeld"] and project.decisions == {"y": [2]}
    back = grid(undo(res, project, tmp_path / "b")[0].target)
    assert back[1][0] == "Person_001" and back[2][0] == "Erika Sommerfeld"          # nur der entfernte Name bleibt verborgen
    project, again = run([src], project, tmp_path / "c")
    assert grid(again[0].target)[1][0] == "Person_003"                              # Nummer 1 wird nicht neu vergeben
    assert fold(fake) in project.retired and all(p.fake_last != fake for p in project.persons.values())


def test_everything(tmp_path):
    src, project, res = filled(tmp_path)
    old = {c.code for c in project.companies} | {d.code for d in project.details}
    assert old and project.addresses
    project.forget(set(project.persons))
    assert not project.persons and project.companies                                # Firmen nur auf Wunsch
    project.forget_other()
    assert not (project.companies or project.details or project.addresses)
    copy = grid(undo(res, project, tmp_path / "b")[0].target)
    assert copy == grid(res[0].target)
    project, again = run([src], project, tmp_path / "c")
    new = {v for r in grid(again[0].target)[1:] for v in r}
    assert not new & {v for r in grid(res[0].target)[1:] for v in r}                # kein altes Pseudonym für jemand anderen


def test_old_project_files_still_open(tmp_path, monkeypatch):
    monkeypatch.setattr(module, "data_dir", lambda: tmp_path)
    store = ProjectStore.create("A", "geheim12")
    store.project.add_person(parse_name("Max Aichinger"), "Max Aichinger")
    store.project.forget({1})
    store.save()
    assert ProjectStore.open(store.path, "geheim12").project.retired == store.project.retired != []
