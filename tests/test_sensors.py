"""Tests for reading the sensors (tools/sensors.py) without LibreHardwareMonitor: which sensor gives each value, and
how a value from several sensors is made."""
import unittest
from types import SimpleNamespace

import setup_tools  # noqa: E402,F401
import sensors  # noqa: E402


def read(found):
    reader = sensors.Sensors.__new__(sensors.Sensors)
    reader.hardware, reader.sensors = [], {key: [SimpleNamespace(Value=value) for value in values]
                                            for key, values in found.items()}
    return reader.read()


class TestValues(unittest.TestCase):
    def test_the_memory_takes_the_average_of_its_sticks_and_the_hottest_stick_its_own(self):
        values = read({"ram_temp": [40.0, 50.0, None], "ram_hottest_temp": [40.0, 50.0, None]})
        self.assertEqual(values, {"ram_temp": 45.0, "ram_hottest_temp": 50.0})

    def test_the_board_s_voltages_come_from_its_fan_chip(self):
        wanted = sensors.wanted({"board": "NCT6687D", "memory": "KF560C30", "memory_modules": ["DIMM #0"]})
        self.assertEqual(wanted["supply_12v"], ("NCT6687D", "Voltage", "+12V"))
        self.assertEqual(wanted["supply_5v"], ("NCT6687D", "Voltage", "+5V"))
        self.assertEqual(wanted["cpu_core_voltage"], ("NCT6687D", "Voltage", "Vcore"))
        self.assertEqual(wanted["ram_hottest_temp"], ("KF560C30", "Temperature", ["DIMM #0"]))


if __name__ == "__main__":
    unittest.main()
