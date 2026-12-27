"""Adressen erkennen, ersetzen, schwärzen, wiederherstellen."""
from pathlib import Path

import pymupdf
import pytest
from docx import Document

from pseudo_app import address, docx, engine
from pseudo_app.address import BLACK, CODE, KEEP, find
from pseudo_app.project import Project, ProjectStore

from conftest import TESTDATEN
from test_files import grid, make, run, undo
from test_pdf import black, everything


@pytest.mark.parametrize("text,want", [
    ("Schäferstraße 12\n61348 Bad Homburg", ("Schäferstraße 12", "61348", "Bad Homburg")),
    ("wohnt in der Berliner Str. 12a in 10115 Berlin.", ("Berliner Str. 12a", "10115", "Berlin")),
    ("An der alten Mühle 4, 83022 Rosenheim", ("An der alten Mühle 4", "83022", "Rosenheim")),
    ("Lindenhof 3, 60311 Frankfurt am Main", ("Lindenhof 3", "60311", "Frankfurt am Main")),
    ("Straße des 17. Juni 135, 10623 Berlin", ("Straße des 17. Juni 135", "10623", "Berlin")),
    ("Postfach 12 34, 79098 Freiburg im Breisgau", ("Postfach 12 34", "79098", "Freiburg im Breisgau")),
    ("Mariahilfer Straße 45, 1060 Wien", ("Mariahilfer Straße 45", "1060", "Wien")),
    ("Patient Tim Lang, Am Rain 14, 82131 Gauting", ("Am Rain 14", "82131", "Gauting")),
    ("Max-Müller-Straße 9", ("Max-Müller-Straße 9", "", "")), ("50667 Köln", ("", "50667", "Köln"))])
def test_find(text, want):
    assert [(f.street_text, f.plz, f.city) for f in find(text)] == [want]


@pytest.mark.parametrize("text", [
    "Heparin 10000 Einheiten", "Der Weg 3 km weit", "Am Montag 14 Uhr", "Im Januar 12 Patienten", "Ring 5 mm",
    "Platz 3 im Ranking", "Die Schäferstraße wurde gesperrt", "2024 Operation", "Leukozyten 12000 Zellen", "AZ 12345 Müller"])
def test_no_address(text):
    assert find(text) == []


def project(mode, style="code"):
    return Project("p", style=style, address_mode=mode)


@pytest.fixture
def letter(tmp_path):
    d = Document()
    d.sections[0].header.paragraphs[0].text = "Praxis Dr. Sonnfeld, Marktweg 1, 50667 Köln"
    for line in ("Frau", "Erika Beispiel", "Max-Müller-Straße 9", "61348 Bad Homburg",
                 "Frau Beispiel ist in die Max-Müller-Str. 9 gezogen. Clexane 40 mg, 10000 Einheiten."):
        d.add_paragraph(line)
    d.save(tmp_path / "brief.docx")
    return tmp_path / "brief.docx"


def lines(path):
    return [b.text for b in docx.read(Path(path).read_bytes())]


def test_word_keep_code_black(letter, tmp_path):
    _, res = run([letter], project(KEEP), tmp_path / "a")
    assert "Max-Müller-Straße 9" in lines(res[0].target)
    p, res = run([letter], project(CODE), tmp_path / "b")
    out = lines(res[0].target)
    assert not res[0].hints and not res[0].leaks
    home = next(a.id for a in p.addresses.values() if a.city == "Bad Homburg")
    assert f"Straße_{home:03d}" in out and f"Ort_{home:03d}" in out and len(p.addresses) == 2
    assert any(f"in die Straße_{home:03d} gezogen. Clexane 40 mg, 10000 Einheiten." in t for t in out)
    p, res = run([letter], project(BLACK), tmp_path / "c")
    out = lines(res[0].target)
    assert address.BAR in out and not p.addresses                # nichts davon wird gespeichert
    assert "Homburg" not in everything_zip(res[0].target) and "Marktweg" not in everything_zip(res[0].target)


def everything_zip(path):
    import zipfile
    with zipfile.ZipFile(path) as z:
        return "".join(z.read(n).decode("utf-8", "ignore") for n in z.namelist())


@pytest.mark.parametrize("style", ["code", "fake"])
def test_restore_word(letter, tmp_path, style):
    p, res = run([letter], project(CODE, style), tmp_path / "a", style)
    assert "Homburg" not in everything_zip(res[0].target)
    back = lines(undo(res, p, tmp_path / "b")[0].target)
    assert back[1:5] == lines(letter)[1:5] or "Max-Müller-Straße 9" in back and "61348 Bad Homburg" in back
    assert any("Marktweg 1, 50667 Köln" in t for t in back)


@pytest.mark.parametrize("style", ["code", "fake"])
@pytest.mark.parametrize("as_number", [True, False])
def test_excel_columns(tmp_path, style, as_number):
    rows = [["Name", "Straße", "PLZ", "Ort", "Notiz"],
            ["Max Müller", "Lindenweg 3", 50667 if as_number else "50667", "Köln", "früher Seeallee 4, 78462 Konstanz"],
            ["Eva Lang", "Lindenweg 3", 50667 if as_number else "50667", "Köln", None],
            ["Tim Ohne", None, None, None, None]]
    p, res = run([make(tmp_path / "a.xlsx", rows)], project(CODE, style), tmp_path / "aus", style)
    out = grid(res[0].target)
    assert out[1][1:4] == out[2][1:4] and out[1][1] != "Lindenweg 3" and len(p.addresses) == 2
    raw = everything_zip(res[0].target)
    for gone in ("Lindenweg", "50667", "Köln", "Seeallee", "Konstanz"):
        assert gone not in raw, gone
    back = grid(undo(res, p, tmp_path / "z")[0].target)
    assert back[1][1] == "Lindenweg 3" and str(back[1][2]) == "50667" and back[1][3] == "Köln"
    assert back[1][4] == rows[1][4]


