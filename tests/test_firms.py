"""Firmen in Briefen und Verträgen, mit nachgestelltem großen Modell und ohne. Alles erfunden."""
from pathlib import Path

import pytest
from docx import Document

from pseudo_app import companies, engine
from pseudo_app.blocks import Block
from pseudo_app.companies import Rule
from pseudo_app.detect import firm_hits
from pseudo_app.project import Project

from test_address import lines
from test_assist import stub        # noqa: F401
from test_files import undo


def word(path, *paragraphs):
    d = Document()
    for p in paragraphs:
        d.add_paragraph(p)
    d.save(path)
    return path


def go(tmp_path, project, *paragraphs):
    """(Scan, Projekt, Ergebnis, Absätze der Kopie)."""
    path = word(tmp_path / "brief.docx", *paragraphs)
    scan = engine.Scan([engine.load(path, Path("brief.docx"), project)], project)
    scan.ask_model()
    resolver = scan.resolver(True)
    while question := resolver.next_question():
        resolver.answer(None)
    res = engine.pseudonymize(scan, resolver.project, tmp_path / "aus")
    assert not res[0].error and not res[0].leaks and not res[0].hints
    return scan, resolver.project, res, lines(res[0].target)


@pytest.mark.parametrize("text,names", [
    ("Die Verkäuferin arbeitet bei der Krautwald Metallbau GmbH in Ulm.", ["Krautwald Metallbau GmbH"]),
    ("Seit 2019 ist er bei Brackmann & Söhne angestellt.", ["Brackmann & Söhne"]),
    ("Kaufvertrag Nr. K-20931            Küchenstudio Brandl e.K.", ["Küchenstudio Brandl e.K."]),
    ("Kaufvertrag Nr. K-20931 Küchenstudio Brandl e.K.", ["Küchenstudio Brandl e.K."]),
    ("Untersuchung in der Tierklinik Wesenbach.", ["Tierklinik Wesenbach"]),
    ("Die Hausverwaltung Grothe Immobilien teilt mit, dass", ["Hausverwaltung Grothe Immobilien"]),
    ("Die Hausverwaltung Grothe Immobilien teilt mit: Der Aufzug wird gewartet.", ["Hausverwaltung Grothe Immobilien"]),
    ("Die Tierklinik Wesenbach schreibt.", ["Tierklinik Wesenbach"]),
    ("Er lebt im Seniorenstift Birkenau.", ["Seniorenstift Birkenau"]), ("Das Wohnhaus Baujahr 1970 und das Haus Nummer 5.", []),
    ("Vorgesetzter ist Backstubenleiter Gernot Haug, Notariatsangestellte Samira Lund.", []),
    ("Der Käufer zahlt den Kaufpreis bei Übergabe.", [])])
def test_candidates(text, names):
    assert [h.raw for h in firm_hits([Block("d", 0, text)])] == names


def test_replaced_and_restored(tmp_path, stub):         # noqa: F811
    stub({"Räumfix": "firma", "Hekatron": "marke"})
    text = ["Den Winterdienst übernimmt die Firma Räumfix für Frau Pia Köster.",
            "Die Krautwald Metallbau GmbH liefert, KRAUTWALD METALLBAU GMBH haftet.", "Rauchmelder von Hekatron sind installiert."]
    _, project, res, out = go(tmp_path, Project("p"), *text)
    assert out == ["Den Winterdienst übernimmt die Firma Firma_001 für Frau Person_001.",
                   "Die Handwerker_001 liefert, Handwerker_001 haftet.", text[2]]
    assert lines(undo(res, project, tmp_path / "z")[0].target)[0] == text[0]


@pytest.mark.parametrize("mode,shown", [(companies.KEEP, "Krautwald Metallbau GmbH"), (companies.AS_PERSON, "Krautwald Metallbau GmbH"),
                                        (companies.BLACK, "█████"), (companies.GROUPS, "Handwerker_001")])
def test_options(tmp_path, mode, shown):
    assert go(tmp_path, Project("p", company_mode=mode), "Es liefert die Krautwald Metallbau GmbH.")[3] == [f"Es liefert die {shown}."]


def test_without_model_only_clear_names(tmp_path):
    out = go(tmp_path, Project("p"), "Die Lieferung erfolgt durch Möbel Strunkhorst bis Freitag.", "Es kommt die Holm & Söhne KG.", "Rezept in der Apotheke einlösen.")[3]
    assert out == ["Die Lieferung erfolgt durch Möbelhaus_001 bis Freitag.", "Es kommt die Firma_001.", "Rezept in der Apotheke einlösen."]


def test_name_inside_and_across(tmp_path):
    """Der Inhaber im Firmennamen ist kein eigener Fund, sonst bleibt er eine Person."""
    _, project, _, out = go(tmp_path, Project("p"), "Herr Jonas Reuter handelt für die Reuter Wohnbau GmbH.", "Herr Reuter unterschreibt.")
    assert out == ["Herr Person_001 handelt für die Vermieter_001.", "Herr Person_001 unterschreibt."] and len(project.persons) == 1
    assert engine._outside((5, 20, "Person_001"), [(12, 30, "Firma_001")]) == [(5, 12, "Person_001")]


