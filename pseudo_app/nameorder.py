"""Steht in einer Spalte "Max Müller" oder "Müller Max"?

Ein einzelner Name verrät das oft nicht ("Walter Martin"), die ganze Spalte aber schon.
"""
from __future__ import annotations

import re

from .lexicon import first_name_gender
from .names import _PARTICLES, fold, strip_titles, words

FIRST_LAST, LAST_FIRST = "first_last", "last_first"
# Spaltentitel, die den Nachnamen vorn ankündigen
_LAST_FIRST_HEADERS = {"namevorname", "nameundvorname", "nachnamevorname", "nachnameundvorname", "nachundvorname"}


def _parts(raw: str) -> list[str]:
    text, _ = strip_titles(re.sub(r"\(.*?\)|\bgeb(?:orene?r?|\.)\s.*$", " ", raw).strip())
    return text.split()


def _first(word: str) -> bool:
    return first_name_gender(word.strip(".,")) is not None


def vote(raw: str) -> str | None:
    """Hinweis eines einzelnen Namens auf die Reihenfolge, None = unklar."""
    parts = _parts(raw)
    if "," in raw or len(parts) < 2 or any(c.isdigit() for c in raw):
        return None
    a, b = parts[0], parts[-1]
    if len(a) > 2 and len(b) > 2 and a.isupper() != b.isupper():        # "MÜLLER Max"
        return LAST_FIRST if a.isupper() else FIRST_LAST
    if fold(a) in _PARTICLES and _first(b):
        return LAST_FIRST                                               # "von der Heide Karl"
    if len(a.strip(".")) == 1 or len(b.strip(".")) == 1:
        return FIRST_LAST if len(a.strip(".")) == 1 else LAST_FIRST     # "M. Müller", "Müller M."
    if _first(a) != _first(b):
        return FIRST_LAST if _first(a) else LAST_FIRST
    return None


def column_order(values: list[str], header: str) -> str | None:
    """Reihenfolge einer Spalte; None = gemischt, dann entscheidet jeder Name für sich."""
    votes = [v for v in map(vote, dict.fromkeys(values)) if v]
    last_first = votes.count(LAST_FIRST)
    if not votes:
        return LAST_FIRST if header in _LAST_FIRST_HEADERS else FIRST_LAST
    share = last_first / len(votes)
    if share >= (0.4 if header in _LAST_FIRST_HEADERS else 0.7):
        return LAST_FIRST
    return FIRST_LAST if share <= 0.3 else None


def with_comma(raw: str) -> str:
    """"Müller Anna Maria" -> "Müller, Anna Maria"."""
    parts = _parts(raw)
    if "," in raw or len(parts) < 2 or len(words(raw)) < 2:
        return raw
    cut = 1
    if fold(parts[0]) in _PARTICLES:
        while cut < len(parts) - 1 and fold(parts[cut]) in _PARTICLES:
            cut += 1
        cut = min(cut + 1, len(parts) - 1)
    else:       # "García López José": Vornamen stehen hinten
        cut = next((k for k in range(1, len(parts)) if all(_first(p) or len(p.strip(".")) == 1 for p in parts[k:])), 1)
    return f"{' '.join(parts[:cut])}, {' '.join(parts[cut:])}"
