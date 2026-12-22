import os
import shutil
from pathlib import Path

import pytest

from pseudo_app import engine, history
from pseudo_app.history import CHANGED, DONE, FAILED, LEAK, NO_COPY, NO_SOURCE, OPEN
from pseudo_app.project import Project, ProjectStore

from test_files import make


@pytest.fixture
def done(tmp_path):
    """Eine verarbeitete Datei: (Projekt, Eintrag, Original)"""
    src = make(tmp_path / "a.xlsx", [["Name"], ["Max Müller"], ["Eva Lang"]])
    project = Project("p")
    history.add(project.files, [(src, Path("a.xlsx"))])
    entry = project.files[history.key(src)]
    assert entry.state() == OPEN
    file = engine.load(src, Path("a.xlsx"), project)
    file.manual = {0: [(1, 2, 3, 4)]}
    resolver = (scan := engine.Scan([file], project)).resolver()
    assert resolver.next_question() is None
    result = engine.pseudonymize(scan, resolver.project, tmp_path / "aus")[0]
    history.record(project.files, result, file)
    return project, entry, src


def test_states(done):
    project, entry, src = done
    assert entry.state() == DONE and entry.persons == 2 and entry.when
    os.utime(src, (1, 1))                               # nur Zeitstempel anders
    assert entry.state() == DONE
    make(src, [["Name"], ["Max Müller"], ["Neue Person"]])
    assert entry.state() == CHANGED
    src.unlink()
    assert entry.state() == NO_SOURCE


def test_missing_copy_and_leak(done):
    _, entry, _ = done
    entry.leaks = 1
    assert entry.state() == LEAK
    Path(entry.target).unlink()
    assert entry.state() == NO_COPY


def test_failed_file(tmp_path):
    bad = tmp_path / "kaputt.xlsx"
    bad.write_bytes(b"x")
    project = Project("p")
    history.add(project.files, [(bad, Path("kaputt.xlsx"))])
    history.record(project.files, engine.FileResult(bad, error="beschädigt"))
    assert project.files[history.key(bad)].state() == FAILED


def test_copies_are_not_added(done, tmp_path):
    project, entry, src = done
    found, _ = engine.collect_paths([tmp_path])
    assert len(found) == 2 and history.add(project.files, found) == 0
    shutil.copy(src, tmp_path / "b.xlsx")
    assert history.add(project.files, engine.collect_paths([tmp_path])[0]) == 1


def test_saved_encrypted(done):
    project, entry, _ = done
    store = ProjectStore.create("Geschäft1", "geheim123")
    store.project = project
    store.save()
    assert b"a.xlsx" not in store.path.read_bytes()
    again = ProjectStore.open(store.path, "geheim123").project.files
    assert list(again.values()) == [entry] and entry.manual == {"0": [[1, 2, 3, 4]]}
