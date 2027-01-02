"""Namen innerhalb einer Arbeitsmappe: Blätter, Bereiche, Tabellen und deren Spalten.

Excel öffnet eine Datei nicht mehr, wenn zwei Blätter gleich heißen, ein Name verbotene Zeichen enthält oder eine Formel
ein Blatt anders nennt als die Blattliste. Deshalb wird jeder neue Name genau einmal bestimmt und dann überall gleich eingesetzt.
"""
from __future__ import annotations

import re
from functools import lru_cache
from typing import Callable

_LITERAL = re.compile(r'("(?:[^"]|"")*")')
_SHEET_REF = re.compile(r"'((?:[^']|'')+)'!|(?<![\w.\]'!])((?:\[\d+\])?[^\W\d][\w.]*(?::[^\W\d][\w.]*)?)!")
_PART = r"(?:[^\[\]']|'.)"                  # Sonderzeichen in Spaltentiteln sind mit ' markiert
_TABLE_REF = re.compile(rf"([^\W\d][\w.\\]*)?\[((?:{_PART}|\[{_PART}*\])+)\]")
_COLUMN = re.compile(rf"\[({_PART}+)\]")
_WORD = re.compile(r"(?<![\w.\\'!\]])(?:[^\W\d]|\\)[\w.\\]*(?![\w.\\]*[!(])")
_CELL = re.compile(r"[A-Za-z]{1,3}\d{0,7}|R\d*C\d*|TRUE|FALSE|WAHR|FALSCH", re.I)
_PLACE = re.compile(r"\x00(\d+)\x00")


def _unique(name: str, taken: set[str], limit: int, add: str) -> str:
    """`name`, bei Bedarf gekürzt und nummeriert. Excel unterscheidet keine Groß- und Kleinschreibung."""
    new, n = name[:limit], 1
    while new.casefold() in taken:
        n += 1
        tail = add.format(n)
        new = name[:limit - len(tail)] + tail
    taken.add(new.casefold())
    return new


def rename_sheets(names: list[str], text_fn: Callable[[str], str]) -> dict[str, str]:
    """Alter -> neuer Blattname. Erlaubt sind 31 Zeichen ohne []:*?/\\, am Rand kein Apostroph."""
    new = {n: text_fn(n) for n in names}
    taken = {n.casefold() for n, x in new.items() if n == x}
    out = {}
    for old, name in new.items():
        if name != old:
            name = re.sub(r"[\[\]:*?/\\]", " ", name).strip("' ") or "Blatt"
            if len(name) > 31:                  # kein halbes Pseudonym stehen lassen
                name = re.sub(r"[\s,;]+\S*$", "", name[:32])[:31]
            name = _unique(name, taken, 31, " ({})")
        out[old] = name
    return out


def rename_plain(names: list[str], text_fn: Callable[[str], str]) -> dict[str, str]:
    """Namen von Bereichen und Tabellen: ein Wort, das nicht mit einer Ziffer beginnt und keine Zelle ist."""
    new = {n: text_fn(n) for n in names}
    taken = {n.casefold() for n, x in new.items() if n == x}
    out = {}
    for old, name in new.items():
        if name != old:
            name = re.sub(r"[^\w.\\]", "_", name)
            if not name or name[0].isdigit() or name[0] == "." or _CELL.fullmatch(name):
                name = "_" + name
            name = _unique(name, taken, 250, "_{}")
        out[old] = name
    return out


def rename_columns(names: list[str], new: list[str]) -> list[str]:
    """Spaltentitel einer Tabelle müssen gefüllt und verschieden sein."""
    taken = {n.casefold() for n, x in zip(names, new) if n == x}
    return [x if n == x else _unique(x.strip() or f"Spalte{i}", taken, 250, " ({})") for i, (n, x) in enumerate(zip(names, new), 1)]


def _quoted(name: str) -> str:
    return "'" + name.replace("'", "''") + "'"


