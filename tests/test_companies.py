"""Firmengruppen, eigene Regeln, Spalten entfernen, Verwendungszweck durchsuchen. Alles erfunden."""
import csv
from pathlib import Path

import pytest
from docx import Document

from pseudo_app import companies, engine
from pseudo_app.companies import Rule, clean_group, is_company, keyword_group
from pseudo_app.names import parse_name
from pseudo_app.project import Project, ProjectStore
from pseudo_app.tables import COMPANY, REMOVE, TEXT

from test_address import everything_zip, lines
from test_files import grid, make, run, undo

HEAD = ["AgKto", "AgName1", "Betrag", "VWZ1", "VWZ2", "VWZ3", "BuchDatum", "Kategorie", "Kommentar"]


def booking(name, amount, purpose, category="", comment=""):
    parts = [purpose[i:i + 27].strip() for i in range(0, 81, 27)]
    return ["DE89370400440532013000", name, amount, *parts, "05.02.2026", category, comment]


ROWS = [booking("Erika Sommerfeld", "85,40", "Rechnung 4711 Behandlung vom 03.02. für Tim Sommerfeld", "Praxis", "Rückruf Max Aichinger"),
        booking("Vattenfall Europe Sales GmbH", "-49,95", "Abschlag Vertragskonto 12345 Vattenfall Europe Sales"),
        booking("VATTENFALL EUROPE SALES GMBH", "-51,00", "ABSCHLAG MÄRZ"),
        booking("Huber Heizungsbau GmbH", "-500,00", "Wartung Aktenzeichen AZ-77/2026 Danke", "Haus & Hof"),
        booking("AICHINGER MAX U. ANNA", "50,00", "MIETE FEBRUAR AN HERRN PETER OSTERLOH"),
        booking("Lindqvist Consulting KG", "-5,00", "Kauf")]


@pytest.fixture
def export(tmp_path):
    path = tmp_path / "umsaetze.csv"
    path.write_text("".join(";".join(f'"{x}"' for x in r) + "\r\n" for r in [HEAD] + ROWS), "cp1252", newline="")
    return path


def read(result):
    assert not result.error, result.error
    return list(csv.reader(result.target.read_text("cp1252").splitlines(), delimiter=";"))


def column(rows, name):
    return [r[HEAD.index(name)] for r in rows[1:]]


@pytest.mark.parametrize("name,group", [
    ("Telekom Deutschland GmbH", "Telekommunikation"), ("Stadtwerke Musterstadt", "Stromanbieter"), ("AOK Bayern", "Krankenkasse"),
    ("Heizung Huber e.K.", "Heizungsfirma"), ("Finanzamt Köln", "Behörde"), ("REWE Markt GmbH", "Supermarkt")])
def test_groups(name, group):
    assert is_company(name) and keyword_group(name) == group


@pytest.mark.parametrize("name", ["Max Aichinger", "Otto Huber", "Peter Bahn", "Erika Post", "Anna Rossmann", "Hans Stark", "Bauer, Eva"])
def test_people_are_not_companies(name):
    assert not is_company(name)


def test_group_names_are_usable():
    assert clean_group("Strom & Gas") == "Strom_Gas" and clean_group("  ") == "Firma" and clean_group("person") != "Person"


def test_bank_export_default(export, tmp_path):
    p, res = run([export], Project("p"), tmp_path / "a")
    out = read(res[0])
    assert set(column(out, "Kommentar")) == {""}                                # Voreinstellung: entfernt
    purposes = ["".join(p) for p in zip(*(column(out, f"VWZ{n}") for n in (1, 2, 3)))]
    assert purposes[0].startswith("Rechnung 4711 Behandlung vom 03.02. für Person_") and purposes[1] == "Abschlag Vertragskonto 12345 Stromanbieter_001"
    assert purposes[2] == "ABSCHLAG MÄRZ" and purposes[4].startswith("MIETE FEBRUAR AN HERRN Person_")          # durchsucht statt entfernt
    names = column(out, "AgName1")
    assert names[1] == names[2] == "Stromanbieter_001" and names[3] == "Haus_Hof_001" and names[5] == "Firma_001"
    assert names[0].startswith("Person_") and names[4].count("Person_") == 2
    assert column(out, "Betrag") == column([HEAD] + ROWS, "Betrag") and out[0] == HEAD
    assert not res[0].leaks and not res[0].hints
    back = column(read(undo(res, p, tmp_path / "b")[0]), "AgName1")
    assert back[1] == "Vattenfall Europe Sales GmbH" and back[5] == "Lindqvist Consulting KG"


