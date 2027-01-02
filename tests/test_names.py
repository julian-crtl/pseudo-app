import pytest

from pseudo_app.names import PhraseIndex, parse_name, similarity_reason, split_people
from pseudo_app.project import Project, ProjectStore, WrongPassword
from pseudo_app.resolver import Mentions, Resolver


@pytest.mark.parametrize("a,b", [
    ("Max Müller", "Müller, Max"), ("Max Müller", "MAX MUELLER"), ("Dr. med. Max Müller", "Max Müller"),
    ("Herr Prof. Dr. Max Müller", "Müller, Dr. Max"), ("Hans-Peter Vogt", "Hans Peter Vogt"),
    ("Zoë O'Brien", "Zoe O’Brien"), ("Karl von der Heide", "von der Heide, Karl"),
    ("Dr. h. c. Max Müller", "Max Müller"), ("Max Müller, M.Sc.", "Max Müller"),
    ("Anna Müller (geb. Schmidt)", "Anna Müller"),
])
def test_same_person(a, b):
    assert parse_name(a).key == parse_name(b).key


@pytest.mark.parametrize("a,b", [
    ("M. Müller", "Max Müller"), ("Herr Müller", "Max Müller"), ("Max Mülller", "Max Müller"),
    ("Müller Max", "Max Müller"), ("Max Peter Müller", "Max Müller"), ("Max", "Max Müller"),
    ("Anna Müller-Schmidt", "Anna Müller"), ("Schmidt", "Müller-Schmidt"), ("Müller-Schmidt", "Herr Müller"),
])
def test_unclear_asks(a, b):
    assert parse_name(a).key != parse_name(b).key
    assert similarity_reason(parse_name(a), parse_name(b))


@pytest.mark.parametrize("a,b", [
    ("Maria Müller", "Max Müller"), ("Anna Schmidt", "Anna Wagner"), ("P. Müller", "Max Müller")])
def test_clearly_different(a, b):
    assert similarity_reason(parse_name(a), parse_name(b)) is None


def test_odd_names_never_crash():
    """Doppelname ohne Vornamen neben einem einzelnen Nachnamen brach den ganzen Durchlauf ab."""
    odd = ["Schmidt", "Müller-Schmidt", "Herr Müller-Schmidt", "Müller", "M. Müller", "Max Müller", "Müller,", ", Max", "von der Heide", "Heide",
           "Dr.", "Herr", "- Müller", "Müller -", "geb. Schmidt", "O-Neil", "A-B", "A", "Schmidt/Müller", "...", "", "Max , ", "Müller 2"]
    for a in odd:
        for b in odd:
            similarity_reason(parse_name(a), parse_name(b))
            mentions = Mentions()
            mentions.add(a)
            mentions.add(b)
            resolver = Resolver(Project("P"), mentions)
            while questions := resolver.open_questions():
                for q in questions:
                    resolver.answer(None, q)


def test_initial_after_title_is_kept():
    assert parse_name("Dr. H. Müller").key == "h mueller"
    assert parse_name("Dr. C. Müller").key == "c mueller"


def test_split_people():
    names = lambda t: [name for name, _ in split_people(t) if name]
    assert names("Anna Schmidt und Peter Wagner") == ["Anna Schmidt", "Peter Wagner"]
    assert names("Max und Anna Müller") == ["Max Müller", "Anna Müller"]
    assert names("Müller, Max; Schmidt, Anna") == ["Müller, Max", "Schmidt, Anna"]
    for text in ("A B / C D", "Max und Anna Müller", " Eva Lang ; "):
        assert "".join(x for _, x in split_people(text)) == text


def test_phrase_index():
    index = PhraseIndex()
    index.add_name(parse_name("Max Müller"), 1)
    r = lambda t: index.replace(t, lambda pid: "X Y")
    assert r("Akte Max Müllers, MÜLLER, MAX") == "Akte X Ys, X Y"
    assert r("max.mueller@example.com") == "X_Y@example.com"
    assert r("Akte_Max_Müller_2024") == "Akte_X_Y_2024"
    assert r("Max Müller-Schmidt") == "Max Müller-Schmidt"     # andere Person
    assert r("Akte-Max-Müller-Vertrag") == "Akte-X_Y-Vertrag"
    index.add_name(parse_name("Max Müller"), 2)                # Namensvetter
    assert index.replace("Max Müller", lambda pids: str(pids)) == "(1, 2)"
    assert r("Maximilian Müller, Max. Müllerstraße".replace(",", ";")) == "Maximilian Müller; Max. Müllerstraße"


def resolve(project, *names, answers=()):
    """names: Text oder Dict mit den Angaben für Mentions.add"""
    mentions, answers = Mentions(), list(answers)
    for n in names:
        mentions.add(**(n if isinstance(n, dict) else {"raw": n}))
    r = Resolver(project, mentions)
    while q := r.next_question():
        choice = answers.pop(0)
        r.answer(q.candidates[choice][0].id if choice is not None else None)
    assert not answers
    return r


def test_answers_are_remembered():
    r = resolve(Project("p"), "Max Müller", "M. Müller", answers=[0])
    assert len(r.project.persons) == 1
    assert len(resolve(r.project, "M. Müller").project.persons) == 1
    r = resolve(Project("p"), "Max Müller", "Max Mülller", answers=[None])
    assert len(resolve(r.project, "Max Mülller", "Max Müller").project.persons) == 2


