"""Quell- und Zielordner eines Projekts."""
from pathlib import Path

import pytest

from pseudo_app import engine, history
from pseudo_app.project import Project

from test_files import grid, make


def process(project, folder):
    """Alles Wartende verarbeiten, wie es die Oberfläche tut."""
    waiting = [r for r in project.files.values() if r.state() in history.PENDING]
    files = [engine.load(Path(r.source), Path(r.relative), project) for r in waiting]
    scan = engine.Scan(files, project)
    resolver = scan.resolver()
    while q := resolver.next_question():
        resolver.answer(q.candidates[0][0].id)
    for result, file in zip(engine.pseudonymize(scan, resolver.project, folder), files):
        assert not result.error, result.error
        history.record(resolver.project.files, result, file)
    return resolver.project


@pytest.fixture
def folders(tmp_path):
    source = tmp_path / "Eingang"
    (source / "2026").mkdir(parents=True)
    make(source / "a.xlsx", [["Name"], ["Max Müller"]])
    make(source / "2026" / "b.xlsx", [["Name"], ["Eva Lang"]])
    (source / "bild.png").write_bytes(b"x")
    (source / "~$a.xlsx").write_bytes(b"x")
    return source, tmp_path / "Ausgang"


def fetch(project, source, target):
    found, _ = engine.scan_folder(source, target)
    return history.add(project.files, found, project.excluded)


def test_structure_and_no_reimport(folders):
    source, target = folders
    found, other = engine.scan_folder(source, target)
    assert [str(r) for _, r in found] == ["a.xlsx", str(Path("2026/b.xlsx"))] and other == 1
    project = Project("p")
    assert fetch(project, source, target) == 2
    project = process(project, target)
    assert (target / "a.xlsx").exists() and (target / "2026" / "b.xlsx").exists()
    assert fetch(project, source, target) == 0
    assert {r.state() for r in project.files.values()} == {history.DONE}


def test_target_inside_source(folders):
    source, _ = folders
    target = source / "fertig"
    project = Project("p")
    fetch(project, source, target)
    project = process(project, target)
    (source / "Wiederhergestellt").mkdir()
    make(source / "Wiederhergestellt" / "a.xlsx", [["Name"], ["Max Müller"]])
    assert fetch(project, source, target) == 0


def test_changed_original_replaces_own_copy(folders):
    source, target = folders
    project = Project("p")
    fetch(project, source, target)
    project = process(project, target)
    make(source / "a.xlsx", [["Name"], ["Max Müller"], ["Tim Beispiel"]])
    project = process(project, target)
    assert len(grid(target / "a.xlsx")) == 3
    assert sorted(p.name for p in target.iterdir()) == ["2026", "a.xlsx"]


def test_edited_or_foreign_copy_is_never_overwritten(folders):
    source, target = folders
    project = Project("p")
    fetch(project, source, target)
    project = process(project, target)
    make(target / "a.xlsx", [["Name"], ["Person_001"], ["von Hand ergänzt"]])      # Kopie bearbeitet
    make(source / "a.xlsx", [["Name"], ["Max Müller"], ["Tim Beispiel"]])
    project = process(project, target)
    assert grid(target / "a.xlsx")[2] == ["von Hand ergänzt"]
    assert len(grid(target / "a (2).xlsx")) == 3
    # fremde Datei gleichen Namens
    make(source / "c.xlsx", [["Name"], ["Max Müller"]])
    make(target / "c.xlsx", [["fremd"]])
    fetch(project, source, target)
    process(project, target)
    assert grid(target / "c.xlsx") == [["fremd"]] and (target / "c (2).xlsx").exists()


def test_removed_file_stays_away_and_missing_folder(folders, tmp_path):
    source, target = folders
    project = Project("p")
    fetch(project, source, target)
    gone = next(iter(project.files))
    del project.files[gone]
    project.excluded.append(gone)
    assert fetch(project, source, target) == 0
    with pytest.raises(engine.FileProblem):
        engine.scan_folder(tmp_path / "weg", None)
