"""Alte .doc-Dateien über das installierte Microsoft Word in .docx umwandeln (nur Windows)."""
from __future__ import annotations

import sys
import tempfile
from pathlib import Path


class WordMissing(Exception):
    pass


def doc_to_docx(path: Path) -> bytes:
    if sys.platform != "win32":
        raise WordMissing
    import pythoncom
    import win32com.client

    pythoncom.CoInitialize()
    word = None
    try:
        try:
            word = win32com.client.DispatchEx("Word.Application")   # eigene, unsichtbare Instanz
        except pythoncom.com_error as e:
            raise WordMissing from e
        word.Visible = False
        word.DisplayAlerts = 0
        word.AutomationSecurity = 3             # Makros beim Öffnen nicht ausführen
        with tempfile.TemporaryDirectory(prefix="pseudo_") as folder:
            target = Path(folder) / "umgewandelt.docx"
            # Falsches Passwort vorgeben: geschützte Dateien melden dann einen Fehler statt zu fragen
            document = word.Documents.Open(str(path.resolve()), ConfirmConversions=False, ReadOnly=True,
                                           AddToRecentFiles=False, PasswordDocument="-", Visible=False)
            try:
                document.SaveAs2(str(target), FileFormat=16, AddToRecentFiles=False)
            finally:
                document.Close(SaveChanges=0)
            return target.read_bytes()
    finally:
        if word is not None:
            word.Quit(SaveChanges=0)
        pythoncom.CoUninitialize()
