"""The case fans, set every second from the hottest of the parts in settings.json's "fans": "curves", only when
"steer" there is true: the BIOS can follow only one sensor, and it never sees the GPU.

On boards with a Nuvoton NCT6687D fan chip (such as the MSI B650 GAMING PLUS WIFI) the sensor library steers a case
fan by overwriting its whole BIOS curve in the fan chip with one value, and can't bring the curve back: only a restart
does. Hence steering is off unless settings.json turns it on. Once on, the fans keep the last value set, and
watchdog.py restarts this program within seconds after a crash. A missing temperature counts as SAFE_DUTY, so a failing
sensor never leaves the fans slow.
"""
import logging
import time

import settings
from sensors import CASE_FANS_BACK_TO_FRONT

CONFIG = settings.section("fans") or {}
CURVES = {key: tuple(ends) for key, ends in CONFIG.get("curves", {}).items()}
LOWEST, SAFE_DUTY = 40, 70
RISE_PER_SECOND, FALL_PER_SECOND = 5, 1


def steers(config, case_fans):
    """Only when settings.json asks for it, gives curves and names the case fans."""
    return bool(config.get("steer") and config.get("curves") and case_fans)


STEER = steers(CONFIG, CASE_FANS_BACK_TO_FRONT)


def wanted(values):
    """The duty the hottest part asks for: LOWEST up to the start of its curve, full speed from its end."""
    return max(SAFE_DUTY if values.get(key) is None
               else LOWEST + (100 - LOWEST) * min(max((values[key] - start) / (full - start), 0), 1)
               for key, (start, full) in CURVES.items())


class CaseFans:
    def __init__(self, sensors):
        self.controls = [sensor.Control for fan in CASE_FANS_BACK_TO_FRONT.values()
                         for sensor in sensors.sensors[f"{fan} duty"] if sensor.Control is not None]
        if len(self.controls) < len(CASE_FANS_BACK_TO_FRONT):
            logging.warning("only %s of the %s case fans can be steered", len(self.controls), len(CASE_FANS_BACK_TO_FRONT))
        self.duty, self.set_at = None, time.monotonic()

    def steer(self, values):
        """Rises quickly and falls slowly, so a short burst of load doesn't make the fans pump up and down."""
        now = time.monotonic()
        target = wanted(values)
        if self.duty is not None:
            seconds = now - self.set_at
            target = min(max(target, self.duty - FALL_PER_SECOND * seconds), self.duty + RISE_PER_SECOND * seconds)
        self._set(target)
        self.set_at = now

    def park(self):
        """When the program ends on its own: a safe speed for whatever comes until it runs again."""
        self._set(SAFE_DUTY)

    def _set(self, duty):
        self.duty = duty
        for control in self.controls:
            control.SetSoftware(round(duty))
