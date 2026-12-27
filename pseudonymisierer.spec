# Bauplan für PyInstaller:  pyinstaller pseudonymisierer.spec
from pathlib import Path

from PyInstaller.utils.hooks import collect_all, collect_data_files, copy_metadata

datas, binaries, hidden = [], [], []
for package in ("spacy", "thinc", "de_core_news_lg"):
    d, b, h = collect_all(package, filter_submodules=lambda name: ".tests" not in name,
                          exclude_datas=["**/tests/**"])
    datas, binaries, hidden = datas + d, binaries + b, hidden + h
for package in ("spacy_legacy", "spacy_loggers", "srsly", "cymem", "preshed", "murmurhash", "blis", "confection"):
    datas += copy_metadata(package)
hidden += ["spacy_legacy", "spacy_loggers", "srsly.msgpack.util", "cymem.cymem", "preshed.maps", "murmurhash.mrmr", "blis.py"]
datas += collect_data_files("gender_guesser")
datas += [("pseudo_app/daten/modell", "pseudo_app/daten/modell"), ("pseudo_app/daten/firmen.txt", "pseudo_app/daten"),
          ("pseudo_app/daten/anleitung.md", "pseudo_app/daten")]
datas += [("pseudo_app/daten/Latin.traineddata", "pseudo_app/daten"), ("pseudo_app/daten/medizin.txt", "pseudo_app/daten"),
          ("pseudo_app/daten/schriften", "pseudo_app/daten/schriften"), ("pseudo_app/daten/symbole", "pseudo_app/daten/symbole")]
if Path("pseudo_app/daten/llama/llama-server.exe").exists():        # nur unter Windows, siehe hole_sprachdaten.py
    datas += [("pseudo_app/daten/llama", "pseudo_app/daten/llama")]

a = Analysis(["pseudo_app/__main__.py"], pathex=["."], datas=datas, binaries=binaries, hiddenimports=hidden,
             excludes=["tkinter", "PySide6.QtNetwork", "PySide6.QtQml", "PySide6.QtQuick", "pytest", "xlwt",
                       "torch", "PIL", "docx", "huggingface_hub", "hf_xet", "httpx", "networkx", "cupy", "matplotlib", "IPython"])
pyz = PYZ(a.pure)
exe = EXE(pyz, a.scripts, exclude_binaries=True, name="Pseudonymisierer", console=False, upx=False, icon="logo.ico")
coll = COLLECT(exe, a.binaries, a.datas, name="Pseudonymisierer", upx=False)
