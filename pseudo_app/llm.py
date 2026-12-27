"""Großes Sprachmodell für knifflige Entscheidungen – läuft vollständig auf diesem Computer.

Modell: Qwen3.5 9B (Apache-2.0), ausgeführt vom mitgelieferten Programm llama-server (llama.cpp, MIT). Das Programm nimmt nur
Verbindungen von diesem Computer an (127.0.0.1), verlangt einen zufälligen Schlüssel, speichert nichts und wird nach
jedem Durchlauf beendet. Fehlt das Modell oder der Arbeitsspeicher, arbeitet die App ohne es weiter und fragt öfter nach.
"""
from __future__ import annotations

import atexit
import ctypes
import http.client
import json
import os
import secrets
import socket
import subprocess
import sys
import threading
import time
from pathlib import Path

from .project import data_dir

MODEL = "qwen3.5-9b-00001-of-00003.gguf"         # die übrigen Teile findet llama.cpp selbst
NEED_TOTAL, NEED_FREE = 15 * 2 ** 30, 5 * 2 ** 30
START_LIMIT, ASK_LIMIT = 240, 240               # Sekunden
BUDGET = 900                                    # so lange darf das Modell je Durchlauf höchstens rechnen


def _model() -> Path:
    """Unter Windows neben der App; beim Entwickeln (Mac) im lokalen Programmordner."""
    folder = Path(sys.executable).parent if getattr(sys, "frozen", False) else data_dir()
    return Path(os.environ.get("PSEUDO_LLM") or folder / "sprachmodell") / MODEL


def _server() -> Path:
    if sys.platform == "win32":
        return Path(os.environ.get("PSEUDO_LLAMA") or Path(__file__).parent / "daten" / "llama") / "llama-server.exe"
    return Path(os.environ.get("PSEUDO_LLAMA") or data_dir() / "llama") / "llama-server"


def memory() -> tuple[int, int]:
    """(Arbeitsspeicher, davon frei) in Bytes."""
    if sys.platform == "win32":
        class Status(ctypes.Structure):
            _fields_ = [("length", ctypes.c_ulong), ("load", ctypes.c_ulong)] + [
                (n, ctypes.c_ulonglong) for n in ("total", "free", "a", "b", "c", "d", "e")]
        status = Status()
        status.length = ctypes.sizeof(status)
        ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status))
        return status.total, status.free
    total = os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES")
    return total, total


def installed() -> bool:
    parts = _model().name.split("-of-")
    count = int(parts[1][:5])
    return _server().exists() and all((_model().parent / MODEL.replace("00001-of", f"{n:05d}-of")).exists() for n in range(1, count + 1))


def state() -> str:
    if not installed():
        return "Großes Sprachmodell nicht installiert"
    return "Großes Sprachmodell bereit" if memory()[0] >= NEED_TOTAL else "Großes Sprachmodell aus: zu wenig Arbeitsspeicher"


def _tie_to_us(process: subprocess.Popen):
    """Windows beendet das Hilfsprogramm mit, falls die App abstürzt."""
    k = ctypes.windll.kernel32
    k.CreateJobObjectW.restype = ctypes.c_void_p

    class Limits(ctypes.Structure):
        _fields_ = [("times", ctypes.c_int64 * 2), ("flags", ctypes.c_uint32), ("sizes", ctypes.c_size_t * 2), ("active", ctypes.c_uint32),
                    ("affinity", ctypes.c_size_t), ("priority", ctypes.c_uint32), ("scheduling", ctypes.c_uint32),
                    ("io", ctypes.c_uint64 * 6), ("memory", ctypes.c_size_t * 4)]
    limits = Limits(flags=0x2000)                       # KILL_ON_JOB_CLOSE
    job = ctypes.c_void_p(k.CreateJobObjectW(None, None))
    k.SetInformationJobObject(job, 9, ctypes.byref(limits), ctypes.sizeof(limits))
    k.AssignProcessToJobObject(job, ctypes.c_void_p(int(process._handle)))
    return job


