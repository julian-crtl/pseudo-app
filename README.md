# Pseudonymisierer

Windows-App, die Personennamen in Tabellen durch Pseudonyme ersetzt – vollständig offline.
Derzeit: `.xlsx`, `.xls`, `.csv`. Geplant: `.docx`, `.doc`, `.pdf`.

## Ablauf in der App
Projekt anlegen oder öffnen → Dateien/Ordner hineinziehen → Spalten prüfen → Rückfragen
beantworten → Namen prüfen → Kopien speichern. Mit „Echte Namen wiederherstellen“ geht es zurück.

## Gut zu wissen
- Originale werden nie verändert, es entstehen immer Kopien.
- Die Zuordnung liegt verschlüsselt unter `%LOCALAPPDATA%\Pseudonymisierer` (mit `.bak`-Kopie des
  vorherigen Stands). **Dieser Ordner sollte gesichert werden; ohne Passwort ist er wertlos.**
- Ersetzt werden nur Namen. Geburtsdatum, Geschlecht usw. bleiben stehen und können Personen
  weiterhin erkennbar machen.
- In Freitext-Zellen werden nur bekannte *vollständige* Namen ersetzt. Einzelne Nachnamen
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
danach beim jeweiligen Lauf unter „Artifacts“.
