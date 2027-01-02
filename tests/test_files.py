import csv
import hashlib
import io
import zipfile
from datetime import date
from pathlib import Path

import openpyxl
import pytest
import xlwt

from pseudo_app import engine
from pseudo_app.project import Project

from conftest import TESTDATEN


TABLES = [TESTDATEN / n for n in ("01_kunden_einfach.xlsx", "02_mitarbeiter_schreibweisen_Max_Müller.xlsx",
                                  "03_teilnehmer_international.xlsx")]


def run(inputs, project, folder, style="code"):
    paths, _ = engine.collect_paths(inputs)
    files = [engine.load(p, r, project) for p, r in paths]
    scan = engine.Scan(files, project)
    resolver = scan.resolver()
    while q := resolver.next_question():
        resolver.answer(None if q.same_name else q.candidates[0][0].id)
    resolver.project.style = style
    return resolver.project, engine.pseudonymize(scan, resolver.project, folder)


def undo(results, project, folder):
    files = [engine.load(r.target, Path(r.target.name), project) for r in results]
    return engine.restore(files, project, folder)


def grid(path, sheet=0):
    return [list(r) for r in openpyxl.load_workbook(path).worksheets[sheet].iter_rows(values_only=True)]


def everything(path) -> str:
    with zipfile.ZipFile(path) as z:
        return "\n".join(z.read(n).decode("utf-8", "ignore") for n in z.namelist())


@pytest.mark.parametrize("style", ["code", "fake"])
def test_testdaten(tmp_path, style):
    before = {p: hashlib.sha256(p.read_bytes()).digest() for p in TABLES}
    project, results = run(TABLES, Project("p"), tmp_path / "aus", style)
    assert before == {p: hashlib.sha256(p.read_bytes()).digest() for p in before}
    assert len(results) == 3 and len(project.persons) == 16
    for r in results:
        assert not r.error and not r.leaks
        text = everything(r.target) + r.target.name
        for name in ("Schmidt", "Köhler", "Koehler", "Wagner", "Hoffmann", "von der Heide", "Vogt",
                     "Kowalski", "García", "Garcia", "Yılmaz", "Yilmaz", "Brien", "Iwanowa", "Max M", "max.m"):
            assert name not in text, (r.target.name, name)
    # Die einzige bewusst stehen gelassene Stelle ("Herr Müller", mehrdeutig) wird gemeldet.
    assert [h for r in results for h in r.hints] == [
        "Blatt „Team Nord“, Zelle D8: Nachname „Müller“ kommt noch vor."]
    # Gleiche Person = gleiches Pseudonym über Dateien hinweg
    max_ = project.pseudonym(1)
    assert grid(results[0].target)[1][0] == grid(results[1].target)[4][0] == max_
    assert grid(results[2].target, 1)[5][0] == max_
    # Diagramm, Formel, Datum bleiben erhalten
    ws = openpyxl.load_workbook(results[1].target).worksheets[0]
    assert len(ws._charts) == 1 and ws["F5"].value == "=COUNTA(A5:A8)"
    assert ws["G5"].value == f'=COUNTIF(A5:A8,"{max_}")'
    assert ws["B5"].value.date() == date(1980, 5, 12)
    back = undo(results, project, tmp_path / "zurueck")
    assert grid(back[0].target) == grid(TESTDATEN / "01_kunden_einfach.xlsx")
    assert grid(back[2].target, 2)[3][0] == "Anna Schmidt und Peter Wagner"


def make(path, rows, **sheets):
    wb = openpyxl.Workbook()
    for r in rows:
        wb.active.append(r)
    wb.save(path)
    return path


@pytest.mark.parametrize("style", ["code", "fake"])
@pytest.mark.parametrize("last", ["Nachname", "Name"])
def test_split_columns(tmp_path, style, last):
    rows = [["Vorname", last, "Ort"], ["Max", "Müller", "Köln"], ["Anna", "Müller", "Bonn"],
            [None, "Schulze", "Ulm"]]
    src = make(tmp_path / "a.xlsx", rows)
    other = make(tmp_path / "b.xlsx", [["Name"], ["Müller, Max"]])
    project, res = run([src, other], Project("p"), tmp_path / "aus", style)
    assert not any(r.leaks or r.hints or r.error for r in res)
    out = grid(res[0].target)
    assert out[1][1] == project.pseudonym(1, "last") != out[2][1]
    assert grid(res[1].target)[1][0] == project.pseudonym(1)
    assert grid(undo(res, project, tmp_path / "z")[0].target) == rows


def test_second_run_same_pseudonym_and_no_double(tmp_path):
    a = make(tmp_path / "a.xlsx", [["Name"], ["Max Müller"]])
    b = make(tmp_path / "b.xlsx", [["Name"], ["Eva Lang"], ["Max Müller"]])
    project, first = run([a], Project("p"), tmp_path / "aus")
    project, second = run([b], project, tmp_path / "aus")
    assert grid(first[0].target)[1][0] == grid(second[0].target)[2][0] == "Person_001"
    project, again = run([second[0].target], project, tmp_path / "aus2")
    assert len(project.persons) == 2 and grid(again[0].target) == grid(second[0].target)
    _, repeat = run([a], project, tmp_path / "aus")
    assert repeat[0].target.name == "a (2).xlsx"


