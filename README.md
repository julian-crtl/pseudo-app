# Pseudonymisierer

Windows-App, die Personennamen in Tabellen und Dokumenten durch Pseudonyme ersetzt – vollständig offline.
Derzeit: `.xlsx`, `.xls`, `.csv`, `.docx`, `.doc` (benötigt installiertes Word). Geplant: `.pdf`.

## Ablauf in der App
Projekt anlegen oder öffnen → Dateien/Ordner hineinziehen → Spalten prüfen (Tabellen) → Vorschläge
prüfen (Word) → Rückfragen beantworten → Namen prüfen → Kopien speichern. Mit „Echte Namen wiederherstellen“ geht es zurück.

## Gut zu wissen
- Originale werden nie verändert, es entstehen immer Kopien.
- Die Zuordnung liegt verschlüsselt unter `%LOCALAPPDATA%\Pseudonymisierer` (mit `.bak`-Kopie des
  vorherigen Stands). **Dieser Ordner sollte gesichert werden; ohne Passwort ist er wertlos.**
- Ersetzt werden nur Namen. Geburtsdatum, Geschlecht usw. bleiben stehen und können Personen
  weiterhin erkennbar machen.
- In Word-Dokumenten sucht ein lokales Sprachmodell (spaCy `de_core_news_lg`) nach Namen. Es findet
  nicht garantiert alle – fehlende Namen lassen sich in der App ergänzen.
- Gleicher Name mit anderem Geburtsdatum: die App fragt nach. Dafür speichert sie Geburtsdaten in der
  verschlüsselten Projektdatei.
- In Freitext-Zellen von Tabellen werden nur bekannte *vollständige* Namen ersetzt. Einzelne Nachnamen
  („Herr Müller“) meldet die App als Hinweis.
- Beim Wiederherstellen wird die Hauptschreibweise eingesetzt („Müller, Max“ → „Max Müller“).

## Entwicklung
```
python3 -m venv .venv && .venv/bin/pip install -r requirements-dev.txt
.venv/bin/python -m pseudo_app                      # App starten
.venv/bin/python -m pytest -q                       # Tests
.venv/bin/python testdaten/erzeuge_testdaten.py     # Testdateien neu erzeugen
```
Die Windows-Installationsdatei baut GitHub Actions (`.github/workflows/windows.yml`); sie liegt
danach im Repository unter „Releases“.
