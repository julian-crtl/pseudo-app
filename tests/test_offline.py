"""Nichts verlässt den Computer: auch mitgelieferte Bibliotheken dürfen nichts melden."""
import subprocess
import sys
from pathlib import Path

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
