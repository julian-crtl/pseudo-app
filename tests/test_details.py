"""Geburtsdaten, Telefon- und Versichertennummern."""
import csv
from datetime import datetime
from pathlib import Path

import pymupdf
import pytest
from docx import Document

from pseudo_app import details, engine, pdf
from pseudo_app.address import BAR, BLACK, CODE, KEEP
from pseudo_app.details import BIRTH, INSURANCE, PHONE, find, valid_kvnr
from pseudo_app.project import Project, ProjectStore

from conftest import TESTDATEN
from test_address import everything_zip, lines
from test_files import grid, make, run, undo
from test_pdf import black, everything, html_pdf

KVNR = "A123456780"         # amtliches Beispiel mit gültiger Prüfziffer


def project(mode, *kinds):
    return Project("p", detail_modes={k: mode for k in kinds or details.KINDS})


@pytest.mark.parametrize("text,kind,key", [
    ("geb. 14.08.1951", BIRTH, "1951-08-14"), ("geboren am 12. Mai 1951 in Köln", BIRTH, "1951-05-12"),
    ("Geburtsdatum\n12.05.1980", BIRTH, "1980-05-12"), ("Kostova (*14.08.1951)", BIRTH, "1951-08-14"),
    ("Tel. 0221 / 12345-67", PHONE, "02211234567"), ("+49 (0) 221 123456", PHONE, "0221123456"),
    ("Tel.: (0221) 12 34 56", PHONE, "0221123456"), ("erreichbar unter 0221-1234567", PHONE, "02211234567"),
    (f"AOK, {KVNR}", INSURANCE, KVNR), ("Vers.-Nr. A 123 456 780", INSURANCE, KVNR),
    ("SV-Nummer: 65 170839 J 003", INSURANCE, "65170839J003")])
def test_find(text, kind, key):
    assert [(k, y) for _, _, k, y in find(text)] == [(kind, key)]


@pytest.mark.parametrize("text", [
    "Aufnahme am 03.02.2024", "Ramipril 5 mg 1-0-1", "RR 120/80 mmHg", "PZN 01234567", "Fallnummer 0123/456789",
    "{00000000-0001-0000-0000-000000000000}", "A123456789", "50667 Köln", "IBAN DE02 1203 0000 0000 2020 51",
    "0800-1600 Uhr", "OPS 5-511.11", "vom 03.02. bis 11.02."])
def test_nothing_found(text):
    assert find(text) == []


def test_check_digit():
    assert valid_kvnr(KVNR) and not valid_kvnr("A123456789")


@pytest.fixture
def letter(tmp_path):
    d = Document()
    d.add_paragraph("Patientin Erika Beispiel, geb. 14.08.1951, wohnt in Fulda.")
    t = d.add_table(rows=2, cols=3)
    for c, (a, b) in enumerate((("Name", "Tim Lang"), ("Geburtsdatum", "02.02.1990"), ("Aufnahme", "03.02.2024"))):
        t.cell(0, c).text, t.cell(1, c).text = a, b
    d.add_paragraph(f"Tel. 0661 123456, Versichertennummer: {KVNR}")
    d.add_paragraph("Frau Beispiel (14. August 1951) wurde am 03.02.2024 aufgenommen. Rückruf: +49 661 123456.")
    d.save(tmp_path / "brief.docx")
    return tmp_path / "brief.docx"


def test_word(letter, tmp_path):
    p, res = run([letter], project(CODE), tmp_path / "a")
    out = lines(res[0].target)
    assert out[0].endswith("geb. Geburtsdatum_001, wohnt in Fulda.")
    assert "Geburtsdatum_002" in out and "03.02.2024" in out                    # Aufnahmedatum bleibt
    assert "Tel. Telefon_001, Versichertennummer: Versichertennr_001" in out
    assert "(Geburtsdatum_001) wurde am 03.02.2024 aufgenommen. Rückruf: Telefon_001." in out[-1]
    assert not res[0].hints
    back = lines(undo(res, p, tmp_path / "b")[0].target)
    assert "Tel. 0661 123456, Versichertennummer: A123456780" in back and "02.02.1990" in back
    p, res = run([letter], project(BLACK), tmp_path / "c")
    assert not p.details                                                        # Geschwärztes wird nicht gespeichert
    for gone in ("1951", "1990", "123456"):
        assert gone not in "\n".join(lines(res[0].target)), gone


def test_each_kind_has_its_own_choice(letter, tmp_path):
    _, res = run([letter], project(BLACK, PHONE), tmp_path / "a")
    text = "\n".join(lines(res[0].target))
    assert "14.08.1951" in text and KVNR in text and "0661" not in text and f"Tel. {BAR}" in text
    _, res = run([letter], project(KEEP), tmp_path / "b")
    assert "0661 123456" in "\n".join(lines(res[0].target))


