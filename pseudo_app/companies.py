"""Firmen erkennen und in Gruppen pseudonymisieren ("Stromanbieter_001"), dazu eigene Regeln.

Reihenfolge der Zuordnung: eigene Regel, Kategorie aus der Banksoftware, mitgelieferte Stichwörter, "Firma".
"""
from __future__ import annotations

import json
import re
from dataclasses import asdict, dataclass, field
from pathlib import Path

from .address import BAR
from .lexicon import SURNAMES, first_name_gender
from .names import WORD, PhraseIndex, fold, words

AUTO, AS_PERSON, GROUPS, KEEP, BLACK = "auto", "person", "code", "keep", "black"
OTHER = "Firma"

_LEGAL = re.compile(
    r"(?<!\w)(?:g?GmbH|mbH|GmbH\s*&\s*Co\.?\s*KG(?:aA)?|AG|KG(?:aA)?|OHG|GbR|UG|SE|eG|e\.\s?G\.|e\.\s?K\.|e\.\s?V\.|eV|PartG(?:\s?mbB)?|"
    r"Ltd\.?|Limited|Inc\.?|LLC|S\.?A\.?R\.?L\.?|S\.\s?A\.|B\.\s?V\.|S\.?r\.?l\.?|S\.à\s?r\.l\.|Co\.|Cie\.?)(?!\w)", re.I)

# Gruppe: Wortanfänge | ganze Wörter (kurze oder mehrdeutige Marken)
_KEYWORDS = {
    "Stromanbieter": ("stadtwerk energie stromversorg oekostrom vattenfall lichtblick naturstrom eprimo octopusenerg elektrizitaet",
                      "strom eon enbw rwe yello tibber ewe mainova entega"),
    "Gasanbieter": ("gasversorg gasag erdgas", ""),
    "Heizungsfirma": ("heizung sanitaer haustechnik viessmann buderus waermetechn klimatechn kaeltetechn", "shk vaillant"),
    "Telekommunikation": ("telekom vodafone telefonica congstar freenet drillisch mobilfunk glasfaser", "o2 1u1 1&1 mobilcom netcologne"),
    "Krankenkasse": ("krankenkasse techniker barmer knappschaft ersatzkasse", "aok dak ikk bkk hkk"),
    "Versicherung": ("versicherung allianz debeka signaliduna generali gothaer barmenia hansemerkur assekuranz lebensvers",
                     "axa huk huk-coburg ergo hdi devk lvm cosmosdirekt"),
    "Zahlungsdienst": ("paypal klarna sumup payone mastercard nexi concardis", "visa stripe adyen telecash"),
    "Bank": ("sparkasse volksbank raiffeisen commerzbank postbank hypovereinsbank kreditbank sparda bausparkasse", "bank ing dkb lbs apobank"),
    "Behörde": ("finanzamt bundeskasse stadtkasse landeskasse gemeindekasse landratsamt hauptzollamt stadtverwaltung kreiskasse justizkasse "
                "rundfunkanstalt beitragsservice", "zoll gez"),
    "Apotheke": ("apotheke", ""),
    "Arztpraxis": ("arztpraxis praxis klinik krankenhaus zahnarzt labor medizin aerztekammer kassenaerztlich", "mvz kv"),
    "Supermarkt": ("edeka kaufland supermarkt lebensmittel alnatura", "rewe aldi lidl netto penny norma tegut denns"),
    "Drogerie": ("drogerie", "dm rossmann"),
    "Bäckerei": ("baeckerei konditorei backwaren", ""),
    "Metzgerei": ("metzgerei fleischerei", ""),
    "Tankstelle": ("tankstelle", "aral shell esso jet totalenergies agip hem star"),
    "Baumarkt": ("hornbach baumarkt hagebau", "obi toom bauhaus"),
    "Onlinehändler": ("amazon zalando", "ebay otto"),
    "Reise": ("lufthansa bookingcom reisebuero hotel airbnb flixbus eurowings", "bahn"),
    "Restaurant": ("restaurant gaststaette gasthaus pizzeria lieferando", "cafe imbiss mcdonalds"),
    "Software": ("microsoft adobe hetzner datev", "google apple strato ionos software"),
    "Vermieter": ("hausverwaltung wohnungsbau wohnbau immobilien vonovia grundstuecks", "vermietung"),
    "Steuerberater": ("steuerberat steuerkanzlei", ""),
    "Rechtsanwalt": ("rechtsanw anwaltskanzlei notar", "kanzlei"),
    "Paketdienst": ("spedition logisti", "dhl ups dpd gls hermes post"),
    "Autohaus": ("autohaus kfz werkstatt reifen", "adac"),
    "Handwerker": ("elektro maler schreinerei tischlerei dachdecker zimmerei fliesen schlosserei gebaeudereinig", "bau"),
    "Verein": ("verein stiftung", ""),
}
_STEMS = [(stem, group) for group, (stems, _) in _KEYWORDS.items() for stem in stems.split()]
_WHOLE = {word: group for group, (_, whole) in _KEYWORDS.items() for word in whole.split()}
GROUP_NAMES = (*_KEYWORDS, OTHER)
_NO_CATEGORY = {"", "sonstiges", "ohnekategorie", "keinekategorie", "unkategorisiert", "nichtzugeordnet", "diverses"}
# Diese Vorsilben benutzt die App schon für anderes
_RESERVED = {"person", "vorname", "nachname", "strasse", "ort", "plz", "stadt", "adresse", "geburtsdatum", "telefon", "versichertennr",
             "konto", "bank", "glaeubiger", "mandat"}


