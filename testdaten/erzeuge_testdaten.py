"""Erzeugt Test-Dateien für Excel, Word und PDF. Alle Namen und Daten sind frei erfunden."""
import io
from datetime import date
from pathlib import Path

import numpy as np
import pymupdf

from docx import Document
from openpyxl import Workbook
from openpyxl.chart import BarChart, Reference
from openpyxl.comments import Comment
from openpyxl.styles import Font, PatternFill
from openpyxl.worksheet.datavalidation import DataValidation
from PIL import Image, ImageDraw, ImageFilter

ORDNER = Path(__file__).parent


def blatt(wb, titel, kopf, zeilen, start=1):
    ws = wb.create_sheet(titel)
    for s, text in enumerate(kopf, 1):
        zelle = ws.cell(start, s, text)
        zelle.font = Font(bold=True, color="FFFFFF")
        zelle.fill = PatternFill("solid", fgColor="305496")
        ws.column_dimensions[zelle.column_letter].width = 24
    for z, zeile in enumerate(zeilen, start + 1):
        for s, wert in enumerate(zeile, 1):
            zelle = ws.cell(z, s, wert)
            if isinstance(wert, date):
                zelle.number_format = "DD.MM.YYYY"
    return ws


def neu():
    wb = Workbook()
    wb.remove(wb.active)
    return wb


def kunden():
    """Einfacher Fall: dieselben Personen auf mehreren Blättern."""
    p = {
        "max": ("Max Müller", date(1980, 5, 12), "männlich"),
        "anna": ("Anna Schmidt", date(1992, 11, 3), "weiblich"),
        "peter": ("Peter Wagner", date(1975, 1, 30), "männlich"),
        "sabine": ("Sabine Köhler", date(1968, 7, 19), "weiblich"),
        "luca": ("Luca Becker", date(2001, 9, 9), "divers"),
        "julia": ("Julia Hoffmann", date(1988, 2, 28), "weiblich"),
        "karl": ("Karl von der Heide", date(1955, 12, 24), "männlich"),
    }
    kopf = ["Name", "Geburtsdatum", "Geschlecht"]
    wb = neu()
    blatt(wb, "Januar", kopf, [p[k] for k in ("max", "anna", "peter", "karl")])
    blatt(wb, "Februar", kopf, [p[k] for k in ("anna", "sabine", "max", "luca")])
    blatt(wb, "März", kopf, [p[k] for k in ("julia", "karl", "max", "anna", "peter")])
    wb.save(ORDNER / "01_kunden_einfach.xlsx")


def schreibweisen():
    """Schwieriger Fall: Varianten, Titel, Tippfehler, Kopfzeile weiter unten,
    Bemerkungen im Freitext, Kommentar, Formel, Diagramm, ausgeblendetes Blatt."""
    wb = neu()
    wb.properties.creator = "Sabine Köhler"
    wb.properties.lastModifiedBy = "Max Müller"
    ws = blatt(wb, "Team Nord", ["Mitarbeiter", "Geburtstag", "Geschlecht", "Bemerkung"], [
        ("Müller, Max", date(1980, 5, 12), "m", "Vertretung durch Anna Schmidt"),
        ("Dr. Anna Schmidt", date(1992, 11, 3), "w", None),
        ("Köhler, Sabine", date(1968, 7, 19), "w", "Rückfragen an max.mueller@example.com"),
        ("Hans-Peter Vogt", date(1971, 3, 8), "m", "Herr Müller übernimmt ab Mai"),
    ], start=4)
    ws["A1"] = "Übersicht Team Nord"
    ws["A2"] = "Verantwortlich: Sabine Köhler"
    ws["A5"].comment = Comment("Max Müller ist ab Juni in Elternzeit.", "Sabine Köhler")
    ws["F4"], ws["F5"] = "Anzahl", "=COUNTA(A5:A8)"
    ws["G4"], ws["G5"] = "Einträge", '=COUNTIF(A5:A8,"Müller, Max")'
    dv = DataValidation(type="list", formula1='"Max Müller,Anna Schmidt"')
    ws.add_data_validation(dv)
    dv.add("F8")
    diagramm = BarChart()
    diagramm.add_data(Reference(ws, min_col=6, min_row=4, max_row=5), titles_from_data=True)
    ws.add_chart(diagramm, "I4")
    blatt(wb, "Team Süd", ["Geschlecht", "Name, Vorname", "Geburtsdatum"], [
        ("m", "M. Müller", date(1980, 5, 12)),
        ("w", "Frau Schmidt", date(1992, 11, 3)),
        ("w", "Sabine Koehler", date(1968, 7, 19)),
        ("m", "Hans Peter Vogt", date(1971, 3, 8)),
        ("m", "Max Mülller", date(1980, 5, 12)),
    ])
    ws = blatt(wb, "Ehemalige", ["Mitarbeiter/in", "Geb.-Datum", "Geschlecht"], [
        ("Peter Wagner", date(1975, 1, 30), "m"),
        ("Maria Müller", date(1983, 4, 1), "w"),
    ])
    ws.sheet_state = "hidden"
    wb.save(ORDNER / "02_mitarbeiter_schreibweisen_Max_Müller.xlsx")


