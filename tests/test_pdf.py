import sys
from pathlib import Path

import numpy as np
import pymupdf
import pytest

from pseudo_app import engine, pdf
from pseudo_app.project import Project

from conftest import TESTDATEN
from test_files import make, run

sys.path.insert(0, str(TESTDATEN))


def everything(path) -> str:
    """Alle Objekte und entpackten Inhalte der Datei, auch unsichtbare."""
    doc, out = pymupdf.open(path), []
    for x in range(1, doc.xref_length()):
        text = doc.xref_object(x)
        out.append(text)
        if doc.xref_is_stream(x) and "/Image" not in text:
            data = doc.xref_stream(x)
            out += [data.decode("latin1"), data.decode("utf-16-be", "ignore")]
    return "\n".join(out) + "\n".join(p.get_text() for p in doc) + Path(path).read_bytes().decode("latin1")


def html_pdf(path, html, rect=(60, 60, 535, 780), change=None):
    doc = pymupdf.open()
    page = doc.new_page()
    page.insert_htmlbox(pymupdf.Rect(rect), f'<div style="font-family:sans-serif;font-size:11pt">{html}</div>')
    if change:
        change(doc, page)
    doc.save(path)
    return path


def black(page, rect) -> float:
    """Anteil dunkler Punkte in einem Bereich."""
    pix = page.get_pixmap(dpi=100, clip=rect, colorspace=pymupdf.csRGB)
    return float((np.frombuffer(pix.samples, np.uint8) < 60).mean())


def test_redaction_does_not_move_other_text():
    """Schützt vor dem Fehler in pymupdf 2.0–2.3: Rest der Zeile rutscht nach links."""
    doc = pymupdf.open()
    page = doc.new_page()
    page.insert_text((50, 100), "Seine Kollegin Sabine Koehler hat die Teilnahme bestaetigt", fontsize=11)
    before = page.search_for("hat die")[0].x0
    page.add_redact_annot(page.search_for("Sabine Koehler")[0] + (.3, 4, -.3, -4), fill=False, cross_out=False)
    page.apply_redactions()
    assert abs(page.search_for("hat die")[0].x0 - before) < 0.1


def test_digital_pdf(tmp_path):
    src = TESTDATEN / "07_rechnung.pdf"
    before = src.read_bytes()
    project, res = run([src], Project("p"), tmp_path)
    r = res[0]
    assert src.read_bytes() == before and not r.error and not r.leaks
    assert not any("Nachname" in h for h in r.hints)
    raw = everything(r.target)
    for name in ("Müller", "Mueller", "mueller", "Yılmaz", "Köhler", "Farsi", "Kowalski", "Garc", "Nguy",
                 "Tim Lang", "Hoffmann", "Wagner"):
        assert name not in raw, name
    page = pymupdf.open(r.target)[0]
    text = page.get_text()
    for stays in ("Schäferstraße 12", "61348 Bad Homburg", "Geburtsdatum", "Betrag", "12.05.1980", "Deutschen Bank",
                  "hat die Teilnahme von Dr.", "bittet", "schriftlich bestätigt", "Hamburg", "Person_001"):
        assert stays in text, stays
    # Übriger Text steht an derselben Stelle wie im Original
    original = pymupdf.open(src)[0]
    for word in ("bittet", "Hamburg", "Geburtsdatum", "schriftlich"):
        assert abs(page.search_for(word)[0].x0 - original.search_for(word)[0].x0) < 0.2, word
    assert black(page, original.search_for("Sabine Köhler")[0] + (1, 3, -1, -3)) > 0.5
    assert len({p.id for p in project.persons.values()}) == 9
    assert not pymupdf.open(r.target).get_toc()[0][1].count("Müller") and not page.get_links()


def test_scan(tmp_path):
    files = [TESTDATEN / "08_scan.pdf"]
    _, res = run(files, Project("p"), tmp_path)
    r = res[0]
    assert not r.error and not r.leaks and any("Unterschriften" in h for h in r.hints)
    # Geschwärzte Datei noch einmal mit Texterkennung lesen
    _, blocks, _ = pdf.read(r.target.read_bytes())
    text = "\n".join(b.text for b in blocks)
    for name in ("Hoffmann", "Weber", "Eva", "Thomas", "Julia"):
        assert name not in text, name
    for stays in ("Lindenweg 3", "50667 Köln", "Kündigung", "Mit freundlichen Grüßen", "Schlüssel", "Wohnung"):
        assert stays in text, stays
    assert r.target.stat().st_size < 3 * files[0].stat().st_size


