import os
import sys
from pathlib import Path

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).parent.parent))

TESTDATEN = Path(__file__).parent.parent / "testdaten"


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    """Eigener Projektordner, schnelle Schlüsselableitung, Netzwerk gesperrt."""
    import socket

    from pseudo_app import project
    monkeypatch.setenv("PSEUDO_DATA_DIR", str(tmp_path / "projekte"))
    monkeypatch.setitem(project._SCRYPT, "n", 2 ** 10)

    def blocked(*a, **k):
        raise AssertionError("Die App darf keine Netzwerkverbindung öffnen")
    monkeypatch.setattr(socket.socket, "connect", blocked)
    monkeypatch.setattr(socket, "getaddrinfo", blocked)
