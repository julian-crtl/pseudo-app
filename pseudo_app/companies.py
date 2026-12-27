"""Firmen erkennen und in Gruppen pseudonymisieren ("Stromanbieter_001"), dazu eigene Regeln.

Reihenfolge der Zuordnung: eigene Regel, Kategorie aus der Banksoftware, mitgelieferte Stichwörter, "Firma".
"""
from __future__ import annotations

import json
import re
from dataclasses import asdict, dataclass, field
from functools import lru_cache
from pathlib import Path

from .address import BAR
from .lexicon import SURNAMES, first_name_gender
from .names import WORD, PhraseIndex, fold, words

AUTO, AS_PERSON, GROUPS, KEEP, BLACK = "auto", "person", "code", "keep", "black"
OTHER = "Firma"

_LEGAL = re.compile(
    r"(?<!\w)(?:g?GmbH|mbH|GmbH\s*&\s*Co\.?\s*KG(?:aA)?|AG|Aktiengesellschaft|KG(?:aA)?|OHG|GbR|UG|SE|eG|e\.\s?G\.|e\.\s?K\.|e\.\s?V\.|eV|PartG(?:\s?mbB)?|"
    r"a\.\s?G\.|VVaG|DAC|Ltd\.?|Limited|Inc\.?|LLC|S\.?A\.?R\.?L\.?|S\.\s?A\.|B\.\s?V\.|S\.?r\.?l\.?|S\.à\s?r\.l\.|Co\.|Cie\.?)(?!\w)", re.I)
# Zusätze, die kein Mensch im Namen trägt
_FIRM_WORDS = re.compile(r"(?<!\w)(?:&|\+|u(?:nd|\.)?)\s*(?:Partner|S[oö]e?hne|Sohn|Co|Kollegen|T[oö]e?chter)(?!\w)|(?<!\w)Inh(?:\.|aber)|"
                         r"(?<!\w)(?:Deutschland|Germany|International|Service|Services|Group|Gruppe|Holding|Vertrieb|Handel|Shop|Store|Online|Filiale|"
                         r"Niederlassung|Center|Zentrum|Studio|Station|Verlag|Institut|Akademie)(?!\w)|\.(?:de|com|net|eu|at|ch)(?!\w)", re.I)

_SURE_FIRM = re.compile(r"(?<!\w)(?:g?GmbH|mbH|AG|KG(?:aA)?|OHG|GbR|UG|eG|e\.\s?K\.|e\.\s?V\.|e\.\s?G\.|PartG|Ltd\.?|Inc\.?|"
                        r"(?:&|\+|und|u\.)\s*(?:Partner|S[oö]e?hne|Sohn|Co\.?|Kollegen|T[oö]e?chter))(?!\w)")

