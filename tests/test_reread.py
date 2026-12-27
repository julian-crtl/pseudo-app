"""Kontrolllesung: Das (nachgestellte) große Modell nennt selbst Menschen, Firmen und Anschriften, Abweichungen werden geklärt. Alles erfunden."""
from pathlib import Path

import pytest
from docx import Document

from pseudo_app import assist, engine
from pseudo_app.address import CODE
from pseudo_app.project import Project

from test_address import lines
from test_assist import stub  # noqa: F401
from test_files import grid, make


def process(tmp_path, paragraphs, project=None):
    d = Document()
    for p in paragraphs:
        d.add_paragraph(p)
    path = tmp_path / "a.docx"
    d.save(path)
    return finish([path], project or Project("p"), tmp_path / "aus")


def finish(paths, project, folder):
    files = [engine.load(p, Path(p.name), project) for p in paths]
    assist.judge(files, project)
    scan = engine.Scan(files, project)
    scan.ask_model()
    resolver = scan.resolver(True)
    while q := resolver.next_question():
        resolver.answer(q.candidates[0][0].id if q.candidates else None)
    folder.mkdir(exist_ok=True)
    res = engine.pseudonymize(scan, resolver.project, folder)[0]
    assert not res.error and not res.leaks, (res.error, res.leaks)
    return scan, res


def test_missing_name_is_added(tmp_path, stub):
    stub().read = {"menschen": ["Xqz Vrblnk"], "firmen": [], "anschriften": []}
    _, res = process(tmp_path, ["Heute rief xqz an, danach Xqz Vrblnk."])
    assert lines(res.target) == ["Heute rief xqz an, danach Person_001."]


def test_whole_company_instead_of_a_name(tmp_path, stub):
    s = stub({"Huber": "firma"})
    s.read = {"menschen": [], "firmen": ["Firma Huber Immobilienverwaltung Nord, Inh. Max Aichinger"], "anschriften": []}
    s.read["menschen"] = ["Max Aichinger"]
    _, res = process(tmp_path, ["Zahlung an Firma Huber Immobilienverwaltung Nord, Inh. Max Aichinger bis Mai."])
    text = lines(res.target)[0]
    assert "Huber" not in text and "Nord" not in text and "Person_001 bis Mai" in text and text.startswith("Zahlung an Firma ")


def test_unusual_street_is_replaced_everywhere(tmp_path, stub):
    stub().read = {"menschen": [], "firmen": [], "anschriften": ["Haus Drosselsang Hinterhof 3a - 48143 Münster"]}
    _, res = process(tmp_path, ["Objekt: das Haus Drosselsang Hinterhof 3a - 48143 Münster.", "Im Haus Drosselsang Hinterhof 3a ist es kalt."], Project("p", address_mode=CODE))
    assert not any("Drosselsang" in x or "48143" in x for x in lines(res.target))


@pytest.mark.parametrize("again,stays", [({}, True), ({"Quendrim": "mensch"}, False)])
def test_supposed_person_is_asked_again(tmp_path, stub, again, stays):
    """Nennt das Modell einen vermeintlichen Namen beim Lesen nicht, wird einzeln nachgefragt."""
    s = stub({"Quendrim": "mensch"})
    s.read, s.again = {"menschen": [], "firmen": [], "anschriften": []}, again
    scan, res = process(tmp_path, ["Gestern hat Quendrim angerufen und um Rückruf gebeten."])
    assert ("Quendrim" in lines(res.target)[0]) is stays
    if stays:                                               # bleibt auch bei einer erneuten Suche so und wird aufgelistet
        assert any(x.raw == "Quendrim" and not x.accepted for x in engine.Scan(scan.files, scan.project, scan).suggestions)


def test_titled_person_is_never_dropped(tmp_path, stub):
    stub().read = {"menschen": [], "firmen": [], "anschriften": []}
    _, res = process(tmp_path, ["Frau Wackernagel zahlt die Miete."])
    assert lines(res.target) == ["Frau Person_001 zahlt die Miete."]


def test_companies_in_tables(tmp_path, stub):
    s = stub({"Fischer Umzüge": "firma", "Eintrag": "allgemein"})
    src = make(tmp_path / "a.xlsx", [["Name", "Betrag"], ["Fischer Umzüge", 3], ["Max Aichinger", 4]])
    _, res = finish([src], Project("p"), tmp_path / "aus")
    out = grid(res.target)
    assert out[1][0].startswith("Firma_") and out[2][0] == "Person_001"


def test_supposed_person_is_a_company(tmp_path, stub):
    """Hält das Modell den Namen für eine Firma, wird sie als Firma ersetzt und bleibt nicht stehen."""
    s = stub({"Quendrim": "mensch"})
    s.read, s.again = {"menschen": [], "firmen": [], "anschriften": []}, {"Quendrim": "firma"}
    _, res = process(tmp_path, ["Das Angebot von Quendrim Dachbau umfasst das Gerüst."])
    text = lines(res.target)[0]
    assert "Quendrim" not in text and "Dachbau" not in text and "Person" not in text and text.endswith("umfasst das Gerüst.")