def international():
    wb = neu()
    blatt(wb, "Kurs A", ["Teilnehmer:in", "Geburtsdatum", "Geschlecht"], [
        ("Nguyễn Thị Lan", date(1995, 6, 14), "weiblich"),
        ("José García López", date(1986, 10, 2), "männlich"),
        ("Zoë O'Brien", date(1999, 1, 17), "weiblich"),
        ("Ayşe Yılmaz", date(1990, 8, 25), "weiblich"),
    ])
    blatt(wb, "Kurs B", ["Teilnehmer:in", "Geburtsdatum", "Geschlecht"], [
        ("Ayse Yilmaz", date(1990, 8, 25), "weiblich"),
        ("Łukasz Kowalski", date(1978, 3, 3), "männlich"),
        ("Jose Garcia Lopez", date(1986, 10, 2), "männlich"),
        ("Mohammed al-Farsi", date(1982, 12, 11), "männlich"),
        ("Max Müller", date(1980, 5, 12), "männlich"),
    ])
    blatt(wb, "Warteliste", ["Vollständiger Name", "Geburtstag", "Geschlecht"], [
        ("Zoe O’Brien", date(1999, 1, 17), "weiblich"),
        ("Olga Iwanowa", date(1973, 5, 6), "weiblich"),
        ("Anna Schmidt und Peter Wagner", None, None),
    ])
    wb.save(ORDNER / "03_teilnehmer_international.xlsx")


def namensvettern():
    """Zwei verschiedene Personen, die exakt gleich heißen."""
    wb = neu()
    kopf = ["Name", "Geburtsdatum", "Geschlecht"]
    blatt(wb, "Filiale 1", kopf, [("Thomas Weber", date(1970, 2, 1), "m"), ("Eva Lang", date(1985, 6, 6), "w")])
    blatt(wb, "Filiale 2", kopf, [("Thomas Weber", date(1999, 9, 30), "m"), ("Eva Lang", date(1985, 6, 6), "w")])
    wb.save(ORDNER / "04_namensvettern.xlsx")


def brief():
    d = Document()
    d.core_properties.author = "Sabine Köhler"
    d.sections[0].header.paragraphs[0].text = "Aktenzeichen 12/2024 – Max Müller"
    d.add_heading("Beschwerde von Max Müller", 1)
    d.add_paragraph("Sehr geehrte Frau Schmidt,")
    p = d.add_paragraph("am Montag hat sich ")
    p.add_run("Max ").bold = True               # Name absichtlich auf mehrere Abschnitte verteilt
    p.add_run("Mül")
    p.add_run("ler").italic = True
    p.add_run(" bei uns gemeldet. Herr Müller war mit der Lieferung nicht zufrieden. "
              "Müllers Antrag liegt bei.")
    d.add_paragraph("Seine Schwester Maria Müller und Dr. Mohammed al-Farsi waren ebenfalls anwesend. "
                    "Die Schäferstraße in Bad Homburg wurde am Freitag gesperrt.")
    d.add_paragraph("Zeugin Klein sagte aus, dass Koch nicht anwesend war.")
    d.add_paragraph("Rückfragen bitte an max.mueller@example.com.")
    d.add_paragraph("Mit freundlichen Grüßen\nSabine Köhler")
    d.save(ORDNER / "05_brief.docx")


