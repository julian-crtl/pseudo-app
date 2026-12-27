"""Gemeinsame Darstellung von Fließtext aus Word und PDF."""
from __future__ import annotations

from dataclasses import dataclass, field

Span = tuple[int, int, str]                 # (start, ende, neuer Text)


PURPOSE = "purpose"             # Block.kind: Verwendungszweck oder anderer Text einer Bankdatei


@dataclass
class Block:
    """Ein Absatz, eine Tabellenzelle oder ein gelöschter Text im Änderungsverlauf."""
    part: str                   # Dateiteil (Word) oder Seite (PDF)
    index: int
    text: str
    kind: str | None = None     # full/first/last: steht laut Tabellenkopf ein Name darin, oder PURPOSE
    raw: str | None = None      # zusammengesetzter Name bei getrennten Spalten
    boxes: list = field(default_factory=list, repr=False)   # PDF: Rechteck je Zeichen oder None
    ocr: bool = False           # aus einem Bild gelesen
    cells: list = field(default_factory=list, repr=False)   # Tabellenzellen darin: (Anfang, Ende, Text links daneben, Spaltentitel, Spalten in der Zeile)
