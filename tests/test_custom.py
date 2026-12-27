"""Eigene Angaben des Nutzers: Spalten, Beschriftungen, Beispiele und Suche mit dem (nachgestellten) großen Modell. Alles erfunden."""
import json
from pathlib import Path

import pytest
from docx import Document

from pseudo_app import assist, custom, engine, profiles
from pseudo_app.address import BLACK, CODE
from pseudo_app.companies import Rule
from pseudo_app.custom import Field
from pseudo_app.profiles import ProfileError, Settings
from pseudo_app.project import Project, ProjectStore

from test_address import everything_zip, lines
from test_files import grid, make, run, undo
from test_pdf import everything, html_pdf


def word(path, *paragraphs):
    d = Document()
    for p in paragraphs:
        d.add_paragraph(p)
    d.save(path)
    return path


def found(text, *fields):
    return [(text[s:e], custom.title(k)) for s, e, k in custom.find(text, list(fields))]


@pytest.mark.parametrize("name,header,same", [
    ("Kundennummer", "Kunden-Nr.", True), ("Kundennummer", "Kd.-Nr. (alt)", True), ("Bankleitzahl", "BLZ", True), ("Autokennzeichen", "Kfz-Kennzeichen", True),
    ("Hobby", "Hobbys", True), ("Beruf", "Berufsgenossenschaft", False), ("Beruf", "", False), ("Kundennummer", "Rechnungsnummer", False)])
def test_header(name, header, same):
    assert bool(custom.for_header([Field(name)], header)) is same


@pytest.mark.parametrize("text,field,want", [
    ("Kunden-Nr. K-44812 vom 3.2.", Field("Kundennummer"), ["K-44812"]),
    ("Kundennummer lautet 44881234, Betrag 12", Field("Kundennummer"), ["44881234"]),
    ("Konto 11, BLZ 370 400 44, bei", Field("Bankleitzahl"), ["370 400 44"]),
    ("Wagen MS-XY 443 und WAF K 12, LWK 4/5, EKG 2", Field("Autokennzeichen", "MS-AB 123"), ["MS-XY 443", "WAF K 12"]),
    ("K-10001 und R-10002", Field("Kundennummer", "K-12345; K-99887"), ["K-10001"]),
    ("Beruf: Lehrer, ledig", Field("Beruf"), ["Lehrer"]),
    ("Berufsunfähigkeit seit 2020, Beruf unbekannt", Field("Beruf"), []),
    ("Kundennummer: Kundennummer_001", Field("Kundennummer"), [])])
def test_find(text, field, want):
    assert [v for v, _ in found(text, field)] == want


def test_excel_columns(tmp_path):
    rows = [["Name", "Kunden-Nr.", "BLZ", "Wagen", "Anzahl"], ["Max Aichinger", 44812, 37040044, "MS-AB 12", 3], ["Eva Lang", 44813, 37040044, "WAF-K 7", 44],
            ["Tim Kessler", 44812, None, "ST-XY 100", 5]]
    p = Project("p", custom=[Field("Kundennummer"), Field("Bankleitzahl", mode=BLACK), Field("Autokennzeichen", "MS-AB 123")])
    p, res = run([make(tmp_path / "a.xlsx", rows)], p, tmp_path / "a")
    out = grid(res[0].target)
    assert [r[1] for r in out] == ["Kunden-Nr.", "Kundennummer_001", "Kundennummer_002", "Kundennummer_001"]
    assert out[1][2] == out[2][2] == "XXXXX" or "█" in out[1][2]
    assert [r[3] for r in out[1:]] == ["Autokennzeichen_001", "Autokennzeichen_002", "Autokennzeichen_003"]
    assert [r[4] for r in out[1:]] == [3, 44, 5] and not res[0].leaks and not res[0].hints
    raw = everything_zip(res[0].target)
    assert "37040044" not in raw and "44812" not in raw
    back = grid(undo(res, p, tmp_path / "b")[0].target)
    assert str(back[1][1]) == "44812" and back[1][3] == "MS-AB 12"


def test_same_code_in_word_and_table(tmp_path):
    p = Project("p", custom=[Field("Kundennummer")])
    a = make(tmp_path / "a.xlsx", [["Name", "Kundennummer"], ["Max Aichinger", "K-44812"], ["Eva Lang", "7"]])
    b = word(tmp_path / "b.docx", "Zu K-44812 gibt es 7 Rechnungen.", "Kundennummer: K 44812")
    p, res = run([a, b], p, tmp_path / "aus")
    code = grid(res[0].target)[1][1]
    assert lines(res[1].target) == [f"Zu {code} gibt es 7 Rechnungen.", f"Kundennummer: {code}"]     # "7" ist zu kurz, um überall zu gelten


def test_pdf_is_black(tmp_path):
    src = html_pdf(tmp_path / "a.pdf", "<p>Fahrzeug</p><p>Kennzeichen MS-XY 443, Farbe blau</p>")
    _, res = run([src], Project("p", custom=[Field("Autokennzeichen", "MS-AB 123", BLACK)]), tmp_path / "aus")
    raw = everything(res[0].target)
    assert "443" not in raw and "Farbe blau" in raw