class Formulas:
    """Setzt neue Namen und Texte in Formeln ein, ohne deren Aufbau zu verändern."""

    def __init__(self, text_fn: Callable[[str], str], sheets: dict[str, str], plain: dict[str, str],
                 columns: dict[str, dict[str, str]]):
        """`columns`: Tabelle -> {alter Titel: neuer Titel}."""
        self.text_fn = text_fn
        fold = lambda names: {k.casefold(): v for k, v in names.items()}
        self.sheets, self.plain = fold(sheets), fold(plain)
        self.columns = {table.casefold(): fold(names) for table, names in columns.items()}
        self._word = lru_cache(maxsize=100_000)(self._new_word)

    def sheet(self, name: str) -> str:
        """Ein Blattname; bei "[1]Blatt" (andere Datei) und "Jan:Dez" jeder Teil für sich."""
        book, name = re.fullmatch(r"(.*\])?(.*)", name, re.S).groups()
        if book:
            return self.text_fn(book) + re.sub(r"[\[\]:*?/\\]", " ", self.text_fn(name))
        return ":".join(self.sheets.get(part.casefold()) or self.text_fn(part) for part in name.split(":"))

    def _new_word(self, word: str) -> str:
        if (known := self.plain.get(word.casefold())) is not None:
            return known if known.casefold() != word.casefold() else word
        if _CELL.fullmatch(word):
            return word
        new = self.text_fn(word)
        return word if new == word else re.sub(r"[^\w.\\]", "_", new)

    def _column(self, escaped: str, table: str) -> str:
        name = re.sub(r"'(.)", r"\1", escaped)
        if escaped.startswith("#") or name.isdigit():           # [#Headers]; [1] ist die Nummer einer anderen Datei
            return escaped
        new = self.columns.get(table.casefold(), {}).get(name.casefold()) or self.text_fn(name)
        return escaped if new.casefold() == name.casefold() else re.sub(r"(['#@\[\]])", r"'\1", new)

    def _table(self, m: re.Match) -> str:
        """Tabelle1[Spalte], Tabelle1[@Spalte] oder Tabelle1[[#This Row],[Spalte]]."""
        table, inside = m[1] or "", m[2]
        if "[" in inside:
            inside = _COLUMN.sub(lambda c: f"[{self._column(c[1], table)}]", inside)
        else:
            mark = "@" if inside.startswith("@") else ""
            if name := inside[len(mark):]:
                new = self._column(name, table)
                inside = inside if new == name else f"@[{new}]" if mark else new
        return f"{self._word(table) if table else ''}[{inside}]"

    def __call__(self, formula: str) -> str:
        pieces = _LITERAL.split(formula)
        for i, piece in enumerate(pieces):
            if i % 2:
                inside = piece[1:-1].replace('""', '"')
                # INDIREKT("'Max Müller'!A1") nennt das Blatt als Text
                if (new := self.place(inside) if "!" in inside else self.text_fn(inside)) != inside:
                    pieces[i] = '"' + new.replace('"', '""') + '"'
            elif piece:
                pieces[i] = self._code(piece)
        return "".join(pieces)

    def _code(self, text: str) -> str:
        kept: list[str] = []

        def keep(new: str) -> str:              # Fertiges nicht noch einmal anfassen
            kept.append(new)
            return f"\0{len(kept) - 1}\0"

        def sheet(m: re.Match) -> str:
            old = (m[1] or m[2]).replace("''", "'") if m[1] else m[2]
            new = self.sheet(old)
            return keep(m[0] if new == old else _quoted(new) + "!")
        if "!" in text:
            text = _SHEET_REF.sub(sheet, text)
        if "[" in text:
            text = _TABLE_REF.sub(lambda m: keep(self._table(m)), text)
        text = _WORD.sub(lambda m: self._word(m[0]), text)
        return _PLACE.sub(lambda m: kept[int(m[1])], text) if kept else text

    def place(self, text: str) -> str:
        """Sprungziel eines Links: 'Blatt'!A1, sonst gewöhnlicher Text."""
        m = re.match(r"(#?)(?:'((?:[^']|'')+)'|([^'!]+))!", text)
        if not m:
            return self.plain.get(text.casefold()) or self.text_fn(text)
        old = m[2].replace("''", "'") if m[2] else m[3]
        if old.casefold() not in self.sheets and not m[2]:      # "Hallo Max Müller!"
            return self.text_fn(text)
        new = self.sheet(old)
        return (m[0] if new == old else m[1] + _quoted(new) + "!") + self.text_fn(text[m.end():])
