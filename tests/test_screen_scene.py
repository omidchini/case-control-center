from datetime import datetime, timedelta
import math
from pathlib import Path
import unittest

import setup_tools  # noqa: E402,F401

import layout
import screen_fonts
import screen_scene


class TestBackground(unittest.TestCase):
    def lines(self):
        return screen_scene.scene(screen_fonts.calm_values(), [], None, None, datetime(2026, 12, 12, 9, 5))

    def test_the_moving_background_comes_before_any_dial(self):
        kinds = [line[0] for line in self.lines()]
        last_background = max(i for i, kind in enumerate(kinds) if kind in "GF")
        first_dial = min(i for i, kind in enumerate(kinds) if kind not in "GF")
        self.assertLess(last_background, first_dial)

    def test_each_frame_edge_is_straight_and_lies_on_its_panels_outline(self):
        edges = [line.split()[1:6] for line in self.lines() if line.startswith("F ")]
        self.assertEqual(len(edges), 4 * len(layout.PANELS))
        outlines = [layout.chamfered(*panel) for panel in layout.PANELS]
        for number, (side, *points) in enumerate(edges):
            x0, y0, x1, y1 = map(float, points)
            self.assertTrue(x0 == x1 or y0 == y1, edges[number])
            panel = number % len(layout.PANELS)
            self.assertEqual(int(side), number // len(layout.PANELS))
            self.assertIn((x0, y0), outlines[panel])
            self.assertIn((x1, y1), outlines[panel])

    def test_bars_take_the_red_and_warm_white_in_turn_never_dark(self):
        edge = next(line for line in self.lines() if line.startswith("F "))
        self.assertTrue(edge.endswith(" 235 0:ff3c28,1:ffc8a0"), edge)


class TestThermometers(unittest.TestCase):
    def setUp(self):
        values = screen_fonts.calm_values() | {"ram_temp": 47, "vrm_temp": 74, "ssd_1_temp": 41}
        lines = screen_scene.scene(values, [], None, None, datetime(2026, 12, 12, 9, 5))
        self.tubes = {float(line.split()[1]) + 2: (order, line.split()[7]) for order, line in enumerate(lines)
                      if line.startswith("R ") and line.split()[2] == f"{layout.TUBE_TOP:g}"}
        self.bulbs = {(float(line.split()[1]) + float(line.split()[3])) / 2: (order, line.split()[6])
                      for order, line in enumerate(lines) if line.startswith("B ") and line.split()[5] == "5"}
        self.assertEqual(len(self.tubes), len(layout.THERMOMETERS))

    def test_each_bulb_has_the_colour_of_the_bottom_of_its_tube(self):
        for x, (_, palette) in self.tubes.items():
            self.assertEqual(self.bulbs[x][1][:6], palette.split(",")[0].split(":")[1], f"thermometer at x {x:g}")

    def test_each_bulb_is_drawn_over_the_end_of_its_tube(self):
        for x, (tube, _) in self.tubes.items():
            self.assertGreater(self.bulbs[x][0], tube, f"thermometer at x {x:g}")


class TestChart(unittest.TestCase):
    """The CPU and GPU load charts, one C line each, which the screen paints and scrolls itself."""
    NOW = datetime(2026, 12, 13, 1, 0, 2)

    def scene(self, history):
        return screen_scene.scene(screen_fonts.calm_values(), history, None, None, self.NOW)

    def charts(self, history):
        return [line.split() for line in self.scene(history) if line.startswith("C ")]

    def loads(self, *by_age):
        """History rows from (age, CPU load) pairs, the GPU at half the CPU."""
        now = self.NOW.timestamp()
        return [(now - age, {"cpu_load": load, "gpu_load": None if load is None else load / 2}) for age, load in by_age]

    def test_one_chart_per_chip_panel_right_after_the_background(self):
        kinds = [line[0] for line in self.scene(self.loads((0, 50)))]
        first = kinds.index("C")
        self.assertEqual(kinds[first:first + 2], ["C", "C"])
        self.assertEqual(kinds.count("C"), 2)
        self.assertTrue(all(kind in "GF" for kind in kinds[:first]))

    def test_each_chart_fills_its_panel_inside_the_frame(self):
        for chart, panel in zip(self.charts(self.loads((0, 50))), layout.PANELS):
            corners = [float(v) for v in chart[7].split(",")]
            inside = layout.chart_outline(panel)
            self.assertEqual(corners, [v for corner in inside for v in corner])
            self.assertEqual(inside, layout.chamfered(*(panel[0] + layout.CHART_INSET, panel[1] + layout.CHART_INSET,
                                                         panel[2] - layout.CHART_INSET, panel[3] - layout.CHART_INSET)))

    def test_values_are_step_averages_oldest_first_and_the_newest_steps_age(self):
        history = self.loads((0, 30), (1, 30), (2, 30), (3, 10), (4, 20), (5, 10), (6, 20), (7, 10))
        cpu, gpu = self.charts(history)
        self.assertEqual(cpu[1:7], [screen_scene.colour(layout.CHART_FILL), screen_scene.colour(layout.CHART_LINE),
                                    str(layout.CHART_FADE), str(layout.CHART_SECONDS),
                                    str(layout.CHART_STEP_SECONDS), "-0.5"])
        self.assertEqual(cpu[8], "14,30")
        self.assertEqual(gpu[8], "7,15")

    def test_steps_without_a_value_are_unknown_and_none_at_all_is_one_unknown(self):
        history = self.loads((0, 30), (8, 50), (9, 50), (10, None))
        self.assertEqual(self.charts(history)[0][8], "50,-,30")
        self.assertEqual(self.charts([])[0][8], "-")

    def test_values_reach_back_one_step_past_the_window(self):
        history = self.loads(*((age, 40) for age in range(layout.CHART_SECONDS * 2)))
        values = self.charts(history)[0][8].split(",")
        self.assertEqual(len(values), layout.CHART_SECONDS // layout.CHART_STEP_SECONDS + 2)

    def test_every_shape_fits_a_line_of_the_link(self):
        history = self.loads(*((age, 99.9) for age in range(layout.CHART_SECONDS * 2)))
        for line in self.scene(history) + screen_fonts.sample_scenes():
            self.assertLess(len(f"SHOW {line}\n".encode()), 640, line[:40])

    def test_the_line_runs_as_on_the_screen(self):
        """The same cases as the screen's own tests (test_dials_core.c), so both draw the same line."""
        box = [(0, 0), (300, 0), (300, 100), (0, 100)]

        def y(values, x, later=0):
            return layout.chart_line_y(box, values, 0, x, later, step=10, window=300)

        self.assertAlmostEqual(y([0, 100], 300), 0)
        self.assertAlmostEqual(y([0, 100], 290), 100)
        self.assertAlmostEqual(y([0, 100], 295), 50)
        self.assertAlmostEqual(y([0, 100], 295, 5), 0)
        self.assertAlmostEqual(y([0, 100], 290, 5), 50)
        self.assertAlmostEqual(y([0, 100], 299, 5), 0)
        self.assertIsNone(y([0, 100], 284, 5))
        for quarter in range(270 * 4, 300 * 4 + 1):
            height = y([0, 100, 100, 0], quarter / 4)
            self.assertTrue(0 <= height <= 100)
            if 280 <= quarter / 4 <= 290:
                self.assertAlmostEqual(height, 0)
        self.assertIsNone(y([10, None, 90], 295))
        self.assertIsNone(y([10, None, 90], 285))

    def test_the_picture_fades_the_chart_towards_both_ends(self):
        history = self.loads(*((age, 50) for age in range(layout.CHART_SECONDS * 2)))
        picture = layout.draw(screen_fonts.calm_values(), history, None, None, self.NOW)
        left, top, right, bottom = layout.PANELS[0]
        row = bottom - 6
        middle = picture.getpixel((200, row))[3]
        self.assertGreater(middle, 0)
        self.assertLess(picture.getpixel((left + 3, row))[3], middle / 4)
        self.assertLess(picture.getpixel((right - 3, row))[3], middle / 4)


class TestMarks(unittest.TestCase):
    """Small arrows at the big meters and the chips' bars: where each value was lowest, on average and highest over the
    chart's window."""
    NOW = datetime(2026, 12, 13, 1, 0, 2)
    CPU, BAR_LEFT, BAR_RIGHT, POWER_BAR_BOTTOM = (124, 200), 246, 386, layout.CHIP_ROWS_TOP + 34

    def history(self, *rows):
        """Rows of (seconds ago, CPU load, CPU temperature, share of the CPU's power bar)."""
        now = self.NOW.timestamp()
        return [(now - age, {"cpu_load": load, "cpu_temp": temp, "gpu_load": None, "gpu_temp": None,
                             ("CPU", "POWER"): power}) for age, load, temp, power in rows]

    def arrows(self, history):
        """Each triangle in a mark's colour on the CPU and GPU panels, as its tip and its two back corners."""
        lines = screen_scene.scene(screen_fonts.calm_values(), history, None, None, self.NOW)
        colours = [screen_scene.colour(fill) for fill in layout.MARK_COLOURS]
        found = []
        for line in lines:
            fields = line.split()
            if fields[0] != "P" or fields[1] not in colours:
                continue
            points = [(float(x), float(y)) for x, y in zip(fields[2::2], fields[3::2])]
            if len(points) == 3 and points[0][1] < layout.PANELS[0][3]:
                found.append(points)
        return found

    def near_dial(self, arrows, low, high):
        return [arrow for arrow in arrows if low <= math.dist(arrow[0], self.CPU) <= high]

    def assert_points_at(self, arrow, tip, outwards):
        """The arrow's tip lies at tip, and its back lies further along outwards; shapes come in half pixels."""
        for got, wanted in zip(arrow[0], tip):
            self.assertAlmostEqual(got, wanted, delta=0.25)
        back = [(a + b) / 2 for a, b in zip(arrow[1], arrow[2])]
        along = (back[0] - tip[0]) * outwards[0] + (back[1] - tip[1]) * outwards[1]
        self.assertAlmostEqual(along, layout.MARK_LENGTH, delta=0.5)

    def test_recent_values_are_lowest_average_and_highest_of_the_window_only(self):
        history = self.history((layout.CHART_SECONDS + 1, 0, 99, None), (30, 20, None, None), (20, 60, None, None),
                               (10, 40, None, None))
        self.assertEqual(layout.recent(history, "cpu_load", self.NOW.timestamp()), (20, 40, 60))
        self.assertIsNone(layout.recent(history, "cpu_temp", self.NOW.timestamp()))

    def test_temperature_marks_point_in_at_the_outer_meter_from_outside(self):
        arrows = self.near_dial(self.arrows(self.history((20, None, 40, None), (10, None, 80, None))),
                                layout.BIG_RADIUS - 1, layout.BIG_RADIUS + 1)
        self.assertEqual(len(arrows), 3)
        for arrow, share in zip(arrows, (0.25, 0.5, 0.75)):
            angle = layout.DIAL_START + layout.DIAL_SWEEP * share
            outwards = layout.point((0, 0), 1, angle)
            self.assert_points_at(arrow, layout.point(self.CPU, layout.BIG_RADIUS, angle), outwards)

    def test_load_marks_point_out_at_the_inner_meter_from_inside(self):
        inner_edge = layout.BIG_RADIUS - 22 - 7
        arrows = self.near_dial(self.arrows(self.history((20, 20, None, None), (10, 60, None, None))),
                                inner_edge - 1, inner_edge + 1)
        self.assertEqual(len(arrows), 3)
        for arrow, share in zip(arrows, (0.2, 0.4, 0.6)):
            angle = layout.DIAL_START + layout.DIAL_SWEEP * share
            inwards = [-v for v in layout.point((0, 0), 1, angle)]
            self.assert_points_at(arrow, layout.point(self.CPU, inner_edge, angle), inwards)

    def test_bar_marks_point_up_at_the_bar_from_below(self):
        arrows = [arrow for arrow in self.arrows(self.history((20, None, None, 0.2), (10, None, None, 0.6)))
                  if abs(arrow[0][1] - self.POWER_BAR_BOTTOM) < 1]
        self.assertEqual(len(arrows), 3)
        for arrow, share in zip(arrows, (0.2, 0.4, 0.6)):
            x = self.BAR_LEFT + (self.BAR_RIGHT - self.BAR_LEFT) * share
            self.assert_points_at(arrow, (x, self.POWER_BAR_BOTTOM), (0, 1))

    def test_history_keeps_what_each_bar_shows(self):
        values = screen_fonts.calm_values() | {"cpu_power": 75, "gpu_fan_duty": 30}
        row = layout.remembered(values, 0)[1]
        self.assertAlmostEqual(row[("CPU", "POWER")], 75 / layout.POWER["CPU"][1])
        self.assertAlmostEqual(row[("GPU", "FAN")], 0.3)
        self.assertAlmostEqual(row[("GPU", "VRAM")], 4096 / 24576)

    def test_no_marks_without_history(self):
        self.assertEqual(self.arrows([]), [])


class TestRoomPages(unittest.TestCase):
    """Rooms on the top strip, ROOMS_PER_PAGE at a time, taking turns in place: each name is a split-flap text on one
    grid of letter cells, so a page turn flips the names letter by letter while the temperatures count."""
    NOW = datetime(2026, 12, 13, 12, 0, 0)
    ROOMS = [[name, 20 + n] for n, name in enumerate(["HALL", "KITCHEN", "BATH", "OFFICE", "GARAGE", "ATTIC",
                                                         "CELLAR", "PORCH"])]

    def strip(self, rooms, seconds_later=0):
        """Each room's name line and the value line after it, split into their fields."""
        moment = self.NOW + timedelta(seconds=seconds_later)
        lines = screen_scene.scene(screen_fonts.calm_values(), [], {"rooms": rooms, "alerts": []}, None, moment)
        return [(line.split(" ", 7), lines[i + 1].split(" ", 7)) for i, line in enumerate(lines)
                if line.startswith("T ") and line.split(" ", 7)[4] == layout.SPLIT_FLAP]

    def names(self, rooms, seconds_later=0):
        return [name[7].strip() for name, _ in self.strip(rooms, seconds_later)]

    def test_one_page_of_rooms_shows_at_a_time(self):
        self.assertEqual(self.names(self.ROOMS), ["HALL", "KITCHEN", "BATH", "OFFICE"])
        self.assertEqual([value[7] for _, value in self.strip(self.ROOMS)], ["20.0°", "21.0°", "22.0°", "23.0°"])

    def test_the_pages_take_turns(self):
        self.assertEqual(self.names(self.ROOMS, layout.ROOM_PAGE_SECONDS), ["GARAGE", "ATTIC", "CELLAR", "PORCH"])
        self.assertEqual(self.names(self.ROOMS, 2 * layout.ROOM_PAGE_SECONDS), self.names(self.ROOMS))

    def test_a_page_turn_keeps_every_name_in_its_place_so_it_flips(self):
        before, after = self.strip(self.ROOMS), self.strip(self.ROOMS, layout.ROOM_PAGE_SECONDS)
        self.assertEqual([name[:7] for name, _ in before], [name[:7] for name, _ in after])
        self.assertEqual([value[:7] for _, value in before], [value[:7] for _, value in after])

    def test_names_sit_on_one_grid_padded_on_the_left_only(self):
        longest = max(len(name) for name, _ in self.ROOMS)
        for name, _ in self.strip(self.ROOMS) + self.strip(self.ROOMS, layout.ROOM_PAGE_SECONDS):
            text = name[7]
            self.assertEqual(name[5], "lm")
            self.assertEqual(text, text.rstrip())
            self.assertEqual(len(text) - len(text.lstrip()), (longest - len(text.lstrip())) // 2)

    def test_a_short_last_page_leaves_its_last_places_blank_so_every_name_keeps_its_place(self):
        rooms = self.ROOMS[:7]
        first, last = self.strip(rooms), self.strip(rooms, layout.ROOM_PAGE_SECONDS)
        self.assertEqual([name[:7] for name, _ in first], [name[:7] for name, _ in last])
        self.assertEqual(self.names(rooms, layout.ROOM_PAGE_SECONDS), ["GARAGE", "ATTIC", "CELLAR", ""])
        self.assertEqual(last[-1][1][7], "")

    def test_few_rooms_stay_on_one_page(self):
        rooms = self.ROOMS[:3]
        self.assertEqual(self.names(rooms), self.names(rooms, layout.ROOM_PAGE_SECONDS))
        self.assertEqual(len(self.names(rooms)), 3)

    def test_every_split_flap_character_takes_one_cell(self):
        cells = {layout.advance(11, layout.SPLIT_FLAP, flap) for flap in layout.FLAPS}
        self.assertEqual(len(cells), 1)
        self.assertLess(layout.advance(11, "Regular", "I"), layout.advance(11, "Regular", "W"))

    def test_split_flap_names_are_in_a_monospace_font_with_capitals_as_tall_as_saira(self):
        flap, saira = layout.font(11, layout.SPLIT_FLAP), layout.font(11, "Regular")
        self.assertEqual(len({flap.getlength(character) for character in layout.FLAPS}), 1)
        capitals = [font.getbbox("H", anchor="ls")[3] - font.getbbox("H", anchor="ls")[1] for font in (flap, saira)]
        self.assertAlmostEqual(*capitals, delta=1)

    def test_the_flaps_are_the_screens(self):
        core = (Path(__file__).resolve().parent.parent / "screen" / "dials" / "dials_core.h").read_text(encoding="utf-8")
        self.assertIn(f'#define FLAPS "{layout.FLAPS}"', core)
        self.assertIn(f'#define SPLIT_FLAP "{layout.SPLIT_FLAP}"', core)


if __name__ == "__main__":
    unittest.main()