class Assistant:
    def __init__(self) -> None:
        self.process: subprocess.Popen | None = None
        self.port, self.key, self.job = 0, "", None
        self.broken = False
        self.used, self.limit = 0.0, BUDGET             # Sekunden in diesem Durchlauf
        self.lock = threading.Lock()

    def available(self) -> bool:
        if self.broken or self.used > self.limit or not installed():
            return False
        if self.process:
            return True
        total, free = memory()
        return total >= NEED_TOTAL and free >= NEED_FREE

    def _start(self) -> None:
        with socket.socket() as s:                      # freie Nummer suchen
            s.bind(("127.0.0.1", 0))
            self.port = s.getsockname()[1]
        self.key = secrets.token_hex(24)
        threads = max(2, min(8, (os.cpu_count() or 4) // 2))
        environment = {k: v for k, v in os.environ.items() if not k.startswith(("LLAMA_", "HF_"))} | {"LLAMA_API_KEY": self.key}
        command = [str(_server()), "-m", str(_model()), "--host", "127.0.0.1", "--port", str(self.port), "-c", "8192", "-np", "1",
                   "-t", str(threads), "--offline", "--no-ui", "--no-slots", "--log-disable", "-cram", "0", "--reasoning-budget", "0"]
        flags = 0x08000000 | 0x00004000 if sys.platform == "win32" else 0       # ohne Fenster, mit niedriger Priorität
        self.process = subprocess.Popen(command, cwd=_server().parent, env=environment, stdin=subprocess.DEVNULL,
                                        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, creationflags=flags)
        if sys.platform == "win32":
            self.job = _tie_to_us(self.process)
        end = time.monotonic() + START_LIMIT
        while time.monotonic() < end and self.process.poll() is None:
            try:
                if self._call("GET", "/health", None, 5)[0] == 200:
                    return
            except OSError:
                pass
            time.sleep(0.3)
        raise OSError("Das Sprachmodell ist nicht gestartet")

    def _call(self, method: str, path: str, body, limit: float) -> tuple[int, bytes]:
        connection = http.client.HTTPConnection("127.0.0.1", self.port, timeout=limit)
        try:
            connection.request(method, path, json.dumps(body) if body else None,
                               {"Content-Type": "application/json", "Authorization": f"Bearer {self.key}"})
            answer = connection.getresponse()
            return answer.status, answer.read()
        finally:
            connection.close()

    def ask(self, system: str, user: str, schema: dict, tokens: int = 400) -> dict | None:
        """Antwort in genau der verlangten Form; None, wenn das Modell nicht helfen kann."""
        with self.lock:
            if not self.available():
                return None
            begin = time.monotonic()
            try:
                if self.process is None:
                    self._start()
                    begin = time.monotonic()
                status, data = self._call("POST", "/v1/chat/completions", {
                    "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
                    "temperature": 0, "seed": 1, "max_tokens": tokens, "chat_template_kwargs": {"enable_thinking": False},
                    "response_format": {"type": "json_schema", "json_schema": {"name": "antwort", "strict": True, "schema": schema}}}, ASK_LIMIT)
                if status != 200:
                    return None                         # z. B. Eingabe zu lang: nur diese Frage entfällt
                return json.loads(json.loads(data)["choices"][0]["message"]["content"])
            except (OSError, http.client.HTTPException):
                self.stop()
                self.broken = True                      # in diesem Durchlauf nicht noch einmal versuchen
                return None
            except (ValueError, KeyError, IndexError):
                return None
            finally:
                self.used += time.monotonic() - begin

    def stop(self) -> None:
        """Arbeitsspeicher freigeben; eine laufende Frage bricht dabei ab."""
        process, self.process = self.process, None
        if process and process.poll() is None:
            process.kill()
            process.wait(10)

    def fresh(self) -> None:
        """Neuer Durchlauf: Zeitvorrat auffüllen, nach einem Fehler wieder versuchen."""
        self.used, self.limit, self.broken = 0.0, BUDGET, False

    def ready(self) -> bool:
        """Ist das Modell auf diesem Computer grundsätzlich nutzbar?"""
        return bool(self.process) or installed() and not self.broken and memory()[0] >= NEED_TOTAL

    def extend(self) -> None:
        """Eigene Angaben verlangen, dass der ganze Text gelesen wird: dafür gibt es noch einmal so viel Zeit."""
        self.limit = self.used + BUDGET


assistant = Assistant()
atexit.register(assistant.stop)