# Gruppe: Wortanfänge | ganze Wörter (kurze oder mehrdeutige Marken). Die Reihenfolge entscheidet.
_KEYWORDS = {
    "Tierarzt": ("tierarzt tieraerzt tierklinik", ""),
    "Wasserversorger": ("wasserwerk wasserversorg abwasser wasserverband", ""),
    "Entsorgung": ("abfallwirtschaft entsorg muellabfuhr containerdienst wertstoff", ""),
    "Gasanbieter": ("gasversorg gasag erdgas", "gas"),
    "Vermieter": ("hausverwaltung wohnungsbau wohnbau wohnungsgesellschaft wohnungsgenoss wohnungswirtschaft immobilien vonovia grundstuecks",
                  "vermietung wohnen"),
    "Stromanbieter": ("stadtwerk energie stromversorg oekostrom vattenfall lichtblick naturstrom eprimo octopusenerg elektrizitaet",
                      "strom eon enbw rwe yello tibber ewe mainova entega badenova n-ergie"),
    "Heizungsfirma": ("heizung sanitaer haustechnik viessmann buderus waermetechn klimatechn kaeltetechn installateur", "shk vaillant thermondo"),
    "Telekommunikation": ("telekom vodafone telefonica congstar freenet drillisch mobilfunk glasfaser", "o2 1u1 1&1 mobilcom netcologne winsim blau"),
    "Krankenkasse": ("krankenkasse techniker barmer knappschaft ersatzkasse", "aok dak ikk bkk hkk"),
    "Behörde": ("finanzamt bundeskasse stadtkasse landeskasse oberkasse landesoberkasse gemeindekasse landratsamt hauptzollamt stadtverwaltung "
                "kreiskasse justizkasse gerichtskasse rundfunkanstalt beitragsservice bundesagentur arbeitsagentur jobcenter rentenversicherung "
                "berufsgenossenschaft amtsgericht landgericht verwaltungsgericht ordnungsamt buergeramt standesamt bundesamt landesamt ministerium "
                "gemeindeverwaltung landeshauptstadt familienkasse", "zoll gez stadt gemeinde landkreis kreis markt"),
    "Versicherung": ("versicherung allianz debeka signaliduna generali gothaer barmenia hansemerkur assekuranz lebensvers provinzial",
                     "axa huk huk-coburg ergo hdi devk lvm cosmosdirekt"),
    "Zahlungsdienst": ("paypal klarna sumup payone mastercard nexi concardis", "visa stripe adyen telecash zettle"),
    "Bank": ("sparkasse volksbank raiffeisen commerzbank postbank hypovereinsbank kreditbank sparda bausparkasse consorsbank targobank "
             "financialservices landesbank", "bank ing dkb lbs apobank n26 kfw"),
    "Apotheke": ("apotheke docmorris shopapotheke", ""),
    "Pflegedienst": ("pflegedienst sozialstation seniorenheim pflegeheim altenheim seniorenresidenz", ""),
    "Arztpraxis": ("arztpraxis praxis klinik krankenhaus zahnarzt zahnaerzt zahnmedizin labor medizin aerztekammer kassenaerztlich radiolog "
                   "kieferorthop orthopaed dermatolog kardiolog augenarzt augenzentrum hausarzt gemeinschaftspraxis physiotherap ergotherap "
                   "logopaed hebamme", "mvz kv"),
    "Optiker": ("optiker fielmann hoergeraete sanitaetshaus", "optik apollo"),
    "Supermarkt": ("edeka kaufland supermarkt lebensmittel alnatura getraenkemarkt", "rewe aldi lidl netto penny norma tegut denns hit"),
    "Drogerie": ("drogerie", "dm rossmann"),
    "Bäckerei": ("baeckerei konditorei backwaren backhaus backstube backshop", ""),
    "Metzgerei": ("metzgerei fleischerei", "metzger fleischer"),
    "Tankstelle": ("tankstelle", "aral shell esso jet totalenergies agip hem star omv"),
    "Baumarkt": ("hornbach baumarkt hagebau", "obi toom bauhaus hellweg"),
    "Elektronikmarkt": ("mediamarkt elektronikmarkt notebooksbilliger", "saturn expert"),
    "Möbelhaus": ("moebel kuechenstudio xxxlutz", "ikea poco roller hoeffner"),
    "Modegeschäft": ("schuhhaus modehaus deichmann", "zara primark c&a h&m kik takko"),
    "Buchhandlung": ("buchhandlung buecher thalia hugendubel", ""),
    "Blumenladen": ("blumen florist gaertnerei", ""),
    "Friseur": ("friseur frisoer friseursalon kosmetikstudio nagelstudio", ""),
    "Onlinehändler": ("amazon amzn zalando aliexpress", "ebay otto etsy temu"),
    "Reise": ("lufthansa bookingcom reisebuero hotel airbnb flixbus eurowings ryanair verkehrsbetriebe parkhaus taxi ferienwohnung autovermietung",
              "bahn db tui bvg mvg hvv sixt easyjet uber bolt"),
    "Restaurant": ("restaurant gaststaette gasthaus gasthof pizzeria lieferando osteria trattoria ristorante brauhaus eiscafe",
                   "cafe imbiss mcdonalds burger bistro doener kebab sushi vapiano starbucks kfc"),
    "Medien": ("netflix spotify zeitung buchverlag zeitschrift disneyplus audible", "verlag dazn sky"),
    "Software": ("microsoft adobe hetzner datev openai anthropic", "google apple strato ionos software"),
    "Steuerberater": ("steuerberat steuerkanzlei wirtschaftspruef", ""),
    "Inkasso": ("inkasso creditreform", ""),
    "Rechtsanwalt": ("rechtsanw anwaltskanzlei notariat", "kanzlei rae notar"),
    "Paketdienst": ("spedition logisti deutschepost", "dhl ups dpd gls hermes post"),
    "Autohaus": ("autohaus kfz werkstatt reifen autoteile autoservice", "adac atu tuev dekra"),
    "Handwerker": ("elektrotechn elektroinstall malerbetrieb malermeister schreinerei tischlerei dachdecker zimmerei fliesenleger schlosserei "
                   "gebaeudereinig holzbau metallbau trockenbau gartenbau galabau zaunbau glaserei rolladen geruestbau stuckateur "
                   "schornsteinfeger schluesseldienst bauunternehm", "elektro maler bau fliesen"),
    "Fitnessstudio": ("fitness mcfit yogastudio", ""),
    "Schule": ("grundschule realschule gymnasium volkshochschule kindergarten kindertages musikschule tanzschule fahrschule", "kita schule vhs"),
    "Hochschule": ("universitaet hochschule studentenwerk studierendenwerk", ""),
    "Kirche": ("kirchengemeinde pfarramt pfarrei erzbistum", ""),
    "Lotterie": ("lotterie lotto", ""),
    "Verein": ("verein stiftung turnverein sportverein tierheim caritas diakonie johanniter malteser aerzteohnegrenzen feuerwehr", "sv tsv fc tv vfl "
               "vfb awo drk dlrg unicef greenpeace wwf"),
}
_STEMS = [(stem, group) for group, (stems, _) in _KEYWORDS.items() for stem in stems.split()]
_WHOLE = {word: group for group, (_, whole) in _KEYWORDS.items() for word in whole.split()}
GROUP_NAMES = (*_KEYWORDS, "Kaufhaus", "Pharmafirma", OTHER)
_SERVICES = {"Bank", "Versicherung", "Krankenkasse", "Stromanbieter", "Gasanbieter", "Telekommunikation"}
_OWN_SERVICE = re.compile(r"(?!(?:Private|Gesetzliche|Allgemeine|Andere|Neue|Ihre|Unsere|Zuständige)\b)(?:[A-ZÄÖÜ][\w-]+ )+(?:Krankenkasse|Sparkasse|Volksbank|Raiffeisenbank|Bank|Versicherung)"
                          r"|(?:Kreiss|S)parkasse(?: [A-ZÄÖÜ][\w-]+)+|(?:Volks|Raiffeisen)bank(?: [A-ZÄÖÜ][\w-]+)+")
