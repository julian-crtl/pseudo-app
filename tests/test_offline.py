"""Nichts verlässt den Computer: auch mitgelieferte Bibliotheken dürfen nichts melden."""
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

from conftest import TESTDATEN

ROOT = Path(__file__).parent.parent


def test_library_reports_are_off():
    """onnxruntime sendet ab Werk Nutzungsdaten an Microsoft. Die Sperre muss stehen, bevor es geladen wird."""
    code = ("import sys, os, pseudo_app.ui\n"
            "assert 'onnxruntime' not in sys.modules\n"
            "assert os.environ['ORT_DISABLE_TELEMETRY'] == '1'\n"
            "import onnxruntime\n"
            "calls, real = [], onnxruntime.disable_telemetry_events\n"
            "onnxruntime.disable_telemetry_events = lambda: calls.append(1) or real()\n"
            "from pseudo_app import ner\n"
            "ner.model()\n"
            "assert calls\n")
    done = subprocess.run([sys.executable, "-c", code], cwd=ROOT, capture_output=True, text=True, timeout=90)
    assert done.returncode == 0, done.stderr


def test_lock_cannot_be_switched_off_from_outside():
    code = "import os; os.environ['ORT_DISABLE_TELEMETRY'] = '0'; import pseudo_app; assert os.environ['ORT_DISABLE_TELEMETRY'] == '1'"
    assert subprocess.run([sys.executable, "-c", code], cwd=ROOT, timeout=60).returncode == 0


def test_only_one_place_loads_the_library():
    users = [p.name for p in (ROOT / "pseudo_app").rglob("*.py") if "import onnxruntime" in p.read_text("utf-8")]
    assert users == ["ner.py"]


def test_only_one_place_starts_other_programs():
    """Der Internet-Test beim Bauen verfolgt gestartete Programme mit. Neue sollen trotzdem auffallen."""
    users = [p.name for p in (ROOT / "pseudo_app").rglob("*.py") if re.search(r"\bsubprocess\b|os\.(system|popen|startfile|spawn|exec)", p.read_text("utf-8"))]
    assert users == ["llm.py"]


def test_nothing_is_released_without_the_network_test():
    """Reihenfolge im Ablauf: aufzeichnen, App benutzen, auswerten, erst dann veröffentlichen."""
    flow = (ROOT / ".github" / "workflows" / "windows.yml").read_text("utf-8")
    steps = ["werkzeug_netz.ps1 -Start", "--selbsttest-modell", "--selbsttest-ablauf", "werkzeug_netz.ps1 -Gegenprobe", "werkzeug_netz.ps1 -Auswerten", "gh release create"]
    places = [flow.index(s) for s in steps]
    assert places == sorted(places) and all(flow.count(s) == 1 for s in steps)
    assert "continue-on-error" not in flow


def test_whole_run_without_audience(tmp_path):
    """Derselbe Durchlauf wie beim Bauen, nur ohne Aufzeichnung und mit wenigen Dateien."""
    source = tmp_path / "quelle"
    source.mkdir()
    for name in ("01_kunden_einfach.xlsx", "05_brief.docx", "07_rechnung.pdf"):
        shutil.copy(TESTDATEN / name, source)
    env = {**os.environ, "QT_QPA_PLATFORM": "offscreen", "PYTHONPATH": str(ROOT), "PSEUDO_DATA_DIR": str(tmp_path / "daten")}
    done = subprocess.run([sys.executable, "-m", "pseudo_app", "--selbsttest-ablauf", str(source), "1"], cwd=tmp_path, env=env, timeout=110)
    report = (tmp_path / "selbsttest-ablauf.txt").read_text("utf-8")
    assert done.returncode == 0, report
    assert "4 Dateien pseudonymisiert" in report and "wiederhergestellt" in report


def test_failed_run_stops_the_build(tmp_path):
    source = tmp_path / "quelle"
    source.mkdir()
    (source / "kaputt.xlsx").write_bytes(b"das ist keine Tabelle")
    env = {**os.environ, "QT_QPA_PLATFORM": "offscreen", "PYTHONPATH": str(ROOT), "PSEUDO_DATA_DIR": str(tmp_path / "daten")}
    done = subprocess.run([sys.executable, "-m", "pseudo_app", "--selbsttest-ablauf", str(source), "0"], cwd=tmp_path, env=env, timeout=110)
    assert done.returncode == 10 and "kaputt.xlsx" in (tmp_path / "selbsttest-ablauf.txt").read_text("utf-8")