@pytest.mark.parametrize("angle", [0.0, 1.2, -1.2])
def test_scan_bars_cover_all_ink(tmp_path, angle):
    """Rund um die Balken darf nichts vom Namen herausschauen (auch keine Umlautpunkte, kein g/y)."""
    from PIL import Image
    names = ["Jürgen Güngöry", "Ägidius Öpping", "Peggy Jäger"]
    doc = pymupdf.open(html_pdf(tmp_path / "n.pdf", "".join(f"<p>Herr {n} war da.</p>" for n in names)))
    only = pymupdf.open(html_pdf(tmp_path / "o.pdf", "".join(
        f'<p><span style="color:#fff">Herr</span> {n} <span style="color:#fff">war da.</span></p>' for n in names)))
    out, images = pymupdf.open(), []
    for source in (doc, only):
        pix = source[0].get_pixmap(dpi=200, colorspace="gray")
        images.append(Image.frombytes("L", (pix.width, pix.height), pix.samples).rotate(
            angle, fillcolor=255, resample=Image.BICUBIC))
    images[0].save(tmp_path / "n.png")
    page = out.new_page()
    page.insert_image(page.rect, filename=tmp_path / "n.png")
    out.save(tmp_path / "scan.pdf")
    _, res = run([tmp_path / "scan.pdf"], Project("p"), tmp_path / "aus")
    result = pymupdf.open(res[0].target)
    pix = pymupdf.Pixmap(result, result[0].get_images()[0][0])
    left = np.frombuffer(pix.samples, np.uint8).reshape(pix.height, pix.stride)[:, ::pix.n][:, :pix.width]
    ink = np.asarray(images[1]) < 130                       # nur die Namen
    visible = (left[ink] < 170).mean()
    assert res[0].replaced == 3 and visible < 0.01, visible


def load(path):
    return engine.load(Path(path), Path(Path(path).name), Project("p"))


def test_manual_bar_removes_signature(tmp_path):
    scan = engine.Scan([load(TESTDATEN / "08_scan.pdf")], Project("p"))
    file = scan.files[0]
    area = (60, 270, 230, 330)
    file.manual[0] = [area]
    resolver = scan.resolver()
    while q := resolver.next_question():
        resolver.answer(q.candidates[0][0].id)
    r = engine.pseudonymize(scan, resolver.project, tmp_path)[0]
    doc = pymupdf.open(r.target)
    assert black(doc[0], pymupdf.Rect(area) + (2, 2, -2, -2)) == 1.0
    image = pymupdf.Pixmap(doc, doc[0].get_images()[0][0])       # auch im Bild selbst gelöscht
    z = image.width / doc[0].rect.width
    a = np.frombuffer(image.samples, np.uint8).reshape(image.height, image.stride)[:, ::image.n]
    part = a[int(area[1] * z) + 9:int(area[3] * z) - 9, int(area[0] * z) + 9:int(area[2] * z) - 9]
    assert part.max() - part.min() < 12


def test_same_person_across_formats(tmp_path):
    a = make(tmp_path / "a.xlsx", [["Name"], ["Müller, Max"]])
    b = html_pdf(tmp_path / "b.pdf", "<p>Heute kam Max Müller zu uns.</p>")
    project, res = run([a, b, TESTDATEN / "05_brief.docx"], Project("p"), tmp_path / "aus")
    max_ = next(p.id for p in project.persons.values() if p.display == "Max Müller")
    assert f"Person_{max_:03d}" in pymupdf.open(res[1].target)[0].get_text()


def test_name_across_lines_and_hyphenation(tmp_path):
    words = "Bei der Besprechung am Montag waren neben den Kollegen aus dem Einkauf auch noch "
    def change(doc, page):
        for i, line in enumerate((words + "Sabine", "Beispielfrau und später Herr Dr. Peter Mustermann zusammen mit Frau Hoff-",
                                  "mann anwesend, danach ging es weiter mit dem nächsten Punkt der Tagesordnung.")):
            page.insert_text((50, 100 + 14 * i), line, fontsize=10)
    src = html_pdf(tmp_path / "u.pdf", "", change=change)
    file = load(src)
    assert "Sabine Beispielfrau und" in file.blocks[0].text and "Frau Hoffmann anwesend" in file.blocks[0].text
    _, res = run([src], Project("p"), tmp_path / "aus")
    raw = everything(res[0].target)
    for name in ("Sabine", "Beispielfrau", "Mustermann", "Hoff", "mann anw"):
        assert name not in raw, name


@pytest.mark.parametrize("angle", [90, 180, 270])
def test_rotated_pages(tmp_path, angle):
    src = html_pdf(tmp_path / "r.pdf", "<p>Heute kam Max Müller zu uns und blieb lange.</p>",
                   change=lambda d, p: p.set_rotation(angle))
    _, res = run([src], Project("p"), tmp_path / "aus")
    page = pymupdf.open(res[0].target)[0]
    assert "Müller" not in everything(res[0].target) and "blieb lange" in page.get_text()
    original = pymupdf.open(src)[0]
    assert page.rect.width == pytest.approx(original.rect.width, abs=1)


