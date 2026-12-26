"""Erkennt medizinische Fachbegriffe, die wie Namen aussehen ("Clexane", "Babinski", "Morbus Crohn").

Grundsatz: Im Zweifel bleibt es ein Vorschlag. Wörter, die auch Nachnamen sind ("Weber", "Ott"),
gelten nur im medizinischen Zusammenhang als Fachbegriff ("Weber nicht lateralisiert").
"""
from __future__ import annotations

import re
from functools import lru_cache
from pathlib import Path

from .lexicon import SURNAMES, first_name_gender


def _set(text: str) -> frozenset[str]:
    return frozenset(text.lower().split())


# Handelsnamen fehlen in der großen Liste weitgehend
_BRANDS = _set("""Clexane Fraxiparin Innohep Arixtra Eliquis Xarelto Lixiana Pradaxa Marcumar Falithrom Plavix Brilique
Efient Novalgin Voltaren Arcoxia Celebrex Dolormin Tramal Valoron Targin Palexia Durogesic Oxygesic Sevredol
Perfalgan Ben-u-ron Aspirin Nexium Pantozol Antra Rennie Buscopan Paspertin Vomex Zofran Emend MCP Iberogast
Imodium Movicol Laxoberal Dulcolax Salofalk Budenofalk Pentasa Claversal Humira Remicade Enbrel Stelara Entyvio
Cosentyx Decortin Urbason Fortecortin Prednisolut Euthyrox Thyronajod Carbimazol Jardiance Forxiga Januvia Janumet
Ozempic Trulicity Victoza Lantus Toujeo Novorapid Humalog Actrapid Apidra Levemir Tresiba Beloc Concor Dilatrend
Nebilet Delix Blopress Atacand Diovan Micardis Entresto Lasix Torem Aldactone Inspra Sortis Zocor Crestor Ezetrol
Repatha Praluent Norvasc Adalat Nitrolingual Corvaton Isoket Cordarex Multaq Spiriva Symbicort Berodual
Seretide Viani Sultanol Salbuhexal Trimbow Trelegy Ultibro Anoro Singulair Bricanyl Tavor Valium Dormicum Zopiclon
Stilnox Risperdal Zyprexa Seroquel Abilify Leponex Haldol Truxal Atosil Melperon Dipiperon Cipralex Trevilor Remergil
Cymbalta Lyrica Neurontin Keppra Lamictal Tegretal Ergenyl Vimpat Madopar Stalevo Sifrol Azilect Aricept Ebixa Exelon
Augmentan Unacid Tazobac Rocephin Zinacef Ciprobay Tavanic Avalox Klacid Zithromax Cotrim Bactrim Clont Zyvoxid
Meronem Monuril Ferinject Venofer Ferrlecit Aranesp Neupogen Neulasta Prolia Xgeva Fosamax Dekristol Vigantol Rhophylac
Syntocinon Arterenol Suprarenin Akrinor Boostrix Prolene Vicryl Monocryl Venflon Braunüle Monovette Xience Redon
Hexal Ratiopharm Stada Sandoz Heumann Zentiva Aristo Teva Mylan Aliud Betapharm Puren Aurobindo Vacoped Aircast Turbohaler Respimat Diskus Perfusor Eisenpräparat""")

# Tests, Zeichen, Skalen und Krankheiten nach Personen. So heißen auch Patienten: zählt nur im
# medizinischen Zusammenhang, dafür genügt hier schon ein Befund im selben Satz.
_TESTS = _set("""Babinski Brudzinski Kernig Lasègue Trömner Gordon Oppenheim Rossolimo Romberg Unterberger Barré Rovsing
McBurney McMurray Lachman Apley Schellong Trendelenburg Duchenne Phalen Tinel Finkelstein Spurling Adson Neer Jobe
Yergason Ortolani Barlow Moro Galant Naegele Bishop Apgar Bracht Courvoisier Karnofsky Barthel Fazekas Kellgren Garden
Pauwels Gleason Deauville Papanicolaou Tiffeneau Judkins Seldinger Bazett Wenckebach Mobitz Killip Simpson Kerley
Bobath Vojta Kabat-Zinn Kabat Jacobson Silverman Epworth Braden Norton Waterlow Tanner Mallampati Cormack Lehane
Wells Hoehn Yahr Rankin Tardieu Ashworth Hodgkin Burkitt Kaposi Raynaud Dupuytren Sudeck Scheuermann Esmarch Kirschner
Foley Gilchrist Cramer Colles Billroth Whipple Roux Hartmann Pfannenstiel Misgav-Ladach Douglas Bauhin Barrett Boeck
Waldenström Hashimoto Basedow Crohn Parkinson Alzheimer Bechterew Menière Addison Cushing Conn Weber Rinne Thomas Ott
Schober Steinmann Lanz Blumberg Murphy Thompson Allen Hamilton Beck Lawrence Hunt Hess Fisher Fischer Leopold Glasgow
Manchester Bartholin Meckel Mallory Baker Foster Nikolski Breslow Clark Fitzpatrick Koplik Coxsackie Köbner Auspitz
Kawasaki Goodpasture Alport Kimmelstiel Cockroft Gault Cimino Tenckhoff Zentor Centor Valsalva Jerger Kiesselbach Halmagyi
Epley Hallpike Dix Frenzel Denver Carpenter Trousseau Chvostek Homans Payr Lisfranc Chopart Tossy Rockwood Salter
Harris Gustilo Tscherne Wagner Fontaine Rutherford Forrest Savary Miller Ranson Hinchey Goodsall Parks Virchow Murray
Marburg Westley Ramsay Downes Silverman Ballard Perthes Köhler Freiberg Schlatter Larsen Kocher Dreyer Ludloff Hawkins
Gerber Patte Bigliani Constant Oswestry Harris Tegner Lysholm Insall Caton Blackburne Cobb Risser Meyerding Pfirrmann
Gaenslen Tiemann Armstrong Peyronie Fournier Kimmelstiel-Wilson Whitmore Modic Fisher Spetzler Cushing Biot Cheyne Stokes Kussmaul Corrigan Quincke Osler Janeway Roth Duke Ewing Wilms""")

