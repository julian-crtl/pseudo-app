"""Option „Metadaten vollständig entfernen“."""
import io
import zipfile
from datetime import datetime

import openpyxl
import pymupdf
import pytest
from docx import Document
from docx.oxml import parse_xml
from docx.oxml.ns import nsdecls
from PIL import Image
from PIL.PngImagePlugin import PngInfo

from pseudo_app import metadata
from pseudo_app.project import Project

from test_address import everything_zip, lines
from test_files import grid, run
from test_pdf import everything


def photo(kind="JPEG", rotation=1) -> bytes:
    out = io.BytesIO()
    image = Image.linear_gradient("L").resize((120, 80)).convert("RGB")
    if kind == "PNG":
        info = PngInfo()
        info.add_text("Comment", "Praxis Geheimort")
        image.save(out, "PNG", pnginfo=info)
    else:
        exif = Image.Exif()
        exif[0x0110], exif[0x0132], exif[0x0112] = "KameraGeheim", "2024:02:03 10:00:00", rotation
        exif.get_ifd(0x8825)[1] = "N"
        image.save(out, "JPEG", exif=exif, comment=b"Kommentar Geheimort")
    return out.getvalue()


def pixels(data):
    return Image.open(io.BytesIO(data)).tobytes()


def test_images_keep_their_pixels():
    for data in (photo(), photo("PNG")):
        clean = metadata.clean_image(data)
        assert pixels(clean) == pixels(data) and b"Geheim" in data and b"Geheim" not in clean
    assert not Image.open(io.BytesIO(metadata.clean_image(photo()))).getexif()


def test_rotation_survives():
    exif = Image.open(io.BytesIO(metadata.clean_image(photo(rotation=6)))).getexif()
    assert dict(exif) == {0x0112: 6}


def test_broken_or_other_images_are_untouched():
    for data in (b"", b"GIF89a...", b"\xff\xd8", b"\xff\xd8\xff"):
        assert metadata.clean_image(data) == data


@pytest.fixture
def letter(tmp_path):
    d = Document()
    c = d.core_properties
    c.title, c.keywords, c.comments, c.category = "Geheimtitel", "Geheimwort", "Geheimkommentar", "Geheimkategorie"
    c.created, c.author = datetime(2021, 3, 4, 5, 6), "Sabine Köhler"
    p = d.add_paragraph("Befund für Herrn Max Müller.")
    p._p.set("{http://schemas.openxmlformats.org/wordprocessingml/2006/main}rsidR", "00AB12CD")
    p._p.append(parse_xml(f'<w:ins {nsdecls("w")} w:id="1" w:author="X" w:date="2021-03-04T05:06:00Z"><w:r><w:t>Neu</w:t></w:r></w:ins>'))
    d.element.body.insert(1, parse_xml(
        f'<w:sdt {nsdecls("w")}><w:sdtPr><w:dataBinding w:xpath="/x" w:storeItemID="{{0}}"/></w:sdtPr>'
        '<w:sdtContent><w:p><w:r><w:t>Titel auf dem Deckblatt</w:t></w:r></w:p></w:sdtContent></w:sdt>'))
    d.add_picture(io.BytesIO(photo()))
    d.save(tmp_path / "brief.docx")
    return tmp_path / "brief.docx"


def test_word(letter, tmp_path):
    _, res = run([letter], Project("p"), tmp_path / "aus")
    core = zipfile.ZipFile(res[0].target).read("docProps/core.xml").decode()
    assert "Geheimtitel" in core and "Köhler" not in core                       # ohne Option: nur Namen weg
    _, res = run([letter], Project("p", strip_metadata=True), tmp_path / "an")
    assert not res[0].error
    raw = everything_zip(res[0].target)
    for gone in ("Geheim", "2021", "rsidR=", "00AB12CD", "dataBinding"):
        assert gone not in raw, gone
    assert "Titel auf dem Deckblatt" in raw and "Befund für Herrn Person_001.Neu" in lines(res[0].target)
    with zipfile.ZipFile(res[0].target) as z:
        assert {i.date_time[0] for i in z.infolist()} == {1980} and z.testzip() is None
        image = next(z.read(n) for n in z.namelist() if "/media/" in n)
        assert Image.open(io.BytesIO(image)).size == (120, 80)
    doc = Document(res[0].target)
    assert doc.core_properties.title == "" and len(doc.inline_shapes) == 1


def test_excel(tmp_path):
    wb = openpyxl.Workbook()
    wb.properties.title, wb.properties.keywords = "Geheimtitel", "Geheimwort"
    wb.custom_doc_props.append(openpyxl.packaging.custom.StringProperty(name="Projekt", value="Geheimprojekt"))
    wb.active.append(["Name", "Wert"])
    wb.active.append(["Max Müller", 5])
    wb.save(tmp_path / "a.xlsx")
    assert "Geheimprojekt" in everything_zip(tmp_path / "a.xlsx")
    _, res = run([tmp_path / "a.xlsx"], Project("p", strip_metadata=True), tmp_path / "an")
    raw = everything_zip(res[0].target)
    assert "Geheim" not in raw and "created" not in raw
    assert grid(res[0].target) == [["Name", "Wert"], ["Person_001", 5]]


def test_pdf(tmp_path):
    doc = pymupdf.open()
    page = doc.new_page()
    page.insert_text((60, 80), "Befund von Max Mueller")
    page.insert_image(pymupdf.Rect(60, 100, 100, 126), stream=photo())
    doc.set_metadata({"title": "Geheimtitel", "keywords": "Geheimwort"})
    note = doc.get_new_xref()
    doc.update_object(note, "<</Type/Metadata/Subtype/XML>>")
    doc.update_stream(note, b"<x>Geheimdaten</x>")
    doc.xref_set_key(page.xref, "Metadata", f"{note} 0 R")
    doc.save(tmp_path / "a.pdf")
    assert "KameraGeheim" in (tmp_path / "a.pdf").read_bytes().decode("latin1")
    _, res = run([tmp_path / "a.pdf"], Project("p", strip_metadata=True), tmp_path / "an")
    assert not res[0].error and "Geheim" not in everything(res[0].target)
    out = pymupdf.open(res[0].target)
    info = out.extract_image(out[0].get_images()[0][0])
    assert (info["width"], info["height"]) == (120, 80) and pixels(info["image"]) == pixels(photo())
    assert not any(out.metadata.get(k) for k in ("title", "keywords", "author", "creationDate", "modDate"))
