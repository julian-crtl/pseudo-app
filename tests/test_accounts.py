"""Bankverbindungen und zerteilter Verwendungszweck (StarMoney-Export). Alle Daten sind erfunden."""
import csv

import pymupdf
import pytest

from pseudo_app import details, engine, tables
from pseudo_app.address import BLACK, CODE
from pseudo_app.details import ACCOUNT, BANK, CREDITOR, MANDATE, find
from pseudo_app.project import Project

from test_files import grid, make, run, undo
from test_pdf import everything, html_pdf

IBAN, KEY = "DE89 3704 0044 0532 0130 00", "DE370400440532013000"
HEAD = "Saldo;AgBlz;AgKto;AgName1;Betrag;VWZ1;VWZ2;VWZ3;BuchDatum;Kategorie;ID;QkBIC;QkIBAN".split(";")
ROWS = [["1000,00", "37040044", "532013000", "Erika Beispiel", "85,40", "Rechnung 4711 Behandlung vo", "m 03.02. Kind, geb. am Tag:",
         "geb.", "05.02.2026", "Praxis", "1", "COBADEFFXXX", IBAN.replace(" ", "")],
        ["900,00", "", "DE02120300000000202051", "Max Aichinger", "-49,95", "Mobilfunk Kundenkonto 12345", "IBAN DE02 1203 0000 0000 20",
         "20 51 Erika Beispiel", "06.02.2026", "Telefon", "2", "COBADEFFXXX", IBAN.replace(" ", "")],
        ["850,00", "", "", "Max Aichinger", "50,00", "Miete, Geburtstag Kind geb.", "14.08.2015 Danke Erika Beis", "piel",
         "07.02.2026", "", "3", "COBADEFFXXX", IBAN.replace(" ", "")]]


@pytest.mark.parametrize("text,want", [
    (f"IBAN: {IBAN}, BIC: COBADEFFXXX", [(ACCOUNT, KEY), (BANK, "COBADEFFXXX")]),
    ("DE89370400440532013000 COBADEFF", [(ACCOUNT, KEY), (BANK, "COBADEFFXXX")]),
    ("AT61 1904 3002 3457 3201 bei Erste", [(ACCOUNT, "AT611904300234573201")]),
    ("Konto 532013000, BLZ 370 400 44", [(ACCOUNT, "532013000"), (BANK, "37040044")]),
    ("Kreditkarte 4111 1111 1111 1111", [(ACCOUNT, "4111111111111111")]),
    ("EREF+4711MREF+M-2024-001CRED+DE98ZZZ09999999999SVWZ+Miete", [(MANDATE, "M-2024-001"), (CREDITOR, "DE98ZZZ09999999999")]),
    ("IBAN DE89 3704 0044 0532 0130 01", [(ACCOUNT, "DE370400440532013001")]),         # beschriftet, aber vertippt
    ("Zahlung an DE89 3704 0044 0532 0130 01", [(ACCOUNT, "DE370400440532013001")]),   # vertippt, sieht aber eindeutig so aus
    ("an DE89 3704 0044\n0532 0130 00 bitte", [(ACCOUNT, KEY)]), ("an DE893704004\n40532013000", [(ACCOUNT, KEY)]),
    ("Bankleitzahl 370 400\n44", [(BANK, "37040044")]), ("Kreditkarte 4111 1111\n1111 1111", [(ACCOUNT, "4111111111111111")])])
def test_find(text, want):
    assert [(k, y) for _, _, k, y in find(text)] == want


@pytest.mark.parametrize("text", [
    "Konto 4400 Erlöse", "Kontostand 1000,00 EUR", "DE12345", "RECHNUNG 2024", "Kundenkonto 12345", "Kontonummer unbekannt",
    "1234 5678 9012 3456", "USt-IdNr. DE123456789\n2024 5566 1122", "Konto 12\n2024 Seiten 14", "Konto 123456,50", "Rechnung DE4711-2024"])
def test_nothing_found(text):
    assert find(text) == []


def project(mode, **more):
    return Project("p", detail_modes={ACCOUNT: mode, **more})


@pytest.fixture
def export(tmp_path):
    path = tmp_path / "umsaetze.csv"
    path.write_text("".join(";".join(f'"{x}"' for x in row) + "\r\n" for row in [HEAD] + ROWS), "cp1252", newline="")
    return path


