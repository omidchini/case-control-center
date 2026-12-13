"""Proof that the RAM's built-in effect is set the way OpenRGB expects: once, inside the limits OpenRGB gives, and in
the exact layout OpenRGB itself uses. kingston_fury_openrgb.bin is OpenRGB 1.1's own description of Kingston Fury
sticks, recorded from its SDK server and kept out of git: without it these tests are skipped. Record it once, with
OpenRGB running: .venv\\Scripts\\python.exe tools\\ram_effect.py --record tests\\kingston_fury_openrgb.bin
Nothing here talks to OpenRGB or the hardware.

Run from the repository: .venv\\Scripts\\python.exe -I -m unittest discover -s tests -v
"""
import struct
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import setup_tools  # noqa: E402,F401

import lights  # noqa: E402
import openrgb  # noqa: E402
import ram_effect  # noqa: E402
from scene import BRIGHT, RUBY  # noqa: E402

RECORDING = Path(__file__).parent / "kingston_fury_openrgb.bin"
SOURCE_EFFECTS = ["Direct", "Static", "Rainbow", "Spectrum", "Rhythm", "Breath", "Dynamic", "Slide", "Slither",
                  "Teleport", "Wind", "Comet", "Rain", "Firework", "Voltage", "Flame", "Twilight", "Fury", "Prism"]
SOURCE_UPDATE_MODE = 1101


def setUpModule():
    if not RECORDING.exists():
        raise unittest.SkipTest("needs OpenRGB's description of Kingston Fury RAM, kept out of git: record it with "
                                "tools\\ram_effect.py --record tests\\kingston_fury_openrgb.bin")


def sticks():
    return openrgb.device(0, RECORDING.read_bytes())


def board():
    return openrgb.Device(5, "MSI B650 GAMING PLUS WIFI (MS-7E26)", [openrgb.Zone("JRAINBOW1", 0, True, None)], [])


class Socket:
    def __init__(self):
        self.sent = b""

    def sendall(self, data):
        self.sent += data

    def messages(self):
        found, at = [], 0
        while at < len(self.sent):
            magic, device, kind, size = openrgb.HEADER.unpack_from(self.sent, at)
            at += openrgb.HEADER.size
            found.append((magic, device, kind, self.sent[at:at + size]))
            at += size
        return found


def client():
    connection = object.__new__(openrgb.OpenRGB)
    connection.sock = Socket()
    return connection


class FakeOpenRGB:
    def __init__(self, name):
        self.calls = []

    def devices(self):
        return [sticks(), board()]

    def description(self, index):
        return RECORDING.read_bytes() if index == 0 else b""

    def resize(self, *arguments):
        self.calls.append(("resize", *arguments))

    def direct(self, index):
        self.calls.append(("direct", index))

    def set_mode(self, index, mode):
        self.calls.append(("set_mode", index, mode))


def room(ram_setting):
    chosen = {"ram_device": "Kingston Fury"} | ({} if ram_setting is None else {"ram": ram_setting})
    with mock.patch.object(lights.threading, "Thread"), \
            mock.patch.object(lights.settings, "section", lambda name: chosen), \
            mock.patch.object(lights, "OpenRGB", FakeOpenRGB), \
            mock.patch.object(lights, "openrgb_listening", lambda: True):
        lit = lights.Lights()
        lit._connect()
    return lit


class TestOpenRGBsDescription(unittest.TestCase):
    def test_all_19_effects_are_read_with_their_limits(self):
        modes = sticks().modes
        self.assertEqual([mode.name for mode in modes], SOURCE_EFFECTS)
        breath = modes[5]
        self.assertEqual((breath.index, breath.speed_min, breath.speed_max, breath.colours_min, breath.colours_max),
                         (5, 10, 1, 1, 10))
        self.assertEqual(sticks().zones[0].count + sum(zone.count for zone in sticks().zones[1:]), 48)

    def test_an_effect_goes_back_in_exactly_the_bytes_openrgb_described_it_with(self):
        description = RECORDING.read_bytes()
        for mode in sticks().modes:
            name = mode.name.encode() + b"\0"
            start = description.index(struct.pack("<H", len(name)) + name)
            self.assertEqual(description.count(struct.pack("<H", len(name)) + name), 1, mode.name)
            size = 2 + len(name) + 48 + 2 + 4 * len(mode.colours)
            connection = client()
            connection.set_mode(0, mode)
            [(magic, device, kind, body)] = connection.sock.messages()
            self.assertEqual((magic, device, kind), (b"ORGB", 0, SOURCE_UPDATE_MODE), mode.name)
            self.assertEqual(struct.unpack_from("<Ii", body), (len(body), mode.index), mode.name)
            self.assertEqual(body[8:], description[start:start + size], mode.name)


