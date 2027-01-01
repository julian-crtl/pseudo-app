"""Pseudonymisierung von Dateien, vollständig offline."""
import os

# onnxruntime meldet sonst ab Werk Nutzungsdaten an Microsoft. Muss gesetzt sein, bevor es geladen wird.
os.environ["ORT_DISABLE_TELEMETRY"] = "1"

__version__ = "0.25.2"
