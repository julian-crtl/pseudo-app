"""Baut pseudo_app/daten/medizin.txt aus Wikidata (CC0). Nur beim Entwickeln nötig.

Aufbau der Datei: erst eindeutige Fachwörter, nach der Zeile "---" mehrdeutige, die auch
Personennamen sind ("Weber", "Crohn") und nur im medizinischen Zusammenhang zählen.
"""
import csv
import hashlib
import io
import json
import re
import tempfile
import time
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from pseudo_app.lexicon import SURNAMES, first_name_gender

ZIEL = Path(__file__).parent / "pseudo_app" / "daten" / "medizin.txt"
DEUTSCH = '{?i rdfs:label ?l} UNION {?i skos:altLabel ?l} FILTER(LANG(?l)="de")'
ABFRAGEN = {
    "Wirkstoffe": '?i wdt:P267 ?x. {?i rdfs:label ?l FILTER(LANG(?l) IN ("de","en"))} UNION '
                  '{?i skos:altLabel ?l FILTER(LANG(?l)="de")}',
    "ICD-10": f"?i wdt:P494 ?x. {DEUTSCH}", "ICD-10-CM": f"?i wdt:P4229 ?x. {DEUTSCH}",
    "Krankheiten": f"?i wdt:P31/wdt:P279* wd:Q112193867. {DEUTSCH}",
    "Anatomie": f"?i wdt:P1402 ?x. {DEUTSCH}", "MeSH": '?i wdt:P486 ?x. ?i rdfs:label ?l FILTER(LANG(?l)="de")'}
WORT = re.compile(r"[^\W\d_]+(?:-[^\W\d_]+)*")


# Antworten werden hier aufgehoben, damit ein abgebrochener Lauf weitermachen kann
ABLAGE = Path(tempfile.gettempdir()) / "pseudo_wikidata"


def frage(sparql: str, art: str = "text/csv") -> str:
    ABLAGE.mkdir(exist_ok=True)
    datei = ABLAGE / (hashlib.sha256(sparql.encode()).hexdigest()[:24] + ".txt")
    if not datei.exists():
        datei.write_text(_lade(sparql, art), "utf-8")
    return datei.read_text("utf-8")


def _lade(sparql: str, art: str) -> str:
    for versuch in range(3):
        try:
            anfrage = urllib.request.Request(
                "https://query.wikidata.org/sparql", urllib.parse.urlencode({"query": sparql}).encode(),
                {"Accept": art, "User-Agent": "wordlist-builder/1.0"})
            with urllib.request.urlopen(anfrage, timeout=60) as antwort:
                return antwort.read().decode("utf-8")
        except OSError:
            if versuch == 2:
                raise
            time.sleep(4)
    return ""


def namen_unter(woerter: list[str]) -> set[str]:
    """Welche Wörter sind auch Familien- oder Vornamen?"""
    werte = " ".join(f'"{w}"@de' for w in woerter)
    daten = frage(f"SELECT DISTINCT ?l WHERE {{VALUES ?l {{{werte}}} ?i rdfs:label ?l; wdt:P31 ?k. "
                  "VALUES ?k {wd:Q101352 wd:Q202444 wd:Q12308941 wd:Q11879590}}", "application/json")
    return {z["l"]["value"].lower() for z in json.loads(daten)["results"]["bindings"]}


def main() -> None:
    with ThreadPoolExecutor(3) as pool:
        listen = list(pool.map(lambda q: frage(f"SELECT DISTINCT ?l WHERE {{{q}}}"), ABFRAGEN.values()))
        begriffe, eponyme = set(), set()
        for liste in listen:
            for (text, *_) in list(csv.reader(io.StringIO(liste)))[1:]:
                if len(text) > 90:
                    continue
                for m in re.finditer(r"(?:Morbus|M\.|nach|Typ)\s+([A-ZÄÖÜ][^\W\d_]{2,}(?:-[A-ZÄÖÜ][^\W\d_]+)*)", text):
                    eponyme |= set(m.group(1).split("-"))
                for wort in WORT.findall(text):
                    *vorn, letztes = wort.split("-")
                    eponyme |= {x for x in vorn if len(x) > 2 and x[0].isupper()}
                    begriffe.add(letztes)
        begriffe = {b for b in begriffe if len(b) > 3 and not b.isupper()}
        alle = sorted({b[0].upper() + b[1:] for b in begriffe | eponyme})
        auch_namen = set().union(*pool.map(namen_unter, [alle[i:i + 1500] for i in range(0, len(alle), 1500)]))
    mehrdeutig = {e.lower() for e in eponyme}
    for b in begriffe:
        if b.lower() in auch_namen or b.lower() in SURNAMES or first_name_gender(b) is not None:
            mehrdeutig.add(b.lower())
    klar = {b.lower() for b in begriffe} - mehrdeutig
    ZIEL.write_text("\n".join([*sorted(klar), "---", *sorted(mehrdeutig)]) + "\n", "utf-8")
    print(f"{len(klar)} eindeutige, {len(mehrdeutig)} mehrdeutige Fachwörter")


if __name__ == "__main__":
    main()
