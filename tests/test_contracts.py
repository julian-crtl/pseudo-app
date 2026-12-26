"""Verträge: Rollen, Überschriften und Fachwörter sind keine Namen. Alles erfunden."""
import pytest

from pseudo_app import pdf
from pseudo_app.blocks import Block
from pseudo_app.detect import detect, suggestions
from pseudo_app.names import PhraseIndex


def find(text):
    return [h for h in detect([Block("d", i, t) for i, t in enumerate(text.split("\n"))], PhraseIndex()) if not h.term]


def replaced(text):
    """Was ohne großes Sprachmodell ersetzt würde."""
    hits = find(text)
    return {h.raw for h in hits if h.sure} | {s.raw for s in suggestions(hits, set()) if s.accepted}


@pytest.mark.parametrize("text", [
    "Unterschrift Verkäufer      Unterschrift Käufer", "I. Grundbuchstand", "Force Majeure, Streik, Aussperrung und Pandemie",
    "Ein Notaranderkonto wird nicht eingerichtet.", "Basiskaufpreis 1.250.000 Euro zuzüglich Earn-Out",
    "Die Käuferin unterwirft sich der sofortigen Zwangsvollstreckung. Käuferin", "Der Erwerber\nErwerber\nVeräußerer"])
def test_contract_words_stay(text):
    assert not replaced(text)


def test_names_in_contracts_are_found():
    text = "Zwischen Herrn Egon Wiebe, Verkäufer, und Frau Katrin Moll, Käuferin, wird geschlossen:\nKäufer: Oskar Brandl, Seestraße 1\ngez. Egon Wiebe"
    assert {"Egon Wiebe", "Katrin Moll", "Oskar Brandl"} <= {r.removeprefix("Herrn ").removeprefix("Frau ") for r in replaced(text)}


@pytest.mark.parametrize("text,name", [("Hannelore Uhde geb. Strack, geb. 17.08.1953", "Strack"), ("Max Wiebe (geb. Hoxha)", "Hoxha"),
                                       ("Egon Wiebe, geb. Dezember 1950", None), ("Egon Wiebe, geb. am 3.4.1950", None)])
def test_birth_name(text, name):
    others = {h.raw for h in find(text) if h.sure} - {"Hannelore Uhde", "Max Wiebe", "Egon Wiebe"}
    assert others == ({name} if name else set())


@pytest.mark.parametrize("read,meant", [("Kāufer und Verkãufer", "Käufer und Verkäufer"), ("Herr Mūller", "Herr Müller"), ("João Araújo", "João Araújo"),
                                        ("Gebōude", "Geböude")])
def test_umlauts_from_weak_scans(read, meant):
    import pymupdf
    line = pdf._Line([(c, pymupdf.Rect(i, 0, i + 1, 1)) for i, c in enumerate(read)])
    pdf._umlauts(line)
    assert line.text == meant and "".join(c for c, _ in line.chars) == meant
