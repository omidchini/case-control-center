import random
import unittest

import setup_tools  # noqa: E402,F401

import lights  # noqa: E402
import scene  # noqa: E402
from openrgb import Device, Zone  # noqa: E402


NO_KEY = 0xFFFFFFFF


def strip(part, count):
    return [[(part, n) for n in range(count)]]


def event(kind, from_end=False):
    return scene.fury_event([kind, 0.1 if from_end else 0.9, 0.5])


class TestFuryEvents(unittest.TestCase):
    def test_a_fill_grows_from_its_end_then_cuts_off(self):
        fill = event(0.1)
        ends = [scene.fury_light(fill, t / 10)[1] for t in range(1, 15)]
        self.assertEqual(ends, sorted(ends))
        self.assertEqual(scene.fury_light(fill, 1.0)[0], 0)
        self.assertLess(scene.fury_light(fill, fill.seconds - 0.01)[2], 0.2)
        self.assertIsNone(scene.fury_light(fill, fill.seconds))
        self.assertIsNone(scene.fury_light(fill, -0.1))
        first, last, _ = scene.fury_light(event(0.1, from_end=True), 1.0)
        self.assertEqual(last, 1)
        self.assertGreater(first, 0)

    def test_a_block_fades_in_and_out_on_about_half(self):
        block = event(0.8)
        self.assertLess(scene.fury_light(block, 0.01)[2], 0.2)
        first, last, lit = scene.fury_light(block, 1.0)
        self.assertEqual((first, lit), (0, 1))
        self.assertTrue(0.4 < last < 0.75)

    def test_every_event_is_a_bar_from_one_end(self):
        for kind in (0, 0.3, 0.6, 0.99):
            first, last, _ = scene.fury_light(event(kind), 1.0)
            self.assertEqual(first, 0)
            self.assertGreater(last, 0.3)

    def test_a_light_half_covered_glows_half(self):
        self.assertAlmostEqual(scene.covered(0, 4, 0, 0.125), 0.5)
        self.assertEqual(scene.covered(3, 4, 0, 0.5), 0)
        self.assertAlmostEqual(scene.covered(1, 4, 0, 1), 1)


