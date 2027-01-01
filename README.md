# Pseudonymisierer

Windows-App, die Personennamen in Tabellen und Dokumenten durch Pseudonyme ersetzt – vollständig offline.
Formate: `.xlsx`, `.xls`, `.csv`, `.docx`, `.doc` (benötigt installiertes Word) und `.pdf` (auch Scans).

## Herunterladen und aktualisieren
[**Neueste Version für Windows herunterladen**](https://github.com/julian-crtl/pseudo-app/releases/latest/download/Pseudonymisierer-Setup.exe)
(rund 1 GB, kein GitHub-Konto nötig)

Beim ersten Mal lädt das Installationsprogramm auf Wunsch zusätzlich ein großes Sprachmodell (5,7 GB). Es braucht einen PC mit
16 GB Arbeitsspeicher und läuft ohne Grafikkarte. Bei Updates bleibt es liegen. Ohne es funktioniert die App auch, fragt aber öfter nach.

Zum Aktualisieren die App schließen und die neue Datei über die alte installieren. Die App ist nicht signiert: Falls Windows
warnt, auf „Weitere Informationen“ und dann „Trotzdem ausführen“ klicken. Die App sucht nicht selbst nach Updates, weil sie
nie ins Internet geht. Nur das Installationsprogramm lädt das Sprachmodell herunter, eigene Dateien werden dabei nicht übertragen. Vor jeder Veröffentlichung bearbeitet die fertig installierte App unter Windows erfundene Dateien, während alle Verbindungen aufgezeichnet werden. Will sie nach außen, wird die Version nicht veröffentlicht (`werkzeug_netz.ps1`).

## Ablauf in der App
Projekt anlegen oder öffnen → Dateien/Ordner hineinziehen → „Dateien pseudonymisieren“ → fertig. Die App hält nur an, wenn etwas
unklar ist (Seite „Offene Punkte“) oder ein gescanntes PDF dabei ist. Die Ergebnisseite zeigt, was die App entschieden hat; über
„Entscheidungen ändern“ lassen sich Spalten, Namen, Firmen und PDF-Seiten einzeln prüfen und die Kopien neu speichern.
Während der Arbeit zeigt eine eigene Seite den aktuellen Schritt, die Laufzeit und „Abbrechen“; dabei wird nichts halb gespeichert.
Fälschlich geschwärzte Wörter gibt „Kein Name“ in der PDF-Ansicht überall wieder frei.
„Nur diese Datei bearbeiten“ geht von Anfang an Seite für Seite. Mit „Wiederherstellen“ geht es zurück.

## Gut zu wissen
- Originale werden nie verändert, es entstehen immer Kopien.
- Jedes Projekt merkt sich seine Dateien samt Stand (offen, pseudonymisiert, Original geändert …). Die Liste liegt
  verschlüsselt in der Projektdatei.
- Die Zuordnung liegt verschlüsselt unter `%LOCALAPPDATA%\Pseudonymisierer` (mit `.bak`-Kopie des
  vorherigen Stands). **Dieser Ordner sollte gesichert werden; ohne Passwort ist er wertlos.**
- Ersetzt werden Namen und auf Wunsch Adressen, Geburtsdaten, Telefon- und Versichertennummern. Geschlecht, Diagnosen,
  E-Mail-Adressen ohne bekannten Namen usw. bleiben stehen und können Personen
  weiterhin erkennbar machen.
- Pro Projekt lassen sich ein Quell- und ein Zielordner festlegen. Neue Dateien im Quellordner erscheinen von selbst
  in der Liste, Kopien landen ohne Nachfrage im Zielordner. Eine Kopie wird nur ersetzt, wenn sie seit dem letzten
  Durchlauf nicht verändert wurde.
- In Texten suchen zwei lokale Sprachmodelle (spaCy `de_core_news_lg` und nobody-pii-de) nach Namen. Sind sie sich einig,
  entscheidet die App selbst. Unsichere Funde stehen auf der Seite „Namen prüfen“ oben und werden im Zweifel ersetzt,
  solange das Häkchen gesetzt ist. Alle Namen findet die App nicht garantiert, fehlende lassen sich dort ergänzen.
- Welche Spalten einer Tabelle Namen, Firmen oder Texte enthalten, entscheidet die App nach Titel und Inhalt. Dabei hilft das große
  Sprachmodell Qwen3.5 9B; es ordnet auch unbekannte Firmen einer Branche zu. Zweifelhafte Funde beurteilt es im Satz: Rollen,
  Marken, Orte und Fachwörter („Käufer“, „Grundbuchstand“) bleiben stehen und werden auf der Ergebnisseite genannt. Es läuft nur auf
  diesem Computer (`llama-server`, erreichbar nur für die App selbst) und wird nach jedem Durchlauf beendet.
- Widersprechen sich die Modelle bei einem seltenen Namen, fragt die App das große noch einmal einzeln mit dem ganzen Satz.
- Firmen, Praxen, Kliniken und Vereine werden auch in Word und PDF ersetzt („Krautwald Metallbau GmbH“ → „Handwerker_001“). Marken von
  Geräten und Medikamenten sowie Behörden und Gerichte bleiben stehen; die Ergebnisseite nennt sie. Ohne großes Sprachmodell werden nur
  eindeutige Firmennamen ersetzt. Unter „Optionen“ lässt sich das mit „Stehen lassen“ abschalten.
- Umschreibungen wie „der Bürgermeister von …“ erkennt die App nicht.
- Kurzformen wie „M. Müller“ ordnet die App selbst zu, wenn nur eine Person passt. Bei ähnlichen Schreibweisen (Meier/Meyer), einem
  weiteren Vornamen oder abweichendem Geburtsdatum fragt sie.
- In PDFs werden Namen geschwärzt und das Pseudonym auf den Balken geschrieben. Text und Bildpunkte darunter
  sind gelöscht, geschwärzte PDFs lassen sich daher nicht zurückübersetzen.
- Scans liest die App per Texterkennung. Handschrift, Unterschriften und Stempel erkennt sie nicht: dafür kann man
  in der Vorschau selbst Balken ziehen, verschieben, in der Größe ändern und löschen.
- Unter „Optionen“ lässt sich je Projekt wählen, was mit Adressen geschieht: stehen lassen, pseudonymisieren
  („Straße_001“, „Ort_001“, wiederherstellbar) oder schwärzen (nicht wiederherstellbar). Erkannt werden Straße mit
  Hausnummer und Postleitzahl mit Ort, nicht aber ein Ortsname allein („wohnt in Fulda“).
- Bei Geburtsdaten lässt sich zusätzlich nur das Jahr behalten („geb. 1951“, nicht wiederherstellbar).
- Dieselbe Auswahl gibt es einzeln für Geburtsdaten (mit „geb.“, „Geburtsdatum“ o. Ä. oder als Tabellenspalte),
  Telefonnummern und Versichertennummern (Krankenversichertennummern auch ohne Beschriftung, per Prüfziffer).
  In Excel wird aus einem wiederhergestellten Geburtsdatum Text statt eines Datumswerts.
- Autor, „zuletzt gespeichert von“ und Firma werden immer entfernt. Unter „Optionen“ lassen sich sämtliche Metadaten
  entfernen: Titel, Schlagwörter, Zeiten, eigene Eigenschaften, Bearbeitungsspuren und Fotodaten (EXIF).
- Bearbeitungsprofile speichern alle Einstellungen aus „Optionen“ unter einem Namen und lassen sich in jedem Projekt anwenden,
  exportieren und importieren. Sie enthalten nie Daten aus Dokumenten. Ein geändertes Profil wirkt erst, wenn es neu
  angewendet wird.
- Schreiben Tabellenblätter Namen verschieden („Müller, Max“, „Max Müller“, „Müller Max“), erkennt die App die
  Reihenfolge je Spalte. Auf der Seite „Spalten prüfen“ lässt sie sich ändern („Ganzer Name“ oder „Nachname Vorname“).
- Verbleibende Rückfragen stehen gesammelt auf einer Seite; gleichartige lassen sich auf einmal beantworten, und noch offene lassen sich anspringen oder einzeln anzeigen. Antworten werden sofort verschlüsselt gesichert und gelten nach einem Abbruch weiter. Beide Personen stehen nebeneinander, mit Geburtsdatum und Fundstellen; im Auswahlfeld lässt sich auch jede andere bekannte Person wählen.
- Unter „Bekannte Namen“ lassen sich Personen zusammenlegen und trennen. Betroffene Kopien werden zum Erneuern vorgemerkt, alte Kopien bleiben zurückübersetzbar.
- Bankverbindungen: IBAN, Kontonummer, Kreditkarte, BIC/BLZ, Gläubiger-ID und Mandatsreferenz lassen sich ersetzen oder
  schwärzen. Kontonummer mit BLZ und die passende IBAN bekommen dasselbe Pseudonym.
- CSV-Exporte von Banksoftware wie StarMoney werden erkannt. Den Verwendungszweck setzt die App aus seinen Teilen
  zusammen und ersetzt darin Namen und Firmen. Dabei kann sie Namen übersehen; wer sicher gehen will, stellt ihn unter „Spalten
  prüfen“ auf „Inhalt entfernen“. Kommentar- und Notizspalten in Bankdateien werden weiterhin geleert. Spalten jeder Tabelle lassen sich dort auch durchsuchen oder leeren.
- Stellt man eine Spalte dort auf „Firma“, bekommt jeder Eintrag ein Firmen-Pseudonym, egal was unter „Optionen“ steht (nur
  „Schwärzen“ gilt auch hier).
- Kontrolllesung: Bei Word, PDF und kürzeren Textspalten liest das große Sprachmodell jeden Abschnitt noch einmal selbst und nennt Menschen,
  Firmen und Anschriften. Übersehenes wird ergänzt; vermeintliche Namen, die es nicht nennt, fragt die App einzeln nach. Das verlängert
  die Laufzeit. Reicht die Zeit nicht für alles, steht das auf der Ergebnisseite.
- „Bekannte Namen“ zeigt alle Personen eines Projekts. Dort lassen sich einzelne oder alle entfernen, auf Wunsch samt Firmen, Adressen
  und weiteren Angaben, auch aus der Sicherungskopie. Alte Kopien sind für sie danach nicht mehr wiederherstellbar. Nummern und
  Ersatznamen entfernter Personen werden nie neu vergeben.
- Eigene Angaben: Unter „Optionen“ lässt sich benennen, was außerdem ersetzt oder geschwärzt werden soll, etwa „Kundennummer“ oder
  „Beruf“, auf Wunsch mit erfundenen Beispielen. Die App sucht nach passenden Spalten, beschrifteten Werten und Werten, die wie die
  Beispiele aussehen; das große Sprachmodell liest zusätzlich den Text. Das kann einzelne Stellen übersehen und dauert bei langen
  Dokumenten spürbar länger. Die Ergebnisseite zeigt je Angabe, was gefunden wurde. Eigene Angaben gehören zum Bearbeitungsprofil.
  „Ausprobieren“ zeigt an einer Datei, was gefunden würde, ohne etwas zu speichern; Falsches lässt sich abwählen, Fehlendes ergänzen.
  Bei weichen Angaben wie „Beruf“ kontrolliert das große Sprachmodell Satz für Satz nach und fragt bei Verdacht unter „Offene Punkte“.
  Gelernte Werte bleiben verschlüsselt im Projekt und kommen nie in ein Profil.
- Eine Ampel auf der Ergebnisseite fasst zusammen, ob die Kopien weitergegeben werden können und was vorher zu prüfen ist.
- „Projekt sichern“ speichert ein Projekt als verschlüsselte Datei, „Projekt laden“ auf der Startseite spielt sie wieder ein, auch auf
  einem neuen Computer.
- „Problem melden“ erstellt einen Bericht nur aus Zahlen, Einstellungen und Programmstellen. Er wird vor dem Speichern gezeigt und nie
  verschickt.
- Vorlagen für Immobilien, Arztpraxis und Finanzen stehen im Profilmenü. Die Anleitung ist in der App eingebaut.
- „Das fehlt noch“ auf der Ergebnisseite: Namen, Firmen, Adressen oder eigene Angaben nachtragen, die stehen geblieben sind. Die Kopien
  werden dabei neu gespeichert.
- Firmen bekommen Pseudonyme nach Gruppe („Stromanbieter_001“): nach eigenen Regeln, der Kategorie aus der Banksoftware oder
  dem mitgelieferten Firmenverzeichnis samt Stichwörtern. Hält die App einen Menschen für eine Firma oder umgekehrt, lässt
  sich das auf der Seite „Namen prüfen“ ändern; sie merkt es sich als Regel. Eigene Regeln können auch Texte entfernen; sie
  liegen verschlüsselt im Projekt.
- Medizinische Fachbegriffe („Clexane“, „Morbus Crohn“, „Weber nicht lateralisiert“) werden nicht als Name
  ersetzt, sondern auf der Seite „Namen prüfen“ unter „Bleibt stehen“ gesammelt. Die Wortliste stammt aus Wikidata (CC0)
  und lässt sich mit `werkzeug_medizin.py` neu bauen.
- Gleicher Name mit anderem Geburtsdatum: die App fragt nach. Dafür speichert sie Geburtsdaten in der
  verschlüsselten Projektdatei.
- In Freitext-Zellen von Tabellen werden nur bekannte *vollständige* Namen ersetzt. Einzelne Nachnamen
  („Herr Müller“) meldet die App als Hinweis.
- Beim Wiederherstellen wird die Hauptschreibweise eingesetzt („Müller, Max“ → „Max Müller“).

## Entwicklung
```
python3 -m venv .venv && .venv/bin/pip install -r requirements-dev.txt
.venv/bin/python hole_sprachdaten.py                # einmalig, Texterkennung und Sprachmodell
.venv/bin/python -m pseudo_app                      # App starten
.venv/bin/python -m pytest -q                       # Tests
.venv/bin/python testdaten/erzeuge_testdaten.py     # Testdateien neu erzeugen
```
Die Windows-Installationsdatei baut GitHub Actions (`.github/workflows/windows.yml`); sie liegt
danach im Repository unter „Releases“.

## Lizenz
Der Code steht unter der AGPL-3.0 (siehe `LICENSE`), passend zur verwendeten PDF-Bibliothek PyMuPDF (AGPL-3.0).
Die Schrift IBM Plex steht unter der SIL Open Font License (`pseudo_app/daten/schriften/LICENSE.txt`), die Fachwortliste
und das Firmenverzeichnis (`werkzeug_firmen.py`) stammen aus Wikidata (CC0). Das Sprachmodell nobody-pii-de steht unter der
Apache License 2.0 (`pseudo_app/daten/modell/LIZENZ.txt`), das große Sprachmodell Qwen3.5 9B ebenso; llama.cpp steht unter der
MIT-Lizenz (`pseudo_app/daten/llama/LIZENZ.txt`).

Die App hilft beim Pseudonymisieren, findet aber nicht garantiert alle Angaben. Ergebnisse vor dem Weitergeben immer prüfen.