class TestTheEffect(unittest.TestCase):
    def test_an_unknown_effect_is_refused_with_the_ones_there_are(self):
        with self.assertRaisesRegex(ValueError, "Sparkle.*Slither"):
            openrgb.effect(sticks(), "Sparkle", None, [BRIGHT])
        with self.assertRaises(ValueError):
            openrgb.effect(sticks(), None, None, [BRIGHT])

    def test_only_speeds_inside_openrgbs_limits_are_taken(self):
        for speed in (1, 5, 10):
            self.assertEqual(openrgb.effect(sticks(), "Breath", speed, [BRIGHT]).speed, speed)
        for speed in (0, 11, -1, True, 5.0, "5"):
            with self.assertRaises(ValueError, msg=speed):
                openrgb.effect(sticks(), "Breath", speed, [BRIGHT])
        with self.assertRaises(ValueError):
            openrgb.effect(sticks(), "Static", 1, [BRIGHT])

    def test_no_speed_keeps_openrgbs(self):
        self.assertEqual(openrgb.effect(sticks(), "Slither", None, [BRIGHT]).speed, sticks().modes[8].speed)

    def test_colours_are_repeated_or_cut_to_what_the_effect_takes(self):
        self.assertEqual(openrgb.effect(sticks(), "Breath", None, [BRIGHT, RUBY]).colours, [BRIGHT, RUBY])
        self.assertEqual(openrgb.effect(sticks(), "Rhythm", None, [BRIGHT]).colours, [BRIGHT, BRIGHT])
        self.assertEqual(len(openrgb.effect(sticks(), "Breath", None, [BRIGHT] * 12).colours), 10)
        self.assertEqual(len(openrgb.effect(sticks(), "Slither", None, [BRIGHT] * 12).colours), 11)
        self.assertEqual(openrgb.effect(sticks(), "Breath", None, [[255, 2, 0]]).colours, [BRIGHT])

    def test_effects_without_colours_of_their_own_get_none(self):
        for name in ("Flame", "Rainbow", "Twilight"):
            self.assertEqual(openrgb.effect(sticks(), name, None, [BRIGHT]).colours, [])

    def test_anything_but_colours_from_0_to_255_is_refused(self):
        for colours in ([], [(256, 0, 0)], [(-1, 0, 0)], [(255, 2)], [(255, 2, 0, 0)], [(255.0, 2, 0)]):
            with self.assertRaises(ValueError, msg=colours):
                openrgb.effect(sticks(), "Breath", None, colours)

    def test_the_description_itself_is_left_alone(self):
        device = sticks()
        openrgb.effect(device, "Breath", 3, [BRIGHT])
        self.assertEqual(device.modes, sticks().modes)


class TestTheLights(unittest.TestCase):
    def test_an_effect_is_set_once_and_the_ram_then_gets_no_scene(self):
        lit = room({"effect": "Slither", "speed": 200})
        calls = lit.openrgb.calls
        [(_, index, mode)] = [call for call in calls if call[0] == "set_mode"]
        self.assertEqual((index, mode.name, mode.speed, mode.colours), (0, "Slither", 200, [BRIGHT, RUBY]))
        self.assertNotIn(("direct", 0), calls)
        self.assertIn(("direct", 5), calls)
        self.assertEqual([index for index, _ in lit.devices], [5])

    def test_colours_from_the_settings_win(self):
        lit = room({"effect": "Breath", "colours": [[255, 0, 0]]})
        [(_, _, mode)] = [call for call in lit.openrgb.calls if call[0] == "set_mode"]
        self.assertEqual(mode.colours, [(255, 0, 0)])

    def test_without_an_effect_the_ram_shows_the_scene_as_before(self):
        lit = room(None)
        self.assertFalse([call for call in lit.openrgb.calls if call[0] == "set_mode"])
        self.assertIn(("direct", 0), lit.openrgb.calls)
        self.assertEqual(sorted(index for index, _ in lit.devices), [0, 5])

    def test_a_wrong_effect_leaves_the_ram_alone_and_the_other_lights_running(self):
        with self.assertLogs(level="ERROR") as logged:
            lit = room({"effect": "Sparkle"})
        self.assertIn("Sparkle", logged.output[0])
        self.assertFalse([call for call in lit.openrgb.calls if call[0] == "set_mode"])
        self.assertNotIn(("direct", 0), lit.openrgb.calls)
        self.assertEqual([index for index, _ in lit.devices], [5])

    def test_a_warning_when_openrgb_no_longer_finds_the_ram(self):
        for ram_setting in (None, {"effect": "Breath"}):
            with mock.patch.object(FakeOpenRGB, "devices", lambda self: [board()]), \
                    self.assertLogs(level="WARNING") as logged:
                room(ram_setting)
            self.assertIn("did not find the RAM", "\n".join(logged.output))
            with self.assertNoLogs(level="WARNING"):
                room(ram_setting)


class TestTheTryOut(unittest.TestCase):
    def test_it_lists_the_effects_and_sets_one_in_ruby(self):
        made = []
        with mock.patch.object(ram_effect, "OpenRGB", lambda name: made.append(FakeOpenRGB(name)) or made[-1]):
            FakeOpenRGB.close = lambda self: None
            listing = ram_effect.main([])
            ram_effect.main(["Comet", "100"])
        self.assertIn("Slither: speed 255 to 0", listing)
        [(_, index, mode)] = made[1].calls
        self.assertEqual((index, mode.name, mode.speed, mode.colours), (0, "Comet", 100, [BRIGHT, RUBY]))

    def test_it_records_openrgbs_description_of_the_ram_byte_for_byte(self):
        with tempfile.TemporaryDirectory() as folder, \
                mock.patch.object(ram_effect, "OpenRGB", FakeOpenRGB), \
                mock.patch.object(FakeOpenRGB, "close", lambda self: None, create=True):
            saved = Path(folder) / "description.bin"
            ram_effect.main(["--record", str(saved)])
            self.assertEqual(saved.read_bytes(), RECORDING.read_bytes())


if __name__ == "__main__":
    unittest.main()
