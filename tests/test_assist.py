"""Selbständige Entscheidungen: Spaltenarten, Firmengruppen, Zweifelsfälle. Das große Modell wird hier nachgestellt."""
from pathlib import Path

import pytest

from pseudo_app import assist, companies, engine, llm
from pseudo_app.detect import Suggestion
from pseudo_app.project import Project
from pseudo_app.resolver import Mentions, Resolver
from pseudo_app.tables import COMPANY, NONE, TEXT

from test_files import grid, make

NAMES = ["Hannelore Strack", "Egon Wiebe", "Margarete Pohlmann", "Fritz Uhde"]


class Stub:
    """Antwortet nach Spaltentitel oder fester Regel, merkt sich die Fragen."""

    def __init__(self, answers=None, header=False):
        self.answers, self.header, self.seen = answers or {}, header, []
        self.read = None                                    # Kontrolllesung: {"menschen": [...], …}, None = keine Antwort
        self.again = {}                                     # Antworten auf die Nachfrage bei Widerspruch

    def available(self):
        return True

    def ask(self, system, user, schema, tokens=400):
        self.seen.append(user)
        if "menschen" in schema["properties"]:                  # Kontrolllesung
            return self.read and {k: [v for v in self.read.get(k, []) if v in user] for k in schema["properties"]}
        if "art" in schema["properties"]:
            return next(({"grund": "", "art": v} for k, v in self.again.items() if f"»{k}«" in user), {"grund": "", "art": "sache"})
        out = {}
        for key, form in schema["properties"].items():
            if key == "kopf":
                out[key] = self.header
                continue
            line = next(x for x in user.splitlines() if x.startswith(f"{key} ") or x.startswith(f"{key}:"))
            found = next((v for k, v in self.answers.items() if k in line), form["enum"][-1])
            out[key] = found if isinstance(found, str) else next((v for v in found if v in form["enum"]), form["enum"][-1])
        return out


@pytest.fixture
def stub(monkeypatch):
    def use(answers=None, header=False):
        s = Stub(answers, header)
        monkeypatch.setattr(assist, "assistant", s)
        return s
    return use


def load(tmp_path, rows, project=None):
    path = make(tmp_path / "liste.xlsx", rows)
    file = engine.load(path, Path("liste.xlsx"), project or Project("p"))
    assist.judge([file], project or Project("p"))
    return file, file.tables[0]


def kinds(table):
    return {c.header: c.kind for c in table.columns}


def test_columns_with_model(tmp_path, stub):
    stub({"Bewohner": "full", "Notiz": "full", "Kreditor": "company", "Hinweis": "text"})
    rows = [["Bewohner", "Notiz", "Kreditor", "Hinweis", "Ort"]] + [
        [n, t, k, h, "Celle"] for n, t, k, h in zip(NAMES, ["wichtig", "offen", "zahlt bar", "Tochter Birgit kommt"],
                                                    ["Nordfrost", "Raabe", "Holm GmbH", "Wittich"], ["a b", "c d", "e f", "g h"])]
    _, table = load(tmp_path, rows)
    assert kinds(table) == {"Bewohner": "full", "Notiz": TEXT, "Kreditor": COMPANY, "Hinweis": TEXT, "Ort": NONE}
    assert not any(c.ask for c in table.columns)


def test_companies_stay_if_the_project_says_so(tmp_path, stub):
    stub({"Kreditor": "company"})
    rows = [["Kreditor", "Name"], ["Nordfrost", NAMES[0]], ["Raabe Papier", NAMES[1]]]
    _, table = load(tmp_path, rows, Project("p", company_mode=companies.KEEP))
    assert kinds(table)["Kreditor"] != COMPANY


def test_contradiction_becomes_a_question(tmp_path, stub):
    stub()                                                  # Modell: „keine Namen“
    _, table = load(tmp_path, [["Name", "Preis"], ["Schrauben M6", "2 EUR"], ["Kabeltrommel", "9 EUR"]])
    assert table.columns[0].ask and table.columns[0].kind == "full" and not table.columns[1].ask


