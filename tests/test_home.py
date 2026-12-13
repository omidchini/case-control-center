"""Tests for the Home Assistant summary (tools/home.py) and how the top strip uses it (tools/layout.py)."""
import unittest
from datetime import datetime

import setup_tools  # noqa: E402,F401
import home  # noqa: E402
import screen_fonts  # noqa: E402
import screen_scene  # noqa: E402

ROOMS = {"LIVING": "sensor.living", "KITCHEN": "sensor.kitchen", "CELLAR": "sensor.cellar"}


def state(entity, value, **attributes):
    return {"entity_id": entity, "state": value, "attributes": attributes}


class SummaryTest(unittest.TestCase):
    def test_rooms_keep_their_order_and_unreadable_ones_show_none(self):
        states = [state("sensor.kitchen", "21.4"), state("sensor.living", "unavailable")]
        self.assertEqual(home.summary(states, ROOMS)["rooms"], [["LIVING", None], ["KITCHEN", 21.4], ["CELLAR", None]])

    def test_only_alerts_that_are_on_count_safety_first(self):
        states = [state("binary_sensor.alert_damp_room", "on", friendly_name="Damp room", device_class="problem"),
                  state("sensor.alert_damp_room_detail", "Bath 64 %"),
                  state("binary_sensor.alert_backup_failed", "unknown", friendly_name="Backup failed or too old"),
                  state("binary_sensor.alert_low_heating_water_pressure", "on",
                        friendly_name="Low heating water pressure", device_class="safety"),
                  state("sensor.alert_low_heating_water_pressure_detail", "none"),
                  state("binary_sensor.door", "on", friendly_name="Door")]
        self.assertEqual(home.summary(states, {})["alerts"],
                         [["Low heating water pressure", "", "safety"], ["Damp room", "Bath 64 %", "house"]])


class StripTest(unittest.TestCase):
    def texts(self, home_summary, values=None):
        lines = screen_scene.scene(values or screen_fonts.calm_values(), [], home_summary, (5.0, "sunny", 1, 9),
                                   datetime(2026, 12, 12, 9, 5))
        return [line.split(" ", 7)[7] for line in lines if line.startswith("T ")]

    def test_rooms_show_with_the_clock(self):
        texts = self.texts({"rooms": [["LIVING", 22.46], ["KITCHEN", None]], "alerts": []})
        self.assertTrue({"09:05", "LIVING", "22.5°", "KITCHEN", "-"} <= set(texts), texts)

    def test_an_open_alert_takes_the_rooms_place(self):
        texts = self.texts({"rooms": [["LIVING", 22.5]], "alerts": [["Damp room", "Bath 64 %", "house"]]})
        self.assertIn("DAMP ROOM  BATH 64 %", texts)
        self.assertNotIn("LIVING", texts)

    def test_a_long_detail_list_shortens_to_its_worst_item(self):
        detail = "Attic 88 %, Bedroom 61 %, Office 60 %, Living 60 %, Hall 60 %"
        texts = self.texts({"rooms": [], "alerts": [["Damp room", detail, "house"]]})
        self.assertIn("DAMP ROOM  ATTIC 88 %", texts)

    def test_the_pcs_own_alarms_come_before_home_alerts(self):
        texts = self.texts({"rooms": [], "alerts": [["Damp room", "", "house"], ["Backup failed", "", "house"]]},
                           screen_fonts.calm_values() | {"pump": 0})
        self.assertEqual([text for text in texts if "PUMP" in text or "DAMP" in text or "BACKUP" in text],
                         ["PUMP  0 RPM", "DAMP ROOM  +1"])


if __name__ == "__main__":
    unittest.main()