@pytest.mark.parametrize("encoding,delimiter", [("cp1252", ";"), ("utf-8-sig", ","), ("utf-8", "\t")])
def test_csv(tmp_path, encoding, delimiter):
    rows = [["Nr", "Name", "Notiz"], ["1", "Müller, Max", "ruft Anna Schäfer an"], ["2", "Anna Schäfer", ""]]
    buf = io.StringIO()
    csv.writer(buf, delimiter=delimiter).writerows(rows)
    src = tmp_path / "liste.csv"
    src.write_bytes(buf.getvalue().encode(encoding))
    _, res = run([src], Project("p"), tmp_path / "aus")
    assert not res[0].error and not res[0].leaks
    out = list(csv.reader(io.StringIO(res[0].target.read_bytes().decode(encoding), newline=""),
                          delimiter=delimiter))
    codes = {out[1][1], out[2][1]}
    assert codes == {"Person_001", "Person_002"} and out[1][2] == f"ruft {out[2][1]} an"


def test_xls(tmp_path):
    wb = xlwt.Workbook()
    ws = wb.add_sheet("Alt")
    for c, v in enumerate(["Name", "Geburtsdatum"]):
        ws.write(0, c, v)
    ws.write(1, 0, "Max Müller")
    ws.write(1, 1, date(1980, 5, 12), xlwt.easyxf(num_format_str="DD.MM.YYYY"))
    wb.save(str(tmp_path / "alt.xls"))
    _, res = run([tmp_path / "alt.xls"], Project("p"), tmp_path / "aus")
    out = grid(res[0].target)
    assert res[0].target.name == "alt.xlsx"
    assert out[1][0] == "Person_001" and out[1][1].date() == date(1980, 5, 12)


def test_hidden_places(tmp_path):
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Max Müller"
    ws.append(["Name"])
    ws.append(["Max Müller"])
    ws.oddHeader.left.text = "Akte Max Müller"
    ws.auto_filter.ref = "A1:A2"
    ws.auto_filter.add_filter_column(0, ["Max Müller"])
    other = wb.create_sheet("Verweis")
    other["A1"] = "='Max Müller'!A2"
    other["A2"].hyperlink = "mailto:max.mueller@example.com"
    wb.save(tmp_path / "x.xlsx")
    _, res = run([tmp_path / "x.xlsx"], Project("p"), tmp_path / "aus")
    text = everything(res[0].target).lower()
    assert not res[0].leaks and not res[0].hints
    assert "müller" not in text and "mueller" not in text
    book = openpyxl.load_workbook(res[0].target)
    assert book["Verweis"]["A1"].value == "='Person_001'!A2"


def test_check_reports_remaining_names(tmp_path):
    project, _ = run([make(tmp_path / "a.xlsx", [["Name"], ["Max Müller"]])], Project("p"), tmp_path / "aus")
    texts = engine._csv_texts([["Max Müller"], ["m.mueller@example.com"]])
    leaks, hints = engine.check(texts, Path("x.csv"), project, {1})
    assert len(leaks) == 1 and any("mueller" in h for h in hints)


def test_ignored_and_placeholder(tmp_path):
    src = make(tmp_path / "a.xlsx", [["Name"], ["Max Müller"], ["unbekannt"], ["-"], ["Zwischensumme"]])
    files = [engine.load(src, Path("a.xlsx"), Project("p"))]
    scan = engine.Scan(files, Project("p"))
    r = scan.resolver()
    assert r.next_question() is None and len(r.project.persons) == 2
    r.exclude({p.id for p in r.project.persons.values() if p.display == "Zwischensumme"})
    res = engine.pseudonymize(scan, r.project, tmp_path / "aus")
    assert [x[0] for x in grid(res[0].target)] == ["Name", "Person_001", "unbekannt", "-", "Zwischensumme"]


def test_bad_files(tmp_path):
    (tmp_path / "kaputt.xlsx").write_bytes(b"kein Excel")
    (tmp_path / "geschuetzt.xlsx").write_bytes(b"\xd0\xcf\x11\xe0" + b"\0" * 600)
    for name, word in (("kaputt.xlsx", "beschädigt"), ("geschuetzt.xlsx", "Passwort")):
        with pytest.raises(engine.FileProblem, match=word):
            engine.load(tmp_path / name, Path(name), Project("p"))


def test_namesakes_file(tmp_path):
    _, res = run([TESTDATEN / "04_namensvettern.xlsx"], Project("p"), tmp_path)
    one, two = grid(res[0].target, 0), grid(res[0].target, 1)
    assert one[1][0] != two[1][0] and one[2][0] == two[2][0]


def test_saving_next_to_originals_uses_subfolder(tmp_path):
    src = make(tmp_path / "a.xlsx", [["Name"], ["Max Müller"]])
    _, res = run([src], Project("p"), tmp_path)
    assert res[0].target == tmp_path / "Pseudonymisiert" / "a.xlsx"


def test_double_surname_without_first_name(tmp_path):
    """"Schmidt" in einer Zeile, "Müller-Schmidt" in einer anderen: brach mit "tuple index out of range" ab."""
    rows = [["Nachname", "Ort"], ["Müller-Schmidt", "Ulm"], ["Schmidt", "Köln"], ["Schmidt", "Köln"], ["Weber", "Bonn"]]
    project, results = run([make(tmp_path / "a.xlsx", rows)], Project("p"), tmp_path / "aus")
    assert not results[0].error and not results[0].leaks
    names = [r[0] for r in grid(results[0].target)[1:]]
    assert names[1] == names[2] and not {"Müller-Schmidt", "Schmidt", "Weber"} & set(names)
    assert grid(undo(results, project, tmp_path / "zurueck")[0].target)[1][0] in ("Müller-Schmidt", "Schmidt")
