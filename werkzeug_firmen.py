"""Baut das Firmenverzeichnis pseudo_app/daten/firmen.txt aus Wikidata (nur beim Entwickeln nötig).

Wikidata-Daten sind gemeinfrei (CC0). Übertragen wird nur die Abfrage selbst; die App fragt nie etwas ab.
    python werkzeug_firmen.py <Ordner für Zwischenergebnisse>
"""
import csv
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

from pseudo_app.detect import model
from pseudo_app.lexicon import SURNAMES, first_name_gender
from pseudo_app.names import WORD

ZIEL = Path(__file__).parent / "pseudo_app" / "daten" / "firmen.txt"
# Gruppe -> Wikidata-Arten (P31). Reihenfolge = Vorrang, wenn eine Firma mehrfach vorkommt
ARTEN = {
    "Krankenkasse": "Q831941 Q563787 Q2835959", "Versicherung": "Q2143354", "Bank": "Q22687 Q806617 Q12758989 Q449067 Q1227557 Q3277997 Q730038 Q13601825 Q157963",
    "Stromanbieter": "Q1341478 Q1326624", "Telekommunikation": "Q11371 Q2401749", "Drogerie": "Q1260046", "Baumarkt": "Q811530 Q27970162",
    "Supermarkt": "Q261428 Q180846 Q18043413", "Elektronikmarkt": "Q76214980", "Möbelhaus": "Q104817981", "Modegeschäft": "Q76213285 Q90301036",
    "Buchhandlung": "Q42414514", "Bäckerei": "Q63869263", "Restaurant": "Q18534542", "Tankstelle": "Q64027599", "Paketdienst": "Q57616098 Q1529128",
    "Reise": "Q46970 Q291240 Q17377208 Q1631129 Q115040846 Q133744 Q7835189 Q2127330", "Kaufhaus": "Q216107 Q2549140 Q2549179",
    "Pharmafirma": "Q19644607", "Software": "Q1058914", "Autohaus": "Q786820", "Medien": "Q721830 Q3579160 Q15265344", "Vermieter": "Q562166 Q1534992",
    "Handwerker": "Q811930", "Arztpraxis": "Q1059324 Q1774898 Q16917", "Hochschule": "Q3918 Q38723 Q17028020 Q15850048", "Verein": "Q336473 Q178790 Q829080",
    "Behörde": "Q20853538 Q1802122", "Lotterie": "Q189409", "Zahlungsdienst": "Q3591545"}
# Weltweit so viele Einträge, dass nur Deutschland, Österreich und die Schweiz sinnvoll sind
NUR_DACH = {"Arztpraxis", "Hochschule", "Verein", "Autohaus", "Behörde", "Lotterie", "Medien", "Handwerker"}
# Branche (P452) -> Gruppe, für Firmen ohne genauere Art
BRANCHEN = {"Q43183": "Versicherung", "Q2518196": "Versicherung", "Q626608": "Versicherung", "Q1341477": "Stromanbieter", "Q1326594": "Stromanbieter",
            "Q29584659": "Gasanbieter", "Q880371": "Software", "Q638608": "Software", "Q11661": "Software", "Q1654942": "Software", "Q1540863": "Software",
            "Q483639": "Software", "Q484847": "Onlinehändler", "Q425779": "Onlinehändler", "Q418": "Telekommunikation", "Q2401742": "Telekommunikation",
            "Q507443": "Pharmafirma", "Q63383285": "Pharmafirma", "Q327092": "Pharmafirma", "Q15825471": "Supermarkt", "Q107602514": "Supermarkt",
            "Q12684": "Modegeschäft", "Q11828862": "Modegeschäft", "Q5915560": "Modegeschäft", "Q11990434": "Möbelhaus", "Q1660132": "Vermieter",
            "Q2588161": "Vermieter", "Q29584784": "Vermieter", "Q1320047": "Medien", "Q16023725": "Medien", "Q3972943": "Medien", "Q11033": "Medien",
            "Q177777": "Paketdienst", "Q1495452": "Restaurant", "Q41958": "Restaurant", "Q1751445": "Restaurant", "Q49389": "Reise", "Q9323634": "Reise",
            "Q27686": "Reise", "Q178512": "Reise", "Q2072431": "Reise", "Q847201": "Reise", "Q385378": "Handwerker", "Q13405640": "Handwerker",
            "Q998426": "Buchhandlung", "Q16319025": "Zahlungsdienst", "Q1061108": "Wasserversorger", "Q180388": "Entsorgung"}
FIRMENARTEN = "Q4830453 Q6881511 Q891723 Q783794 Q43229 Q210167 Q507619 Q134161 Q15079786"

NAMEN = """OPTIONAL { ?c rdfs:label ?de FILTER(LANG(?de)="de") } OPTIONAL { ?c rdfs:label ?en FILTER(LANG(?en)="en") }
 OPTIONAL { ?c skos:altLabel ?a FILTER(LANG(?a)="de") } OPTIONAL { ?c wdt:P1813 ?k FILTER(LANG(?k) IN ("de","en")) }"""
KOPF = """SELECT ?c (SAMPLE(?s) AS ?links) (SAMPLE(?i) AS ?ind) (SAMPLE(COALESCE(?de,?en)) AS ?name)
 (GROUP_CONCAT(DISTINCT ?a;separator="|") AS ?auch) (GROUP_CONCAT(DISTINCT ?k;separator="|") AS ?kurz) WHERE {"""