def test_excel(tmp_path):
    rows = [["Name", "Geburtsdatum", "Telefon", "Versichertennummer", "Notiz", "Termin"],
            ["Max Müller", datetime(1980, 5, 12), "0221 123456", KVNR, "geb. 12.05.1980, Handy 0171 2345678", datetime(2024, 2, 3)],
            ["Eva Lang", "03.04.1985", 221987654, "B 555", None, datetime(2024, 2, 4)],
            ["Max Müller", datetime(1980, 5, 12), "+49 221 123456", KVNR, None, None]]
    p, res = run([make(tmp_path / "a.xlsx", rows)], project(CODE), tmp_path / "aus")
    out = grid(res[0].target)
    assert out[1][1] == out[3][1] == "Geburtsdatum_001" and out[2][1] == "Geburtsdatum_002"
    assert out[1][2] == out[3][2] == "Telefon_001" and out[1][3] == out[3][3] == "Versichertennr_001"
    assert out[2][2].startswith("Telefon_") and out[1][4].startswith("geb. Geburtsdatum_001, Handy Telefon_")
    assert out[1][5] == datetime(2024, 2, 3)                                    # Termin bleibt ein Datum
    raw = everything_zip(res[0].target)
    for gone in ("123456", "2345678", "987654", "1985"):
        assert gone not in raw, gone
    back = grid(undo(res, p, tmp_path / "z")[0].target)
    assert back[1][1] == "12.05.1980" and back[2][1] == "03.04.1985" and back[1][3] == KVNR


def test_csv(tmp_path):
    (tmp_path / "a.csv").write_text("Name;Geb.-Datum;Mobil\nMax Müller;12.05.1980;0171 2345678\n", encoding="utf-8")
    _, res = run([tmp_path / "a.csv"], project(BLACK), tmp_path / "aus")
    assert list(csv.reader(res[0].target.read_text("utf-8").splitlines(), delimiter=";"))[1][1:] == [BAR, BAR]


def test_pdf_table_column(tmp_path):
    src = TESTDATEN / "07_rechnung.pdf"
    p, res = run([src], project(CODE), tmp_path / "a")
    raw = everything(res[0].target)
    for gone in ("12.05.1980", "14.06.1995", "02.02.1990"):
        assert gone not in raw, gone
    assert "31.03.2024" in pymupdf.open(res[0].target)[0].get_text() and len(p.details) == 3
    _, res = run([src], project(BLACK), tmp_path / "b")
    where = pymupdf.open(src)[0].search_for("12.05.1980")[0]
    assert black(pymupdf.open(res[0].target)[0], where + (1, 3, -1, -3)) == 1.0


def test_scan(tmp_path):
    source = pymupdf.open(html_pdf(tmp_path / "t.pdf", "<p>Patient Tim Lang, geb. 14.08.1951</p><p>Tel. 0661 / 123456</p>"
                                                       "<p>Aufnahme am 03.02.2024 wegen Husten und Fieber.</p>"))
    out = pymupdf.open()
    page = out.new_page()
    page.insert_image(page.rect, stream=source[0].get_pixmap(dpi=200).tobytes("png"))
    out.save(tmp_path / "scan.pdf")
    _, res = run([tmp_path / "scan.pdf"], project(BLACK), tmp_path / "aus")
    text = "\n".join(b.text for b in pdf.read(res[0].target.read_bytes())[1])
    assert "1951" not in text and "123456" not in text and "03.02.2024" in text


def test_unticked_stays_and_is_remembered(letter, tmp_path):
    first = project(CODE)
    scan = engine.Scan([engine.load(letter, Path("brief.docx"), first)], first)
    resolver = scan.resolver()
    while q := resolver.next_question():
        resolver.answer(q.candidates[0][0].id)
    keep = f"{PHONE}|0661123456"
    scan.details.finish({keep})
    res = engine.pseudonymize(scan, resolver.project, tmp_path / "a")
    text = "\n".join(lines(res[0].target))
    assert "Tel. 0661 123456" in text and "1951" not in text and not res[0].hints
    again = engine.Scan([engine.load(letter, Path("brief.docx"), resolver.project)], resolver.project)
    again.resolver()
    assert again.details.skipped == {keep}


def test_same_number_across_files_and_storage(letter, tmp_path):
    store = ProjectStore.create("Praxis", "geheim123")
    store.project.detail_modes = {PHONE: CODE}
    store.project, _ = run([letter], store.project, tmp_path / "a")
    store.save()
    assert b"0661" not in store.path.read_bytes()
    p = ProjectStore.open(store.path, "geheim123").project
    other = make(tmp_path / "b.xlsx", [["Name", "Telefon"], ["Eva Lang", "0661/99887766"], ["Tim Lang", "0661-123456"]])
    p, res = run([other], p, tmp_path / "b")
    assert [r[1] for r in grid(res[0].target)[1:]] == ["Telefon_002", "Telefon_001"]


def test_only_year(letter, tmp_path):
    p, res = run([letter], project(details.YEAR, BIRTH), tmp_path / "a")
    out = lines(res[0].target)
    assert out[0].endswith("geb. 1951, wohnt in Fulda.") and "1990" in out and "(1951) wurde am 03.02.2024" in out[-1]
    assert "14.08" not in "".join(out) and not p.details and not res[0].hints
    rows = [["Name", "Geburtsdatum"], ["Max Müller", datetime(1980, 5, 12)], ["Eva Lang", "03.04.85"]]
    _, res = run([make(tmp_path / "a.xlsx", rows)], project(details.YEAR, BIRTH), tmp_path / "b")
    assert [r[1] for r in grid(res[0].target)[1:]] == ["1980", "1985"]
    _, res = run([TESTDATEN / "07_rechnung.pdf"], project(details.YEAR, BIRTH), tmp_path / "c")
    text = pymupdf.open(res[0].target)[0].get_text()
    assert "1995" in text and "14.06" not in everything(res[0].target)
