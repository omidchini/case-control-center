"""A small client for OpenRGB's SDK server, the local connection OpenRGB offers other programs (protocol version 3)."""
import select
import socket
import struct
from dataclasses import dataclass, replace

PORT = 6742
PROTOCOL = 3
REQUEST_COUNT, REQUEST_DEVICE, REQUEST_PROTOCOL, SET_CLIENT_NAME, DEVICE_LIST_CHANGED = 0, 1, 40, 50, 100
RESIZE_ZONE, UPDATE_LEDS, DIRECT_MODE, UPDATE_MODE = 1000, 1050, 1100, 1101
HEADER = struct.Struct("<4sIII")
MODE_NUMBERS = struct.Struct("<12I")
HAS_SPEED, HAS_MODE_COLOURS = 0x1, 0x40
NO_LED = 0xFFFFFFFF


@dataclass
class Zone:
    name: str
    count: int
    resizable: bool
    matrix: list | None


@dataclass
class Mode:
    """One of a device's effects, in the order OpenRGB sends and takes its numbers."""
    index: int
    name: str
    value: int
    flags: int
    speed_min: int
    speed_max: int
    brightness_min: int
    brightness_max: int
    colours_min: int
    colours_max: int
    speed: int
    brightness: int
    direction: int
    colour_mode: int
    colours: list


@dataclass
class Device:
    index: int
    name: str
    zones: list
    modes: list


class Reader:
    def __init__(self, data):
        self.data, self.at = data, 0

    def take(self, fmt):
        values = struct.unpack_from("<" + fmt, self.data, self.at)
        self.at += struct.calcsize("<" + fmt)
        return values if len(values) > 1 else values[0]

    def many(self, count):
        values = struct.unpack_from(f"<{count}I", self.data, self.at)
        self.at += 4 * count
        return values

    def skip(self, size):
        self.at += size

    def text(self):
        length = self.take("H")
        self.skip(length)
        return self.data[self.at - length:self.at].rstrip(b"\0").decode("utf-8", "replace")


def device(index, data):
    r = Reader(data)
    r.take("Ii")
    name = r.text()
    for _ in range(5):
        r.text()
    modes = []
    count = r.take("H")
    r.take("i")
    for number in range(count):
        mode_name = r.text()
        numbers = r.take("12I")
        modes.append(Mode(number, mode_name, *numbers, [r.take("4B")[:3] for _ in range(r.take("H"))]))
    zones = []
    for _ in range(r.take("H")):
        zone_name = r.text()
        r.take("i")
        low, high, count = r.take("III")
        matrix = None
        if r.take("H"):
            height, width = r.take("II")
            cells = r.many(height * width)
            matrix = [cells[row * width:(row + 1) * width] for row in range(height)]
        zones.append(Zone(zone_name, count, low != high, matrix))
    return Device(index, name, zones, modes)


def effect(device, name, speed=None, colours=()):
    """The device's built-in effect of that name, at that speed and in those colours (repeated or cut to as many as
    the effect takes), refused unless inside the limits OpenRGB gives for it."""
    found = {mode.name: mode for mode in device.modes}
    if name not in found:
        raise ValueError(f"{device.name} has no effect {name!r}; it has {', '.join(found)}")
    mode = found[name]
    if speed is not None:
        slowest, fastest = sorted((mode.speed_min, mode.speed_max))
        if not mode.flags & HAS_SPEED or type(speed) is not int or not slowest <= speed <= fastest:
            raise ValueError(f"{name} takes speeds {mode.speed_min} to {mode.speed_max}, not {speed}")
        mode = replace(mode, speed=speed)
    if mode.flags & HAS_MODE_COLOURS:
        if not colours or not all(len(colour) == 3 and all(type(value) is int and 0 <= value <= 0xFF
                                                            for value in colour) for colour in colours):
            raise ValueError(f"{name} needs {mode.colours_min} to {mode.colours_max} colours of red, green and blue "
                             f"from 0 to 255, not {colours}")
        count = min(max(len(colours), mode.colours_min), mode.colours_max)
        mode = replace(mode, colours=[tuple(colours[number % len(colours)]) for number in range(count)])
    return mode


def packed(colours):
    return bytes(value for colour in colours for value in (*colour, 0))


class OpenRGB:
    def __init__(self, client_name):
        self.sock = socket.create_connection(("127.0.0.1", PORT), timeout=5)
        self.changed = False
        self._send(0, SET_CLIENT_NAME, client_name.encode() + b"\0")
        self._send(0, REQUEST_PROTOCOL, struct.pack("<I", PROTOCOL))
        self._reply(REQUEST_PROTOCOL)

    def devices(self):
        self._send(0, REQUEST_COUNT)
        count = struct.unpack("<I", self._reply(REQUEST_COUNT))[0]
        return [device(index, self.description(index)) for index in range(count)]

    def description(self, device_index):
        """OpenRGB's own bytes describing one device, exactly as it sends them."""
        self._send(device_index, REQUEST_DEVICE, struct.pack("<I", PROTOCOL))
        return self._reply(REQUEST_DEVICE)

    def resize(self, device_index, zone_index, size):
        self._send(device_index, RESIZE_ZONE, struct.pack("<ii", zone_index, size))

    def direct(self, device_index):
        self._send(device_index, DIRECT_MODE)

    def show(self, device_index, colours):
        body = struct.pack("<H", len(colours)) + packed(colours)
        self._send(device_index, UPDATE_LEDS, struct.pack("<I", len(body) + 4) + body)

    def set_mode(self, device_index, mode):
        """Switches the device to one of its effects, sent back in the layout OpenRGB described it in."""
        name = mode.name.encode() + b"\0"
        numbers = MODE_NUMBERS.pack(mode.value, mode.flags, mode.speed_min, mode.speed_max, mode.brightness_min,
                                    mode.brightness_max, mode.colours_min, mode.colours_max, mode.speed,
                                    mode.brightness, mode.direction, mode.colour_mode)
        body = (struct.pack("<iH", mode.index, len(name)) + name + numbers + struct.pack("<H", len(mode.colours))
                + packed(mode.colours))
        self._send(device_index, UPDATE_MODE, struct.pack("<I", len(body) + 4) + body)

    def list_changed(self):
        """True once OpenRGB has said its device list changed, for example when it finishes finding devices."""
        while select.select([self.sock], [], [], 0)[0]:
            self._read()
        return self.changed

    def close(self):
        self.sock.close()

    def _send(self, device_index, kind, data=b""):
        self.sock.sendall(HEADER.pack(b"ORGB", device_index, kind, len(data)) + data)

    def _read(self):
        magic, device_index, kind, size = HEADER.unpack(self._receive(HEADER.size))
        if magic != b"ORGB":
            raise ConnectionError("OpenRGB sent something that is not an SDK message")
        data = self._receive(size)
        self.changed |= kind == DEVICE_LIST_CHANGED
        return kind, data

    def _reply(self, wanted):
        while True:
            kind, data = self._read()
            if kind == wanted:
                return data

    def _receive(self, size):
        data = b""
        while len(data) < size:
            chunk = self.sock.recv(size - len(data))
            if not chunk:
                raise ConnectionError("OpenRGB closed the connection")
            data += chunk
        return data