DACH = "VALUES ?land { wd:Q183 wd:Q40 wd:Q39 } ?c wdt:P17 ?land."
DEWIKI = "?w schema:about ?c; schema:isPartOf <https://de.wikipedia.org/>."


def wd(ids: str) -> str:
    return " ".join("wd:" + i for i in ids.split())


def frage(text: str, ziel: Path) -> list[dict]:
    if not ziel.exists():
        anfrage = urllib.request.Request("https://query.wikidata.org/sparql", urllib.parse.urlencode({"query": text}).encode(),
                                         {"User-Agent": "offline-company-list/1.0", "Accept": "text/csv"})
        for pause in (10, 40, None):
            try:
                daten = urllib.request.urlopen(anfrage, timeout=70).read()
                break
            except (urllib.error.URLError, TimeoutError) as fehler:
                print(ziel.name, fehler, flush=True)
                if pause is None:
                    return []
                time.sleep(pause)
        ziel.write_bytes(daten)
        time.sleep(1)
    return list(csv.DictReader(ziel.read_text("utf-8").splitlines()))


def brauchbar(name: str, links: int) -> bool:
    """Einzelne Wörter, die auch Menschen oder Alltagsdinge bezeichnen, würden falsch zugeordnet."""
    if not 1 < len(name) <= 60 or not re.search(r"[^\W\d_]", name) or re.search(r"[\t\n]|^Q\d+$", name):
        return False
    woerter = WORD.findall(name)
    if len(woerter) > 1:
        return not all(first_name_gender(w) is not None or w.lower() in SURNAMES for w in woerter)      # "Hugo Boss" braucht den Zusatz AG
    if first_name_gender(name) is not None or name.lower() in SURNAMES or len(name) < 3 and links < 20:
        return False
    return links >= 25 or not model().vocab.has_vector(name.lower())


def main(ordner: Path) -> None:
    ordner.mkdir(exist_ok=True)
    fragen = []
    for gruppe, arten in ARTEN.items():
        basis = f"VALUES ?art {{ {wd(arten)} }} ?c wdt:P31 ?art; wikibase:sitelinks ?s."
        fragen.append((gruppe, f"{gruppe}_dach", f"{KOPF} {basis} {DACH} {NAMEN} }} GROUP BY ?c"))
        if gruppe not in NUR_DACH:
            fragen.append((gruppe, f"{gruppe}_welt", f"{KOPF} {basis} FILTER(?s > 7) {DEWIKI} {NAMEN} }} GROUP BY ?c"))
    branchen = list(BRANCHEN)
    for n in range(0, len(branchen), 8):
        kopf = f"{KOPF} VALUES ?i {{ {wd(' '.join(branchen[n:n + 8]))} }} ?c wdt:P452 ?i; wikibase:sitelinks ?s."
        fragen.append(("", f"branche{n}_dach", f"{kopf} {DACH} {NAMEN} }} GROUP BY ?c"))
        fragen.append(("", f"branche{n}_welt", f"{kopf} FILTER(?s > 12) {DEWIKI} {NAMEN} }} GROUP BY ?c"))
    for art in FIRMENARTEN.split():
        for land in ("Q183", "Q40", "Q39"):
            fragen.append(("Firma", f"firma_{art}_{land}", f"SELECT ?c (0 AS ?ind) ?links ?name (?name AS ?auch) (SAMPLE(?k) AS ?kurz) WHERE {{ "
                           f"?c wdt:P31 wd:{art}; wdt:P17 wd:{land}; wikibase:sitelinks ?links. {DEWIKI} ?c rdfs:label ?name FILTER(LANG(?name)=\"de\") "
                           f"OPTIONAL {{ ?c wdt:P1813 ?k FILTER(LANG(?k)=\"de\") }} }} GROUP BY ?c ?links ?name"))
    zeilen: dict[str, tuple[int, str]] = {}         # Name -> (Bekanntheit, Gruppe)
    vergeben = {}
    for gruppe, name, text in fragen:
        gefunden = frage(text, ordner / f"{name}.csv")
        print(name, len(gefunden), flush=True)
        for z in gefunden:
            ziel = vergeben.setdefault(z["c"], gruppe or BRANCHEN.get(z["ind"].rsplit("/", 1)[-1], "Firma"))
            for n in {z["name"], *z["auch"].split("|"), *z["kurz"].split("|")}:
                n = re.sub(r"\s*\(.*?\)", "", n).strip()
                if brauchbar(n, int(z["links"])):
                    if zeilen.get(n, (-1, ""))[0] < int(z["links"]):
                        zeilen[n] = int(z["links"]), ziel
    ZIEL.write_text("# Bekannte Firmen und Einrichtungen, aus Wikidata (CC0), erzeugt mit werkzeug_firmen.py\n"
                    + "".join(f"{g}\t{n}\n" for n, (_, g) in sorted(zeilen.items(), key=lambda x: (x[1][1], x[0]))), "utf-8")
    print("Namen", len(zeilen), "Bytes", ZIEL.stat().st_size)


if __name__ == "__main__":
    main(Path(sys.argv[1]))