_COMMON = {"bank", "versicherung", "versicherungen", "strom", "gas", "blau", "energie", "sparkasse", "krankenkasse"}
_FIRST_WORD_ONLY = {"stadt", "gemeinde", "markt", "kreis", "gas", "blau", "hit", "star", "expert", "strom", "bau"}      # "Stadt Freiburg", nicht "Anna Stadt"
_NO_CATEGORY = {"", "sonstiges", "ohnekategorie", "keinekategorie", "unkategorisiert", "nichtzugeordnet", "diverses"}
# Diese Vorsilben benutzt die App schon für anderes
_RESERVED = {"person", "vorname", "nachname", "strasse", "ort", "plz", "stadt", "adresse", "geburtsdatum", "telefon", "versichertennr",
             "konto", "bank", "glaeubiger", "mandat"}


@dataclass
class Rule:
    """action "group": Text gehört zu `group`; "person": ist ein Mensch; "remove": Text (samt folgender Nummer) entfernen."""
    action: str
    text: str
    group: str = ""


@dataclass
class Company:
    group: str
    number: int
    name: str
    key: str

    @property
    def code(self) -> str:
        return f"{self.group}_{self.number:03d}"


def clean_group(text: str) -> str:
    """Gruppenname als ein Wort: "Strom & Gas" -> "Strom_Gas"."""
    name = re.sub(r"[^\w-]+", "_", text.strip()).strip("_-")
    name = re.sub(r"_?\d+$", "", name)[:40]
    if not name:
        return OTHER
    return f"{name}-Gruppe" if fold(name) in _RESERVED else name[0].upper() + name[1:]


