"""Tests for the Home Assistant summary (tools/home.py) and how the top strip uses it (tools/layout.py)."""
import re
import unittest
from datetime import datetime
from pathlib import Path

import setup_tools  # noqa: E402,F401
import home  # noqa: E402
import layout  # noqa: E402
import screen_fonts  # noqa: E402
import screen_scene  # noqa: E402

ROOMS = {"LIVING": "sensor.living", "KITCHEN": "sensor.kitchen", "CELLAR": "sensor.cellar"}
ROOM_PAGES = [[name, 22.5] for name in ("LIVING", "BATH", "HALL", "ATTIC", "CELLAR", "PORCH")]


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
    def texts(self, home_summary, values=None, now=datetime(2026, 12, 12, 9, 5)):
        """The fields of every text on the screen: x, y, size, weight, anchor, colour and the text itself."""
        lines = screen_scene.scene(values or screen_fonts.calm_values(), [], home_summary, (5.0, "sunny", 1, 9), now)
        return [line.split(" ", 7)[1:] for line in lines if line.startswith("T ")]

    def words(self, *arguments, **options):
        return [text[-1].strip() for text in self.texts(*arguments, **options)]

    def strip(self, alerts, turn, seconds=layout.ALERT_CLEAR_SECONDS, rooms=ROOM_PAGES, values=None):
        """The strip's texts that many seconds into a turn: the rooms' names, and the alert's icon, name and detail."""
        now = datetime.fromtimestamp((5040 * 40000 + turn) * layout.PAGE_SECONDS + seconds)
        texts = self.texts({"rooms": rooms, "alerts": alerts}, values, now)
        flaps = [(place, text) for place, text in enumerate(texts) if text[3] == layout.SPLIT_FLAP]
        name = next(place for place, text in flaps if text[2] == str(layout.ALERT_SIZE))
        return ([text for _, text in flaps if text[2] != str(layout.ALERT_SIZE)],
                [texts[name + 2], *texts[name:name + 2]])

    def strip_words(self, *arguments, **options):
        rooms, alert = self.strip(*arguments, **options)
        return " ".join(text[-1].strip() for text in rooms + alert).split()

    def alert(self, alerts, number=0, values=None):
        """The alert's icon, name and detail at the turn of the alert with that number."""
        return self.strip(alerts, 2 * number + 1, values=values)[1]

    def alert_words(self, *arguments):
        return [text[-1].strip() for text in self.alert(*arguments)]

    def test_rooms_show_with_the_clock(self):
        words = self.words({"rooms": [["LIVING", 22.46], ["KITCHEN", None]], "alerts": []})
        self.assertTrue({"09:05", "LIVING", "22.5°", "KITCHEN", "-"} <= set(words), words)

    def test_open_alerts_come_in_between_the_room_pages(self):
        alerts = [["Low pressure", "", "safety"], ["Stale air", "", "house"]]
        self.assertEqual([self.strip_words(alerts, turn) for turn in range(5)],
                         [["LIVING", "BATH", "HALL"], [layout.WARNING, "LOW", "PRESSURE"],
                          ["ATTIC", "CELLAR", "PORCH"], ["STALE", "AIR"], ["LIVING", "BATH", "HALL"]])

    def test_the_letters_flip_away_before_the_next_ones_come(self):
        for turn in range(4):
            self.assertEqual(self.strip_words([["Low pressure", "1.0 bar", "safety"]], turn, 0), [])

    def test_the_longest_texts_have_flipped_away_before_the_next_ones_come(self):
        core = (Path(__file__).resolve().parent.parent / "screen" / "dials" / "dials_core.h").read_text(encoding="utf-8")
        flap_ms, stagger_ms = (int(re.search(rf"#define {name} (\d+)", core)[1]) for name in ("FLAP_MS", "FLAP_STAGGER_MS"))
        alerts = [["Low heating water pressure", "1.2 bar, lowest 1.0 in 24 h", "safety"]]
        for turn in range(2):
            rooms, alert = self.strip(alerts, turn, layout.PAGE_SECONDS - 1)
            places = max(len(text[-1]) for text in rooms + alert if text[-1].strip())
            gone_after = ((places - 1) * stagger_ms + (len(layout.FLAPS) - 1) * flap_ms) / 1000
            self.assertEqual(self.strip_words(alerts, turn + 1, gone_after), [])

    def test_rooms_and_alerts_keep_their_places_and_colours_so_they_flip(self):
        alerts = [["Low pressure", "1.0 bar", "safety"]]
        (rooms, alert), (no_rooms, same_alert) = self.strip(alerts, 0), self.strip(alerts, 1)
        self.assertEqual([text[:6] for text in rooms], [text[:6] for text in no_rooms])
        self.assertEqual([text[:6] for text in alert[1:]], [text[:6] for text in same_alert[1:]])

    def test_an_alert_flips_away_in_its_own_colour(self):
        alerts = [["Low pressure", "1.0 bar", "safety"], ["Stale air", "Bath 1200", "house"]]
        for number in range(2):
            self.assertEqual(self.alert(alerts, number)[1][5], self.strip(alerts, 2 * number + 2, 0)[1][1][5])

    def test_without_rooms_the_alerts_follow_each_other(self):
        alerts = [["Damp room", "", "house"], ["Stale air", "", "house"]]
        self.assertEqual([self.strip_words(alerts, turn, 0, rooms=[]) for turn in range(3)],
                         [["DAMP", "ROOM"], ["STALE", "AIR"], ["DAMP", "ROOM"]])

    def test_without_alerts_the_room_pages_follow_each_other(self):
        self.assertEqual([self.strip_words([], turn, 0) for turn in range(2)],
                         [["LIVING", "BATH", "HALL"], ["ATTIC", "CELLAR", "PORCH"]])

    def test_a_long_detail_list_shortens_to_its_worst_item(self):
        detail = "Attic 88 %, Bedroom 61 %, Office 60 %, Living 60 %, Hall 60 %"
        self.assertEqual(self.alert_words([["Damp room", detail, "house"]]), ["", "DAMP ROOM", "ATTIC 88 %"])

    def test_every_open_alert_takes_its_turn_the_pcs_own_first(self):
        alerts = [["Low heating water pressure", "1.0 bar", "safety"], ["Damp room", "Bath 64 %", "house"],
                  ["Stale air", "Bedroom 1474", "house"]]
        pump_stopped = screen_fonts.calm_values() | {"pump": 0}
        self.assertEqual([self.alert_words(alerts, turn, pump_stopped)[1:] for turn in range(5)],
                         [["PUMP", "0 RPM"], ["LOW HEATING WATER PRESSURE", "1.0 BAR"], ["DAMP ROOM", "BATH 64 %"],
                          ["STALE AIR", "BEDROOM 1474"], ["PUMP", "0 RPM"]])

    def test_only_a_safety_alert_has_a_warning_icon_just_left_of_its_name(self):
        alerts = [["Low heating water pressure", "1.0 bar", "safety"], ["Stale air", "Bedroom 1474", "house"]]
        icon, name, _ = self.alert(alerts)
        self.assertEqual((icon[3], icon[6]), ("Symbols", layout.WARNING))
        first_letter = float(name[0]) + layout.Canvas().text_width(
            " " * (len(name[6]) - len(name[6].lstrip())), layout.ALERT_SIZE, layout.SPLIT_FLAP)
        self.assertAlmostEqual(first_letter - float(icon[0]), layout.ALERT_ICON_GAP, delta=0.2)
        self.assertEqual(self.alert(alerts, 1)[0][6], "")

    def test_the_next_alert_flips_in_the_same_place(self):
        alerts = [["Low heating water pressure", "1.0 bar", "safety"], ["Stale air", "Bedroom 1474", "house"]]
        for before, after in zip(self.alert(alerts)[1:], self.alert(alerts, 1)[1:]):
            self.assertEqual(before[:5], after[:5])
            self.assertEqual(before[3], layout.SPLIT_FLAP)

    def test_a_long_alert_stays_between_the_clock_and_the_weather(self):
        icon, name, _ = self.alert([["Low heating water pressure", "1.0 bar", "safety"]])
        canvas = layout.Canvas()
        clock = layout.STRIP_EDGE + canvas.text_width("00:00", 50)
        icon_left = float(icon[0]) - canvas.text_width(icon[6], layout.ALERT_ICON_SIZE, "Symbols")
        name_right = float(name[0]) + canvas.text_width(name[6], layout.ALERT_SIZE, layout.SPLIT_FLAP)
        self.assertGreater(icon_left, clock)
        self.assertLess(name_right, layout.weather_block(canvas, (-12.0, "snowy", -15.0, -10.0)))


if __name__ == "__main__":
    unittest.main()
