"""Projektsicherung, Ampel, Fehlerbericht, Vorlagen und Anleitung. Alles erfunden."""
from pathlib import Path
from types import SimpleNamespace

import pytest

from pseudo_app import diagnose, engine, profiles, verdict
from pseudo_app import project as module
from pseudo_app.custom import Field
from pseudo_app.engine import FileResult
from pseudo_app.names import parse_name
from pseudo_app.profiles import Settings
from pseudo_app.project import Project, ProjectStore, WrongPassword, back_up, backup_name, list_projects, load_backup

from test_files import make, run


@pytest.fixture
def home(tmp_path, monkeypatch):
    folder = tmp_path / "app"
    folder.mkdir()
    monkeypatch.setattr(module, "data_dir", lambda: folder)
    monkeypatch.setattr(profiles, "data_dir", lambda: folder)
    return folder


def filled(name="Praxis"):
    store = ProjectStore.create(name, "geheim12")
    store.project.add_person(parse_name("Max Aichinger"), "Max Aichinger")
    store.save()
    return store


def test_backup_on_a_new_computer(home, tmp_path):
    store, target = filled(), tmp_path / "x.pseudosicherung"
    back_up(store, target)
    assert backup_name(target) == "Praxis" and b"Aichinger" not in target.read_bytes() and store.project.last_backup
    for file in home.iterdir():
        file.unlink()
    with pytest.raises(WrongPassword):
        load_backup(target, "falsch123", False)
    assert not list_projects()
    load_backup(target, "geheim12", False)
    (name, path), = list_projects()
    assert name == "Praxis" and ProjectStore.open(path, "geheim12").project.persons[1].display == "Max Aichinger"


def test_backup_beside_or_instead_of_the_project(home, tmp_path):
    store, target = filled(), tmp_path / "x.pseudosicherung"
    back_up(store, target)
    store.project.add_person(parse_name("Eva Lang"), "Eva Lang")
    store.save()
    second = load_backup(target, "geheim12", False)
    assert sorted(n for n, _ in list_projects()) == ["Praxis", "Praxis (2)"] and len(second.project.persons) == 1
    assert len(ProjectStore.open(store.path, "geheim12").project.persons) == 2          # das vorhandene bleibt unberührt
    assert ProjectStore.open(second.path, "geheim12").project.name == "Praxis (2)"
    load_backup(target, "geheim12", True)
    assert len(list_projects()) == 2 and len(ProjectStore.open(store.path, "geheim12").project.persons) == 1
    assert len(ProjectStore.open(store.path.with_suffix(".bak"), "geheim12").project.persons) == 2      # ersetzt, aber noch als .bak da


def test_not_a_backup(tmp_path):
    for content in ("", "{}", '{"head": {"name": "x"}}', "Text"):
        (tmp_path / "x").write_text(content)
        with pytest.raises(ValueError):
            backup_name(tmp_path / "x")


def result(**more):
    return FileResult(Path("a.docx"), **more)


@pytest.mark.parametrize("results,level", [
    ([result()], verdict.GOOD), ([result(leaks=["Seite 1: „x“"]), result()], verdict.STOP), ([result(hints=["Seite 1: Konto „DE02“ kommt noch vor."])], verdict.STOP),
    ([result(hints=["Seite 1: Nachname „Klein“ kommt noch vor."])], verdict.LOOK), ([result(hints=["Seite 1: Firma „Post“ kommt noch vor."])], verdict.LOOK),
    ([result(error="gesperrt"), result()], verdict.LOOK)])
def test_verdict(results, level):
    found, reasons = verdict.judge(results, None, True)
    assert found == level and bool(reasons) is (level != verdict.GOOD)


def test_verdict_of_a_real_run(tmp_path):
    files = [engine.load(make(tmp_path / "a.xlsx", [["Name", "Wert"], ["Max Aichinger", 1]]), Path("a.xlsx"), Project("p"))]
    scan = engine.Scan(files, Project("p"))
    assert verdict.judge([result()], scan, False)[0] == verdict.GOOD                    # reine Namensspalte: braucht kein großes Modell
    files[0].blocks = [SimpleNamespace(ocr=True)]
    level, reasons = verdict.judge([result(hints=["Seite 1: aus einem Bild gelesen."])], scan, True)
    assert level == verdict.LOOK and len(reasons) == 1 and "Handschrift" in reasons[0]


def test_report_contains_nothing_private(tmp_path):
    secret = ["Aichinger", "K-44812", "Geheimordner", "Lohnliste", "Musterweg", "Schwiegermutter", "streng"]
    folder = tmp_path / "Geheimordner"
    folder.mkdir()
    path = make(folder / "Lohnliste.xlsx", [["Name", "Schwiegermutter", "Adresse"], ["Max Aichinger", "K-44812", "Musterweg 5, 48143 Münster"]])
    project = Project("streng geheim", address_mode="code", custom=[Field("Schwiegermutter", "K-1", learned=["K-44812"])])
    scan = engine.Scan([engine.load(path, Path("Lohnliste.xlsx"), project)], project)
    resolver = scan.resolver(True)
    while q := resolver.next_question():
        resolver.answer(None)
    results = engine.pseudonymize(scan, resolver.project, tmp_path / "aus")
    try:
        raise ValueError("Max Aichinger in Lohnliste.xlsx")
    except ValueError as e:
        diagnose.record(e)
    diagnose.begin()
    diagnose.step("Suchen", 3)
    text = diagnose.report(resolver.project, scan, results, verdict.GOOD, "Balken fehlte")
    assert not [s for s in secret if s.casefold() in text.casefold()], text
    for part in ("ValueError", "test_release.py", "Suchen 3 s", ".xlsx", "eigene Angabe 1", "Balken fehlte", "Ampel: good"):
        assert part in text, part


def test_templates(home, tmp_path):
    assert [n for n, _ in profiles.TEMPLATES] == ["Immobilien", "Arztpraxis", "Finanzen"]
    for name, settings in profiles.TEMPLATES:
        profile = profiles.from_template(name)
        assert profiles.get(profile.id).settings == settings and profiles.from_template(name).id == profile.id
        project = Project("p")
        profile.settings.apply(project)
        assert Settings.of(project).shared() == settings and all(f.numeric or f.exact for f in project.custom)     # keine langsamen Suchen vorgeben
    project = Project("p")
    profiles.from_template("Finanzen").settings.apply(project)
    src = make(tmp_path / "a.xlsx", [["Name", "IBAN", "Kunden-Nr.", "Betrag"], ["Max Aichinger", "DE02120300000000202051", 4711, 12.5]])
    _, res = run([src], project, tmp_path / "aus")
    from test_files import grid
    assert grid(res[0].target)[1] == ["Person_001", "Konto_001", "Kundennummer_001", 12.5]