def test_short_name_first_then_full_name():
    r = resolve(Project("p"), "M. Müller")
    r = resolve(r.project, "Max Müller", answers=[0])
    assert [p.display for p in r.project.persons.values()] == ["Max Müller"]


def test_resolver_does_not_touch_original():
    project = Project("p")
    resolve(project, "Max Müller")
    assert not project.persons


def test_fake_names_unique_and_not_real():
    r = resolve(Project("p"), "Paula Winterfeld", *[f"Vor{i:03d}x Nach{i * 7919}y" for i in range(400)],
                answers=[])
    fakes = [p.fake_last for p in r.project.persons.values()]
    assert len(set(fakes)) == len(fakes) == 401
    assert "Winterfeld" not in fakes


def test_store_encrypted_and_password():
    store = ProjectStore.create("Geschäft1", "geheim123")
    store.project = resolve(store.project, "Max Müller").project
    store.save()
    raw = store.path.read_bytes() + store.path.with_suffix(".bak").read_bytes()
    assert b"ller" not in raw
    assert ProjectStore.open(store.path, "geheim123").project.persons[1].display == "Max Müller"
    with pytest.raises(WrongPassword):
        ProjectStore.open(store.path, "falsch")


def test_fake_names_when_list_is_used_up():
    """Alle Namen der Ersatzliste kommen echt vor: darf nicht hängen bleiben."""
    from pseudo_app import fakenames
    r = resolve(Project("p"), *[f"Vor{i * 7919}x {n}" for i, n in enumerate(fakenames.LAST)])
    fakes = {p.fake_last for p in r.project.persons.values()}
    assert len(fakes) == len(r.project.persons) == len(set(fakenames.LAST))


def born(raw, birth, **more):
    return {"raw": raw, "birth": birth, **more}


def test_same_name_other_birthday_asks():
    a, b = born("Thomas Weber", "1970-02-01"), born("Weber, Thomas", "1999-09-30")
    two = resolve(Project("p"), a, b, answers=[None]).project
    assert len(two.persons) == 2
    assert len(resolve(two, a, b).project.persons) == 2                 # nicht noch einmal fragen
    one = resolve(Project("p"), a, b, answers=[0]).project
    assert len(one.persons) == 1 and len(resolve(one, a, b).project.persons) == 1
    # Ohne Geburtsdatum ist bei Namensvettern unklar, wer gemeint ist
    r = resolve(two, "Thomas Weber", answers=[1])
    assert len(r.project.persons) == 2
    # Bisher ohne Datum bekannt: gleiche Person, Datum wird ergänzt
    r = resolve(resolve(Project("p"), "Thomas Weber").project, a)
    assert r.project.persons[1].births == ["1970-02-01"]


def test_namesakes_in_text_and_round_trip():
    p = resolve(Project("p"), born("Thomas Weber", "1970-02-01"), born("Thomas Weber", "1999-09-30"),
                answers=[None]).project
    text = p.real_index().replace("Anruf Thomas Weber", p.pseudonyms)
    assert text == "Anruf Person_001 oder Person_002"


def test_mr_and_mrs_are_different():
    r = resolve(Project("p"), "Max Müller", "Maria Müller", "Herr Müller", "Frau Müller", answers=[0, 0])
    by = {p.display: p.aliases for p in r.project.persons.values()}
    assert "Herr Müller" in by["Max Müller"] and "Frau Müller" in by["Maria Müller"]
    r = resolve(r.project, "Herr Müller", "Frau Müller")                # Antworten gemerkt
    assert len(r.project.persons) == 2


def test_new_possibility_asks_again():
    p = resolve(Project("p"), "Max Müller", "M. Müller", answers=[0]).project
    p = resolve(p, "M. Müller").project
    p = resolve(p, "Moritz Müller").project                             # kein Bezug zu Max
    assert len(p.persons) == 2
    resolve(p, "M. Müller", answers=[1])


def test_short_name_in_document_uses_same_document():
    text = lambda raw, file: {"raw": raw, "file": file, "prose": True}
    r = resolve(Project("p"), text("Max Müller", "a"), text("Paul Müller", "b"),
                text("Herr Müller", "a"), text("Herr Müller", "b"))
    assert {x.prose_file: x.pid for x in r._queue if x.prose_file} == {"a": 1, "b": 2}


def test_old_project_file_still_opens():
    """Projekte aus Version 0.1 kennen weder Geburtsdaten noch gemerkte Entscheidungen."""
    from pseudo_app import project as m
    store = ProjectStore.create("Alt", "geheim123")
    store.project = resolve(store.project, "Max Müller").project
    original = m.asdict
    def old(p):
        d = original(p)
        d.pop("decisions")
        d.pop("files")
        for key in ("addresses", "address_mode", "next_address", "ignored_addresses", "detail_modes", "details", "companies", "rules", "company_mode", "ignored_companies", "ignored_details"):
            d.pop(key)
        for x in d["persons"].values():
            x.pop("births")
        return d
    m.asdict = old
    try:
        store.save()
    finally:
        m.asdict = original
    assert ProjectStore.open(store.path, "geheim123").project.persons[1].births == []
