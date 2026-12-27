"""Bearbeitungsprofile: benannte Vorlagen für die Optionen eines Projekts.

Ein Profil enthält nur Einstellungen, nie Namen oder andere Angaben aus Dokumenten. Es liegt
deshalb unverschlüsselt im Programmordner und darf weitergegeben werden.
"""
from __future__ import annotations

import copy
import json
import os
import uuid
from dataclasses import asdict, dataclass, field, replace
from pathlib import Path

from . import address, companies, custom, details
from .project import STYLE_CODE, STYLE_FAKE, Project, data_dir

SUFFIX = ".pseudoprofil"
_FORMAT = "pseudonymisierer-profil"


class ProfileError(Exception):
    """Fehler mit verständlicher Meldung."""


@dataclass
class Settings:
    """Alles, was unter „Optionen“ eingestellt wird."""
    style: str = STYLE_CODE
    address_mode: str = address.KEEP
    birth: str = details.KEEP
    phone: str = details.KEEP
    insurance: str = details.KEEP
    account: str = details.KEEP
    strip_metadata: bool = False
    companies: str = companies.AUTO
    custom: list[custom.Field] = field(default_factory=list)        # eigene Angaben

    @classmethod
    def of(cls, project: Project) -> "Settings":
        return cls(project.style, project.address_mode, *(project.detail_modes.get(k, details.KEEP) for k in details.KINDS),
                   project.strip_metadata, project.company_mode, copy.deepcopy(project.custom))

    def apply(self, project: Project) -> None:
        project.style, project.address_mode = self.style, self.address_mode
        project.detail_modes = {k: getattr(self, k) for k in details.KINDS}
        project.strip_metadata, project.company_mode = self.strip_metadata, self.companies
        old = {f.kind: f for f in project.custom}
        project.custom = copy.deepcopy(self.custom)
        for f in project.custom:                            # Gelerntes gehört zum Projekt und bleibt beim Wechsel des Profils erhalten
            if f.kind in old and not (f.learned or f.wrong):
                f.learned, f.wrong = list(old[f.kind].learned), list(old[f.kind].wrong)

    def shared(self) -> "Settings":
        """Zum Speichern als Profil: ohne Werte aus Dokumenten."""
        return replace(self, custom=custom.shared(self.custom))

    @classmethod
    def checked(cls, data: object) -> "Settings":
        """Aus einer Datei: nur bekannte Werte annehmen."""
        modes = {details.KEEP, details.CODE, details.BLACK}
        allowed = {"style": {STYLE_CODE, STYLE_FAKE}, "address_mode": modes, "birth": modes | {details.YEAR},
                   "phone": modes, "insurance": modes, "account": modes, "strip_metadata": {True, False},
                   "companies": {companies.AUTO, companies.AS_PERSON, companies.GROUPS, companies.KEEP, companies.BLACK}}
        if not isinstance(data, dict):
            raise ProfileError("Die Datei enthält keine gültigen Einstellungen.")
        data = dict(data)
        try:
            own = custom.checked(data.pop("custom", []))
        except ValueError:
            raise ProfileError("Die eigenen Angaben im Profil sind ungültig.") from None
        for key, value in data.items():
            if key not in allowed or not isinstance(value, (str, bool)) or value not in allowed[key]:
                raise ProfileError("Das Profil enthält unbekannte Einstellungen. Vielleicht stammt es aus einer neueren Version.")
        return cls(**data, custom=own)

    def summary(self) -> str:
        """Kurze Beschreibung für Listen und Hinweise."""
        verb = {details.CODE: "pseudonymisieren", details.BLACK: "schwärzen", details.YEAR: "nur Jahr"}
        parts = ["Namen als Nummern" if self.style == STYLE_CODE else "Namen als Ersatznamen"]
        for title, mode in [("Adressen", self.address_mode)] + [(details.TITLES[k], getattr(self, k)) for k in details.KINDS]:
            if mode in verb:
                parts.append(f"{title} {verb[mode]}")
        parts += [f"{f.name} {verb[f.mode]}" for f in self.custom]
        if self.companies != companies.AUTO:
            parts.append({companies.AS_PERSON: "Firmen wie Personen", companies.GROUPS: "Firmen in Gruppen", companies.KEEP: "Firmen bleiben",
                          companies.BLACK: "Firmen schwärzen"}[self.companies])
        if self.strip_metadata:
            parts.append("Metadaten entfernen")
        return ", ".join(parts)


@dataclass
class Profile:
    id: str
    name: str
    settings: Settings


