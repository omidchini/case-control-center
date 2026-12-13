"""Switch the screen's logging or the PC's pictures to the screen on or off, without touching the card.

  log on|off        the detailed logs: on the screen its memory and kernel log, on the PC a line of readings and
                    the dial program's report once a minute and the picture log; sets "screen": {"log": ...} in
                    settings.json; the running screen link (tools\\screen_link.py) sends it to the screen within a few
                    seconds, the screen answers with a STATE line in logs\\screen.log and keeps the choice on its card
  pictures on|off   the pictures tools\\live_display.py sends to the screen, the fallback under the screen's own dials:
                    sets "screen": {"pictures": ...}; the live display follows within a few seconds

Usage: python screen_switch.py log|pictures on|off
"""
import json
import os
import sys

import settings

NAMES = ("log", "pictures")


def switch(name, on):
    current = json.loads(settings.SETTINGS.read_text(encoding="utf-8")) if settings.SETTINGS.exists() else {}
    current.setdefault("screen", {})[name] = on
    new = settings.SETTINGS.with_suffix(".json.new")
    new.write_text(json.dumps(current, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    os.replace(new, settings.SETTINGS)


if __name__ == "__main__":
    if len(sys.argv) != 3 or sys.argv[1] not in NAMES or sys.argv[2] not in ("on", "off"):
        sys.exit(__doc__)
    switch(sys.argv[1], sys.argv[2] == "on")
    print(f"screen {sys.argv[1]} {sys.argv[2]}: followed within a few seconds")
