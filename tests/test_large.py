"""Große Tabellen: Die Rechenzeit darf nicht mit dem Quadrat der Zeilen oder Personen wachsen."""
import io
import time
from pathlib import Path

import openpyxl

from pseudo_app import engine, ui, xlsx_rewrite
from pseudo_app.project import Project, ProjectStore
from pseudo_app.resolver import Mentions, Resolver

from test_files import make
from test_ui import wait_for, window       # noqa: F401


def test_large_sheet_is_written_quickly(tmp_path):
    """20 000 Zeilen brauchten 8 Sekunden, in denen das ganze Fenster stillstand."""
    book = openpyxl.Workbook(write_only=True)
    sheet = book.create_sheet("Liste")
    for i in range(20_000):
        sheet.append([f"Name {i}", "Ulm", i])
    src = io.BytesIO()
    book.save(src)
    start = time.time()
    data, _ = xlsx_rewrite.rewrite(src.getvalue(), {"Liste": {f"A{i + 1}": f"Person_{i}" for i in range(20_000)}}, lambda text: text)
    assert time.time() - start < 4
    rows = list(openpyxl.load_workbook(io.BytesIO(data), read_only=True)["Liste"].iter_rows(values_only=True))
    assert len(rows) == 20_000 and rows[0] == ("Person_0", "Ulm", 0) and rows[-1] == ("Person_19999", "Ulm", 19_999)


def test_list_of_names_is_built_once(window, tmp_path, monkeypatch):       # noqa: F811
    """Das Namensverzeichnis wurde für jede Person neu erstellt: bei 6000 Personen über eine Minute Stillstand."""
    app, w = window
    w.store = ProjectStore.create("Groß", "geheim123")
    w.show_files()
    last = ["Aichinger", "Brandstetter", "Cordes", "Dorfner", "Eberle", "Forstner", "Gruber", "Ilgner", "Jost", "Kettler"]
    path = make(tmp_path / "a.xlsx", [["Name", "Geburtsdatum"]] + [[f"{f} {n}", ""] for f in ("Max", "Anna", "Paul") for n in last])
    w.files = [engine.load(path, Path("a.xlsx"), w.store.project)]
    w.show_columns()
    w.search_names()
    wait_for(app, lambda: ui.PAGES[w.stack.currentIndex()] == "review")
    calls, real = [], Project.key_index
    monkeypatch.setattr(Project, "key_index", lambda self: calls.append(1) or real(self))
    w.show_review()
    assert w.review.rowCount() == 30 and len(calls) == 1


def test_first_round_prepared_in_the_background():
    """Vorab gerechnet kommt dasselbe heraus, und nach den Antworten geht es normal weiter."""
    def resolver():
        m = Mentions()
        for name in ("Anna Kraus", "Anna Krause", "Anna Krauser"):
            m.add(name)
        return Resolver(Project("P"), m)
    plain, ready = resolver(), resolver().prepare()
    first = ready.open_questions()
    assert first and [q.raw for q in plain.open_questions()] == [q.raw for q in first]
    for _ in range(5):
        for q in first:
            ready.answer(None, q)
        if not (first := ready.open_questions()):
            break
    assert not ready.pending() and len(ready.project.persons) == 3