# Mehrteilige Bezeichnungen, auch wenn vorn ein Vorname steht
_PHRASES = {"clark level", "lee silverman", "ann arbor", "le fort", "guillain barré", "glasgow coma", "montreal cognitive", "beck depressions",
            "hoehn yahr", "kellgren lawrence", "child pugh", "osgood schlatter", "mini mental", "helicobacter pylori",
            "austin flint", "graham steell", "frank starling", "marie tooth", "von willebrand", "von recklinghausen",
            "von hippel", "de quervain"}

# Allgemeine Klinikwörter ohne eigenen Eintrag in der großen Liste
_WORDS = _set("""Blutsperre Larynxmaske Röntgen Sonographie Schädel Thorax Abdomen Labor Anamnese Epikrise Procedere Befund
Diagnose Diagnosen Therapie Verlauf Medikation Untersuchung Auskultation Perkussion Palpation Motorik Sensibilität
Reflexe Koordination Hirnnerven Pupillen Rigor Tremor Quick Leukozyten Thrombozyten Drainage Verband Schiene Katheter
Port Stent Zugang Naht Narkose Anästhesie Station Normalstation Intensivstation Ambulanz Klinik Praxis Konsil Notaufnahme
Lippenbremse Gez Lochien Knochenmark Stromgebiet Giemen Allergien Sozialanamnese Risikofaktoren Atemgeräusch Herztöne Peristaltik
Chemotherapie Strahlentherapie Physiotherapie Ergotherapie Logopädie Operateur Nachbehandlung Analgesie""")

_SUFFIX = re.compile(
    r"(?:itis|itiden|ose|osen|ämie|urie|algie|pathie|plegie|parese|phasie|ektomie|tomie|stomie|skopie|graphie|grafie|"
    r"gramm|metrie|plastik|pexie|lyse|zentese|therapie|prophylaxe|insuffizienz|stenose|infarkt|karzinom|sarkom|adenom|"
    r"lymphom|melanom|syndrom|symptomatik|fraktur|ruptur|läsion|zyste|divertikel|ödem|hernie|embolie|thrombose|"
    r"implantation|operation|resektion|exstirpation|punktion|biopsie|injektion|infusion|katheter|drainage|prothese|"
    r"logie|iatrie|toxin|zellen|reflex|tremor|phänomen|bakter|kokkus|virus|coccus|monas|"
    r"mycin|micin|cillin|floxacin|cyclin|azol|olol|pril|sartan|statin|dipin|gliptin|gliflozin|glutid|formin|prazol|"
    r"parin|xaban|gatran|mab|tinib|ciclib|triptan|azepam|zolam|oxetin|pramin|caine?|cain|curonium|fentanil|morphon|"
    r"solon|sterid|sonid|thiazid|semid|vir|platin|rubicin|taxel)$", re.I)
_ADJECTIVE = re.compile(r"(?:log|skop|graph|graf|metr|path|troph|iatr|chirurg|therapeut|gen|tom|pneumon|kardi|neur|onk|klin|ton|"
                        r"stat|akut|chron|vesikul|alveol|muskul|vaskul|okul)(?:isch|är|al)e?[rsnm]?$|^(?:chronisch|akut|arteriell|"
                        r"linksventrikulär|rechtsventrikulär|vesikulär|stationär|ambulant|postoperativ|präoperativ)e?[rsnm]?$", re.I)