def test_unknown_header_row(tmp_path, stub):
    s = stub({"Leitung": "full"}, header=True)
    _, table = load(tmp_path, [["Leitung", "Kurs"]] + [[n, "Yoga"] for n in NAMES])
    assert table.header_row == 0 and kinds(table) == {"Leitung": "full", "Kurs": NONE} and len(s.seen) == 2


def test_remembered_columns_are_not_asked(tmp_path, stub):
    s = stub({"Leitung": "full"})
    project = Project("p", column_rules={"leitung": NONE, "kurs": NONE})
    _, table = load(tmp_path, [["Leitung", "Kurs"]] + [[n, "Yoga"] for n in NAMES], project)
    assert set(kinds(table).values()) == {NONE} and not s.seen


def test_own_decision_against_names_is_not_remembered(tmp_path, stub):
    stub()
    file, table = load(tmp_path, [["Name", "Info"], [NAMES[0], "bezahlt"], [NAMES[1], "offen"]])
    table.set_kind(table.columns[0], NONE)
    project = Project("p")
    engine.remember_columns(project, [file])
    assert "name" not in project.column_rules               # im nächsten Export können dort Namen stehen


def test_suspicious_values_are_shown_to_the_model(tmp_path, stub):
    """Ein einzelner Name weit unten in einer langen Spalte darf nicht untergehen."""
    s = stub({"Vermerk": "text"})
    rows = [["Vermerk", "Nr"]] + [[f"Lieferung {n} geprüft", str(n)] for n in range(200)] + [["Rückruf Hannelore Strack", "x"]]
    _, table = load(tmp_path, rows)
    assert "Hannelore Strack" in s.seen[0] and kinds(table)["Vermerk"] == TEXT


def test_without_model(tmp_path):
    """Ohne großes Modell: Texte mit Namen werden durchsucht, Einzelwörter lieber nachgefragt."""
    rows = [["Betreuung", "Verlauf", "Mittel"]] + [[n, t, m] for n, t, m in zip(
        NAMES, ["Rückruf", "mit Herrn Reuter besprochen", "Gerät getauscht", "wartet"], ["Eliquis", "Ramipril", "Novalgin", "Torasemid"])]
    _, table = load(tmp_path, rows)
    assert table.header_row == -1 or kinds(table)["Verlauf"] == TEXT
    assert all(c.ask or c.kind in (NONE, TEXT) for c in table.columns if "Mittel" in c.header)


def test_groups_and_doubts(stub):
    stub({"Nordfrost": "Supermarkt", "Zwackel": "mensch", "Weber": "fachbegriff"})
    assert assist.groups(["Nordfrost", "Raabe"]) == {"Nordfrost": "Supermarkt", "Raabe": companies.OTHER}
    items = [Suggestion("Zwackel", 1, ["kam »Zwackel« zur"], accepted=False), Suggestion("Weber", 1, ["»Weber« negativ"], accepted=False)]
    assist.settle(items)
    assert [(s.accepted, s.settled, s.chosen) for s in items] == [(True, True, False), (False, True, False)]


def test_real_names_are_not_dropped_by_the_large_model(stub):
    stub({"Brinkhoff": "wort", "Käufer": "wort", "Niebüll": "ort", "Anna": "marke"})
    items = [Suggestion("Mattis Brinkhoff", 1, ["Name »Mattis Brinkhoff«"], score=0.99), Suggestion("Käufer", 1, ["»Käufer«"], score=0.39),
             Suggestion("Niebüll", 1, ["»Niebüll«, 20. Februar"], score=0.99), Suggestion("Anna Lund", 1, ["»Anna Lund«"], score=0.9, strong=True)]
    assist.settle(items)
    assert [s.accepted for s in items] == [True, False, False, True]


