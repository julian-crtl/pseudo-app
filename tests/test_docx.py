import sys
import types
import zipfile
from pathlib import Path

import pytest
from docx import Document
from docx.oxml import parse_xml
from docx.oxml.ns import nsdecls

from pseudo_app import docx, engine, word_convert
from pseudo_app.project import Project

from conftest import TESTDATEN
from test_files import make, run, undo


def texts(path):
    return [b.text for b in docx.read(Path(path).read_bytes())]


def save(doc, path):
    doc.save(path)
    return path


@pytest.mark.parametrize("style", ["code", "fake"])
def test_testdaten_word(tmp_path, style):
    files = [TESTDATEN / "05_brief.docx", TESTDATEN / "06_protokoll.docx"]
    project, res = run(files, Project("p"), tmp_path / "aus", style)
    for r in res:
        assert not r.error and not r.leaks and not r.hints
        with zipfile.ZipFile(r.target) as z:
            raw = "".join(z.read(n).decode("utf-8", "ignore") for n in z.namelist())
        text = "\n".join(texts(r.target))
        for name in ("Müller", "Schmidt", "Köhler", "Farsi", "Nguyễn", "Wagner", "Tim Lang", "mueller"):
            assert name not in raw and name not in text, name
    brief, protokoll = "\n".join(texts(res[0].target)), "\n".join(texts(res[1].target))
    assert "Schäferstraße in Bad Homburg" in brief
    assert "Winter war lang" in protokoll and "Max-Planck-Institut" in protokoll and "Die Bank_001 und" in protokoll
    if style == "code":
        assert "Sehr geehrte Frau Person_" in brief and "Dr. Person_" in brief
        # "Herr Müller" ist Max, obwohl auch Maria Müller vorkommt
        max_ = next(p.id for p in project.persons.values() if p.display == "Max Müller")
        assert f"Herr Person_{max_:03d} war" in brief
    back = undo(res, project, tmp_path / "z")
    assert "am Montag hat sich Max Müller bei uns gemeldet." in "\n".join(texts(back[0].target))
    assert "Die Deutsche Bank und" in "\n".join(texts(back[1].target))
    if style == "fake":
        assert texts(back[1].target) == [t.replace("Schmidt, Anna", "Anna Schmidt") for t in texts(files[1])]


def test_formatting_is_kept(tmp_path):
    _, res = run([TESTDATEN / "05_brief.docx"], Project("p"), tmp_path)
    runs = Document(res[0].target).paragraphs[2].runs
    assert runs[1].bold and runs[1].text.startswith("Person_") and runs[0].text == "am Montag hat sich "


def test_same_person_in_excel_and_word(tmp_path):
    a = make(tmp_path / "a.xlsx", [["Name"], ["Xq Vandoorn"]])
    d = Document()
    d.add_paragraph("Gestern kam xq vandoorn, dann ging Herr Vandoorn.")
    b = save(d, tmp_path / "b.docx")
    project, res = run([b, a], Project("p"), tmp_path / "aus")
    assert len(project.persons) == 1
    assert texts(res[0].target) == ["Gestern kam Person_001, dann ging Herr Person_001."]


def test_track_changes_comments_textbox_form(tmp_path):
    d = Document()
    p = d.add_paragraph("Vertrag mit ")
    p._p.append(parse_xml(f'<w:del {nsdecls("w")} w:id="1" w:author="Max Müller"><w:r><w:delText>Anna Schmidt'
                          '</w:delText></w:r></w:del>'))
    p._p.append(parse_xml(f'<w:ins {nsdecls("w")} w:id="2" w:author="Max Müller"><w:r><w:t>Peter Wagner'
                          '</w:t></w:r></w:ins>'))
    p._p.append(parse_xml(f'<w:r {nsdecls("w")}><w:pict><v:shape xmlns:v="urn:schemas-microsoft-com:vml">'
                          '<v:textbox><w:txbxContent><w:p><w:r><w:t>Frau Schmidt</w:t></w:r></w:p>'
                          '</w:txbxContent></v:textbox></v:shape></w:pict></w:r>'))
    t = d.add_table(rows=3, cols=2)
    for r, (a, b) in enumerate([("Vorname", "Erika"), ("Nachname", "Beispielfrau"), ("Ort", "Köln")]):
        t.cell(r, 0).text, t.cell(r, 1).text = a, b
    d.add_comment(d.add_paragraph("Notiz").runs, text="Bitte Anna Schmidt fragen", author="Max Müller", initials="MM")
    project, res = run([save(d, tmp_path / "x.docx")], Project("p"), tmp_path / "aus")
    assert not res[0].leaks and not res[0].hints
    with zipfile.ZipFile(res[0].target) as z:
        raw = "".join(z.read(n).decode("utf-8", "ignore") for n in z.namelist())
    for name in ("Schmidt", "Wagner", "Müller", "Erika", "Beispielfrau", '"MM"'):
        assert name not in raw, name
    erika = next(p for p in project.persons.values() if p.first == "Erika")
    out = texts(res[0].target)
    assert erika.last == "Beispielfrau" and f"Vorname_{erika.id:03d}" in out and f"Nachname_{erika.id:03d}" in out
    assert "Köln" in out