def run_text(inputs, project, folder):
    """Wie run(), aber der Verwendungszweck bleibt und wird durchsucht."""
    project.column_rules = {f"bank:vwz{n}": tables.NONE for n in (1, 2, 3)}
    return run(inputs, project, folder)


def read(path):
    return list(csv.reader(path.read_text("cp1252").splitlines(), delimiter=";"))


def test_starmoney_export(export, tmp_path):
    p, res = run_text([export], project(CODE, birth=CODE), tmp_path / "a")
    out = read(res[0].target)
    col = HEAD.index
    own = out[1][col("QkIBAN")]
    assert own == out[1][col("AgKto")] and own.startswith("Konto_")             # Konto + BLZ = passende IBAN
    assert out[2][col("AgKto")] == out[2][col("VWZ2")].removeprefix("IBAN ") != own
    assert out[2][col("VWZ3")].strip() == out[1][col("AgName1")]                # Name hinter der zerteilten IBAN
    assert out[3][col("VWZ2")].startswith("Geburtsdatum_001 Danke Person_") and out[3][col("VWZ3")] == ""
    for name in ("Betrag", "BuchDatum", "Kategorie", "ID", "Saldo"):            # Auswertbares bleibt
        assert [r[col(name)] for r in out[1:]] == [r[col(name)] for r in ROWS]
    raw = res[0].target.read_bytes()
    assert raw.startswith(b'"Saldo";"AgBlz"') and raw.count(b"\r\n") == 4     # Aufbau wie im Original
    for gone in (b"DE02", b"2020", b"532013", b"COBA", b"Beis", b"piel", b"14.08"):
        assert gone not in raw, gone
    assert not res[0].leaks and not res[0].hints
    back = read(undo(res, p, tmp_path / "b")[0].target)
    assert back[2][col("AgKto")] == "DE02120300000000202051"


def test_black(export, tmp_path):
    p, res = run([export], project(BLACK), tmp_path / "a")
    assert not p.details and b"Konto_" not in res[0].target.read_bytes() and b"DE89" not in res[0].target.read_bytes()


def test_off_by_default(export, tmp_path):
    _, res = run([export], Project("p"), tmp_path / "a")
    assert b"DE02120300000000202051" in res[0].target.read_bytes()


def test_excel_and_ledger_accounts(tmp_path):
    rows = [["Name", "Konto", "IBAN", "Mandatsreferenz"], ["Max Aichinger", 4400, IBAN, "M-1"], ["Eva Lang", 1200, IBAN, "M-2"]]
    _, res = run([make(tmp_path / "a.xlsx", rows)], project(CODE), tmp_path / "aus")
    out = grid(res[0].target)
    assert [r[1] for r in out[1:]] == [4400, 1200]                              # Buchungskonten bleiben
    assert out[1][2] == out[2][2] == "Konto_001" and [r[3] for r in out[1:]] == ["Mandat_001", "Mandat_002"]


def test_pdf_statement(tmp_path):
    src = html_pdf(tmp_path / "a.pdf", f"<p>Kontoauszug</p><p>IBAN {IBAN} BIC COBADEFFXXX</p><p>Betrag 85,40 EUR</p>")
    _, res = run([src], project(CODE), tmp_path / "aus")
    raw = everything(res[0].target)
    assert "0532" not in raw and "COBADEFF" not in raw
    assert "Konto_001" in pymupdf.open(res[0].target)[0].get_text() and "85,40" in raw


def test_quotes_only_where_they_were(tmp_path):
    (tmp_path / "a.csv").write_text("Name;Ort\nMax Aichinger;Ulm\n", "utf-8")
    assert not tables.read_csv(tmp_path / "a.csv")[1].quoted
    _, res = run([tmp_path / "a.csv"], Project("p"), tmp_path / "aus")
    assert res[0].target.read_text("utf-8") == "Name;Ort\nPerson_001;Ulm\n"


def test_remaining_is_reported(tmp_path):
    p = project(CODE)
    scan = engine.Scan([], p)
    scan.details = details.DetailBook(p)
    _, hints = engine.check([("Text", f"IBAN {IBAN}")], tmp_path, p, set(), scan)
    assert any("Konto" in h for h in hints)
