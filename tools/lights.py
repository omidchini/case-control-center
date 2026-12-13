"""The room lights showing one of the scenes in scene.py: settings.json's "lights": {"scene": "fury"} (the default,
like the Kingston Fury RAM's own light) or "ruby".

settings.json's "lights" also says where the lights sit (Room): which OpenRGB devices belong to the room, zones to
resize or to split into pieces, pieces that run right to left, and the order of the pieces through the room. The
scenes see the room as those pieces, each one or more rows of neighbouring lights from left to right or bottom to top;
a key grid (a keyboard's) gives its rows. The case lights go through OpenRGB, which this starts when it isn't
running; Govee bars are sent directly. The RAM follows "ram": nothing or "openrgb" sends it the scene through OpenRGB
like the rest, which it shows only about 4 times a second; {"effect": "Fury", "speed": 100} has OpenRGB switch it once
to one of its own effects, in the scene's colours unless "colours" says otherwise, which it then runs smoothly by
itself; "direct" writes it straight over the memory bus (ram.py: shelved, read its warning first). Everything runs in
a background thread, which also moves the scene on, so a slow or missing OpenRGB never holds up the screen.
"""
import logging
import socket
import subprocess
import threading
import time

import ram
import settings
from govee import Govee
from openrgb import NO_LED, PORT, OpenRGB, effect
from scene import BRIGHT, RUBY, SCENES

OPENRGB = r"C:\Program Files\OpenRGB\OpenRGB.exe"
RETRY_SECONDS, OPENRGB_START_SECONDS = 5, 60
DETACHED_PROCESS, CREATE_BREAKAWAY_FROM_JOB, CREATE_NO_WINDOW = 0x8, 0x1000000, 0x8000000
GOVEE_BRIGHTNESS, GOVEE_REACH = 8, 0.5
RAM_COLOURS = (BRIGHT, RUBY)


def colours(part, count, lit, base, reach=1):
    """The base colour for each light of a part (a device or the Govee bars), moved towards the colour lit on it, at
    most reach of the way. The Govee bars go only half way: at full reach their bars outshone the room while their
    base looked dim."""
    shown = []
    for light in range(count):
        glow, colour = lit.get((part, light), (0, base))
        shown.append(mixed(glow * reach, colour, base))
    return shown


def mixed(glow, colour, base):
    return tuple(round(start + (shade - start) * glow) for start, shade in zip(base, colour))


def grid_rows(part, first, grid):
    """A key grid's rows, each from left to right, without its empty places."""
    rows = [[(part, first + light) for light in row if light != NO_LED] for row in grid]
    return [row for row in rows if row]


def consecutive(pieces, first=0):
    """(name, first light, count) for pieces of the given sizes that follow each other."""
    found = []
    for name, count in pieces:
        found.append((name, first, count))
        first += count
    return found


class Room:
    """Where the lights sit, from settings.json's "lights". Without "devices" every OpenRGB device belongs to the room;
    "zone_sizes" and "zone_pieces" resize zones OpenRGB can't measure, such as the board's addressable headers."""

    def __init__(self, config):
        self.devices = config.get("devices", [])
        self.ram = config.get("ram_device")
        self.zone_sizes = config.get("zone_sizes", {})
        self.zone_pieces = config.get("zone_pieces", {})
        self.right_to_left = config.get("right_to_left", [])
        self.order = config.get("order", [])
        self.govee_pieces = config.get("govee_pieces", [])

    def belongs(self, device):
        return not self.devices or any(name in device.name for name in self.devices)

    def holds_ram(self, device):
        return bool(self.ram) and self.ram in device.name

    def size(self, zone_name):
        """The zone's number of lights when settings.json gives it, else None."""
        pieces = self.zone_pieces.get(zone_name)
        return sum(count for _, count in pieces) if pieces else self.zone_sizes.get(zone_name)

    def piece(self, name, part, lights):
        """A piece of one row of lights, from left to right or bottom to top."""
        backwards = any(placed in name for placed in self.right_to_left)
        return name, [[(part, light) for light in (reversed(lights) if backwards else lights)]]

    def govee(self):
        return [self.piece(name, "govee", range(first, first + count))
                for name, first, count in consecutive(self.govee_pieces)]

    def device_pieces(self, device):
        pieces, first = [], 0
        for zone in device.zones:
            if zone.matrix and len(zone.matrix) > 1:
                pieces.append((f"{device.name} {zone.name}", grid_rows(device.index, first, zone.matrix)))
            else:
                split = self.zone_pieces.get(zone.name, [(zone.name, zone.count)])
                pieces += [self.piece(f"{device.name} {name}", device.index, range(start, start + count))
                           for name, start, count in consecutive(split, first)]
            first += zone.count
        return pieces

    def in_order(self, pieces):
        """The pieces' lights in the room's order, by the first of its names each piece's name holds; others after."""
        def rank(named):
            return next((number for number, name in enumerate(self.order) if name in named[0]), len(self.order))
        return [lights for _, lights in sorted(pieces, key=rank)]


def chosen_scene(name):
    if name not in SCENES:
        logging.error("lights: settings.json names the scene %r, which doesn't exist; showing fury", name)
    return SCENES.get(name, SCENES["fury"])()


def openrgb_listening():
    with socket.socket() as probe:
        probe.settimeout(0.5)
        return probe.connect_ex(("127.0.0.1", PORT)) == 0


def openrgb_running():
    found = subprocess.run(["tasklist", "/FI", "IMAGENAME eq OpenRGB.exe", "/NH"], capture_output=True, text=True,
                           creationflags=CREATE_NO_WINDOW)
    return "OpenRGB.exe" in found.stdout


