"""Room temperatures and open alerts from Home Assistant, read in the background with the screen's own token.

The token is a long-lived token of a Home Assistant user without admin rights, kept in the file settings.json's
"home": "token_file" names (default ~/.case-control-center/ha-token), never in the repository. Running this file asks for it
without showing it, saves it there and asks Home Assistant once whether it takes it:
  .venv\\Scripts\\python.exe tools\\home.py
settings.json's "home" also gives the address and the rooms in the order shown:
{"url": "http://homeassistant.local:8123", "rooms": {"LIVING": "sensor....", ...}}.
An open alert is any binary_sensor.alert_<key> that is "on" (any other state counts as off), built in Home Assistant
for both the phone and this screen: its name; its device_class, "safety" shown first, anything else as "house";
sensor.alert_<key>_detail's state as its detail, "none" when there is none; and, for a safety alert that stays on after
its cause has ended, sensor.alert_<key>_phase, "held" from then on.
"""
import getpass
import json
import logging
import threading
import time
import urllib.error
import urllib.request
from datetime import datetime
from pathlib import Path

import settings

TOKEN_FILE = Path((settings.section("home") or {}).get("token_file", "~/.case-control-center/ha-token")).expanduser()
ALERT_PREFIX, DETAIL, PHASE = "binary_sensor.alert_", "sensor.alert_{}_detail", "sensor.alert_{}_phase"
SEVERITIES = ("safety", "held", "house")
REFRESH_SECONDS, RETRY_SECONDS, STALE_SECONDS, TIMEOUT_SECONDS = 30, 60, 300, 10


def degrees(state):
    try:
        return float(state)
    except (TypeError, ValueError):
        return None


def summary(states, rooms):
    """{"rooms": [[name, degrees or None], ...], "alerts": [[name, detail, severity], ...]} from /api/states."""
    by_id = {state["entity_id"]: state for state in states}

    def companion(pattern, entity):
        return by_id.get(pattern.format(entity.removeprefix(ALERT_PREFIX)), {}).get("state", "none")

    def detail(entity):
        shown = companion(DETAIL, entity)
        return "" if shown in ("none", "unknown", "unavailable") else shown

    def severity(state):
        if state["attributes"].get("device_class") != "safety":
            return "house"
        return "held" if companion(PHASE, state["entity_id"]) == "held" else "safety"

    alerts = [[state["attributes"].get("friendly_name", state["entity_id"]), detail(state["entity_id"]),
               severity(state)]
              for state in states if state["entity_id"].startswith(ALERT_PREFIX) and state["state"] == "on"]
    return {"rooms": [[name, degrees(by_id.get(entity, {}).get("state"))] for name, entity in rooms.items()],
            "alerts": sorted(alerts, key=lambda alert: (SEVERITIES.index(alert[2]), alert[0]))}


def failure_reason(error):
    if isinstance(error, urllib.error.HTTPError):
        return f"Error {error.code}"
    if isinstance(error, FileNotFoundError):
        return "Token file missing"
    return "No answer" if isinstance(error, OSError) else "Unreadable answer"


class Home:
    def __init__(self):
        self.settings = settings.section("home")
        self._latest = None
        self._fetched_at = 0.0
        self._fetched_when = ""
        self._failure = self._reason = None
        if self.settings:
            threading.Thread(target=self._refresh, daemon=True).start()

    def current(self):
        """The summary, None when not set up. Without one from the last five minutes: the rooms without degrees and,
        once a reading has failed, an alert that says so."""
        if not self.settings:
            return None
        if self._latest and time.monotonic() - self._fetched_at < STALE_SECONDS:
            return self._latest
        return {"rooms": [[name, None] for name in self.settings["rooms"]],
                "alerts": [["Home Assistant not read", self._lost(), "house"]] if self._reason else []}

    def _lost(self):
        """Why and since when it is not read; a VPN that takes the home's addresses is the usual cause of no answer."""
        hint = ", VPN on?" if self._reason == "No answer" else ""
        return self._reason + self._fetched_when + hint

    def _refresh(self):
        while True:
            time.sleep(self.read())

    def read(self):
        """Reads Home Assistant once; returns the seconds until the next try."""
        try:
            self._latest = summary(self._states(), self.settings["rooms"])
            self._fetched_at, self._fetched_when = time.monotonic(), f" since {datetime.now():%H:%M}"
            self._failure = None
            return REFRESH_SECONDS
        except (OSError, ValueError, KeyError) as error:
            if str(error) != self._failure:
                logging.warning("Home Assistant not read, trying again every %d s: %s", RETRY_SECONDS, error)
                self._failure = str(error)
            self._reason = failure_reason(error)
            return RETRY_SECONDS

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
