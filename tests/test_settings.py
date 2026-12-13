import datetime
import unittest
from unittest import mock

import setup_tools  # noqa: E402,F401

import fans  # noqa: E402
import layout  # noqa: E402
import screen_fonts  # noqa: E402
import sensors  # noqa: E402

CASE_FANS = {"BACK": "System Fan #2"}
CURVES = {"gpu_temp": [45, 60]}


class TestFanSteering(unittest.TestCase):
    def test_the_fans_are_steered_only_when_the_settings_ask_and_say_how(self):
        self.assertTrue(fans.steers({"steer": True, "curves": CURVES}, CASE_FANS))
        self.assertFalse(fans.steers({"curves": CURVES}, CASE_FANS))
        self.assertFalse(fans.steers({"steer": True}, CASE_FANS))
        self.assertFalse(fans.steers({"steer": True, "curves": CURVES}, {}))
        self.assertFalse(fans.steers({}, {}))


class TestSensorNames(unittest.TestCase):
    def test_without_settings_every_value_is_asked_for_and_none_matches(self):
        wanted = sensors.wanted({})
        self.assertLessEqual({"cpu_temp", "gpu_load", "ram_temp", "system_temp", "ssd_2_temp"}, set(wanted))
        self.assertFalse(any(sensors.matches(sought, "AMD Ryzen 7 7700", "Temperature", "Core (Tctl/Tdie)")
                             for sought in wanted.values()))

    def test_a_named_part_matches_its_sensor_only(self):
        wanted = sensors.wanted({"cpu": "Ryzen", "memory_modules": ["DIMM #0"], "memory": "KF560"})
        self.assertTrue(sensors.matches(wanted["cpu_temp"], "AMD Ryzen 7 7700", "Temperature", "Core (Tctl/Tdie)"))
        self.assertFalse(sensors.matches(wanted["cpu_temp"], "AMD Ryzen 7 7700", "Load", "Core (Tctl/Tdie)"))
        self.assertTrue(sensors.matches(wanted["ram_temp"], "KF560C30-16", "Temperature", "DIMM #0"))

    def test_the_settings_can_replace_a_sensor_for_other_parts(self):
        wanted = sensors.wanted({"cpu": "Ryzen", "values": {"cpu_temp": ["Intel Core", "Temperature", "CPU Package"]}})
        self.assertTrue(sensors.matches(wanted["cpu_temp"], "Intel Core i7-14700K", "Temperature", "CPU Package"))
        self.assertFalse(sensors.matches(wanted["cpu_temp"], "AMD Ryzen 7 7700", "Temperature", "Core (Tctl/Tdie)"))


class TestWithoutCaseFans(unittest.TestCase):
    def test_the_dials_draw_without_case_fans(self):
        with mock.patch.object(layout, "CASE_FANS_BACK_TO_FRONT", {}):
            drawn = layout.draw(screen_fonts.calm_values(), [], None, None, datetime.datetime(2026, 12, 12, 18))
        self.assertEqual(drawn.size, (layout.WIDTH, layout.HEIGHT))


if __name__ == "__main__":
    unittest.main()
