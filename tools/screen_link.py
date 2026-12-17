"""The PC's end of the screen link: reads what the screen sends over its USB serial port into logs\\screen.log, and
switches the detailed logs on or off.

The screen's link program (screen/link/caselink.c) sends one line per event: kind, seconds since the screen's
power-on, text. Each line lands in logs\\screen.log with the PC's time in front. Detailed logs are a debug function,
switched by "screen": {"log": true or false} in settings.json (tools\\screen_switch.py log on|off edits it): on the
screen its memory every 10 s and the kernel log, which this program sends the screen at each connect and whenever
settings.json changes; here the dial program's report once a minute. Off or missing, only events, warnings and errors
are kept. It waits for the screen when it is unplugged, in picture-only mode or the PC sleeps.

Requests queued by tools\\screen_send.py in logs\\screen-outbox go out in order. Files the screen sends back (FILE
lines) are rebuilt in logs\\screen-files, checked against their sha256; their data lines stay out of the log.

tools\\live_display.py starts this program and hands it the values each second on its standard input, one JSON line,
kept in memory only. While they are fresh, the dials go to
the screen's own dial program as soon as new values come, as shapes (tools\\screen_scene.py), each in a SHOW line, and
"SHOW FRAME" after them. Values tools\\screen_replay.py plays into logs\\screen-values-demo.json take their place
while that file is fresh.

Usage: python screen_link.py
"""
import base64
import collections
import hashlib
import json
import logging
import logging.handlers
import os
import sys
import threading
import time
from datetime import datetime
from pathlib import Path

import serial
import serial.tools.list_ports

import layout
import screen_scene
import settings

VENDOR_ID, PRODUCT_ID = 0x303A, 0x2986
LOGS = Path(__file__).resolve().parent.parent / "logs"
LOG = LOGS / "screen.log"
OUTBOX = LOGS / "screen-outbox"
FILES = LOGS / "screen-files"
DEMO_VALUES = LOGS / "screen-values-demo.json"
VALUES_FRESH_SECONDS = 5
RECEIVE_BUFFER_BYTES = 1 << 20
READ_WAIT_SECONDS = 0.05
LOG_BYTES, LOG_BACKUPS = 1_000_000, 2
RECONNECT_SECONDS = 5
SETTINGS_EVERY_SECONDS = 2
SCREEN = logging.getLogger("screen")


def screen_setting(name):
    """True or False from settings.json, False when missing, None while the file cannot be read (as while someone
    saves it)."""
    try:
        return bool((settings.section("screen") or {}).get(name, False))
    except (OSError, ValueError):
        return None


def logging_wanted():
    return screen_setting("log")


def pictures_wanted():
    return screen_setting("pictures")


def readings_wanted():
    return screen_setting("readings")


def command_for(on):
    return b"LOG on\n" if on else b"LOG off\n"


def find_port():
    for port in serial.tools.list_ports.comports():
        if port.vid == VENDOR_ID and port.pid == PRODUCT_ID:
            return port.device
    return None


def settings_stamp():
    try:
        return settings.SETTINGS.stat().st_mtime_ns
    except OSError:
        return None


def values_text(values, home, weather):
    return json.dumps({"values": values, "home": home, "weather": weather})


def write_demo_values(values, home, weather, path=DEMO_VALUES):
    """Replaces the replayed values in one step; skips this second while the link happens to be reading them."""
    partial = path.with_suffix(".partial")
    partial.write_text(values_text(values, home, weather), encoding="utf-8")
    try:
        os.replace(partial, path)
    except PermissionError:
        pass


class LiveValues:
    """The latest values tools\\live_display.py handed over, one JSON line each, with when they came."""

    def __init__(self):
        self.latest = None, None

    def follow(self, stream):
        threading.Thread(target=lambda: [self.take(line) for line in stream], daemon=True).start()
        return self

    def take(self, line):
        try:
            self.latest = time.time(), json.loads(line)
        except ValueError:
            pass