def protokoll():
    d = Document()
    d.add_heading("Protokoll der Teamsitzung", 1)
    d.add_paragraph("Leitung: Peter Wagner")
    t = d.add_table(rows=1, cols=3)
    for z, text in zip(t.rows[0].cells, ("Teilnehmer", "Abteilung", "Unterschrift")):
        z.text = text
    for name, abteilung in (("Schmidt, Anna", "Einkauf"), ("Nguyễn Thị Lan", "Versand"), ("Tim Lang", "IT")):
        zeile = t.add_row().cells
        zeile[0].text, zeile[1].text = name, abteilung
    d.add_paragraph("Frau Schmidt berichtet über den Einkauf. Der Winter war lang, die Kosten stiegen.")
    d.add_paragraph("Die Deutsche Bank und das Max-Planck-Institut haben noch nicht geantwortet.")
    d.save(ORDNER / "06_protokoll.docx")


def rechnung():
    """Digitales PDF mit Tabelle, Formularfeld, Kommentar, Lesezeichen und Link."""
    d = pymupdf.open()
    s = d.new_page()
    s.insert_htmlbox(pymupdf.Rect(60, 50, 535, 420), """<div style="font-family:sans-serif;font-size:11pt">
<p>Frau<br>Ayşe Yılmaz<br>Schäferstraße 12<br>61348 Bad Homburg</p>
<h2>Rechnung für Max Müller</h2><p>Sehr geehrte Frau Yılmaz,</p>
<p>wie am Montag besprochen, übernimmt <b>Max Müller</b> die Kosten für den Kurs in Hamburg. Seine Kollegin Sabine
Köhler hat die Teilnahme von Dr. Mohammed al-Farsi und Łukasz Kowalski schriftlich bestätigt. Herr Müller bittet
darum, die Unterlagen direkt an max.mueller@example.com zu senden. Der Betrag von 1.250,00 € ist bis zum
31.03.2024 fällig, danach fallen Gebühren der Deutschen Bank an.</p>
<p>Mit freundlichen Grüßen</p><p>José García López</p></div>""")
    zeilen = [("Teilnehmer", "Geburtsdatum", "Betrag"), ("Müller, Max", "12.05.1980", "500,00 €"),
              ("Nguyễn Thị Lan", "14.06.1995", "500,00 €"), ("Tim Lang", "02.02.1990", "250,00 €")]
    for z, zeile in enumerate(zeilen):
        for sp, text in enumerate(zeile):
            feld = pymupdf.Rect(60 + sp * 155, 440 + z * 22, 215 + sp * 155, 462 + z * 22)
            s.draw_rect(feld, color=(.6, .6, .6), width=.5)
            s.insert_htmlbox(feld + (4, 3, -4, 0), f'<span style="font-family:sans-serif;font-size:10pt">{text}</span>')
    s.insert_text((60, 575), "Ansprechpartner:", fontsize=10)
    w = pymupdf.Widget()
    w.field_name, w.field_type, w.field_value = "Ansprechpartner", pymupdf.PDF_WIDGET_TYPE_TEXT, "Julia Hoffmann"
    w.rect, w.text_fontsize = pymupdf.Rect(150, 562, 330, 580), 10
    s.add_widget(w)
    s.add_text_annot((500, 60), "Bitte mit Sabine Köhler klären.").set_info(title="Peter Wagner")
    ziel = s.search_for("max.mueller@example.com")[0]
    s.insert_link({"kind": pymupdf.LINK_URI, "from": ziel, "uri": "mailto:max.mueller@example.com"})
    d.set_toc([[1, "Rechnung Max Müller", 1]])
    d.set_metadata({"title": "Rechnung Max Müller", "author": "Sabine Köhler"})
    d.save(ORDNER / "07_rechnung.pdf", garbage=3, deflate=True)