_HEADS = re.compile(r"(?:zeichen|test|syndrom|krankheit|index|score|skala|scale|klassifikation|handgriffe?|manöver|reflex|"
                    r"regel|lagerung|schuh|schiene|verband|drähte?|linien?|ösophagus|anämie|läsion|demenz|fraktur|zyste|"
                    r"kontraktur|lösung|katheter|zellen|lymphom|tumor|punkt|typ|pugh|schlatter|weiss|body|b|c|a|x|"
                    r"thyreoiditis|enzephalopathie|arthritis|gangrän|abszess|hernie|operation|plastik|block)", re.I)

_FINDING = (r"(?:(?:positiv|negativ)(?!\s+(?:getestet|auf|für))|schlank|unauffällig|auffällig|pathologisch|regelrecht|auslösbar|unsicher|entfällt|frei|"
            r"nicht\s+(?:lateralisiert|auslösbar|möglich|prüfbar)|ausgeschlossen|Grad|Stadium|Typ|Score|Index|Test|Zeichen|Skala|"
            r"Syndrom|Klassifikation|Manöver|Handgriff|Punkte|Depressions-Inventar|Level|Kontraktur|Fraktur|Zyste|\d+\s*/\s*\d+|\d+\s*%|\d+\s*Punkte|"
            r"[IVX]{1,4}\b)")
_SIDE = r"(?:(?:beidseits|bds\.?|bilateral|rechts|links|re\.|li\.|beidseitig)\s+)?"
_CHAIN = r"(?:\s*(?:,|/|und|sowie|oder)\s*[A-ZÄÖÜ][^\W\d_]+(?:-[^\W\d_]+)*)*"
_AFTER = re.compile(rf"(?:{_CHAIN}\s+{_SIDE}{_FINDING}(?!\w)|-[A-ZÄÖÜ])")
_BEFORE = re.compile(r"(?:\b(?:Morbus|Mb\.|M\.|Syndrom|Zeichen|Test|Reflex|Zyste|Klassifikation|Score|Index)\s+|"
                     r"\b(?:nach|Typ|Stadium|modifiziert|n\.)\s+|[^\W\d_]-)$")
_DISEASE_BEFORE = re.compile(r"\b(?:Morbus|Mb\.)\s+$")
_KEIN = re.compile(r"\b(?:[Kk]eine?|Verdacht auf|V\.\s?a\.|Z\.\s?n\.|DD|Differentialdiagnosen?|Diagnosen?|Nebenwirkungen|nach)\b:?\s")
_FINDING_ANY = re.compile(rf"(?<!\w){_FINDING}(?!\w)")
_STATE = re.compile(r"\s*(?:Z\.\s?n\.|V\.\s?a\.|Zustand nach|Verdacht auf)\s")
# Zeilen, die nur Fachbegriffe aufzählen: "Impfungen: Priorix, Rotarix"
_LIST_LABEL = re.compile(r"(?:^|[.;\n]\s*)[^\W\d_]*(?:medikation|medikamente|therapie|impfungen|impfstatus|diagnosen?|allergien|"
                         r"unverträglichkeiten|nebenwirkungen|vorerkrankungen|befunde?|mikrobiologie)\s*:\s*(?P<items>[^.;\n]*)$", re.I)
_DOSE = re.compile(r"\s*®?\s*(?:[^\W\d_]+\s+)?(?:\d+(?:[.,]\d+)?\s*(?:mg|µg|μg|mcg|g|ml|IE|I\.\s?E\.|mmol|Hub|Tbl|Tabl|Tropfen|°)(?!\w)|"
                   r"\d(?:[.,]5)?\s?-\s?\d(?:[.,]5)?\s?-\s?\d)")
_ROMAN = re.compile(r"[IVX]+")
_ABBREVIATIONS = _set("MRT CT EKG EEG EMG PET ERCP CTG LAD RCA COPD ASS BGA CRP TSH INR HNO OP ICD ECOG ASA")
_NEUTRAL = _set("grad stadium typ score index test zeichen syndrom klassifikation morbus mb skala punkte der die das und nach bei")


@lru_cache(maxsize=1)
def _lists() -> tuple[frozenset[str], frozenset[str]]:
    path = Path(__file__).parent / "daten" / "medizin.txt"
    clear, _, both = path.read_text("utf-8").partition("---\n")
    return frozenset(clear.split()), frozenset(both.split())