class DialFeed:
    """The shapes for the screen's own dials, as soon as new values come, while they are fresh; keeps the chart's
    history. Fresh replayed values (tools\\screen_replay.py) take the place of the live ones."""

    def __init__(self, live, demo=DEMO_VALUES):
        self.live, self.demo = live, demo
        self.history = collections.deque(maxlen=layout.CHART_STEPS * layout.CHART_STEP_SECONDS)
        self.written = None

    def fresh(self):
        """When the values came and what they are: the replayed ones if written in the last few seconds, else the live
        ones if they came in that time."""
        try:
            written = self.demo.stat().st_mtime
            if time.time() - written <= VALUES_FRESH_SECONDS:
                return written, json.loads(self.demo.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            pass
        written, content = self.live.latest
        if written is not None and time.time() - written <= VALUES_FRESH_SECONDS:
            return written, content
        return None, None

    def lines(self):
        written, content = self.fresh()
        if not content or written == self.written:
            return []
        self.written = written
        values = content["values"]
        self.history.append(layout.remembered(values, time.time()))
        shapes = screen_scene.scene(values, self.history, content.get("home"), content["weather"], datetime.now())
        return [f"SHOW {shape}" for shape in shapes] + ["SHOW FRAME"]


class Link:
    """One connection: forwards every line from the screen to the log, sends the logging switch when it changes."""

    def __init__(self, port, wanted=logging_wanted, stamp=settings_stamp, feed=None):
        self.port = port
        self.feed = feed
        self.wanted = wanted
        self.stamp = stamp
        self.sent = None
        self.seen_stamp = None
        self.next_settings_check = 0.0
        self.fetching = None
        self.partial = b""

    def send_switch_if_changed(self, now):
        if now < self.next_settings_check:
            return
        self.next_settings_check = now + SETTINGS_EVERY_SECONDS
        stamp = self.stamp()
        if self.sent is not None and stamp == self.seen_stamp:
            return
        on = self.wanted()
        logging.getLogger().setLevel(logging.DEBUG if on else logging.INFO)
        if on is None:
            return
        self.seen_stamp = stamp
        if on != self.sent:
            self.port.write(command_for(on))
            self.sent = on

    def send_queued(self):
        for request in sorted(OUTBOX.glob("*.txt")) if OUTBOX.exists() else []:
            for line in request.read_text(encoding="utf-8").splitlines():
                self.port.write(line.encode() + b"\n")
            request.unlink()

    def fetched(self, text):
        """Rebuilds a file the screen sends; returns False for its data lines, which stay out of the log."""
        word, _, rest = text.partition(" ")
        if word == "begin":
            self.fetching = (rest, bytearray())
        elif word == "data":
            if not self.fetching:
                return False
            try:
                self.fetching[1].extend(base64.b64decode(rest, validate=True))
            except ValueError:
                SCREEN.warning("fetched %s arrived garbled, not kept: data line of %d characters, %r ... %r",
                               self.fetching[0], len(rest), rest[:40], rest[-40:])
                self.fetching = None
            return False
        elif word == "end" and self.fetching:
            path, content = self.fetching
            self.fetching = None
            if rest == f"{path} {hashlib.sha256(content).hexdigest()}":
                FILES.mkdir(parents=True, exist_ok=True)
                (FILES / path.strip("/").replace("/", "_")).write_bytes(content)
            else:
                SCREEN.warning("fetched %s arrived damaged (sha256 differs), not kept", path)
        return True

    def pump(self, now):
        self.send_switch_if_changed(now)
        self.send_queued()
        shapes = self.feed.lines() if self.feed else []
        if shapes:
            self.port.write("".join(line + "\n" for line in shapes).encode())
        line = self.partial + self.port.readline()
        if not line.endswith(b"\n"):
            self.partial = line
            return
        self.partial = b""
        text = line.decode("utf-8", "replace").rstrip("\r\n")
        kind, _, rest = text.partition("\t")
        if kind in ("MEM", "PROC") or "frames per second" in rest:
            SCREEN.debug(text)
        elif kind != "FILE" or self.fetched(rest.partition("\t")[2]):
            SCREEN.info(text)


def run_forever():
    feed = DialFeed(LiveValues().follow(sys.stdin.buffer) if sys.stdin else LiveValues())
    while True:
        device = find_port()
        if not device:
            time.sleep(RECONNECT_SECONDS)
            continue
        try:
            with serial.Serial(device, timeout=READ_WAIT_SECONDS, write_timeout=5) as port:
                port.set_buffer_size(rx_size=RECEIVE_BUFFER_BYTES)
                logging.info("screen link connected on %s", device)
                link = Link(port, feed=feed)
                while True:
                    link.pump(time.monotonic())
        except (serial.SerialException, OSError) as error:
            logging.warning("screen link lost: %s", error)
            time.sleep(RECONNECT_SECONDS)


def start_logging():
    LOG.parent.mkdir(exist_ok=True)
    handler = logging.handlers.RotatingFileHandler(LOG, maxBytes=LOG_BYTES, backupCount=LOG_BACKUPS, encoding="utf-8")
    handler.setFormatter(logging.Formatter("%(asctime)s %(message)s"))
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s",
                        handlers=[handler] + ([logging.StreamHandler()] if sys.stderr else []))


if __name__ == "__main__":
    start_logging()
    run_forever()