def test_rules(export, tmp_path):
    rules = [Rule("group", "lindqvist", "Beratung"), Rule("group", "Huber", "Heizungsfirma"), Rule("remove", "Aktenzeichen")]
    project = Project("p", rules=rules, column_rules={f"bank:vwz{n}": "none" for n in (1, 2, 3)})
    _, res = run([export], project, tmp_path / "a")
    out = read(res[0])
    names = column(out, "AgName1")
    assert names[5] == "Beratung_001" and names[3] == "Heizungsfirma_001"       # Regel geht vor Kategorie
    whole = "".join("".join(r) for r in out)
    assert "AZ-77" not in whole and "2026 Danke" not in whole and "Danke" in whole and "XXXXX" in whole


def test_search_purpose(export, tmp_path):
    project = Project("p", column_rules={f"bank:{n}": TEXT for n in ("vwz1", "vwz2", "vwz3", "kommentar")})
    _, res = run([export], project, tmp_path / "a")
    out = read(res[0])
    whole = "\n".join(";".join(r) for r in out)
    for gone in ("Sommerfeld", "Tim", "Aichinger", "AICHINGER", "OSTERLOH", "PETER", "Vattenfall", "VATTENFALL"):
        assert gone not in whole, gone
    for stays in ("Rechnung 4711", "Abschlag", "MIETE FEBRUAR", "Rückruf Person_"):
        assert stays in whole, stays
    assert "Stromanbieter_001" in column(out, "VWZ2")[1] + column(out, "VWZ3")[1]


PURPOSES = [("Rainer Schlichting", "Nebenkosten 2025 Schlichting EG links", "Schlichting", "Nebenkosten 2025"),
            ("Dirk Eisenbarth", "Malerarbeiten Bad Fa. Steinbeißer Rechnung 88", "Steinbeißer", "Rechnung 88"),
            ("PayPal Europe", "PP.8812.PP . Hutmanufaktur Tonart, Ihr Einkauf bei Hutmanufaktur Tonart", "Tonart", "Ihr Einkauf bei Firma_"),
            ("Steuerbüro", "LOHN JANUAR MANDANT WIESENHUETTER KG", "WIESENHUETTER", "LOHN JANUAR MANDANT Firma_"),
            ("Kreissparkasse", "Taschengeld Februar", None, "Taschengeld Februar"),
            ("Bernd Holtkötter", "Uebernahme Tankkosten Skiurlaub danke Bernd", "Bernd", "Tankkosten")]


@pytest.mark.parametrize("partner,text,gone,stays", PURPOSES)
def test_purpose_details(tmp_path, partner, text, gone, stays):
    """Nachname des Zahlungspartners und Firmen im Verwendungszweck, auch ohne großes Sprachmodell."""
    path = tmp_path / "u.csv"
    path.write_text(f"Buchungstag;Betrag;Name Zahlungsbeteiligter;Verwendungszweck\r\n05.02.2026;1,00;{partner};{text}\r\n", "cp1252", newline="")
    _, res = run([path], Project("p"), tmp_path / "a")
    new = read(res[0])[1][3]
    assert stays in new and (gone is None or gone not in new), new
    assert not res[0].leaks and not res[0].hints


def test_old_projects_search_the_purpose(tmp_path, monkeypatch):
    """Bis 0.19.0 wurde das Leeren wie eine Entscheidung gemerkt. Danach gilt eine eigene Wahl."""
    from pseudo_app import project as module
    monkeypatch.setattr(module, "data_dir", lambda: tmp_path)
    store = ProjectStore.create("Alt", "geheim12")
    rules = {"bank:vwz": REMOVE, "bank:verwendungszweck": REMOVE, "bank:kommentar": REMOVE, "notiz": REMOVE}
    store.project.column_rules, store.project.revision = dict(rules), 1
    store.save()
    store = ProjectStore.open(store.path, "geheim12")
    assert store.project.column_rules == {"bank:kommentar": REMOVE, "notiz": REMOVE}
    store.project.column_rules = dict(rules)
    store.save()
    assert ProjectStore.open(store.path, "geheim12").project.column_rules == rules