@dataclass
class Rule:
    """action "group": Text gehört zu `group`; action "remove": Text (samt folgender Nummer) entfernen."""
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
    for token in tokens:
        if group := _WHOLE.get(token):
            return group
    squeezed = [t.replace("-", "") for t in tokens]
    for stem, group in _STEMS:
        if any(t.startswith(stem) or len(stem) > 6 and stem in t for t in squeezed) or len(stem) > 9 and stem in "".join(squeezed):
            return group
    return None


def is_company(name: str) -> bool:
    if _LEGAL.search(name):
        return True
    group = keyword_group(name)
    if group is None:
        return False
    # "Otto Star" oder "Bahn, Peter" sind Menschen: Kurzwörter allein genügen nur ohne Vornamen
    parts = words(name)
    stem = any(fold(w).startswith(s) for w in parts for s, _ in _STEMS)
    return stem or not (1 < len(parts) <= 3 and any(first_name_gender(w) is not None for w in parts))


def matches(rule: Rule, name: str) -> bool:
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
        fitting = [r for r in self.project.rules if r.action == "group" and matches(r, name)]
        return max(fitting, key=lambda r: len(r.text), default=None)

    def group_for(self, name: str, category: str = "") -> str:
        if rule := self.rule_for(name):
            return clean_group(rule.group)
        if re.sub(r"[\W_]", "", fold(category)) not in _NO_CATEGORY:
            return clean_group(category)
        return keyword_group(name) or OTHER

    def _create(self, name: str, key: str, group: str) -> Company:
        number = max((c.number for c in self.project.companies if c.group == group), default=0) + 1
        entry = Company(group, number, name, key)
        self.project.companies.append(entry)
        self.entries[key] = entry
        self._index = None
        return entry

    def learn(self, name: str, category: str = "") -> Company:
        key = company_key(name)
        entry = self.entries.get(key)
        rule = self.rule_for(name)
        if entry and rule and clean_group(rule.group) != entry.group:       # neue Regel gilt ab sofort
            self.project.companies.remove(entry)
            entry = None
        entry = entry or self._create(name.strip(), key, self.group_for(name, category))
        self.counts[key] = self.counts.get(key, 0) + 1
        return entry

    def move(self, key: str, group: str) -> Company:
        """Vom Nutzer umgeordnet: als Regel merken."""
        old = self.entries[key]
        self.project.rules = [r for r in self.project.rules if not (r.action == "group" and fold(r.text) == fold(old.name))]
        self.project.rules.append(Rule("group", old.name, clean_group(group)))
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
            if (key := fold(m.group())) in singles and key not in self.skipped and m.group()[0].isupper():
                tail = re.match(rf"\s*{_LEGAL.pattern}", text[m.end():], re.I)
                out.append((m.start(), m.end() + (tail.end() if tail else 0), self.render(key, mode)))
        for start, end, keys, _ in self._index.find(text):
            if keys[0] not in self.skipped:
                tail = re.match(rf"\s*{_LEGAL.pattern}", text[end:], re.I)
                end += tail.end() if tail else 0
                out = [s for s in out if s[1] <= start or end <= s[0]] + [(start, end, self.render(keys[0], mode))]
        return out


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
    return [r for r in rules if r.action in ("group", "remove") and r.text.strip()]