class TestFuryScene(unittest.TestCase):
    def test_each_event_runs_through_the_pieces_in_turn(self):
        pieces = [strip("a", 10), strip("b", 10), strip("c", 10)]
        fury = scene.FuryScene(random.Random(4))
        lit_first = {}
        for step in range(40):
            for part, _ in fury.lit(0.05, pieces):
                lit_first.setdefault(part, step)
        self.assertEqual(sorted(lit_first, key=lit_first.get), ["a", "b", "c"])
        self.assertLess(lit_first["a"], lit_first["b"])

    def test_bars_take_red_warm_white_and_dark_in_turn_over_the_ruby_base(self):
        pieces = [strip("a", 28)]
        fury = scene.FuryScene(random.Random(1))
        seen = []
        for _ in range(600):
            for glow, colour in fury.lit(0.05, pieces).values():
                self.assertTrue(0 < glow <= 1)
                if colour not in seen[-1:]:
                    seen.append(colour)
        self.assertEqual(fury.base, scene.FURY_BASE)
        self.assertEqual(seen[:4], [scene.BRIGHT, scene.STAR, scene.DARK, scene.BRIGHT])

    def test_a_bar_on_a_key_grid_runs_along_one_row_only(self):
        keyboard = [[("keys", row * 20 + key) for key in range(20)] for row in range(6)]
        fury = scene.FuryScene(random.Random(2))
        rows_used = set()
        for _ in range(1200):
            rows = {light // 20 for _, light in fury.lit(0.05, [keyboard])}
            self.assertLessEqual(len(rows), 1)
            rows_used |= rows
        self.assertGreater(len(rows_used), 2)


ROOM = lights.Room({
    "zone_pieces": {"JRAINBOW2": [["case top", 28], ["case bottom", 28], ["monitor bar", 35]]},
    "right_to_left": ["case bottom", "monitor bar"],
    "order": ["case top", "Keyboard", "govee"],
})


class TestRoomPieces(unittest.TestCase):
    def test_the_long_strip_splits_into_case_top_bottom_and_monitor_bar_left_to_right(self):
        board = Device(5, "MSI B650", [Zone("JRAINBOW1", 30, True, None), Zone("JRAINBOW2", 91, True, None)], [])
        pieces = dict(ROOM.device_pieces(board))
        self.assertEqual(pieces["MSI B650 JRAINBOW1"], [[(5, n) for n in range(30)]])
        self.assertEqual(pieces["MSI B650 case top"], [[(5, n) for n in range(30, 58)]])
        self.assertEqual(pieces["MSI B650 case bottom"], [[(5, n) for n in reversed(range(58, 86))]])
        self.assertEqual(pieces["MSI B650 monitor bar"], [[(5, n) for n in reversed(range(86, 121))]])

    def test_a_key_grid_gives_its_rows_left_to_right_without_the_empty_places(self):
        grid = [[0, NO_KEY, 1], [2, 3, 4], [NO_KEY, NO_KEY, NO_KEY]]
        keyboard = Device(7, "Razer Blackwidow V4", [Zone("Underglow Left", 2, False, None),
                                                     Zone("Keyboard", 6, False, grid)], [])
        pieces = dict(ROOM.device_pieces(keyboard))
        self.assertEqual(pieces["Razer Blackwidow V4 Keyboard"], [[(7, 2), (7, 3)], [(7, 4), (7, 5), (7, 6)]])
        self.assertEqual(pieces["Razer Blackwidow V4 Underglow Left"], [[(7, 0), (7, 1)]])

    def test_a_grid_of_one_row_stays_one_strip_of_all_its_lights(self):
        headset = Device(3, "Razer Kraken V4 X", [Zone("Unknown", 2, False, [[0]])], [])
        self.assertEqual(dict(ROOM.device_pieces(headset))["Razer Kraken V4 X Unknown"], [[(3, 0), (3, 1)]])

    def test_pieces_follow_the_room_order_and_unknown_ones_come_last(self):
        named = [("Something new", [1]), ("Razer Blackwidow V4 Keyboard", [2]), ("MSI B650 case top", [3]),
                 ("govee right", [4])]
        self.assertEqual(ROOM.in_order(named), [[3], [2], [4], [1]])

    def test_a_split_zone_is_resized_to_its_pieces_and_others_only_when_given(self):
        room = lights.Room({"zone_sizes": {"JRAINBOW1": 30}, "zone_pieces": {"JRAINBOW2": [["top", 28], ["bar", 35]]}})
        self.assertEqual((room.size("JRAINBOW1"), room.size("JRAINBOW2"), room.size("Keyboard")), (30, 63, None))

    def test_without_a_device_list_every_device_belongs_to_the_room(self):
        keyboard = Device(7, "Razer Blackwidow V4", [], [])
        self.assertTrue(lights.Room({}).belongs(keyboard))
        self.assertFalse(lights.Room({"devices": ["Radeon"]}).belongs(keyboard))
        self.assertFalse(lights.Room({}).holds_ram(keyboard))

    def test_govee_bars_are_pieces_of_their_sizes_one_after_the_other(self):
        room = lights.Room({"govee_pieces": [["govee left", 2], ["govee right", 3]], "right_to_left": ["govee left"]})
        self.assertEqual(room.govee(), [("govee left", [[("govee", 1), ("govee", 0)]]),
                                        ("govee right", [[("govee", 2), ("govee", 3), ("govee", 4)]])])

    def test_lights_start_from_the_scene_base_and_move_to_the_lit_colour(self):
        lit = {("govee", 1): (0.5, (255, 150, 60))}
        shown = lights.colours("govee", 3, lit, scene.RUBY)
        self.assertEqual(shown, [scene.RUBY, (140, 76, 30), scene.RUBY])

    def test_the_govee_bars_go_only_part_of_the_way(self):
        lit = {("govee", 0): (1, scene.BRIGHT)}
        self.assertEqual(lights.colours("govee", 1, lit, scene.FURY_BASE, 0.5), [(158, 2, 0)])

    def test_an_unknown_scene_name_falls_back_to_fury(self):
        with self.assertLogs(level="ERROR"):
            self.assertIsInstance(lights.chosen_scene("sparkle"), scene.FuryScene)


if __name__ == "__main__":
    unittest.main()
