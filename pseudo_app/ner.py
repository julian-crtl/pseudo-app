"""Zweites Sprachmodell: findet Personen und Firmen auch in Stichworten und Buchungstexten – offline.

Modell: nobody-pii-de (Apache-2.0, https://huggingface.co/naeyn/nobody-pii-de), eine GLiNER-Variante, verkleinert
durch werkzeug_modell.py. Hier steht nur die Ausführung mit onnxruntime, ohne die großen Entwicklerbibliotheken.
"""
from __future__ import annotations

import os
import re
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

import numpy as np

FOLDER = Path(__file__).parent / "daten" / "modell"
LABELS = ("person", "organization")
_WORDS = re.compile(r"\w+(?:[-_]\w+)*|\S")
MAX_WIDTH = 12                          # längster Fund in Wörtern (steht im Modell fest)
WINDOW, OVERLAP = 160, 30               # lange Absätze in überlappenden Stücken
BATCH_WORDS = 300                       # größere Portionen brauchen nur mehr Arbeitsspeicher


@dataclass(frozen=True)
class Entity:
    start: int
    end: int
    person: float                       # Wahrscheinlichkeiten 0–1
    company: float

    @property
    def is_person(self) -> bool:
        return self.person >= self.company

    @property
    def score(self) -> float:
        return max(self.person, self.company)


class Model:
    def __init__(self, folder: Path = FOLDER, file: str = "modell.onnx"):
        import onnxruntime as ort
        ort.disable_telemetry_events()          # zusätzlich zur Sperre in __init__.py
        from tokenizers import Tokenizer
        options = ort.SessionOptions()
        options.intra_op_num_threads = max(1, min(8, (os.cpu_count() or 2) // 2))
        options.enable_mem_pattern = False
        options.log_severity_level = 3
        self.session = ort.InferenceSession(str(folder / file), options, providers=["CPUExecutionProvider"])
        self.tokenizer = Tokenizer.from_file(str(folder / "tokenizer.json"))
        self.tokenizer.no_padding()
        self.tokenizer.no_truncation()
        self.prompt = [part for label in LABELS for part in ("<<ENT>>", label)] + ["<<SEP>>"]

    def scores(self, texts: list[list[str]]) -> np.ndarray:
        """Wahrscheinlichkeit je Text, Anfangswort, Länge und Art."""
        encoded = self.tokenizer.encode_batch([self.prompt + words for words in texts], is_pretokenized=True)
        length, words = max(len(e.ids) for e in encoded), max(len(t) for t in texts)
        ids, attention, mask = (np.zeros((len(texts), length), np.int64) for _ in range(3))
        skip = len(self.prompt)
        for row, enc in enumerate(encoded):
            ids[row, :len(enc.ids)], attention[row, :len(enc.ids)] = enc.ids, 1
            last = None
            for col, word in enumerate(enc.word_ids):
                if word is not None and word != last and word >= skip:
                    mask[row, col] = word - skip + 1        # nur der erste Teil jedes Wortes zählt
                last = word
        starts = np.repeat(np.arange(words), MAX_WIDTH)
        spans = np.stack([starts, starts + np.tile(np.arange(MAX_WIDTH), words)], -1)
        lengths = np.array([[len(t)] for t in texts], np.int64)
        valid = spans[None, :, 1] < lengths
        out = self.session.run(["logits"], {
            "input_ids": ids, "attention_mask": attention, "words_mask": mask, "text_lengths": lengths,
            "span_idx": spans[None] * valid[..., None], "span_mask": valid})[0]
        return 1 / (1 + np.exp(-out.astype(np.float64))) * valid.reshape(len(texts), words, MAX_WIDTH, 1)


@lru_cache(maxsize=1)
def model() -> Model:
    return Model()


_seen: dict[tuple[str, float], list[Entity]] = {}


def cached(texts: list[str], threshold: float) -> list[list[Entity]]:
    """Wie find(), rechnet gleiche Texte aber nur einmal (auch nach "Zurück")."""
    new = [t for t in dict.fromkeys(texts) if (t, threshold) not in _seen]
    if len(_seen) + len(new) > 200_000:
        _seen.clear()
        new = list(dict.fromkeys(texts))
    _seen.update(((t, threshold), found) for t, found in zip(new, find(new, threshold) if new else ()))
    return [_seen[t, threshold] for t in texts]


def available() -> bool:
    return all((FOLDER / name).exists() for name in ("modell.onnx", "modell.bin", "tokenizer.json"))


def find(texts: list[str], threshold: float = 0.3, using: Model | None = None) -> list[list[Entity]]:
    """Überschneidungsfreie Funde je Text; bei Überschneidung gewinnt der wahrscheinlichste."""
    using = using or model()
    jobs = []                           # (Text, Wortpositionen)
    for n, text in enumerate(texts):
        words = [m.span() for m in _WORDS.finditer(text)]
        for begin in range(0, max(1, len(words) - OVERLAP), WINDOW - OVERLAP):
            if piece := words[begin:begin + WINDOW]:
                jobs.append((n, piece))
    jobs.sort(key=lambda j: len(j[1]))
    raw: list[dict] = [{} for _ in texts]
    at = 0
    while at < len(jobs):
        size = 1                        # ähnlich lange Stücke gemeinsam rechnen
        while at + size < len(jobs) and (size + 1) * (len(jobs[at + size][1]) + 8) <= BATCH_WORDS:
            size += 1
        batch, at = jobs[at:at + size], at + size
        result = using.scores([[texts[n][a:b] for a, b in piece] for n, piece in batch])
        for row, (n, piece) in enumerate(batch):
            for first, width in zip(*np.nonzero(result[row].max(-1) >= threshold)):
                span = piece[first][0], piece[first + width][1]
                person, company = map(float, result[row, first, width])
                old = raw[n].get(span)
                if old is None or max(person, company) > old.score:
                    raw[n][span] = Entity(*span, person, company)
    out = []
    for found in raw:
        chosen: list[Entity] = []
        for e in sorted(found.values(), key=lambda e: -e.score):
            if all(e.end <= c.start or c.end <= e.start for c in chosen):
                chosen.append(e)
        out.append(sorted(chosen, key=lambda e: e.start))
    return out
