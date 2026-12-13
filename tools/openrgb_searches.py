"""Switches off every OpenRGB device search except those settings.json's "lights": "openrgb_searches" lists, so
OpenRGB stops probing the memory bus for RAM and boards that aren't in this PC (OpenRGB issue 4934; AGENTS.md, RAM
safety).

Usage, from an admin PowerShell (the display starts OpenRGB as admin) with OpenRGB closed:
  .venv\\Scripts\\python.exe tools\\openrgb_searches.py "$env:APPDATA\\OpenRGB\\OpenRGB.json"
A new OpenRGB version may add searches that start switched on: run it again after an update.
"""
import json
import sys
from pathlib import Path

import settings

KEEP = set((settings.section("lights") or {}).get("openrgb_searches", []))
if not KEEP:
    sys.exit('settings.json lists no OpenRGB searches to keep ("lights": "openrgb_searches"), nothing changed')

path = Path(sys.argv[1])
settings = json.loads(path.read_text(encoding="utf-8"))
detectors = settings["Detectors"]["detectors"]
missing = KEEP - detectors.keys()
if missing:
    sys.exit(f"not in OpenRGB's list, nothing changed: {sorted(missing)}")
for name in detectors:
    detectors[name] = name in KEEP
path.write_text(json.dumps(settings, indent=4, ensure_ascii=False), encoding="utf-8")
print(f"{len(KEEP)} of {len(detectors)} searches left on: {', '.join(sorted(KEEP))}")