def _kind(word: str) -> str:
    """"klar" (Fachwort), "test"/"auch" (Fachwort und Name), "neutral" (Beiwerk) oder "" (unbekannt)."""
    low = word.lower()
    clear, both = _lists()
    if word.isupper() and low in _ABBREVIATIONS:
        return "klar"
    if low in _NEUTRAL or len(word) == 1 or word[0].islower() or _ROMAN.fullmatch(word):
        return "neutral"
    if low in _TESTS:
        return "test"
    if low in both and low not in _BRANDS | _WORDS:
        return "auch"
    if low in SURNAMES:
        return ""
    if low in _BRANDS or low in _WORDS or low in clear:
        return "klar"
    if "-" in word:
        head = word.rsplit("-", 1)[1]
        return "klar" if _HEADS.fullmatch(head) or _kind(head) == "klar" else ""
    if first_name_gender(word) is not None:
        return ""
    if _part_of_term(low, clear):
        return "klar"
    return "klar" if len(word) > 6 and _SUFFIX.search(word) or _ADJECTIVE.search(word) else ""


def _listed(text: str, start: int, end: int) -> bool:
    """Steht das Wort für sich allein in einer Aufzählung von Medikamenten oder Diagnosen?"""
    return bool((m := _LIST_LABEL.search(text[:start])) and re.search(r"(?:^|,\s*)$", m.group("items"))
                and re.match(r"\s*(?:[,.;\n]|$)", text[end:]))


def _part_of_term(low: str, clear: frozenset[str]) -> bool:
    """Mehrzahl ("Tonsillen") oder Zusammensetzung ("Dialyseaufklärung") eines Fachworts."""
    if len(low) > 7 and any(low.endswith(e) and low[:-len(e)] + x in clear
                            for e in ("n", "en", "e", "s", "es") for x in ("", "e", "a")):
        return True
    return any(low[:i] in clear or low[i:] in clear and len(low) - i >= 7 for i in range(7, len(low) - 3)) \
        or any(low[i:] in clear for i in range(4, len(low) - 7))


def _clinical_sentence(text: str, start: int, end: int) -> bool:
    """Spricht der Satz rund um einen Test- oder Krankheitsnamen von Befunden statt von Personen?"""
    left = max(text.rfind(c, 0, start) for c in (". ", "\n", ";")) + 1
    stops = [i for i in (text.find(c, end) for c in (". ", "\n", ";")) if i >= 0]
    before, after = text[left:start], text[end:min(stops, default=len(text))]
    if _KEIN.search(before):
        return True
    others = [w for w in re.findall(r"[^\W\d_]+(?:-[^\W\d_]+)*", before + " " + after) if w.lower() in _TESTS]
    return bool(others) or bool(re.match(r"[^,]{0,25}?,", after) or not after.strip(" .")) \
        and bool(_FINDING_ANY.search(before + after))


def is_term(text: str, start: int, end: int) -> bool:
    """Ist die gefundene Stelle ein Fachbegriff statt eines Namens?"""
    piece = text[start:end]
    words = re.findall(r"[^\W\d_]+(?:-[^\W\d_]+)*", piece)
    if not words:
        return False
    if " ".join(re.findall(r"[^\W\d_]+", piece.lower())) in _PHRASES:
        return True
    if _STATE.match(piece):
        return True                                 # "Z. n. Pneumonie rechter Unterlappen"
    kinds = [_kind(w) for w in words]
    before, after = text[max(0, start - 40):start], text[end:end + 90]
    context = bool(_BEFORE.search(before) or _AFTER.match(after)
                   or re.search(rf"\s{_FINDING}$|^(?:Morbus|Mb\.|M\.)\s", piece))
    if "" in kinds:
        # Unbekanntes Einzelwort mit Dosierung dahinter: ein Medikament
        names = any(first_name_gender(w) is not None or w.lower() in SURNAMES for w in words)
        return len(words) == 1 and bool(_DOSE.match(after)) \
            or len(words) <= 2 and not names and _listed(text, start, end)
    if "auch" in kinds:
        return context or bool(_DOSE.match(after))
    if "test" in kinds:
        return context or _clinical_sentence(text, start, end)
    # Kurze Großbuchstabenfolgen ("KOCH") sind für sich allein kein Beleg
    return "klar" in kinds or not any(len(w) > 1 and w[0].isupper() and w.lower() not in _NEUTRAL
                                      and not _ROMAN.fullmatch(w) for w in words)


def eponym(text: str) -> bool:
    """Nur Wörter, nach denen Tests oder Krankheiten heißen ("Lanz", "Wells")."""
    words = [w.lower() for w in re.findall(r"[^\W\d_]+(?:-[^\W\d_]+)*", text)]
    return bool(words) and all(w in _TESTS for w in words)


def overrides_name(text: str, start: int, end: int) -> bool:
    """Fachbegriff, obwohl die Stelle wie ein vollständiger Name aussieht ("Morbus Crohn", "Lee Silverman")."""
    phrase = " ".join(re.findall(r"[^\W\d_]+", text[start:end].lower()))
    return phrase in _PHRASES or bool(_DISEASE_BEFORE.search(text[max(0, start - 12):start]))
