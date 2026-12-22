"""Lädt einmalig die Sprachdaten für die Texterkennung (nur beim Entwickeln und Bauen nötig).

Die fertige App enthält die Datei bereits und lädt selbst nie etwas aus dem Internet.
"""
import hashlib
import urllib.request
from pathlib import Path

URL = "https://github.com/tesseract-ocr/tessdata_fast/raw/main/script/Latin.traineddata"
SHA256 = "6dbdaf8ecc6c40f025c2648bf3b3f3fbffe073e1fd2df2047fde2e2b2f020d53"
ZIEL = Path(__file__).parent / "pseudo_app" / "daten" / "Latin.traineddata"


def pruefsumme(daten: bytes) -> str:
    return hashlib.sha256(daten).hexdigest()


if __name__ == "__main__":
    if ZIEL.exists() and pruefsumme(ZIEL.read_bytes()) == SHA256:
        print("Sprachdaten sind schon da.")
    else:
        with urllib.request.urlopen(URL, timeout=120) as antwort:
            daten = antwort.read()
        if pruefsumme(daten) != SHA256:
            raise SystemExit("Prüfsumme stimmt nicht – Datei wird nicht verwendet.")
        ZIEL.parent.mkdir(exist_ok=True)
        ZIEL.write_bytes(daten)
        print("Sprachdaten geladen:", ZIEL)
