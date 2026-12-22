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
Name Kontakt Liebe Lieber Hallo Guten Tag Unterschrift""".split()}

# Nach einer Anrede folgen manchmal Funktionen statt Namen
AFTER_TITLE_NOT_NAME = {"doktor", "professor", "professorin", "kollege", "kollegin", "direktor", "direktorin",
                        "präsident", "präsidentin", "minister", "ministerin", "bundeskanzler",
                        "bundeskanzlerin", "bürgermeister", "bürgermeisterin", "rechtsanwalt",
                        "rechtsanwältin", "vorsitzender", "vorsitzende", "richter", "richterin"}


@lru_cache(maxsize=1)
def _detector():
    import gender_guesser.detector
    return gender_guesser.detector.Detector(case_sensitive=False)


@lru_cache(maxsize=50_000)
def first_name_gender(word: str) -> str | None:
    """"m", "f", "" (bekannter Vorname, Geschlecht offen) oder None (kein bekannter Vorname)."""
    found = _detector().get_gender(word.split("-")[0])
    return {"male": "m", "mostly_male": "m", "female": "f", "mostly_female": "f", "andy": ""}.get(found)
