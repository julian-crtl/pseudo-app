"""Zweites Sprachmodell und Firmenverzeichnis. Alle Menschen erfunden."""
import pytest

from pseudo_app import companies, engine, ner
from pseudo_app.blocks import Block
from pseudo_app.detect import detect
from pseudo_app.names import PhraseIndex


def names(text, part="d"):
    return [h for h in detect([Block(part, 0, engine._readable_case(text) if part != "d" else text)], PhraseIndex()) if not h.term]


def test_model_is_there():
    assert ner.available(), "Bitte einmal hole_sprachdaten.py ausführen"


def test_long_text_in_pieces():
    text = "Es war ruhig. " * 120 + "Danach kam Annegret Kirschner vorbei. " + "Es war ruhig. " * 120
    found = [e for e in ner.find([text], 0.5)[0] if e.is_person]
    assert [text[e.start:e.end] for e in found] == ["Annegret Kirschner"]
    assert ner.find(["", "   "]) == [[], []]


def test_batches_give_the_same_result():
    texts = ["Miete Emilia Stolte", "Rechnung der Vattenfall Europe Sales GmbH vom 3. Mai an Bjarne Tietjen", "nichts", "Danke Malte"]
    together, alone = ner.find(texts, 0.3), [ner.find([t], 0.3)[0] for t in texts]
    assert [[(e.start, e.end, e.is_person) for e in x] for x in together] == [[(e.start, e.end, e.is_person) for e in x] for x in alone]


@pytest.mark.parametrize("text,name", [
    ("MIETE MAERZ OMA HILTRUD", "Hiltrud"), ("GUTSCHRIFT KIRSCHNER ANNEGRET NEBENKOSTEN 2025", "Kirschner Annegret"),
    ("Reitstunden Februar Emilia Stolte", "Emilia Stolte"), ("Untermiete Zimmer Ludmila K.", "Ludmila K."), ("Konzertkarten Danke dir! Malte", "Malte")])
def test_booking_texts(text, name):
    assert name in [h.raw for h in names(text, "Tabelle 0") if h.sure or h.likely]


def test_lists_and_signatures():
    assert [h.raw for h in names("Anwesend: Tamara, Goran Petrovic und Lutz Sommer")] == ["Tamara", "Goran Petrovic", "Lutz Sommer"]
    assert "Oberhuber" in names("gez. i. A. M. Oberhuber")[0].raw


@pytest.mark.parametrize("text", ["Therapie mit Eliquis 5 mg und Novalgin bei Bedarf.", "SEPA-Lastschrift", "Glasgow Coma Scale 15, Babinski negativ.",
                                  "Der Koch kocht im Winter gerne Suppe.", "Zum Beispiel Husten."])
def test_nothing_sure_without_people(text):
    assert not [h.raw for h in names(text) if h.sure]


@pytest.mark.parametrize("name,group", [
    ("Ryanair DAC", "Reise"), ("Stadt Freiburg", "Behörde"), ("LIDL SAGT DANKE", "Supermarkt"), ("Kreissparkasse Göppingen", "Bank"),
    ("Vapiano", "Restaurant"), ("badenova AG & Co. KG", "Stromanbieter"), ("Universität Kassel", "Hochschule")])
def test_known_companies(name, group):
    assert companies.is_company(name) and companies.CompanyBook(type("P", (), dict(companies=[], rules=[]))).group_for(name) == group


@pytest.mark.parametrize("name", ["Jan Post", "Freitag Immo", "Marquardt Ingolf und Beate", "Eheleute Grabowski", "Hoxha, Arben", "Dr. Tillmanns", "Bao Tran"])
def test_people_stay_people(name):
    found = ner.find([name], 0.05)[0]
    assert not companies.is_company(name, max((e.person for e in found), default=0), max((e.company for e in found), default=0))