# Fertige Vorlagen. Beim Auswählen entsteht daraus ein eigenes Profil, das sich ändern lässt.
_ALL = dict(address_mode=address.CODE, birth=details.CODE, phone=details.CODE, insurance=details.CODE, account=details.CODE, strip_metadata=True)
TEMPLATES = [
    ("Immobilien", Settings(**_ALL, custom=[custom.Field("Grundbuchblatt", "1187"), custom.Field("Flurstück", "118/3"), custom.Field("Steuernummer", "111/2222/3333"),
                                            custom.Field("E-Mail-Adresse")])),
    ("Arztpraxis", Settings(**_ALL, custom=[custom.Field("Patientennummer"), custom.Field("Fallnummer"), custom.Field("E-Mail-Adresse")])),
    ("Finanzen", Settings(**_ALL, custom=[custom.Field("Steuernummer", "111/2222/3333"), custom.Field("Steuer-ID"), custom.Field("Kundennummer"),
                                          custom.Field("Vertragsnummer"), custom.Field("E-Mail-Adresse")]))]


def from_template(name: str) -> Profile:
    """Vorlage als Profil. Gibt es schon ein Profil dieses Namens, gilt dieses: Es kann angepasst sein."""
    return by_name(name) or save(name, next(s for n, s in TEMPLATES if n == name))


def _path() -> Path:
    return data_dir() / "profile.json"


def _read(data: object) -> Profile:
    if not isinstance(data, dict) or not isinstance(data.get("name"), str) or not isinstance(data.get("id"), str) \
            or not data["name"].strip():
        raise ProfileError("Das ist keine gültige Profildatei.")
    return Profile(data["id"][:64], data["name"].strip()[:60], Settings.checked(data.get("settings")))


def load() -> list[Profile]:
    path = _path()
    if not path.exists():
        return []
    try:
        found = [_read(p) for p in json.loads(path.read_text("utf-8"))]
    except (ValueError, TypeError, ProfileError):
        os.replace(path, path.with_suffix(".defekt"))       # aufheben statt überschreiben
        return []
    return sorted(found, key=lambda p: p.name.casefold())


def _plain(profile: Profile) -> dict:
    data = asdict(replace(profile, settings=profile.settings.shared()))
    for f in data["settings"]["custom"]:
        del f["learned"], f["wrong"]
    return data


def _store(profiles: list[Profile]) -> None:
    tmp = _path().with_suffix(".tmp")
    tmp.write_text(json.dumps([_plain(p) for p in profiles], ensure_ascii=False, indent=1), "utf-8")
    os.replace(tmp, _path())


def get(profile_id: str) -> Profile | None:
    return next((p for p in load() if p.id == profile_id), None)


def by_name(name: str) -> Profile | None:
    return next((p for p in load() if p.name.casefold() == name.strip().casefold()), None)


def free_name(name: str) -> str:
    result, n = name, 2
    while by_name(result):
        result, n = f"{name} ({n})", n + 1
    return result


def save(name: str, settings: Settings, profile_id: str = "") -> Profile:
    """Neu anlegen oder, mit `profile_id`, ein bestehendes Profil ändern."""
    name = name.strip()
    if not name:
        raise ProfileError("Bitte einen Namen eingeben.")
    other = by_name(name)
    if other and other.id != profile_id:
        raise ProfileError("Ein Profil mit diesem Namen gibt es schon.")
    profile = Profile(profile_id or uuid.uuid4().hex, name, settings.shared())
    _store([p for p in load() if p.id != profile.id] + [profile])
    return profile


def delete(profile_id: str) -> None:
    _store([p for p in load() if p.id != profile_id])


def export(profile: Profile, path: Path) -> None:
    path.write_text(json.dumps({"format": _FORMAT, "version": 1, **_plain(profile)}, ensure_ascii=False, indent=1), "utf-8")


def read_file(path: Path) -> Profile:
    try:
        if path.stat().st_size > 100_000:
            raise ProfileError("Das ist keine gültige Profildatei.")
        data = json.loads(path.read_text("utf-8"))
    except (OSError, ValueError) as e:
        raise ProfileError("Die Datei konnte nicht gelesen werden.") from e
    if not isinstance(data, dict) or data.get("format") != _FORMAT:
        raise ProfileError("Das ist keine Profildatei des Pseudonymisierers.")
    return _read(data)


def state(project: Project) -> tuple[Profile | None, bool]:
    """Angewendetes Profil und ob das Projekt inzwischen davon abweicht."""
    profile = get(project.profile) if project.profile else None
    return profile, profile is not None and profile.settings != Settings.of(project).shared()
