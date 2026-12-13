"""Plays the values that logs\\live-display.log recorded back into logs\\screen-values-demo.json, one minute's line a
second, so the screen's own dials can be tried without the sensors or the fans. Readings the log does
not keep (memory, drives, GPU fan) stay unknown and show as "-". The screen link prefers this file while it is fresh,
so the live display keeps running untouched and takes over again a few seconds after the replay ends.

The file holds what the dials show apart from the chart, which tools\\screen_link.py keeps itself:
{"values": {...}, "home": ..., "weather": ...}.

--demo instead writes a recorded minute picked at random each second, idle and busy ones mixed, so every dial jumps;
readings the log lacks get made-up values there.

Usage: python screen_replay.py [--demo]
"""
import itertools
import random
import re
import sys
import time
from pathlib import Path

import screen_link
import sensors
from home import Home
from weather import Weather

LOGS = Path(__file__).resolve().parent.parent / "logs"
RECORDED = LOGS / "live-display.log"
NUMBER = r"(-|[\d,.]+)"
FIELDS = {
    "cpu_load": rf"CPU load {NUMBER}",
    "cpu_busiest_core": rf"busiest core {NUMBER}",
    "cpu_clock": rf"CPU load [^;]*?clock {NUMBER}",
    "cpu_power": rf"CPU load [^;]*?power {NUMBER}",
    "cpu_temp": rf"CPU load [^;]*?power [^,]*, {NUMBER} °C",
    "cpu_fan": rf"CPU load [^;]*?fan {NUMBER}",
    "cpu_fan_duty": rf"CPU load [^;]*?fan [^;]*? at {NUMBER}",
    "gpu_load": rf"GPU load {NUMBER}",
    "gpu_clock": rf"GPU load [^;]*?clock {NUMBER}",
    "gpu_power": rf"GPU load [^;]*?power {NUMBER}",
    "gpu_temp": rf"GPU load [^;]*?power [^,]*, {NUMBER} °C",
    "gpu_hotspot": rf"hot spot {NUMBER}",
    "pump": rf"pump {NUMBER}",
    "system_temp": rf"system {NUMBER}",
    "vrm_temp": rf"VRM {NUMBER}",
    "pcie_temp": rf"PCIe x1 {NUMBER}",
    **{f"{fan} rpm": rf"case fans [^;]*?{place.lower()} {NUMBER}" for place, fan in sensors.CASE_FANS_BACK_TO_FRONT.items()},
    **{f"{fan} duty": rf"case fans [^;]*?{place.lower()} [^,;]*? at {NUMBER}"
       for place, fan in sensors.CASE_FANS_BACK_TO_FRONT.items()},
}


def parse(line):
    """The values in one "last 60 s:" line, every other reading None; None for any other line."""
    if "INFO last 60 s:" not in line:
        return None
    values = dict.fromkeys(sensors.WANTED)
    for key, pattern in FIELDS.items():
        found = re.search(pattern, line)
        if found and found[1] != "-":
            values[key] = float(found[1].replace(",", ""))
    return values


def recorded():
    with RECORDED.open(encoding="utf-8", errors="replace") as log:
        return [values for values in map(parse, log) if values]


def jumpy(minutes):
    """Recorded minutes in random order, with made-up values where the log has none."""
    while True:
        values = dict(random.choice(minutes))
        yield {key: random.uniform(20, 80) if value is None else value for key, value in values.items()}


def main(demo):
    minutes = recorded()
    if not minutes:
        raise SystemExit(f"no recorded values in {RECORDED}")
    print(f"{'demo' if demo else 'replay'} of {len(minutes)} recorded minutes, one a second, into "
          f"{screen_link.DEMO_VALUES.name}")
    weather, home = Weather(), Home()
    for values in jumpy(minutes) if demo else itertools.cycle(minutes):
        screen_link.write_demo_values(values, home.current(), weather.current())
        time.sleep(1)


if __name__ == "__main__":
    if sys.argv[1:] not in ([], ["--demo"]):
        sys.exit(__doc__)
    main(sys.argv[1:] == ["--demo"])