def company_key(name: str) -> str:
    """"TELEKOM DEUTSCHLAND GMBH" = "Telekom Deutschland GmbH"."""
    return " ".join(fold(w) for w in words(_LEGAL.sub(" ", name))) or fold(name)


def keyword_group(name: str) -> str | None:
    text = fold(name)
    tokens = re.findall(r"[a-z0-9&]+(?:-[a-z0-9]+)*", text)
    for n, token in enumerate(tokens):
        if (group := _WHOLE.get(token)) and (n == 0 or token not in _FIRST_WORD_ONLY):
            return group
    squeezed = [t.replace("-", "") for t in tokens]
    for stem, group in _STEMS:
        if any(t.startswith(stem) or len(stem) > 6 and stem in t for t in squeezed) or len(stem) > 9 and stem in "".join(squeezed):
            return group
    return None


@lru_cache(maxsize=1)
def directory() -> dict[str, str]:
    """Mitgelieferte Liste bekannter Firmen: Schlüssel -> Gruppe."""
    path = Path(__file__).parent / "daten" / "firmen.txt"
    out: dict[str, str] = {}
    for line in path.read_text("utf-8").splitlines() if path.exists() else ():
        group, _, name = line.partition("\t")
        if name:
            key = company_key(name)
            if out.get(key, OTHER) == OTHER:
                out[key] = group
    return out


def listed_group(name: str, whole: bool = False) -> str | None:
    """Gruppe einer bekannten Firma; ohne `whole` genügt der Anfang ("LIDL SAGT DANKE")."""
    tokens = company_key(name).split()
    for size in range(len(tokens), 0, -1):
        if whole and size < len(tokens):
            return None
        group = directory().get(" ".join(tokens[:size]))
        if group and (size == len(tokens) or size > 1 or len(tokens[0]) > 2):
            return group
    return None


def like_person(name: str) -> bool:
    """Sieht aus wie ein Mensch: zwei bis vier Wörter, darunter ein Vorname, nichts Firmentypisches."""
    parts = [w for w in WORD.findall(name) if fold(w) not in ("dr", "prof", "med", "herr", "herrn", "frau", "und", "u", "eheleute", "familie")]
    return 1 < len(parts) <= 5 and not any(c.isdigit() for c in name) and any(first_name_gender(w) is not None for w in parts)


def is_company(name: str, person: float | None = None, company: float | None = None) -> bool:
    """`person` und `company`: Einschätzung des zweiten Sprachmodells (0–1), falls vorhanden."""
    if _LEGAL.search(name) or _FIRM_WORDS.search(name):
        return True
    if any(fold(w).startswith(s) for w in words(name) for s, _ in _STEMS) or listed_group(name, whole=True):
        return True
    human = like_person(name) or bool(re.match(r"\s*(?:Eheleute|Familie|Fam\.|Herrn?|Frau)\s", name, re.I))
    if keyword_group(name) or listed_group(name):
        # "Otto Star" oder "Bahn, Peter" sind Menschen: Kurzwörter allein genügen nur ohne Vornamen
        return not human
    if person is None or company is None:
        return False
    if human:
        return company > 0.8 and company > 2 * person
    known = any(w.lower() in SURNAMES or first_name_gender(w) is not None for w in WORD.findall(name))
    return company >= person or person < (0.5 if known else 0.9)


def surely_named(name: str) -> bool:
    """Rechtsform oder "& Söhne": ohne Zweifel der Name einer Firma."""
    m = _SURE_FIRM.search(name)
    return bool(m and re.search(r"\w{2}", name[:m.start()]))


def probably_named(name: str) -> bool:
    """Für den Fließtext, wenn kein großes Sprachmodell da ist: "Möbel Strunkhorst", aber nicht "Apotheke"."""
    return len(WORD.findall(name)) > 1 and keyword_group(name) is not None and not re.search(r"\bfür\b", name)


def serves_people(name: str) -> bool:
    """Bekannte Bank, Versicherung oder Ähnliches: keine Marke eines Geräts, sondern jemandes Vertragspartner."""
    if _OWN_SERVICE.fullmatch(name):                    # "Techniker Krankenkasse", "Sparkasse Lindental"
        return True
    return fold(name) not in _COMMON and (listed_group(name, whole=True) in _SERVICES or _WHOLE.get(fold(name)) in _SERVICES)


