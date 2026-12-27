"""Ampel auf der Ergebnisseite: Kann die Kopie so weitergegeben werden?"""
from __future__ import annotations

import re


GOOD, LOOK, STOP = "good", "look", "stop"
TITLES = {GOOD: "Keine Auffälligkeiten gefunden", LOOK: "Bitte ansehen, bevor du die Kopien weitergibst", STOP: "Noch nicht weitergeben"}
ALWAYS = "Kein Programm findet alles. Lies wichtige Kopien vor dem Weitergeben kurz durch."
# Bei diesen Resten steht sicher noch etwas in der Kopie, bei einzelnen Nachnamen ("Klein") und Firmen nur vielleicht
_SURE = re.compile(r": (?!Nachname |Firma ).*kommt noch vor\.$")


def judge(results, scan, model_ready: bool) -> tuple[str, list[str]]:
    """(Stufe, Gründe). `results`: Ergebnisse des Speicherns, `scan`: engine.Scan dazu oder None."""
    stop, look = [], []
    count = lambda n, one, many: one if n == 1 else many.format(n)
    if leaks := sum(bool(r.leaks) for r in results):
        stop.append(count(leaks, "In einer Kopie stehen noch echte Namen.", "In {} Kopien stehen noch echte Namen."))
    if rest := sum(any(_SURE.search(h) for h in r.hints) for r in results):
        stop.append(count(rest, "In einer Kopie steht noch etwas, das ersetzt werden sollte.", "In {} Kopien steht noch etwas, das ersetzt werden sollte."))
    if failed := sum(bool(r.error) for r in results):
        look.append(count(failed, "Eine Datei wurde nicht verarbeitet, für sie gibt es keine neue Kopie.", "{} Dateien wurden nicht verarbeitet, für sie gibt es keine neuen Kopien."))
    if scan is not None:
        if pages := sum(any(b.ocr for b in f.blocks or ()) for f in scan.files):
            look.append(count(pages, "Eine Datei wurde aus Bildern gelesen. Handschrift, Stempel und Unterschriften erkennt die App nicht.",
                              "{} Dateien wurden aus Bildern gelesen. Handschrift, Stempel und Unterschriften erkennt die App nicht."))
        if scan.documents and not model_ready:
            look.append("Das große Sprachmodell war nicht dabei. Seltene Namen und Firmen werden dann eher übersehen.")
        elif unread := scan.unread + scan.own_unread:
            look.append(count(unread, "Für einen Textabschnitt reichte die Zeit nicht, er wurde nur einfach geprüft.",
                              "Für {} Textabschnitte reichte die Zeit nicht, sie wurden nur einfach geprüft."))
    ocr = "aus einem Bild gelesen"
    if other := sum(any(ocr not in h and not _SURE.search(h) for h in r.hints) for r in results):
        look.append(count(other, "Zu einer Datei gibt es Hinweise, siehe unten.", "Zu {} Dateien gibt es Hinweise, siehe unten."))
    return (STOP if stop else LOOK if look else GOOD), stop + look
