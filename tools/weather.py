"""Current weather from Open-Meteo (free, no account) for the place in settings.json, refreshed in the background."""
import json
import threading
import time
import urllib.request

import settings

URL = ("https://api.open-meteo.com/v1/forecast?latitude={latitude}&longitude={longitude}"
       "&current=temperature_2m,weather_code,is_day&daily=temperature_2m_min,temperature_2m_max"
       "&timezone=auto&forecast_days=1")
REFRESH_SECONDS = 900
RETRY_SECONDS = 60
STALE_SECONDS = 3600
TIMEOUT_SECONDS = 10
CONDITIONS = {0: "sunny", 1: "sunny", 2: "partlycloudy", 3: "cloudy", 45: "fog", 48: "fog",
              **dict.fromkeys((51, 53, 55, 56, 57, 61, 63, 66, 80, 81), "rainy"),
              **dict.fromkeys((65, 67, 82), "pouring"), **dict.fromkeys((71, 73, 75, 77, 85, 86), "snowy"),
              95: "lightning-rainy", 96: "hail", 99: "hail"}
"""Open-Meteo's WMO weather codes as Home Assistant's weather conditions, which the dials draw as icons."""


class Weather:
    def __init__(self):
        place = settings.section("weather")
        self.place = place["place"] if place else None
        self._latest = None
        self._fetched_at = 0.0
        if place:
            threading.Thread(target=self._refresh, args=(URL.format(**place),), daemon=True).start()

    def current(self):
        """(temperature, condition, today's low, today's high), or None when not set or older than an hour."""
        return self._latest if time.monotonic() - self._fetched_at < STALE_SECONDS else None

    def _refresh(self, url):
        while True:
            try:
                with urllib.request.urlopen(url, timeout=TIMEOUT_SECONDS) as response:
                    data = json.load(response)
                current, daily = data["current"], data["daily"]
                condition = CONDITIONS.get(current["weather_code"], "exceptional")
                if condition == "sunny" and not current["is_day"]:
                    condition = "clear-night"
                self._latest = (current["temperature_2m"], condition,
                                daily["temperature_2m_min"][0], daily["temperature_2m_max"][0])
                self._fetched_at = time.monotonic()
                time.sleep(REFRESH_SECONDS)
            except (OSError, ValueError, KeyError, IndexError):
                time.sleep(RETRY_SECONDS)
