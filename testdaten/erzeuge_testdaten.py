"""Erzeugt Test-Dateien für Excel und Word. Alle Namen und Daten sind frei erfunden."""
from datetime import date
from pathlib import Path

from docx import Document
from openpyxl import Workbook
from openpyxl.chart import BarChart, Reference
from openpyxl.comments import Comment
from openpyxl.styles import Font, PatternFill
from openpyxl.worksheet.datavalidation import DataValidation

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


if __name__ == "__main__":
    kunden()
    schreibweisen()
    international()
    namensvettern()
    brief()
    protokoll()
    print("Testdateien erzeugt in", ORDNER)