def matches(rule: Rule, name: str) -> bool:
    if rule.action == "person":                     # "Falk" ist ein Mensch, "Falkensteiner GmbH" deshalb noch nicht
        return bool(rule.text.strip()) and company_key(rule.text) == company_key(name)
    return bool(rule.text.strip()) and fold(rule.text.strip()) in fold(name)


def _remove_pattern(text: str) -> re.Pattern:
    """Der Text, ohne Rücksicht auf Groß-/Kleinschreibung, samt direkt folgender Nummer."""
    core = r"\s+".join(re.escape(w) for w in text.split())
    return re.compile(rf"(?<!\w){core}(?!\w)(?:\s*(?:Nr\.?|Nummer)?\s*[:.#-]?\s*[\w/-]*\d[\w/.-]*\w|\s*[:.#-]?\s*\d)?", re.I)


@dataclass
class CompanyBook:
    """Firmen und Textregeln eines Durchlaufs."""
    project: object
    counts: dict[str, int] = field(default_factory=dict)        # Firmenschlüssel -> Häufigkeit
    removed: dict[str, int] = field(default_factory=dict)       # durch Regeln entfernte Texte
    skipped: set[str] = field(default_factory=set)

    def __post_init__(self) -> None:
        self.entries = {c.key: c for c in self.project.companies}
        self._patterns = [_remove_pattern(r.text) for r in self.project.rules if r.action == "remove" and r.text.strip()]
        self._index: PhraseIndex | None = None

    @property
    def text_mode(self) -> str:
        """Wie Firmen im Fließtext ersetzt werden."""
        return BLACK if self.project.company_mode == BLACK else GROUPS

    def full_key(self, key: str, others: set[str]) -> str:
        """Kurzform einer Firma: "Krautwald" -> "krautwald metallbau", wenn nur eine so beginnt."""
        if key in self.entries or " " in key:
            return key
        longer = {k for k in {*self.entries, *others} if key in k.split() and k != key}
        return longer.pop() if len(longer) == 1 else key

    @property
    def rules_on(self) -> bool:
        return bool(self._patterns)

    def finish(self, skipped: set[str]) -> None:
        """Abgewählte Firmen bleiben stehen, auch beim nächsten Mal."""
        self.skipped = set(skipped)
        ignored = set(self.project.ignored_companies)
        for key in self.counts:
            (ignored.add if key in skipped else ignored.discard)(key)
        self.project.ignored_companies = sorted(ignored)

    def rule_for(self, name: str) -> Rule | None:
        """Die genaueste passende Regel."""
        fitting = [r for r in self.project.rules if r.action in ("group", "person") and matches(r, name)]
        return max(fitting, key=lambda r: len(r.text), default=None)

    def group_for(self, name: str, category: str = "", guess: str = "") -> str:
        """`guess`: Vermutung des großen Sprachmodells, gilt nur, wenn sonst nichts passt."""
        if (rule := self.rule_for(name)) and rule.action == "group":
            return clean_group(rule.group)
        if re.sub(r"[\W_]", "", fold(category)) not in _NO_CATEGORY:
            return clean_group(category)
        found = (listed_group(name, whole=True), keyword_group(name), listed_group(name), guess)
        return next((g for g in found if g and g != OTHER), OTHER)

    def _create(self, name: str, key: str, group: str) -> Company:
        number = max([self.project.floors.get(group, 0)] + [c.number for c in self.project.companies if c.group == group]) + 1
        while any(d.code == f"{group}_{number:03d}" for d in self.project.details if d.kind.startswith("eigen:")):
            number += 1
        entry = Company(group, number, name, key)
        self.project.companies.append(entry)
        self.entries[key] = entry
        self._index = None
        return entry

    def learn(self, name: str, category: str = "", guess: str = "") -> Company:
        key = company_key(name)
        entry = self.entries.get(key)
        rule = self.rule_for(name)
        if entry and rule and rule.action == "group" and clean_group(rule.group) != entry.group:       # neue Regel gilt ab sofort
            self.project.companies.remove(entry)
            entry = None
        entry = entry or self._create(name.strip(), key, self.group_for(name, category, guess))
        self.counts[key] = self.counts.get(key, 0) + 1
        return entry

    def rename_rule(self, action: str, text: str, group: str = "") -> None:
        """Korrektur des Nutzers merken; eine ältere Regel für denselben Text entfällt."""
        self.project.rules = [r for r in self.project.rules if r.action == "remove" or company_key(r.text) != company_key(text)]
        self.project.rules.append(Rule(action, text, group))

    def move(self, key: str, group: str) -> Company:
        """Vom Nutzer umgeordnet: als Regel merken."""
        old = self.entries[key]
        self.rename_rule("group", old.name, clean_group(group))
        if clean_group(group) == old.group:
            return old
        self.project.companies.remove(old)
        return self._create(old.name, key, clean_group(group))

    def render(self, key: str, mode: str) -> str:
        return BAR if mode == BLACK else self.entries[key].code

    def learn_text(self, text: str) -> None:
        for pattern in self._patterns:
            for m in pattern.finditer(text):
                self.removed[m.group()] = self.removed.get(m.group(), 0) + 1

    def rule_spans(self, text: str) -> list[tuple[int, int, str]]:
        out: list[tuple[int, int, str]] = []
        for pattern in self._patterns:
            out += [(*m.span(), BAR) for m in pattern.finditer(text) if not any(s < m.end() and m.start() < e for s, e, _ in out)]
        return out

    def name_spans(self, text: str, mode: str) -> list[tuple[int, int, str]]:
        """Bekannte Firmen im Fließtext, etwa im Verwendungszweck."""
        if not self.entries or mode in (KEEP, AS_PERSON):
            return []
        if self._index is None:
            self._index = PhraseIndex()
            for key in self.entries:
                self._index.add_phrase(tuple(key.split()), key)
        out = []
        singles = {k for k in self.entries if " " not in k and len(k) > 4 and k not in SURNAMES and first_name_gender(k) is None}
        for m in WORD.finditer(text) if singles else ():
            if (key := fold(m.group())) in singles and key not in self.skipped and m.group()[0].isupper() and not _CODE_AFTER.match(text, m.end()):
                tail = re.match(rf"\s*{_LEGAL.pattern}", text[m.end():], re.I)
                out.append((m.start(), m.end() + (tail.end() if tail else 0), self.render(key, mode)))
        for start, end, keys, _ in self._index.find(text):
            if keys[0] not in self.skipped and not _CODE_AFTER.match(text, end):
                tail = re.match(rf"\s*{_LEGAL.pattern}", text[end:], re.I)
                end += tail.end() if tail else 0
                out = [s for s in out if s[1] <= start or end <= s[0]] + [(start, end, self.render(keys[0], mode))]
        return out