def test_short_form_gets_the_same_code(tmp_path, stub):     # noqa: F811
    stub({"Tessmark": "firma"})
    out = go(tmp_path, Project("p"), "Arbeitgeber ist die Tessmark Spedition GmbH.", "Er war bis 2021 bei Tessmark beschäftigt.")[3]
    assert out[1] == out[0].replace("Arbeitgeber ist die", "Er war bis 2021 bei").replace(".", " beschäftigt.")


def test_own_decisions(tmp_path):
    text = "Es liefert die Krautwald Metallbau GmbH."
    assert go(tmp_path, Project("p", ignored_companies=["krautwald metallbau"]), text)[3] == [text]
    assert go(tmp_path, Project("p", rules=[Rule("group", "Krautwald", "Schlosser")]), text)[3] == ["Es liefert die Schlosser_001."]
    assert go(tmp_path, Project("p", rules=[Rule("person", "Möbel Strunkhorst")]), "Es kommt Möbel Strunkhorst.")[3] == ["Es kommt Person_001."]


def test_judgement_survives_a_second_scan(tmp_path, stub):      # noqa: F811
    s = stub({"Tessmark": ("firma", "Firma")})
    scan, project, _, _ = go(tmp_path, Project("p"), "Er war bis 2021 bei Tessmark beschäftigt.")
    questions = lambda: [x for x in s.seen if not x.startswith("Text:")]          # ohne Kontrolllesung
    asked = len(questions())
    again = engine.Scan(scan.files, Project("p"), scan)
    again.ask_model()
    assert len(questions()) == asked and [again.is_firm(h) for _, h in again.firm_hits] == [True]


def test_company_taken_for_a_person(tmp_path, stub):     # noqa: F811
    s = stub({"Lindhorst": ("firma", "marke")})
    s.again = {"Lindhorst": "firma"}
    scan, project, _, out = go(tmp_path, Project("p"), "Den Wagen hat die Firma Lindhorst repariert.")
    assert out == ["Den Wagen hat die Firma Firma_001 repariert."] and not project.persons


def test_person_who_owns_the_company(tmp_path, stub):     # noqa: F811
    stub({"Holtkötter": "firma"})
    _, _, _, out = go(tmp_path, Project("p"), "Auftragnehmer: Zimmerei Holtkötter e.K., Inhaber Bernd Holtkötter.")
    assert out == ["Auftragnehmer: Handwerker_001, Inhaber Person_001."]


@pytest.mark.parametrize("name,known", [("Allianz", True), ("AOK", True), ("Techniker Krankenkasse", True), ("Sparkasse Lindental", True), ("Gesetzliche Krankenkasse", False), ("Versicherung", False), ("Bank", False), ("Bosch", False)])
def test_well_known_services(name, known):
    assert companies.serves_people(name) == known


@pytest.mark.parametrize("text", ["Laut Umberath nimmt er Ramipril von Hexal.", "Rücksprache mit Ohlendiek: Entlassung morgen möglich."])
def test_rare_name_after_a_cue_is_never_dropped(tmp_path, stub, text):     # noqa: F811
    stub({"Umberath": "marke", "Ohlendiek": "marke"})
    assert "Person_001" in go(tmp_path, Project("p"), text)[3][0]


def test_nothing_falls_between_name_and_company(tmp_path, stub):     # noqa: F811
    """Verdrängt ein Name die Firma, muss er selbst ersetzt werden."""
    from pseudo_app.detect import FirmHit, Hit
    stub()
    scan, _, _, _ = go(tmp_path, Project("p"), "Die Hausverwaltung Grothe Immobilien schreibt.")
    file, block = scan.files[0], scan.files[0].blocks[0]
    at = block.text.index
    scan.firm_hits = [(file, FirmHit(block, at("Haus"), at(" schreibt"), 0.0))]
    scan.firm_votes = {scan.firm_hits[0][1].raw: True}
    scan.hits = [(file, Hit(block, at("Grothe"), at("Grothe") + 6, "Grothe", True)), (file, Hit(block, 0, at(" Immo"), "Hausverwaltung Grothe", True))]
    resolver = scan.resolver(True)
    while resolver.next_question():
        resolver.answer(None)
    spans = [(h.start, h.end) for _, h in scan.hits if h.ref] + [(s, e) for v in scan.firm_spans.values() for s, e, _ in v]
    assert any(s <= at("Grothe") < e for s, e in spans)


def test_pdf_bar(tmp_path):
    import pymupdf
    d = pymupdf.open()
    d.new_page().insert_text((60, 80), "Es liefert die Krautwald Metallbau GmbH aus Ulm.", fontsize=11)
    d.save(tmp_path / "v.pdf")
    project = Project("p")
    file = engine.load(tmp_path / "v.pdf", Path("v.pdf"), project)
    scan = engine.Scan([file], project)
    resolver = scan.resolver(True)
    assert [t for bars in engine.preview_bars(scan, resolver.project, file, set()).values() for _, t, _ in bars] == ["Handwerker_001"]
    res = engine.pseudonymize(scan, resolver.project, tmp_path / "aus")
    with pymupdf.open(res[0].target) as out:
        assert "Krautwald" not in out[0].get_text() and "aus Ulm" in out[0].get_text()
