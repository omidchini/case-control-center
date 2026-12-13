"""Settings from settings.json, which stays out of the repository: everything that differs from one PC or home to the
next. settings.example.json shows every section, with this project's own PC as the example. CASE_CONTROL_CENTER_SETTINGS
names another file instead, for example one that doesn't exist, to run the tests without settings."""
import json
import os
from pathlib import Path

SETTINGS = Path(os.environ.get("CASE_CONTROL_CENTER_SETTINGS") or Path(__file__).resolve().parent.parent / "settings.json")


def section(name):
    return json.loads(SETTINGS.read_text(encoding="utf-8")).get(name) if SETTINGS.exists() else None