def start_openrgb(program):
    """Starts OpenRGB minimised to the tray with its SDK server on; outside this program's job where Windows allows,
    so restarting the display leaves it running."""
    command = [program, "--startminimized", "--server"]
    try:
        subprocess.Popen(command, creationflags=DETACHED_PROCESS | CREATE_BREAKAWAY_FROM_JOB)
    except OSError:
        subprocess.Popen(command, creationflags=DETACHED_PROCESS)


class Lights:
    def __init__(self):
        chosen = settings.section("lights") or {}
        self.room, self.openrgb_program = Room(chosen), chosen.get("openrgb", OPENRGB)
        self.scene, self.stepped = chosen_scene(chosen.get("scene", "fury")), time.monotonic()
        self.frame_ready = threading.Event()
        self.openrgb, self.devices, self.retry_at, self.openrgb_started = None, [], 0.0, -OPENRGB_START_SECONDS
        bars = chosen.get("govee_bars")
        self.govee = Govee(bars, GOVEE_BRIGHTNESS) if bars else None
        ram_choice = chosen.get("ram")
        self.ram = ram.Ram().start() if ram_choice == "direct" else None
        self.ram_effect = ram_choice if isinstance(ram_choice, dict) else None
        per_stick = ram.LIGHTS_PER_STICK
        self.govee_lights = sum(count for _, count in self.room.govee_pieces)
        self.own_pieces = (self.room.govee() if self.govee else []) + (
            [self.room.piece(f"ram stick {stick + 1}", "ram", range(stick * per_stick, (stick + 1) * per_stick))
             for stick in range(len(ram.STICKS))] if self.ram else [])
        self.pieces = self.room.in_order(self.own_pieces)
        self.failing = set()
        threading.Thread(target=self._run, daemon=True).start()

    def show(self):
        """Called at each step of the display."""
        self.frame_ready.set()

    def _run(self):
        while True:
            self.frame_ready.wait()
            self.frame_ready.clear()
            now = time.monotonic()
            lit = self.scene.lit(now - self.stepped, self.pieces)
            self.stepped = now
            base = self.scene.base
            if self.govee:
                self._attempt("the Govee bars",
                              lambda: self.govee.show(colours("govee", self.govee_lights, lit, base, GOVEE_REACH)) or True)
            if self.ram:
                self._attempt("the RAM", lambda: self.ram.show(colours("ram", ram.LIGHTS, lit, base)) or True)
            if not self._attempt("OpenRGB", lambda: self._show_openrgb(lit, base)):
                self._drop()

    def _attempt(self, name, send):
        """Logs the first failure of a run of them and the recovery, not every frame in between."""
        try:
            sent = send()
        except Exception:
            if name not in self.failing:
                logging.exception("lights: sending to %s failed", name)
                self.failing.add(name)
            return False
        if sent and name in self.failing:
            logging.info("lights: %s works again", name)
            self.failing.discard(name)
        return True

    def _show_openrgb(self, lit, base):
        if self.openrgb and self.openrgb.list_changed():
            logging.info("lights: OpenRGB's device list changed")
            self._drop()
        if not self.openrgb and time.monotonic() >= self.retry_at:
            self._connect()
        for index, count in self.devices:
            self.openrgb.show(index, colours(index, count, lit, base))
        return bool(self.devices)

    def _connect(self):
        self.retry_at = time.monotonic() + RETRY_SECONDS
        if not openrgb_listening():
            if time.monotonic() - self.openrgb_started >= OPENRGB_START_SECONDS and not openrgb_running():
                logging.info("lights: starting OpenRGB")
                start_openrgb(self.openrgb_program)
                self.openrgb_started = time.monotonic()
            return
        self.openrgb = OpenRGB("case-control-center lights")
        listed, found = self.openrgb.devices(), []
        if self.room.ram and not any(self.room.holds_ram(device) for device in listed):
            logging.warning("lights: OpenRGB did not find the RAM; OpenRGB users report this as the first sign of "
                            "damaged settings chips on the sticks, see the README's RAM safety section")
        for device in listed:
            if not device.zones or not self.room.belongs(device):
                logging.info("lights: %s is not one of the room's lights, left as it is", device.name)
                continue
            if self.ram and self.room.holds_ram(device):
                logging.info("lights: %s is written directly, not through OpenRGB", device.name)
                continue
            if self.ram_effect and self.room.holds_ram(device):
                self._set_ram_effect(device)
                continue
            for number, zone in enumerate(device.zones):
                if self.room.size(zone.name):
                    zone.count = self.room.size(zone.name)
                    self.openrgb.resize(device.index, number, zone.count)
            self.openrgb.direct(device.index)
            self.devices.append((device.index, sum(zone.count for zone in device.zones)))
            found.extend(self.room.device_pieces(device))
        self.pieces = self.room.in_order(self.own_pieces + found)
        logging.info("lights: OpenRGB connected, %s devices with %s lights", len(self.devices),
                     sum(count for _, count in self.devices))

    def _set_ram_effect(self, device):
        """Once per connection; a wrong setting leaves the RAM as it is and the other lights running."""
        try:
            mode = effect(device, self.ram_effect.get("effect"), self.ram_effect.get("speed"),
                          self.ram_effect.get("colours", RAM_COLOURS))
        except ValueError as reason:
            logging.error("lights: the RAM effect in settings.json can't be used, the RAM is left as it is: %s", reason)
            return
        self.openrgb.set_mode(device.index, mode)
        logging.info("lights: %s runs its own %s effect at speed %s in %s", device.name, mode.name, mode.speed,
                     mode.colours)

    def _drop(self):
        if self.openrgb:
            self.openrgb.close()
        self.openrgb, self.devices, self.pieces = None, [], self.room.in_order(self.own_pieces)