_CODE_AFTER = re.compile(r"_\d{3}")          # "Schule_001" ist schon ein Pseudonym


def restore_spans(entries: list[Company], text: str) -> list[tuple[int, int, str]]:
    if "_" not in text or not entries:
        return []
    known = {c.code: c.name for c in entries}
    return [(*m.span(), known[m.group()]) for m in re.finditer(r"(?<![\w-])[^\W\d_][\w-]*_\d{3,}(?!\d)", text) if m.group() in known]


# ---- Weitergabe ----------------------------------------------------------
SUFFIX = ".pseudoregeln"
_FORMAT = "pseudonymisierer-regeln"


def export_rules(rules: list[Rule], path: Path) -> None:
    path.write_text(json.dumps({"format": _FORMAT, "version": 1, "rules": [asdict(r) for r in rules]}, ensure_ascii=False, indent=1), "utf-8")


def read_rules(path: Path) -> list[Rule]:
    try:
        data = json.loads(path.read_text("utf-8")) if path.stat().st_size < 2_000_000 else None
        if data["format"] != _FORMAT:
            raise ValueError
        rules = [Rule(str(r["action"]), str(r["text"])[:200], str(r.get("group", ""))[:40]) for r in data["rules"]]
    except (OSError, ValueError, KeyError, TypeError) as e:
        raise ValueError("Das ist keine gültige Regeldatei.") from e
    return [r for r in rules if r.action in ("group", "person", "remove") and r.text.strip()]
