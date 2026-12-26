"""Lädt einmalig die Sprachdaten für Texterkennung und Namenssuche (nur beim Entwickeln und Bauen nötig).

Die fertige App enthält die Dateien bereits und lädt selbst nie etwas aus dem Internet.
"""
import hashlib
import io
import os
import shutil
import sys
import time
import urllib.request
import zipfile
from pathlib import Path

DATEN = Path(__file__).parent / "pseudo_app" / "daten"
# Verkleinertes Sprachmodell, erzeugt mit werkzeug_modell.py; Lizenz: pseudo_app/daten/modell/LIZENZ.txt
MODELL = "https://github.com/julian-crtl/pseudo-app/releases/download/modell-1/"
DATEIEN = {
    "Latin.traineddata": ("https://github.com/tesseract-ocr/tessdata_fast/raw/main/script/Latin.traineddata",
                          "6dbdaf8ecc6c40f025c2648bf3b3f3fbffe073e1fd2df2047fde2e2b2f020d53"),
    "modell/modell.onnx": (MODELL + "modell.onnx", "6cc3d6c2e3f0c093b6487851924773094e498dbbe08ab5a339e51dc2de76d743"),
    "modell/modell.bin": (MODELL + "modell.bin", "c5bfb81271e4d677e2c9b51ada351c0adf4cc7feca0dcae8a7b5e1dabf52b02a"),
    "modell/tokenizer.json": (MODELL + "tokenizer.json", "c5b8041501fcdee792b9b112dd592861f04391a24633a73fd9f05aaaf6e8eff1"),
}


# Führt das große Sprachmodell aus (llama.cpp, MIT-Lizenz). Das Modell selbst lädt der Installer, siehe installer.iss.
LLAMA = ("https://github.com/ggml-org/llama.cpp/releases/download/b13368/llama-b13368-bin-win-cpu-x64.zip",
         "6ddc1b22f4d41c191097cb1474e6ccc64d76f006c2b178cb04c61e64cddc103f")
LLAMA_TEILE = ("llama-server.exe", "llama-server-impl.dll", "llama-common.dll", "llama.dll", "mtmd.dll", "ggml.dll", "ggml-base.dll", "libomp.dll")
LAUFZEIT = ("msvcp140.dll", "vcruntime140.dll", "vcruntime140_1.dll")       # fehlen auf manchen Windows-PCs


def pruefsumme(daten: bytes) -> str:
    return hashlib.sha256(daten).hexdigest()


def lade(url: str) -> bytes:
    """Mehrere Versuche: der Server ist gelegentlich kurz überlastet."""
    for pause in (5, 15, 30, 60, None):
        try:
            with urllib.request.urlopen(url, timeout=120) as antwort:
                return antwort.read()
        except OSError as fehler:
            if pause is None:
                raise
            print(f"Download fehlgeschlagen ({fehler}), neuer Versuch in {pause} s")
            time.sleep(pause)
    raise AssertionError


if __name__ == "__main__":
    for name, (url, summe) in DATEIEN.items():
        ziel = DATEN / name
        if ziel.exists() and pruefsumme(ziel.read_bytes()) == summe:
            print("Schon da:", name)
            continue
        daten = lade(url)
        if pruefsumme(daten) != summe:
            raise SystemExit(f"Prüfsumme stimmt nicht – {name} wird nicht verwendet.")
        ziel.parent.mkdir(parents=True, exist_ok=True)
        ziel.write_bytes(daten)
        print("Geladen:", name)
    if sys.platform == "win32":
        daten = lade(LLAMA[0])
        if pruefsumme(daten) != LLAMA[1]:
            raise SystemExit("Prüfsumme stimmt nicht – llama.cpp wird nicht verwendet.")
        ziel = DATEN / "llama"
        ziel.mkdir(exist_ok=True)
        with zipfile.ZipFile(io.BytesIO(daten)) as archiv:
            for name in archiv.namelist():
                datei = Path(name).name
                if datei in LLAMA_TEILE or datei.startswith(("ggml-cpu-", "LICENSE")):
                    (ziel / datei).write_bytes(archiv.read(name))
        fehlt = [n for n in LLAMA_TEILE if not (ziel / n).exists()]
        if fehlt:
            raise SystemExit(f"In llama.cpp fehlt: {fehlt}")
        for name in LAUFZEIT:
            shutil.copy(Path(os.environ["SystemRoot"]) / "System32" / name, ziel / name)
        print("Geladen: llama.cpp")