def test_modes(export, tmp_path):
    _, res = run([export], Project("p", company_mode=companies.AS_PERSON), tmp_path / "a")
    assert all("Person_" in n for n in column(read(res[0]), "AgName1"))
    _, res = run([export], Project("p", company_mode=companies.KEEP), tmp_path / "b")
    assert column(read(res[0]), "AgName1")[5] == "Lindqvist Consulting KG"
    p, res = run([export], Project("p", company_mode=companies.BLACK), tmp_path / "c")
    assert column(read(res[0]), "AgName1")[5] == "XXXXX" and not p.companies


def test_other_tables(tmp_path):
    rows = [["Kunde", "Bemerkung"], ["Lindqvist Consulting KG", "Ansprechpartnerin Erika Sommerfeld"], ["Max Aichinger", "Stammkunde"]]
    src = make(tmp_path / "a.xlsx", rows)
    p, res = run([src], Project("p"), tmp_path / "a")
    assert [r[0] for r in grid(res[0].target)[1:]] == ["Firma_001", "Person_001"] and grid(res[0].target)[1][1] == rows[1][1]
    p = Project("p")                                        # schon als Person bekannt: bleibt dabei
    p.add_person(parse_name(rows[1][0]), rows[1][0])
    _, res = run([src], p, tmp_path / "a2")
    assert grid(res[0].target)[1][0] == "Person_001"
    _, res = run([src], Project("p", company_mode=companies.GROUPS, column_rules={"bemerkung": TEXT}), tmp_path / "b")
    assert grid(res[0].target)[1][0] == "Firma_001" and "Sommerfeld" not in everything_zip(res[0].target)
    _, res = run([src], Project("p", column_rules={"bemerkung": REMOVE}), tmp_path / "c")
    raw = everything_zip(res[0].target)
    assert "Stammkunde" not in raw and "Bemerkung" in raw and [r[1] for r in grid(res[0].target)[1:]] in ([None, None], ["", ""])


def test_bank_choice_does_not_affect_other_tables(export, tmp_path):
    project, _ = run([export], Project("p"), tmp_path / "a")
    src = make(tmp_path / "b.xlsx", [["Name", "Kommentar"], ["Max Aichinger", "wichtig"]])
    _, res = run([src], project, tmp_path / "b")
    assert grid(res[0].target)[1][1] == "wichtig"


def test_known_company_and_rule_in_word(tmp_path, export):
    project, _ = run([export], Project("p", rules=[Rule("remove", "Vertragsnummer")]), tmp_path / "a")
    d = Document()
    d.add_paragraph("Die Vattenfall Europe Sales GmbH hat gekündigt, Vertragsnummer: V-123/45. Danke.")
    d.save(tmp_path / "b.docx")
    _, res = run([tmp_path / "b.docx"], project, tmp_path / "b")
    assert lines(res[0].target) == ["Die Stromanbieter_001 hat gekündigt, █████. Danke."]


def test_move_becomes_a_rule():
    project = Project("p")
    book = companies.CompanyBook(project)
    a, b = book.learn("Lindqvist Consulting KG"), book.learn("Osterloh Service GmbH")
    assert (a.code, b.code) == ("Firma_001", "Firma_002")
    assert book.move(b.key, "IT Beratung").code == "IT_Beratung_001"
    assert companies.CompanyBook(project).learn("OSTERLOH SERVICE GMBH").code == "IT_Beratung_001"
    book.finish({a.key})
    assert project.ignored_companies == [a.key]


def test_new_rule_moves_known_company():
    project = Project("p")
    companies.CompanyBook(project).learn("Lindqvist Consulting KG")
    project.rules.append(Rule("group", "Lindqvist", "Beratung"))
    assert companies.CompanyBook(project).learn("Lindqvist Consulting KG").code == "Beratung_001"