def test_excel_full_address_column_and_place_only(tmp_path):
    rows = [["Name", "Anschrift"], ["Max Müller", "Haus Seeblick, Insel Mainau"], ["Eva Lang", "Lindenweg 3, 50667 Köln"]]
    _, res = run([make(tmp_path / "a.xlsx", rows)], project(BLACK), tmp_path / "aus")
    assert [r[1] for r in grid(res[0].target)] == ["Anschrift", address.BAR, f"{address.BAR}, {address.BAR}"]
    rows = [["Name", "Ort"], ["Max Müller", "Filiale Köln"]]     # "Ort" allein ist keine Adresse
    _, res = run([make(tmp_path / "b.xlsx", rows)], project(BLACK), tmp_path / "aus")
    assert grid(res[0].target)[1][1] == "Filiale Köln"


def test_pdf(tmp_path):
    src = TESTDATEN / "07_rechnung.pdf"
    p, res = run([src], project(CODE), tmp_path / "a")
    text = pymupdf.open(res[0].target)[0].get_text()
    assert "Schäferstraße" not in everything(res[0].target) and "Homburg" not in everything(res[0].target)
    assert "Straße_001" in text and "Ort_001" in text and "12.05.1980" in text and "1.250,00" in text
    _, res = run([src], project(BLACK), tmp_path / "b")
    page = pymupdf.open(res[0].target)[0]
    where = pymupdf.open(src)[0].search_for("Schäferstraße 12")[0]
    assert "_001\n61" not in page.get_text() and "Straße_" not in page.get_text()
    assert black(page, where + (1, 3, -1, -3)) == 1.0            # ganz schwarz, ohne Schrift


def test_scan(tmp_path):
    _, res = run([TESTDATEN / "08_scan.pdf"], project(BLACK), tmp_path / "a")
    from pseudo_app import pdf
    text = "\n".join(b.text for b in pdf.read(res[0].target.read_bytes())[1])
    assert "Lindenweg" not in text and "50667" not in text and "Kündigung" in text


def test_unticked_address_stays_and_is_remembered(letter, tmp_path):
    first = project(CODE)
    scan = engine.Scan([engine.load(letter, Path("brief.docx"), first)], first)
    resolver = scan.resolver()
    while q := resolver.next_question():
        resolver.answer(q.candidates[0][0].id)
    praxis = next(a.id for a in scan.book.entries.values() if a.city == "Köln")
    home = next(a.id for a in scan.book.entries.values() if a.city == "Bad Homburg")
    scan.book.finish({home})                                    # Straße und Ort in eigenen Absätzen
    res = engine.pseudonymize(scan, resolver.project, tmp_path / "c")
    assert "61348 Bad Homburg" in lines(res[0].target) and not res[0].hints
    scan.book.finish({praxis})
    res = engine.pseudonymize(scan, resolver.project, tmp_path / "a")
    out = "\n".join(lines(res[0].target))
    assert "Marktweg 1, 50667 Köln" in out and "Homburg" not in out and not res[0].hints
    again = engine.Scan([engine.load(letter, Path("brief.docx"), resolver.project)], resolver.project)
    again.resolver()
    assert again.book.skipped == {praxis}


def test_own_output_is_not_replaced_again(letter, tmp_path):
    p, res = run([letter], project(CODE, "fake"), tmp_path / "a", "fake")
    count = len(p.addresses)
    p, again = run([res[0].target], p, tmp_path / "b", "fake")
    assert len(p.addresses) == count


def test_saved_in_project():
    store = ProjectStore.create("Praxis", "geheim123")
    store.project.address_mode = CODE
    address.Book(store.project, CODE).learn("Lindenweg 3", "50667", "Köln")
    store.save()
    assert b"Lindenweg" not in store.path.read_bytes()
    again = ProjectStore.open(store.path, "geheim123").project
    assert again.addresses[1].display == "Lindenweg 3, 50667 Köln" and again.next_address == 2


@pytest.mark.parametrize("text,street", [
    ("wohnhaft Bült 3, 48143 Münster", "Bült 3"), ("Neubrückenstraße 12 / 48143 Münster", "Neubrückenstraße 12"), ("Kirchweg 5 • 48143 Münster", "Kirchweg 5"),
    ("am 3. Mai 2024, 48143 Münster", ""), ("Termin in Raum 4, 48143 Münster", "")])
def test_street_before_the_town(text, street):
    assert [(f.street_text, f.plz) for f in address.find(text)] == [(street, "48143")]


@pytest.mark.parametrize("text,want", [
    ("wohnhaft Musterweg 5, 48143\nMünster", ("Musterweg 5", "48143", "Münster")), ("wohnhaft Am Alten\nMarkt 12, 50667 Köln", ("Am Alten Markt 12", "50667", "Köln")),
    ("Herr Klein\nMusterweg 5\n48143 Münster", ("Musterweg 5", "48143", "Münster"))])
def test_address_across_lines(text, want):
    assert [(f.street_text.replace("\n", " "), f.plz, f.city) for f in address.find(text)] == [want]
