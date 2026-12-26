"""Bearbeitungsprofile speichern, anwenden, weitergeben."""
import json

import pytest

from pseudo_app import address, details, profiles
from pseudo_app.profiles import ProfileError, Settings
from pseudo_app.project import Project, data_dir

LETTER = Settings("fake", address.CODE, details.YEAR, details.CODE, details.BLACK, details.CODE, True)


def test_nothing_is_shipped():
    assert profiles.load() == []


def test_apply_and_state():
    project = Project("p")
    p = profiles.save("Arztbrief", LETTER)
    p.settings.apply(project)
    project.profile = p.id
    assert Settings.of(project) == LETTER and profiles.state(project) == (p, False)
    project.strip_metadata = False
    assert profiles.state(project)[1]                       # angepasst
    LETTER.apply(project)
    profiles.save("Arztbrief", Settings(), p.id)            # Profil geändert: Projekt behält seine Einstellungen
    assert Settings.of(project) == LETTER and profiles.state(project)[1]
    profiles.save("Brief", LETTER, p.id)                    # Umbenennen löst die Verbindung nicht
    assert profiles.state(project)[0].name == "Brief" and not profiles.state(project)[1]
    profiles.delete(p.id)
    assert profiles.state(project) == (None, False) and Settings.of(project) == LETTER


def test_names_are_unique():
    p = profiles.save("Arztbrief", LETTER)
    for name in ("arztbrief", "  "):
        with pytest.raises(ProfileError):
            profiles.save(name, LETTER)
    assert profiles.save("Arztbrief", Settings(), p.id).id == p.id and len(profiles.load()) == 1
    assert profiles.free_name("Arztbrief") == "Arztbrief (2)"


def test_export_import(tmp_path):
    p = profiles.save("Arztbrief", LETTER)
    profiles.export(p, tmp_path / "a.pseudoprofil")
    assert profiles.read_file(tmp_path / "a.pseudoprofil") == p


@pytest.mark.parametrize("content", [
    "kein json", "[]", "{}", '{"format": "pseudonymisierer-profil", "id": "x", "name": ""}',
    json.dumps({"format": "pseudonymisierer-profil", "id": "x", "name": "A", "settings": {"phone": "senden"}}),
    json.dumps({"format": "pseudonymisierer-profil", "id": "x", "name": "A", "settings": {"unbekannt": True}}),
    json.dumps({"format": "pseudonymisierer-profil", "id": "x", "name": "A", "settings": {"phone": ["code"]}})])
def test_bad_files(tmp_path, content):
    (tmp_path / "a.pseudoprofil").write_text(content, encoding="utf-8")
    with pytest.raises(ProfileError):
        profiles.read_file(tmp_path / "a.pseudoprofil")


def test_damaged_store_is_kept_aside():
    (data_dir() / "profile.json").write_text("kaputt", encoding="utf-8")
    assert profiles.load() == [] and (data_dir() / "profile.defekt").exists()
    profiles.save("Neu", Settings())
    assert [p.name for p in profiles.load()] == ["Neu"]


def test_summary():
    assert Settings().summary() == "Namen als Nummern"
    assert LETTER.summary() == ("Namen als Ersatznamen, Adressen pseudonymisieren, Geburtsdaten nur Jahr, "
                                "Telefonnummern pseudonymisieren, Versichertennummern schwärzen, "
                                "Bankverbindungen pseudonymisieren, Metadaten entfernen")
