"""Room temperatures and open alerts from Home Assistant, read in the background with the screen's own token.

The token is a long-lived token of a Home Assistant user without admin rights, kept in the file settings.json's
"home": "token_file" names (default ~/.case-control-center/ha-token), never in the repository. Running this file asks for it
without showing it, saves it there and asks Home Assistant once whether it takes it:
  .venv\\Scripts\\python.exe tools\\home.py
settings.json's "home" also gives the address and the rooms in the order shown:
{"url": "http://homeassistant.local:8123", "rooms": {"LIVING": "sensor....", ...}}.
An open alert is any binary_sensor.alert_<key> that is "on" (any other state counts as off), built in Home Assistant
for both the phone and this screen: its name; its device_class, "safety" shown first, anything else as "house"; and
sensor.alert_<key>_detail's state as its detail, "none" when there is none.
"""
import getpass
import json
import logging
import threading
import time
import urllib.request
from pathlib import Path

import settings

TOKEN_FILE = Path((settings.section("home") or {}).get("token_file", "~/.case-control-center/ha-token")).expanduser()
ALERT_PREFIX, DETAIL = "binary_sensor.alert_", "sensor.alert_{}_detail"
REFRESH_SECONDS, RETRY_SECONDS, STALE_SECONDS, TIMEOUT_SECONDS = 30, 60, 300, 10


def degrees(state):
    try:
        return float(state)
    except (TypeError, ValueError):
        return None


def summary(states, rooms):
    """{"rooms": [[name, degrees or None], ...], "alerts": [[name, detail, severity], ...]} from /api/states."""
    by_id = {state["entity_id"]: state for state in states}

    def detail(entity):
        shown = by_id.get(DETAIL.format(entity.removeprefix(ALERT_PREFIX)), {}).get("state", "none")
        return "" if shown in ("none", "unknown", "unavailable") else shown

    alerts = [[state["attributes"].get("friendly_name", state["entity_id"]), detail(state["entity_id"]),
               "safety" if state["attributes"].get("device_class") == "safety" else "house"]
              for state in states if state["entity_id"].startswith(ALERT_PREFIX) and state["state"] == "on"]
    return {"rooms": [[name, degrees(by_id.get(entity, {}).get("state"))] for name, entity in rooms.items()],
            "alerts": sorted(alerts, key=lambda alert: (alert[2] != "safety", alert[0]))}


class Home:
    def __init__(self):
        self.settings = settings.section("home")
        self._latest = None
        self._fetched_at = 0.0
        self._failure = None
        if self.settings:
            threading.Thread(target=self._refresh, daemon=True).start()

    def current(self):
        """The summary, or None when not set up or older than five minutes."""
        return self._latest if time.monotonic() - self._fetched_at < STALE_SECONDS else None

    def _refresh(self):
        while True:
            try:
                self._latest = summary(self._states(), self.settings["rooms"])
                self._fetched_at = time.monotonic()
                self._failure = None
                time.sleep(REFRESH_SECONDS)
            except (OSError, ValueError, KeyError) as error:
                if str(error) != self._failure:
                    logging.warning("Home Assistant not read, trying again every %d s: %s", RETRY_SECONDS, error)
                    self._failure = str(error)
                time.sleep(RETRY_SECONDS)

    def _states(self):
        return asked(self.settings["url"], TOKEN_FILE.read_text(encoding="ascii").strip(), "/api/states")


def asked(url, token, path):
    request = urllib.request.Request(url.rstrip("/") + path, headers={"Authorization": f"Bearer {token}"})
    with urllib.request.urlopen(request, timeout=TIMEOUT_SECONDS) as response:
        return json.load(response)


def save_token():
    token = getpass.getpass("Paste the Home Assistant token (it stays hidden), then Enter: ").strip()
    if not token:
        raise SystemExit("Nothing pasted, nothing saved.")
    TOKEN_FILE.parent.mkdir(parents=True, exist_ok=True)
    TOKEN_FILE.write_text(token, encoding="ascii")
    print(f"Saved to {TOKEN_FILE} ({len(token)} characters).")
    try:
        print("Home Assistant takes it:", asked(settings.section("home")["url"], token, "/api/")["message"])
    except (OSError, ValueError, KeyError, TypeError) as error:
        raise SystemExit(f"Home Assistant did not take it: {error}")


if __name__ == "__main__":
    save_token()
