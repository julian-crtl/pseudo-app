"""Lädt einmalig die Sprachdaten für die Texterkennung (nur beim Entwickeln und Bauen nötig).

Die fertige App enthält die Datei bereits und lädt selbst nie etwas aus dem Internet.
"""
import hashlib
import time
import urllib.request
from pathlib import Path

URL = "https://github.com/tesseract-ocr/tessdata_fast/raw/main/script/Latin.traineddata"
SHA256 = "6dbdaf8ecc6c40f025c2648bf3b3f3fbffe073e1fd2df2047fde2e2b2f020d53"
ZIEL = Path(__file__).parent / "pseudo_app" / "daten" / "Latin.traineddata"


def pruefsumme(daten: bytes) -> str:
    return hashlib.sha256(daten).hexdigest()


def lade() -> bytes:
    """Mehrere Versuche: der Server ist gelegentlich kurz überlastet."""
    for pause in (5, 15, 30, 60, None):
        try:
            with urllib.request.urlopen(URL, timeout=120) as antwort:
                return antwort.read()
        except OSError as fehler:
            if pause is None:
                raise
            print(f"Download fehlgeschlagen ({fehler}), neuer Versuch in {pause} s")
            time.sleep(pause)
    raise AssertionError


if __name__ == "__main__":
    if ZIEL.exists() and pruefsumme(ZIEL.read_bytes()) == SHA256:
        print("Sprachdaten sind schon da.")
    else:
        daten = lade()
        if pruefsumme(daten) != SHA256:
            raise SystemExit("Prüfsumme stimmt nicht – Datei wird nicht verwendet.")
        ZIEL.parent.mkdir(exist_ok=True)
        ZIEL.write_bytes(daten)
        print("Sprachdaten geladen:", ZIEL)