class Stub:
    def __init__(self, finds, check="ja", column=None):
        self.finds, self.check, self.column, self.asked, self.on = finds, check, column or {}, [], True

    def available(self):
        return self.on

    def extend(self):
        pass

    def ask(self, system, user, schema, tokens=400):
        fields = schema["properties"]
        self.asked.append(user)
        if "menschen" in fields:                                # Kontrolllesung, siehe test_reread.py
            return None
        if "funde" in fields:
            text = user.split("Text:\n")[1]
            names = fields["funde"]["items"]["properties"]["art"]["enum"]
            return {"funde": [{"stelle": v, "art": n} for v, n in self.finds if n in names and (v in text or v == "erfunden")]}
        if "passt" in fields:
            return {"was": "", "passt": self.check}
        return {k: next((v for t, v in self.column.items() if f"{k} „{t}“" in user and v in f["enum"]), f["enum"][-1]) for k, f in fields.items()}


def with_model(paths, project, folder, stub, monkeypatch):
    monkeypatch.setattr(assist, "assistant", stub)
    files = [engine.load(p, Path(p.name), project) for p in paths]
    assist.judge(files, project)
    scan = engine.Scan(files, project)
    scan.ask_model()
    resolver = scan.resolver(True)
    folder.mkdir()
    return scan, resolver.project, engine.pseudonymize(scan, resolver.project, folder)


def test_model_finds_what_has_no_pattern(tmp_path, monkeypatch):
    src = word(tmp_path / "a.docx", "Die Patientin ist Busfahrerin.", "Ihr Mann war Koch.", "Die Busfahrerin klagt über Schmerzen.", "Wer kocht, der Koch sagt es.")
    stub = Stub([("Busfahrerin", "Beruf"), ("erfunden", "Beruf")])
    scan, project, res = with_model([src], Project("p", custom=[Field("Beruf")]), tmp_path / "aus", stub, monkeypatch)
    assert lines(res[0].target) == ["Die Patientin ist Beruf_001.", "Ihr Mann war Koch.", "Die Beruf_001 klagt über Schmerzen.", "Wer kocht, der Koch sagt es."]
    assert scan.own_unread == 0 and not res[0].leaks and not res[0].hints
    again = engine.Scan(scan.files, project, scan)              # nach einer Korrektur wird nicht neu gefragt
    assert again.own_hits == scan.own_hits


@pytest.mark.parametrize("check,left", [("ja", False), ("nein", True)])
def test_odd_hits_are_checked(tmp_path, monkeypatch, check, left):
    src = word(tmp_path / "a.docx", "Befund an L5 mit Fallnummer 88120071.")
    _, _, res = with_model([src], Project("p", custom=[Field("Religion")]), tmp_path / "aus", Stub([("88120071", "Religion")], check), monkeypatch)
    assert ("88120071" in lines(res[0].target)[0]) is left


def test_unread_passages_are_counted(tmp_path, monkeypatch):
    src = word(tmp_path / "a.docx", *["Ein längerer Absatz ohne besondere Angaben. " * 12 + str(n) for n in range(4)])
    stub = Stub([])
    stub.ask = lambda *a, **k: None
    scan, _, res = with_model([src], Project("p", custom=[Field("Beruf")]), tmp_path / "aus", stub, monkeypatch)
    assert scan.own_unread == 4 and not res[0].error


def test_model_recognises_a_column(tmp_path, monkeypatch):
    src = make(tmp_path / "a.xlsx", [["Name", "Was macht er"], ["Max Aichinger", "Koch"], ["Eva Lang", "Lehrerin"]])
    stub = Stub([], column={"Was macht er": "Beruf"})
    _, _, res = with_model([src], Project("p", custom=[Field("Beruf")]), tmp_path / "aus", stub, monkeypatch)
    assert [r[1] for r in grid(res[0].target)] == ["Was macht er", "Beruf_001", "Beruf_002"]


def test_removed_field_is_forgotten_but_can_be_restored(tmp_path):
    src = make(tmp_path / "a.xlsx", [["Name", "Kundennummer"], ["Max Aichinger", "K-44812"]])
    p, res = run([src], Project("p", custom=[Field("Kundennummer")]), tmp_path / "a")
    p.custom = []
    assert grid(undo(res, p, tmp_path / "b")[0].target)[1][1] == "K-44812"
    _, again = run([src], p, tmp_path / "c")
    assert grid(again[0].target)[1][1] == "K-44812"


def test_code_differs_from_company_group(tmp_path):
    src = make(tmp_path / "a.xlsx", [["Name", "Mitglied in", "Verein"], ["SV Neudorf e.V.", "x", "Kegelclub"]])
    p, res = run([src], Project("p", custom=[Field("Verein")], rules=[Rule("group", "SV Neudorf", "Verein")]), tmp_path / "a")
    row = grid(res[0].target)[1]
    assert row[0] != row[2] and row[2].startswith("Verein_")
    assert grid(undo(res, p, tmp_path / "b")[0].target)[1][2] == "Kegelclub"


