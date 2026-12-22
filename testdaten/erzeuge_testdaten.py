"""Erzeugt Test-Excel-Dateien. Alle Namen und Daten sind frei erfunden."""
from datetime import date
from pathlib import Path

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


if __name__ == "__main__":
    kunden()
    schreibweisen()
    international()
    print("Testdateien erzeugt in", ORDNER)