def scan():
    """Nachgeahmter Scan: schief, verrauscht, mit Unterschrift. Seite 2 liegt quer."""
    seiten = ["""<p>Peter Wagner<br>Lindenweg 3<br>50667 Köln</p><h2>Kündigung</h2>
<p>Sehr geehrte Frau Hoffmann,</p><p>hiermit kündige ich meinen Vertrag zum Ende des Jahres. Meine Frau Eva Wagner
und mein Nachbar Thomas Weber haben die Kündigung als Zeugen gelesen. Bitte senden Sie die Bestätigung an meine
Adresse in Köln. Herr Weber steht für Rückfragen zur Verfügung.</p><p>Mit freundlichen Grüßen</p>
<p style="margin-top:60pt">Peter Wagner</p>""",
              """<h2>Anlage</h2><p>Die Übergabe der Schlüssel erfolgte am Freitag durch Julia Hoffmann an Thomas Weber.
Der Zustand der Wohnung wurde gemeinsam geprüft und in Ordnung befunden.</p>"""]
    aus, zufall = pymupdf.open(), np.random.default_rng(1)
    for nr, html in enumerate(seiten):
        d = pymupdf.open()
        s = d.new_page()
        s.insert_htmlbox(pymupdf.Rect(65, 70, 530, 700),
                         f'<div style="font-family:serif;font-size:12pt">{html}</div>')
        pix = s.get_pixmap(dpi=200, colorspace="gray")
        bild = Image.frombytes("L", (pix.width, pix.height), pix.samples)
        if nr == 0:                             # Unterschrift als Kringel
            x, y = 200, 1010
            punkte = [(x + i * 6, y + 28 * np.sin(i / 2.1) * np.cos(i / 9)) for i in range(60)]
            ImageDraw.Draw(bild).line(punkte, fill=60, width=4)
        bild = bild.rotate(0.9, fillcolor=250, resample=Image.BICUBIC).filter(ImageFilter.GaussianBlur(.6))
        punkte = np.asarray(bild).astype(int) + zufall.normal(0, 14, (bild.height, bild.width)).astype(int)
        bild = Image.fromarray(punkte.clip(0, 255).astype("uint8"))
        breite, hoehe = s.rect.width, s.rect.height
        if nr == 1:
            bild, breite, hoehe = bild.rotate(90, expand=True), hoehe, breite
        puffer = io.BytesIO()
        bild.save(puffer, "JPEG", quality=70)
        q = aus.new_page(width=breite, height=hoehe)
        q.insert_image(q.rect, stream=puffer.getvalue())
    aus.save(ORDNER / "08_scan.pdf", garbage=3, deflate=True)


def arztbrief():
    d = Document()
    for zeile in """Sehr geehrte Frau Kollegin Dr. Brandstetter,
wir berichten über Ihren Patienten Herrn Tobias Reinfeld, der sich in unserer stationären Behandlung befand.
Diagnosen: Akute Cholezystitis, arterielle Hypertonie, Morbus Basedow, Z. n. Appendektomie 1998
Medikation: Ramipril 5 mg 1-0-0, Clexane 40 mg s. c., Novalgin 500 mg bei Bedarf
Impfungen: Priorix, Rotarix
Untersuchung: Murphy-Zeichen positiv, McBurney und Lanz unauffällig, Rinne beidseits positiv, Weber nicht lateralisiert.
Babinski beidseits negativ, Lasègue negativ, Romberg unsicher. Physiotherapie nach Bobath empfohlen.
Die Operation erfolgte durch Oberarzt Dr. Falkner. Postoperativ Verlegung auf die Normalstation.
Hartmann aus der Verwaltung wurde informiert. Schwester Marit begleitete Herrn Reinfeld.
Prof. Dr. med. Henrike Sandmann""".splitlines():
        d.add_paragraph(zeile)
    d.save(ORDNER / "09_arztbrief.docx")


if __name__ == "__main__":
    kunden()
    schreibweisen()
    international()
    namensvettern()
    brief()
    protokoll()
    rechnung()
    scan()
    arztbrief()
    print("Testdateien erzeugt in", ORDNER)