def test_store_and_profile(tmp_path, monkeypatch):
    from pseudo_app import project as module
    monkeypatch.setattr(module, "data_dir", lambda: tmp_path)
    monkeypatch.setattr(profiles, "data_dir", lambda: tmp_path)
    fields = [Field("Kundennummer", "K-1234"), Field("Beruf", mode=BLACK)]
    store = ProjectStore.create("A", "geheim12")
    store.project.custom = fields
    store.save()
    assert ProjectStore.open(store.path, "geheim12").project.custom == fields
    saved = profiles.save("Kanzlei", Settings.of(store.project))
    assert profiles.get(saved.id).settings.custom == fields and "Beruf schwärzen" in saved.settings.summary()
    profiles.export(saved, tmp_path / "x.pseudoprofil")
    other = Project("B")
    profiles.read_file(tmp_path / "x.pseudoprofil").settings.apply(other)
    assert other.custom == fields and other.custom[0] is not fields[0]
    data = json.loads((tmp_path / "x.pseudoprofil").read_text("utf-8"))
    data["settings"]["custom"] = [{"name": "123", "mode": CODE}]
    (tmp_path / "x.pseudoprofil").write_text(json.dumps(data), "utf-8")
    with pytest.raises(ProfileError):
        profiles.read_file(tmp_path / "x.pseudoprofil")
    del data["settings"]["custom"]                              # Profil aus einer älteren Version
    (tmp_path / "x.pseudoprofil").write_text(json.dumps(data), "utf-8")
    assert profiles.read_file(tmp_path / "x.pseudoprofil").settings.custom == []


IBAN = "DE02 1203 0000 0000 2020 51"            # amtliches Beispiel


@pytest.mark.parametrize("mode", ["eigen", "eingebaut"])
@pytest.mark.parametrize("paragraphs", [
    ["Zahlbar auf das Konto IBAN DE02 1203 0000", "0000 2020 51 bei der Musterbank."], ["Konto: DE021203000", "00000202051, Musterbank"],
    ["Konto DE02120300000000202051 bei der Musterbank"], ["Konto DE02 1203 0000 0000 2020 51"]])
def test_iban_across_lines(tmp_path, mode, paragraphs):
    """Steht die IBAN über zwei Zeilen oder ohne Leerzeichen, muss sie trotzdem ganz verschwinden."""
    p = Project("p", custom=[Field("IBAN", IBAN, BLACK)]) if mode == "eigen" else Project("p", detail_modes={"account": BLACK})
    _, res = run([word(tmp_path / "a.docx", *paragraphs)], p, tmp_path / "a")
    text = "\n".join(lines(res[0].target))
    assert not any(x in text for x in ("1203", "DE02", "2020", "0000", "51")) and "Konto" in text and not res[0].hints
    src = html_pdf(tmp_path / "a.pdf", "".join(f"<p>{x}</p>" for x in paragraphs))
    _, res = run([src], p, tmp_path / "b")
    raw = everything(res[0].target)
    assert not any(x in raw for x in ("DE02", "2020 51", "202051")) and "Konto" in raw


@pytest.mark.parametrize("text,field,want", [
    ("Vertrag AB12-3456\n7890-X liegt bei", Field("Policennummer", "CD98-7654-3210-Y"), ["AB12-3456\n7890-X"]),
    ("FIN WVWZZZ1KZ\nAW000001 blau", Field("Fahrgestellnummer", "WVWZZZ9KZBW111111"), ["WVWZZZ1KZ\nAW000001"]),
    ("Er ist Diplom\nSoziologe hier", Field("Beruf", "Diplom Soziologe"), ["Diplom\nSoziologe"]),
    ("Rückruf 0171 2345678", Field("Handynummer"), ["0171 2345678"]), ("geb. am 03.02.1950", Field("Geburtsdatum"), ["03.02.1950"]),
    ("Kundennummer 4711\n2026 begann", Field("Kundennummer"), ["4711"])])
def test_find_across_lines(text, field, want):
    assert [v for v, _ in found(text, field)] == want


def test_model_answers_without_the_line_break(tmp_path, monkeypatch):
    src = word(tmp_path / "a.docx", "Sie arbeitet als staatlich geprüfte", "Hauswirtschafterin in Teilzeit.")
    stub = Stub([])
    ask = stub.ask
    stub.ask = lambda s, u, f, t=400: {"vorhanden": True, "funde": [{"stelle": "staatlich geprüfte Hauswirtschafterin", "art": "Beruf"}]} \
        if "funde" in f["properties"] else ask(s, u, f, t)
    _, _, res = with_model([src], Project("p", custom=[Field("Beruf")]), tmp_path / "aus", stub, monkeypatch)
    assert lines(res[0].target) == ["Sie arbeitet als Beruf_001", " in Teilzeit."]


def test_half_a_value_is_reported(tmp_path):
    from pseudo_app import details
    p = Project("p", detail_modes={"account": BLACK})
    scan = engine.Scan([], p)
    scan.details = details.DetailBook(p)
    _, hints = engine.check([("Seite 1", "IBAN DE02 1203 0000"), ("Seite 1", "0000 2020 51")], tmp_path, p, set(), scan)
    assert len(hints) == 1 and "Konto" in hints[0]
