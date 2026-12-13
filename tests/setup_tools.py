"""Puts the tools folder on the import path and points the tools at settings.example.json, so the tests check the
example's PC whatever settings.json holds. Imported by every test before any tool."""
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TOOLS = ROOT / "tools"
os.environ["CASE_CONTROL_CENTER_SETTINGS"] = str(ROOT / "settings.example.json")
sys.path.insert(0, str(TOOLS))
