"""Wortlisten für die Namenserkennung im Fließtext."""
from __future__ import annotations

from functools import lru_cache

# Häufige deutsche Nachnamen. Dienen nur als Hinweis, nie als alleiniger Beweis.
SURNAMES = {w.lower() for w in """Müller Schmidt Schneider Fischer Weber Meyer Wagner Becker Schulz Hoffmann
Schäfer Koch Bauer Richter Klein Wolf Schröder Neumann Schwarz Zimmermann Braun Krüger Hofmann Hartmann
Lange Schmitt Werner Schmitz Krause Meier Lehmann Schmid Schulze Maier Köhler Herrmann König Walter Mayer
Huber Kaiser Fuchs Peters Lang Scholz Möller Weiß Jung Hahn Schubert Vogel Friedrich Keller Günther Frank
Berger Winkler Roth Beck Lorenz Baumann Franke Albrecht Schuster Simon Ludwig Böhm Winter Kraus Martin
Schumacher Krämer Vogt Stein Jäger Otto Sommer Groß Seidel Heinrich Brandt Haas Schreiber Graf Schulte
Dietrich Ziegler Kuhn Kühn Pohl Engel Horn Busch Bergmann Thomas Voigt Sauer Arnold Wolff Pfeiffer
Hoffmeister Ritter Lindner Kaufmann Seifert Nowak Kowalski Yilmaz Kaya Demir Öztürk Çelik Şahin
Beyer Barth Ernst Hübner Fiedler Wenzel Kramer Bender Reuter Götz Kirchner Wilhelm Marx Ebert Behrens
Hansen Petersen Jansen Janssen Paulsen Schütz Schütte Thiel Kunz Ullrich Ulrich Brinkmann Mertens
Hermann Lutz Naumann Noack Nguyen Pham Tran Popescu Ivanov Petrov Hein Heinz Konrad Reinhardt""".split()}

# Berufs-/Rollenwörter, die das Sprachmodell manchmal zum Namen zählt ("Zeugin Klein")
ROLE_WORDS = {w.lower() for w in """Zeuge Zeugin Kunde Kundin Mieter Mieterin Vermieter Vermieterin Patient
Patientin Mandant Mandantin Klient Klientin Kollege Kollegin Mitarbeiter Mitarbeiterin Teilnehmer
Teilnehmerin Ansprechpartner Ansprechpartnerin Geschäftsführer Geschäftsführerin Leiter Leiterin Richter
Richterin Rechtsanwalt Rechtsanwältin Notar Notarin Arzt Ärztin Lehrer Lehrerin Schüler Schülerin
Direktor Direktorin Präsident Präsidentin Bürgermeister Bürgermeisterin Minister Ministerin Nachbar
Nachbarin Bruder Schwester Vater Mutter Sohn Tochter Eheleute Familie Kläger Klägerin Beklagter Beklagte
Name Kontakt Liebe Lieber Hallo Guten Tag Unterschrift
Käufer Käuferin Verkäufer Verkäuferin Erwerber Erwerberin Veräußerer Veräußerin Auftraggeber Auftraggeberin Auftragnehmer
Auftragnehmerin Besteller Bestellerin Lieferant Lieferantin Makler Maklerin Pächter Pächterin Verpächter Verpächterin Eigentümer
Eigentümerin Besitzer Besitzerin Halter Halterin Vorbesitzer Züchter Züchterin Gläubiger Gläubigerin Schuldner Schuldnerin Bürge
Bürgin Darlehensgeber Darlehensgeberin Darlehensnehmer Darlehensnehmerin Leasinggeber Leasingnehmer Versicherungsnehmer
Versicherungsnehmerin Arbeitgeber Arbeitgeberin Arbeitnehmer Arbeitnehmerin Gesellschafter Gesellschafterin Prokurist Prokuristin
Bevollmächtigter Bevollmächtigte Vertreter Vertreterin Treuhänder Treuhänderin Erblasser Erblasserin Vermächtnisnehmer Schenker
Schenkerin Beschenkter Beschenkte Partei Parteien Vertragspartei Vertragsparteien Vertragspartner Vertragspartnerin Beteiligter
Beteiligte Erschienener Erschienene Unterzeichner Unterzeichnerin Berater Beraterin Fachberater Fachberaterin Monteur Monteurin""".split()}

