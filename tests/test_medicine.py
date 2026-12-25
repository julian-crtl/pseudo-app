"""Fachbegriffe in Arztbriefen sind keine Namen – und Patienten keine Fachbegriffe."""
from pathlib import Path

import pytest

from pseudo_app import docx, engine
from pseudo_app.blocks import Block
from pseudo_app.detect import detect
from pseudo_app.names import PhraseIndex
from pseudo_app.project import Project

from conftest import TESTDATEN
from test_files import run


def find(text):
    return detect([Block("d", i, t) for i, t in enumerate(text.split("\n"))], PhraseIndex())


def names(text):
    return [h.raw for h in find(text) if not h.term]


@pytest.mark.parametrize("text", [
    "Medikation: Clexane 40 mg, Novalgin 500 mg, Metoprolol 47,5 mg", "Morbus Basedow und Morbus Crohn",
    "Babinski beidseits negativ, Trömner links positiv", "Rinne beidseits positiv, Weber nicht lateralisiert.",
    "Kernig und Brudzinski negativ.", "Physiotherapie nach Bobath und Logopädie nach Lee Silverman.",
    "Koronarangiographie nach Judkins über A. radialis", "M. Sudeck, Baker-Zyste, Hallux valgus",
    "Z. n. Appendektomie 1998", "Impfungen: Priorix, Rotarix", "Anästhesie: Propofol, Larynxmaske",
    "Helicobacter pylori negativ", "Neurologischer Befund", "Leichte Mikroangiopathie, Fazekas Grad 2."])
def test_terms_are_not_names(text):
    assert names(text) == []


# Diese Namen stehen auch in der Fachwortliste
@pytest.mark.parametrize("name", ["Hartmann", "Weber", "Crohn", "Romberg", "Gordon", "Oppenheim", "Foster", "Wagner"])
@pytest.mark.parametrize("satz", ["{} wurde beschwerdefrei entlassen.", "Rücksprache mit {} erfolgte am Freitag.",
                                  "{} negativ getestet, Isolation aufgehoben.", "Herr {} kommt zur Kontrolle.",
                                  "Untersucher: {}", "Patient {} hat Morbus Crohn."])
def test_people_are_never_skipped(name, satz):
    text = satz.format(name)
    start = text.index(name)
    assert not any(h.term and h.start <= start < h.end for h in find(text))


def test_person_and_test_with_same_name():
    hits = find("Morbus Crohn seit 1998.\nDr. Crohn hat den Befund freigegeben.")
    assert [(h.raw, h.block.index) for h in hits if not h.term] == [("Crohn", 1)]


def test_sentence_end_and_job_titles():
    assert names("Operation durch Oberarzt Dr. Falkner. Postoperativ Verlegung.") == ["Falkner"]
    assert "Weber" in names("Operateur Dr. Weber, Narkose Frau Dr. Schmitz-Kaiser.")
    hit = next(h for h in find("Sehr geehrte Frau Kollegin Dr. Brandstetter,") if h.raw == "Brandstetter")
    assert hit.sure


def test_term_can_still_be_added_as_name():
    scan = engine.Scan([engine.load(TESTDATEN / "09_arztbrief.docx", Path("a.docx"), Project("p"))], Project("p"))
    assert "Clexane" in scan.terms and "Clexane" not in [s.raw for s in scan.suggestions]
    assert scan.add_name("Clexane") == 1 and "Clexane" not in scan.terms


def test_letter(tmp_path):
    _, res = run([TESTDATEN / "09_arztbrief.docx"], Project("p"), tmp_path)
    text = "\n".join(b.text for b in docx.read(res[0].target.read_bytes()))
    for gone in ("Brandstetter", "Reinfeld", "Falkner", "Sandmann", "Hartmann", "Marit"):
        assert gone not in text, gone
    for stays in ("Morbus Basedow", "Clexane 40 mg", "McBurney und Lanz unauffällig", "Weber nicht lateralisiert",
                  "Babinski", "Romberg unsicher", "nach Bobath", "Priorix, Rotarix", "Postoperativ Verlegung"):
        assert stays in text, stays
