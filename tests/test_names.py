from collections import Counter

import pytest

from pseudo_app.names import PhraseIndex, parse_name, similarity_reason, split_people
from pseudo_app.project import Project, ProjectStore, WrongPassword
from pseudo_app.resolver import Resolver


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
    ("Anna Müller-Schmidt", "Anna Müller"),
])
def test_unclear_asks(a, b):
    assert parse_name(a).key != parse_name(b).key
    assert similarity_reason(parse_name(a), parse_name(b))


@pytest.mark.parametrize("a,b", [
    ("Maria Müller", "Max Müller"), ("Anna Schmidt", "Anna Wagner"), ("P. Müller", "Max Müller")])
def test_clearly_different(a, b):
    assert similarity_reason(parse_name(a), parse_name(b)) is None


def test_initial_after_title_is_kept():
    assert parse_name("Dr. H. Müller").key == "h mueller"
    assert parse_name("Dr. C. Müller").key == "c mueller"


def test_split_people():
    names = lambda t: [x for ok, x in split_people(t) if ok]
    assert names("Anna Schmidt und Peter Wagner") == ["Anna Schmidt", "Peter Wagner"]
    assert names("Max und Anna Müller") == ["Max Müller", "Anna Müller"]
    assert names("Müller, Max; Schmidt, Anna") == ["Müller, Max", "Schmidt, Anna"]
    assert "".join(x for _, x in split_people("A B / C D")) == "A B / C D"


def test_phrase_index():
    index = PhraseIndex()
    index.add_name(parse_name("Max Müller"), 1)
    r = lambda t: index.replace(t, lambda pid: "X Y")
    assert r("Akte Max Müllers, MÜLLER, MAX") == "Akte X Ys, X Y"
    assert r("max.mueller@example.com") == "X_Y@example.com"
    assert r("Akte_Max_Müller_2024") == "Akte_X_Y_2024"
    assert r("Maximilian Müller, Max. Müllerstraße".replace(",", ";")) == "Maximilian Müller; Max. Müllerstraße"


def resolve(project, *names, answers=()):
    r, answers = Resolver(project, Counter(names), {}), list(answers)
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