def test_text_as_outlines(tmp_path):
    """Schrift als Linien (kein Text, kein Bild): wird per Bild gelesen und wirklich entfernt."""
    plain = pymupdf.open(html_pdf(tmp_path / "t.pdf", "<p>Heute kam Max Müller zu uns und blieb sehr lange.</p>"))
    svg = pymupdf.open(stream=plain[0].get_svg_image(text_as_path=True).encode(), filetype="svg")
    (tmp_path / "linien.pdf").write_bytes(svg.convert_to_pdf())
    assert not pymupdf.open(tmp_path / "linien.pdf")[0].get_text().strip()
    _, res = run([tmp_path / "linien.pdf"], Project("p"), tmp_path / "aus")
    assert res[0].replaced == 1
    text = "\n".join(b.text for b in pdf.read(res[0].target.read_bytes())[1])
    assert "Müller" not in text and "sehr lange" in text


def test_searchable_scan(tmp_path):
    """Scan mit unsichtbarer Textebene: Bild und Text müssen beide sauber sein."""
    scan = pymupdf.open(TESTDATEN / "08_scan.pdf")
    pix = scan[0].get_pixmap(dpi=200, colorspace=pymupdf.csRGB)
    (tmp_path / "s.pdf").write_bytes(pix.pdfocr_tobytes(language="Latin", tessdata=str(pdf.OCR_DATA)))
    assert "Weber" in pymupdf.open(tmp_path / "s.pdf")[0].get_text()
    _, res = run([tmp_path / "s.pdf"], Project("p"), tmp_path / "aus")
    assert not res[0].leaks and "Weber" not in everything(res[0].target)
    bars = [d for d in pymupdf.open(res[0].target)[0].get_drawings() if d["fill"] == (0, 0, 0)]
    assert 5 <= len(bars) <= 7                                  # nicht doppelt übereinander


def test_hidden_content(tmp_path):
    """Weißer Text, Text außerhalb der Seite, Anhang, Alternativtext."""
    def change(doc, page):
        page.insert_text((60, 300), "Geheim: Erika Beispiel", fontsize=8, color=(1, 1, 1))
        page.insert_text((60, 700), "Erika Beispiel abgeschnitten")
        page.set_cropbox(pymupdf.Rect(0, 0, 595, 500))
        doc.embfile_add("liste.txt", b"Erika Beispiel")
        tree = doc.get_new_xref()
        doc.update_object(tree, "<</Type/StructTreeRoot/Alt(Foto von Erika Beispiel)>>")
        doc.xref_set_key(doc.pdf_catalog(), "StructTreeRoot", f"{tree} 0 R")
    src = html_pdf(tmp_path / "h.pdf", "<p>Vertrag mit Erika Beispiel über die Wohnung.</p>", change=change)
    assert "Beispiel" in everything(src)
    _, res = run([src], Project("p"), tmp_path / "aus")
    assert "Beispiel" not in everything(res[0].target) and not res[0].leaks
    assert "Angehängte Dateien wurden entfernt." in res[0].hints


def test_password_and_restore(tmp_path):
    doc = pymupdf.open(TESTDATEN / "07_rechnung.pdf")
    doc.save(tmp_path / "zu.pdf", encryption=pymupdf.PDF_ENCRYPT_AES_256, user_pw="x", owner_pw="y")
    with pytest.raises(engine.FileProblem, match="Passwort"):
        load(tmp_path / "zu.pdf")
    back = engine.restore([load(TESTDATEN / "07_rechnung.pdf")], Project("p"), tmp_path / "z")
    assert "nicht zurückübersetzen" in back[0].error and back[0].target is None


@pytest.mark.parametrize("mark", ["-", "\u00ad", "\u2010"])
def test_hyphenation_across_blocks(tmp_path, mark):
    """Manche PDFs machen aus jeder Zeile einen eigenen Block: "Bewilli-" darf kein Name werden."""
    page_lines = ["Sehr geehrte Frau Seiden" + mark, "sticker, die Stadt erteilt die Bewilli" + mark, "gung. Kosten der Kranken-", "und Pflegeversicherung trägt das Amt."]
    from pseudo_app import pdf
    blocks, y = [], 100
    for text in page_lines:
        blocks.append([pdf._Line([(c, pymupdf.Rect(50 + 6 * i, y, 56 + 6 * i, y + 11)) for i, c in enumerate(text)])])
        y += 26
    out = []
    pdf._Group(blocks, 595).emit("Seite 1", out)
    text = "\n".join(b.text for b in out)
    assert "Seidensticker, die" in text and "Bewilligung." in text and "Kranken-" in text
    assert all(len(b.text) == len(b.boxes) for b in out)