SENTENCES = [("Frau Dr. Yuki Tanaka leitet das Labor.", ["Yuki Tanaka"]),
             ("Hiermit kündige ich, Fatima El Amrani, meinen Vertrag.", ["Fatima El Amrani"]),
             ("Protokoll: Anwesend waren Becker, Schulz und Lehmann.", ["Becker", "Schulz", "Lehmann"]),
             ("Der Vertrag mit Karl von der Heide endet im Juni.", ["Karl von der Heide"]),
             ("Name: Müller, Max", ["Müller, Max"]),
             ("Kontakt: Chukwuemeka Okafor, Einkauf", ["Chukwuemeka Okafor"]),
             ("Łukasz Kowalski hat am Freitag gekündigt.", ["Łukasz Kowalski"]),
             ("Anna Müller-Schmidt rief an.", ["Anna Müller-Schmidt"]),
             ("Patientin Erika Beispiel, geb. 14.08.1951, wohnt in Fulda.", ["Erika Beispiel"]),
             ("Die Patientin Rosa Sommer klagt über Husten.", ["Rosa Sommer"]),
             ("Patient Karl Heinz Winter wurde entlassen.", ["Karl Heinz Winter"]),
             ("Patient Morbus Crohn bekannt.", []),
             ("Der Patient Kommt zur Kontrolle.", []),
             ("Der Koch kocht im Winter gerne Suppe.", []),
             ("Die Allgemeinen Geschäftsbedingungen der Deutschen Bank gelten.", []),
             ("Das Projekt Alpha wird im März in Hamburg abgeschlossen.", [])]


@pytest.mark.parametrize("text,names", SENTENCES)
def test_detection(text, names):
    from pseudo_app.detect import detect
    from pseudo_app.names import PhraseIndex
    known = PhraseIndex()
    assert [h.raw for h in detect([docx.Block("word/document.xml", 0, text)], known)] == names


def test_doc_needs_word(tmp_path, monkeypatch):
    (tmp_path / "alt.doc").write_bytes(b"\xd0\xcf\x11\xe0")
    monkeypatch.setattr(sys, "platform", "darwin")
    with pytest.raises(engine.FileProblem, match="Microsoft Word"):
        engine.load(tmp_path / "alt.doc", Path("alt.doc"), Project("p"))


def test_doc_conversion_calls(tmp_path, monkeypatch):
    """Word selbst gibt es hier nicht: prüft nur Ablauf und Aufräumen mit einem Platzhalter."""
    log = []

    class FakeDoc:
        def SaveAs2(self, name, FileFormat, AddToRecentFiles):
            assert FileFormat == 16
            Path(name).write_bytes((TESTDATEN / "05_brief.docx").read_bytes())

        def Close(self, SaveChanges):
            log.append("zu")

    class FakeWord:
        Documents = types.SimpleNamespace(Open=lambda path, **k: log.append(k["ReadOnly"]) or FakeDoc())

        def Quit(self, SaveChanges):
            log.append("beendet")

    com = types.SimpleNamespace(CoInitialize=lambda: None, CoUninitialize=lambda: None, com_error=OSError)
    client = types.SimpleNamespace(DispatchEx=lambda name: FakeWord())
    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.setitem(sys.modules, "pythoncom", com)
    monkeypatch.setitem(sys.modules, "win32com", types.SimpleNamespace(client=client))
    monkeypatch.setitem(sys.modules, "win32com.client", client)
    data = word_convert.doc_to_docx(tmp_path / "alt.doc")
    assert docx.read(data) and log == [True, "zu", "beendet"]


def test_known_name_in_mail_address(tmp_path):
    a = make(tmp_path / "a.xlsx", [["Name"], ["Max Müller"], ["Eva Lang"]])
    d = Document()
    d.add_paragraph("Mail an max.mueller@example.com oder mueller.max@example.com, Betreff Lang, Eva.")
    b = save(d, tmp_path / "b.docx")
    project, res = run([b, a], Project("p"), tmp_path / "aus")
    assert [p.display for p in project.persons.values()] == ["Max Müller", "Eva Lang"]
    assert texts(res[0].target) == [
        "Mail an Person_001@example.com oder Person_001@example.com, Betreff Person_002."]


def test_title_elsewhere_helps(tmp_path):
    from pseudo_app.detect import detect
    from pseudo_app.names import PhraseIndex
    blocks = [docx.Block("d", i, t) for i, t in enumerate(("Erika Beispiel kam heute.", "Frau Beispiel geht es gut.", "Zum Beispiel Husten."))]
    hits = detect(blocks, PhraseIndex())
    assert ("Erika Beispiel", True, 0) in [(h.raw, h.sure, h.block.index) for h in hits]
    assert not any(h.block.index == 2 and h.sure for h in hits)