def test_rules_file_and_storage(tmp_path):
    rules = [Rule("group", "Vattenfall", "Strom"), Rule("remove", "Aktenzeichen")]
    companies.export_rules(rules, tmp_path / "r.pseudoregeln")
    assert companies.read_rules(tmp_path / "r.pseudoregeln") == rules
    (tmp_path / "x").write_text("[]")
    with pytest.raises(ValueError):
        companies.read_rules(tmp_path / "x")
    store = ProjectStore.create("Bank", "geheim123")
    store.project.rules = rules
    companies.CompanyBook(store.project).learn("Vattenfall GmbH")
    store.save()
    assert b"Vattenfall" not in store.path.read_bytes()
    again = ProjectStore.open(store.path, "geheim123").project
    assert again.rules == rules and again.companies[0].code == "Strom_001"


def test_own_output_again(export, tmp_path):
    project, res = run([export], Project("p"), tmp_path / "a")
    count = len(project.companies), len(project.persons)
    project, again = run([res[0].target], project, tmp_path / "b")
    assert (len(project.companies), len(project.persons)) == count
    assert read(again[0]) == read(res[0])


FIRM_ROWS = [["Firma", "Vorname", "Nachname", "Notiz"],
             ["Lindqvist", "Max", "Aichinger", "Angebot an Lindqvist"],
             ["Stadtwerke Musterstadt", "Erika", "Sommerfeld", ""],
             ["Peter Osterloh", "Tim", "Kessler", ""],
             ["lindqvist", "Eva", "Bauer", ""], ["-", "Jan", "Tietjen", ""], [4711, "Ute", "Hagedorn", ""], ["1&1", "Ina", "Falk", ""]]


@pytest.mark.parametrize("mode", [companies.AUTO, companies.AS_PERSON, companies.KEEP, companies.GROUPS])
def test_company_column(tmp_path, mode):
    """Als „Firma“ gewählt: jeder Eintrag ist eine Firma, auch wenn er wie ein Mensch aussieht."""
    src = make(tmp_path / "a.xlsx", FIRM_ROWS)
    p, res = run([src], Project("p", company_mode=mode, column_rules={"firma": COMPANY}), tmp_path / "a")
    out = grid(res[0].target)
    assert [r[0] for r in out[1:]] == ["Firma_001", "Stromanbieter_001", "Firma_002", "Firma_001", "-", "Firma_003",
                                     "Telekommunikation_001"]
    assert out[1][3] == "Angebot an Firma_001" and all(r[1].startswith("Vorname_") for r in out[1:])
    raw = everything_zip(res[0].target)
    assert not any(n in raw for n in ("indqvist", "Musterstadt", "Osterloh", "4711", "1&amp;1")) and not res[0].leaks
    assert len(p.persons) == 7 and p.column_rules["firma"] == COMPANY
    back = grid(undo(res, p, tmp_path / "b")[0].target)
    assert [str(r[0]) for r in back[1:4]] == ["Lindqvist", "Stadtwerke Musterstadt", "Peter Osterloh"]


def test_company_column_black_and_person_rule(tmp_path):
    src = make(tmp_path / "a.xlsx", FIRM_ROWS)
    p, res = run([src], Project("p", company_mode=companies.BLACK, column_rules={"firma": COMPANY}), tmp_path / "a")
    assert not p.companies and set(grid(res[0].target)[1][0]) == {"█"}
    rules = [Rule("person", "Peter Osterloh")]
    _, res = run([src], Project("p", rules=rules, column_rules={"firma": COMPANY}), tmp_path / "b")
    assert grid(res[0].target)[3][0].startswith("Person_") and grid(res[0].target)[1][0] == "Firma_001"


def test_company_choice_is_remembered_for_name_columns(tmp_path):
    src = make(tmp_path / "a.xlsx", [["Name"], ["Lindqvist"]])
    project = Project("p")
    file = engine.load(src, Path("a.xlsx"), project)
    file.tables[0].columns[0].kind = COMPANY
    engine.remember_columns(project, [file])
    assert engine.load(src, Path("a.xlsx"), project).tables[0].columns[0].kind == COMPANY