# Nach einer Anrede folgen manchmal Funktionen statt Namen
AFTER_TITLE_NOT_NAME = {"doktor", "professor", "professorin", "kollege", "kollegin", "direktor", "direktorin",
                        "präsident", "präsidentin", "minister", "ministerin", "bundeskanzler",
                        "bundeskanzlerin", "bürgermeister", "bürgermeisterin", "rechtsanwalt",
                        "rechtsanwältin", "vorsitzender", "vorsitzende", "richter", "richterin"}


# Wörter aus Buchungstexten und Stichworten, die am Rand eines Fundes nicht zum Namen gehören
NOT_IN_NAMES = {w.lower() for w in """Miete Mietzahlung Nebenkosten Kaution Wohnung Whg Haus Garage Stellplatz Rechnung Rechnungsnummer
Rechnungsnr RE RG RNR Nr Nummer Kunde Kundennummer KdNr Rate Raten Ratenzahlung Restzahlung Anzahlung Abschlag Nachzahlung
Rueckzahlung Rückzahlung Erstattung Auslagen Gehalt Lohn Lohnzahlung Honorar Unterhalt Taschengeld Spende Beitrag Mitgliedsbeitrag
Quartal Monat Januar Februar März Maerz April Mai Juni Juli August September Oktober November Dezember Jan Feb Mrz Apr Jun Jul
Aug Sep Sept Okt Nov Dez Behandlung Privatrechnung Zahnarzt
Implantat Therapie Physiotherapie Massage Praxis Termin Fortbildung Teilnahme Seminar Kurs Geschenk Geburtstag Geburtstagsgeschenk
Danke Vielen Dank Gruss Gruß Grüße Gruesse Alles Gute Oma Opa Papa Mama Mutti Vati Tante Onkel Kind Kinder Fam Familie Eheleute
Herr Herrn Frau Hr Fr Dr Prof Med Fa Firma An Von Für Fuer Vom Und Der Die Das Dem Den Ihr Ihre Unser Mein Meine Bei Bzgl Betr
Betreff Betrifft Verwendungszweck Zweck Überweisung Ueberweisung Gutschrift Lastschrift Dauerauftrag Kartenzahlung Barauszahlung
Einzahlung Abbuchung Auftrag Bestellung Lieferung Vertrag Vertragskonto Versicherung Leasing Leasingrate Darlehen Kredit
Zinsen Tilgung Sparplan Depot Konto Umbuchung Uebertrag Übertrag Wartung Reparatur Montage Handwerkerrechnung Putzhilfe
Std Stunden Euro EUR Bar Privat Mieter Mieterin Vermieter Patient Patientin Pat Name Geb Abo Buchung Ref Info Datum Vorgang
Hebammenrechnung Steuer Lohnsteuer Finanzamt Anteil Reise Urlaub Essen Einkauf Rezept Attest Gutachten Befund Labor Eigenanteil
Zuzahlung Gez Whg Zaunbau Hilfe Nachhilfe Unterricht Klavierunterricht Babysitten Reinigung Garten Umzug Fahrt Fahrtkosten Tank Tanken""".split()}
# Davon heißen auch Menschen so: "Klaus Garten". Diese Wörter fallen nur am Anfang weg ("Garten Aylin Demirtas")
ALSO_SURNAMES = {w.lower() for w in """Haus Garten Reise Essen Bar Fahrt Kind Kinder Gute Dank Mai Juni Juli August April Kunde Lohn Tank Rate
Steuer Einkauf Geschenk Praxis Garage Zweck Kurs Urlaub Buchung Termin Vorgang Quartal Monat Pat Med Hilfe Alles Bei Von Vom Der Den
Dem An Umzug Jan Sept Ref Name Anteil Essen Danke Montage""".split()}


@lru_cache(maxsize=1)
def _detector():
    import gender_guesser.detector
    return gender_guesser.detector.Detector(case_sensitive=False)


@lru_cache(maxsize=50_000)
def first_name_gender(word: str) -> str | None:
    """"m", "f", "" (bekannter Vorname, Geschlecht offen) oder None (kein bekannter Vorname)."""
    found = _detector().get_gender(word.split("-")[0])
    return {"male": "m", "mostly_male": "m", "female": "f", "mostly_female": "f", "andy": ""}.get(found)