def test_contradiction_is_asked_again(stub):
    """Seltene Namen hält das große Modell für Marken; das kleine ist sich sicher: einzeln nachfragen."""
    s = stub({"Quendrim": "marke", "Peyronie": "fachbegriff", "Lindhorst": "marke", "Olumiant": "marke"})
    s.again = {"Quendrim": "mensch", "Lindhorst": "firma"}
    items = [Suggestion(n, 1, [f"kam »{n}« zur"], score=p, passage=f"Gestern kam »{n}« zur Praxis.")
             for n, p in (("Quendrim", 1.0), ("Peyronie", 1.0), ("Lindhorst", 0.9), ("Olumiant", 0.2))]
    assist.settle(items)
    assert [i.accepted for i in items] == [True, False, False, False] and items[2].meaning == "firma"
    assert len(s.seen) == 4 and s.seen[1] == "Gestern kam »Quendrim« zur Praxis."


def test_no_answer_means_replace(stub, monkeypatch):
    s = stub({"Quendrim": "marke"})
    ask = s.ask
    s.ask = lambda system, user, schema, tokens=400: None if "art" in schema["properties"] else ask(system, user, schema, tokens)
    item = Suggestion("Quendrim", 1, ["»Quendrim« rief an"], score=1.0)
    assist.settle([item])
    assert item.accepted


def test_group_from_model_is_used(tmp_path, stub):
    stub({"Nordfrost": "Supermarkt"})
    path = make(tmp_path / "a.xlsx", [["Lieferant", "Name"], ["Nordfrost", NAMES[0]], ["Vattenfall", NAMES[1]]])
    project = Project("p", column_rules={"lieferant": COMPANY})
    scan = engine.Scan([engine.load(path, Path("a.xlsx"), project)], project)
    scan.ask_model()
    resolver = scan.resolver()
    res = engine.pseudonymize(scan, resolver.project, tmp_path / "aus")
    assert [r[0] for r in grid(res[0].target)[1:]] == ["Supermarkt_001", "Stromanbieter_001"]


def test_short_forms_only_if_unambiguous():
    def resolve(names, assume):
        mentions = Mentions()
        for n in names:
            mentions.add(n, "a")
        r = Resolver(Project("p"), mentions, assume)
        return r, r.open_questions()
    r, questions = resolve(["Max Jost", "M. Jost"], True)
    assert not questions and len(r.project.persons) == 1 and list(r.assumed) == ["M. Jost"]
    assert len(resolve(["Max Jost", "M. Jost"], False)[1]) == 1
    assert len(resolve(["Max Jost", "Moritz Jost", "M. Jost"], True)[1]) == 1       # zwei kommen in Frage
    assert len(resolve(["Anna Meier", "Anna Meyer"], True)[1]) == 1                 # könnte ein anderer Mensch sein
    assert len(resolve(["Anna Schneider", "Anna Maria Schneider"], True)[1]) == 1


def test_model_needs_files_and_memory(tmp_path, monkeypatch):
    monkeypatch.setenv("PSEUDO_LLM", str(tmp_path))
    monkeypatch.setenv("PSEUDO_LLAMA", str(tmp_path))
    a = llm.Assistant()
    monkeypatch.setattr(llm, "memory", lambda: (32 * 2 ** 30, 20 * 2 ** 30))
    assert not a.available() and a.ask("", "", {}) is None
    llm._server().write_bytes(b"")
    for n in (1, 2):
        (tmp_path / f"qwen3.5-9b-0000{n}-of-00003.gguf").write_bytes(b"")
    assert not a.available()                                # ein Teil fehlt
    (tmp_path / "qwen3.5-9b-00003-of-00003.gguf").write_bytes(b"")
    assert a.available()
    monkeypatch.setattr(llm, "memory", lambda: (8 * 2 ** 30, 6 * 2 ** 30))
    assert not a.available()                                # zu wenig Arbeitsspeicher
    monkeypatch.setattr(llm, "memory", lambda: (32 * 2 ** 30, 20 * 2 ** 30))
    a.used = llm.BUDGET + 1
    assert not a.available()
    a.fresh()
    assert a.ask("", "", {}) is None and a.broken and a.process is None      # defektes Programm: App läuft ohne weiter


