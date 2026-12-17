"""Tests for the PC end of the screen link (tools/screen_link.py) and its switches (tools/screen_switch.py)."""
import base64
import hashlib
import io
import json
import logging
import os
import time
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import setup_tools  # noqa: E402,F401
import screen_link  # noqa: E402
import screen_replay  # noqa: E402
import screen_send  # noqa: E402
import screen_switch  # noqa: E402
import settings  # noqa: E402


class FakePort:
    def __init__(self, lines=()):
        self.lines = list(lines)
        self.written = []

    def readline(self):
        return self.lines.pop(0) if self.lines else b""

    def write(self, data):
        self.written.append(data)


class Switch:
    def __init__(self, on):
        self.on, self.stamp = on, 1

    def set(self, on):
        self.on, self.stamp = on, self.stamp + 1


class TestLink(unittest.TestCase):
    def make(self, on=True, lines=()):
        switch = Switch(on)
        port = FakePort(lines)
        return screen_link.Link(port, wanted=lambda: switch.on, stamp=lambda: switch.stamp), port, switch

    def test_sends_the_switch_at_connect(self):
        link, port, _ = self.make(on=False)
        link.pump(0)
        self.assertEqual(port.written, [b"LOG off\n"])

    def test_sends_again_only_when_the_setting_changes(self):
        link, port, switch = self.make(on=True)
        for second in range(0, 10):
            link.pump(second)
        self.assertEqual(port.written, [b"LOG on\n"])
        switch.set(False)
        link.pump(20)
        switch.set(False)
        link.pump(30)
        self.assertEqual(port.written, [b"LOG on\n", b"LOG off\n"])

    def test_reads_the_settings_at_most_every_two_seconds(self):
        link, port, switch = self.make(on=True)
        link.pump(0)
        switch.set(False)
        link.pump(1)
        self.assertEqual(port.written, [b"LOG on\n"])
        link.pump(2)
        self.assertEqual(port.written, [b"LOG on\n", b"LOG off\n"])

    def test_every_line_from_the_screen_goes_to_the_log_its_regular_reports_as_details(self):
        report = "DIALS\t14.00\t53.4 frames per second, 51% of one core"
        link, _, _ = self.make(lines=[b"MEM\t12.00\ttotal 115196\r\n", b"KMSG\t13.00\tbad \xff byte\n",
                                      report.encode() + b"\n", b"DIALS\t15.00\tstopped\n"])
        with self.assertLogs("screen", level="DEBUG") as seen:
            for second in range(4):
                link.pump(second)
        self.assertEqual([(r.levelname, r.getMessage()) for r in seen.records],
                         [("DEBUG", "MEM\t12.00\ttotal 115196"), ("INFO", "KMSG\t13.00\tbad � byte"),
                          ("DEBUG", report), ("INFO", "DIALS\t15.00\tstopped")])

    def test_the_switch_also_sets_the_detail_of_this_programs_log(self):
        root = logging.getLogger()
        self.addCleanup(root.setLevel, root.level)
        link, _, switch = self.make(on=True)
        link.pump(0)
        self.assertEqual(root.level, logging.DEBUG)
        switch.set(False)
        link.pump(10)
        self.assertEqual(root.level, logging.INFO)


    def test_a_line_that_arrives_in_pieces_is_logged_once_whole(self):
        link, port, _ = self.make(lines=[b"OUT\t12.00\thal", b"f and half\n"])
        with self.assertLogs("screen", logging.INFO) as logged:
            link.pump(0.0)
            link.pump(1.0)
        self.assertEqual(logged.output, ["INFO:screen:OUT\t12.00\thalf and half"])

    def test_a_half_written_settings_file_is_retried_not_fatal(self):
        state = {"on": None, "stamp": 1}
        port = FakePort()
        link = screen_link.Link(port, wanted=lambda: state["on"], stamp=lambda: state["stamp"])
        link.pump(0)
        self.assertEqual(port.written, [])
        state["on"] = False
        link.pump(2)
        self.assertEqual(port.written, [b"LOG off\n"])


class TestRequests(unittest.TestCase):
    def setUp(self):
        self.folder = Path(tempfile.mkdtemp())
        self.addCleanup(lambda: __import__("shutil").rmtree(self.folder))
        for name, value in (("OUTBOX", self.folder / "outbox"), ("FILES", self.folder / "files")):
            patcher = mock.patch.object(screen_link, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)
        patcher = mock.patch.object(screen_send, "OUTBOX", self.folder / "outbox")
        patcher.start()
        self.addCleanup(patcher.stop)

    def link(self, lines=()):
        port = FakePort(lines)
        return screen_link.Link(port, wanted=lambda: True, stamp=lambda: 1), port

    def test_put_lines_carry_the_file_exactly(self):
        content = bytes(range(256)) * 7
        lines = screen_send.put_lines("caselink", content)
        self.assertEqual(lines[0], f"PUT caselink {len(content)} {hashlib.sha256(content).hexdigest()}")
        self.assertEqual(lines[-1], "END")
        self.assertTrue(all(len(line) <= 600 for line in lines))
        self.assertEqual(b"".join(base64.b64decode(line[5:]) for line in lines[1:-1]), content)

    def test_put_refuses_names_the_screen_refuses(self):
        for name in ("../x", "tries", ".hidden", "Big"):
            with self.assertRaises(SystemExit):
                screen_send.put_lines(name, b"x")

    def test_dials_switch_takes_only_on_or_off(self):
        self.assertEqual(screen_send.request(["dials", "on"]), ["DIALS on"])
        self.assertEqual(screen_send.request(["dials", "off"]), ["DIALS off"])
        with self.assertRaises(SystemExit):
            screen_send.request(["dials", "maybe"])

    def test_queued_requests_go_out_in_order_and_leave_the_outbox(self):
        screen_send.queue(["PING"])
        screen_send.queue(["READ /data/mem.log"])
        link, port = self.make_and_pump()
        self.assertEqual(port.written[1:], [b"PING\n", b"READ /data/mem.log\n"])
        self.assertEqual(list((self.folder / "outbox").glob("*")), [])

    def test_requests_queued_in_the_same_clock_tick_all_go_out_in_order(self):
        with mock.patch.object(screen_send.time, "time_ns", return_value=1_000):
            for number in range(3):
                screen_send.queue([f"RUN echo {number}"])
        link, port = self.make_and_pump()
        self.assertEqual(port.written[1:], [b"RUN echo 0\n", b"RUN echo 1\n", b"RUN echo 2\n"])

    def make_and_pump(self):
        link, port = self.link()
        link.pump(0)
        return link, port

    def test_a_fetched_file_is_rebuilt_and_its_data_lines_stay_out_of_the_log(self):
        content = b"12.0 MemFree: 57400 kB\n" * 40
        chunks = [content[i:i + 288] for i in range(0, len(content), 288)]
        lines = [b"FILE\t1.00\tbegin /data/mem.log\n"]
        lines += [b"FILE\t1.00\tdata " + base64.b64encode(c) + b"\n" for c in chunks]
        lines += [f"FILE\t1.00\tend /data/mem.log {hashlib.sha256(content).hexdigest()}\n".encode()]
        link, _ = self.link(lines)
        with self.assertLogs("screen", level="INFO") as seen:
            for second in range(len(lines)):
                link.pump(second)
        self.assertEqual((self.folder / "files" / "data_mem.log").read_bytes(), content)
        self.assertFalse(any("\tdata " in r.getMessage() for r in seen.records))

    def test_a_damaged_fetched_file_is_not_kept(self):
        lines = [b"FILE\t1.00\tbegin /data/x\n", b"FILE\t1.00\tdata aGk=\n",
                 b"FILE\t1.00\tend /data/x " + b"0" * 64 + b"\n"]
        link, _ = self.link(lines)
        with self.assertLogs("screen", level="INFO"):
            for second in range(3):
                link.pump(second)
        self.assertFalse((self.folder / "files" / "data_x").exists())

    def test_data_lines_of_a_dropped_file_stay_out_of_the_log(self):
        link, _ = self.link([b"FILE\t1.00\tdata AAAA\n", b"OUT\t1.00\tafter\n"])
        with self.assertLogs("screen", logging.INFO) as logged:
            link.pump(0.0)
            link.pump(1.0)
        self.assertEqual(logged.output, ["INFO:screen:OUT\t1.00\tafter"])

    def test_a_garbled_data_line_drops_the_file_but_not_the_link(self):
        lines = [b"FILE\t1.00\tbegin /data/x\n", b"FILE\t1.00\tdata a$k=\n", b"PONG\t2.00\tcaselink 2\n"]
        link, _ = self.link(lines)
        with self.assertLogs("screen", level="INFO") as seen:
            for second in range(3):
                link.pump(second)
        self.assertIn("PONG\t2.00\tcaselink 2", [r.getMessage() for r in seen.records])
        self.assertIsNone(link.fetching)


RECORDED_LINE = ("2026-12-12 00:37:07,498 INFO last 60 s: 19.9 frames per second, gap between frames 50 ms average, "
                 "51 ms longest; reading sensors 239 ms average, 426 ms longest; drawing dials 34 ms average, 39 ms "
                 "longest; CPU load 6 %, busiest core 20 %, clock 279 MHz, power 36 W, 46 °C, fan 695 rpm at 36 %; "
                 "GPU load 1 %, clock 20 MHz, power 17 W, 35 °C, hot spot 40 °C; pump 3,287 rpm; case fans back "
                 "820 rpm at 43 %, center 1,053 rpm at 43 %, front 908 rpm at 43 %; board sensors: system 40 °C, "
                 "VRM 37 °C, PCIe x1 78 °C")


class TestReplay(unittest.TestCase):
    def test_a_recorded_line_gives_every_value_it_holds(self):
        values = screen_replay.parse(RECORDED_LINE)
        fans = list(screen_replay.sensors.CASE_FANS_BACK_TO_FRONT.values())
        self.assertEqual(
            {key: values[key] for key in ("cpu_load", "cpu_busiest_core", "cpu_clock", "cpu_power", "cpu_temp",
                                          "cpu_fan", "cpu_fan_duty", "gpu_load", "gpu_clock", "gpu_power",
                                          "gpu_temp", "gpu_hotspot", "pump", "system_temp", "vrm_temp", "pcie_temp",
                                          f"{fans[0]} rpm", f"{fans[1]} rpm", f"{fans[2]} duty")},
            {"cpu_load": 6, "cpu_busiest_core": 20, "cpu_clock": 279, "cpu_power": 36, "cpu_temp": 46,
             "cpu_fan": 695, "cpu_fan_duty": 36, "gpu_load": 1, "gpu_clock": 20, "gpu_power": 17, "gpu_temp": 35,
             "gpu_hotspot": 40, "pump": 3287, "system_temp": 40, "vrm_temp": 37, "pcie_temp": 78,
             f"{fans[0]} rpm": 820, f"{fans[1]} rpm": 1053, f"{fans[2]} duty": 43})

    def test_readings_the_log_lacks_or_shows_as_dashes_are_unknown(self):
        values = screen_replay.parse(RECORDED_LINE.replace("pump 3,287 rpm", "pump -"))
        self.assertEqual(set(values), set(screen_replay.sensors.WANTED))
        self.assertIsNone(values["pump"])
        self.assertIsNone(values["ram_load"])

    def test_demo_values_come_from_the_recording_and_fill_its_gaps(self):
        minutes = [screen_replay.parse(RECORDED_LINE)]
        values = next(screen_replay.jumpy(minutes))
        self.assertEqual(values["cpu_load"], 6)
        self.assertTrue(20 <= values["ram_load"] <= 80)

    def test_other_lines_are_skipped(self):
        self.assertIsNone(screen_replay.parse("2026-12-12 00:37:07,498 WARNING screen not found"))


class TestDialFeed(unittest.TestCase):
    def setUp(self):
        self.folder = Path(tempfile.mkdtemp())
        self.addCleanup(lambda: __import__("shutil").rmtree(self.folder))
        self.live = screen_link.LiveValues()
        self.demo = self.folder / "demo.json"
        self.feed = screen_link.DialFeed(self.live, self.demo)

    def write(self, age=0, path=None, cpu_load=None):
        values = screen_replay.parse(RECORDED_LINE)
        if cpu_load is not None:
            values["cpu_load"] = cpu_load
        content = {"values": values, "home": None, "weather": [5.0, "sunny", 1, 9]}
        if path is None:
            self.live.latest = time.time() - age, content
            return
        path.write_text(json.dumps(content), encoding="utf-8")
        os.utime(path, (time.time() - age, time.time() - age))

    def test_fresh_demo_values_take_the_place_of_the_live_ones(self):
        self.write(cpu_load=5)
        self.write(path=self.demo, cpu_load=95)
        self.feed.lines()
        self.assertEqual(self.feed.history[-1][1]["cpu_load"], 95)

    def test_stale_demo_values_leave_the_live_ones(self):
        self.write(cpu_load=5)
        self.write(path=self.demo, cpu_load=95, age=screen_link.VALUES_FRESH_SECONDS + 1)
        self.feed.lines()
        self.assertEqual(self.feed.history[-1][1]["cpu_load"], 5)

    def test_new_values_go_out_once_as_shapes_and_a_frame(self):
        self.write()
        lines = self.feed.lines()
        self.assertGreater(len(lines), 50)
        self.assertTrue(all(line.startswith("SHOW ") for line in lines))
        self.assertEqual(lines[-1], "SHOW FRAME")
        self.assertEqual(self.feed.lines(), [])
        self.assertEqual(len(self.feed.history), 1)

    def test_the_next_values_go_out_as_soon_as_they_are_written(self):
        self.write(age=1)
        self.feed.lines()
        self.write()
        self.assertEqual(self.feed.lines()[-1], "SHOW FRAME")
        self.assertEqual(len(self.feed.history), 2)

    def test_stale_or_missing_values_send_nothing(self):
        self.assertEqual(self.feed.lines(), [])
        self.write(age=screen_link.VALUES_FRESH_SECONDS + 1)
        self.assertEqual(self.feed.lines(), [])

    def test_values_handed_over_come_back_as_they_were_sent(self):
        values = screen_replay.parse(RECORDED_LINE)
        self.live.take(screen_link.values_text(values, None, [5.0, "sunny", 1, 9]))
        self.assertEqual(self.feed.fresh()[1], {"values": values, "home": None, "weather": [5.0, "sunny", 1, 9]})

    def test_a_garbled_line_keeps_the_last_values(self):
        self.live.take('{"values": {"cpu_load": 7}}')
        self.live.take('{"values": {"cpu_lo')
        self.assertEqual(self.live.latest[1], {"values": {"cpu_load": 7}})

    def test_every_line_on_the_stream_is_taken_in_turn(self):
        self.live.follow(io.BytesIO(b'{"n": 1}\n{"n": 2}\n'))
        deadline = time.time() + 2
        while self.live.latest[1] != {"n": 2} and time.time() < deadline:
            time.sleep(0.01)
        self.assertEqual(self.live.latest[1], {"n": 2})

    def test_replayed_values_come_back_as_they_were_written(self):
        values = screen_replay.parse(RECORDED_LINE)
        screen_link.write_demo_values(values, None, [5.0, "sunny", 1, 9], self.demo)
        self.assertEqual(self.feed.fresh()[1], {"values": values, "home": None, "weather": [5.0, "sunny", 1, 9]})
        self.assertFalse(self.demo.with_suffix(".partial").exists())

    def test_the_link_writes_the_feed_in_one_go(self):
        self.write()
        port = FakePort()
        screen_link.Link(port, wanted=lambda: None, stamp=lambda: 1, feed=self.feed).pump(100.0)
        self.assertEqual(len(port.written), 1)
        self.assertTrue(port.written[0].endswith(b"SHOW FRAME\n"))


class TestSwitchFile(unittest.TestCase):
    def test_switch_keeps_other_settings_and_link_reads_it(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "settings.json"
            path.write_text(json.dumps({"weather": {"place": "Berlin"}}), encoding="utf-8")
            with mock.patch.object(settings, "SETTINGS", path):
                self.assertFalse(screen_link.logging_wanted())
                screen_switch.switch("log", True)
                self.assertTrue(screen_link.logging_wanted())
                self.assertEqual(json.loads(path.read_text(encoding="utf-8"))["weather"], {"place": "Berlin"})
                screen_switch.switch("log", False)
                self.assertFalse(screen_link.logging_wanted())
                path.write_text('{"screen": {"log": tr', encoding="utf-8")
                self.assertIsNone(screen_link.logging_wanted())

    def test_pictures_are_off_until_switched_on_and_leave_logging_alone(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "settings.json"
            with mock.patch.object(settings, "SETTINGS", path):
                self.assertFalse(screen_link.pictures_wanted())
                screen_switch.switch("pictures", True)
                self.assertTrue(screen_link.pictures_wanted())
                self.assertFalse(screen_link.logging_wanted())

    def test_readings_are_off_until_switched_on_and_leave_the_other_switches_alone(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "settings.json"
            with mock.patch.object(settings, "SETTINGS", path):
                self.assertFalse(screen_link.readings_wanted())
                screen_switch.switch("readings", True)
                self.assertTrue(screen_link.readings_wanted())
                self.assertFalse(screen_link.logging_wanted())
                self.assertFalse(screen_link.pictures_wanted())

    def test_switch_replaces_the_file_in_one_step(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "settings.json"
            with mock.patch.object(settings, "SETTINGS", path), mock.patch("os.replace") as replace:
                screen_switch.switch("log", False)
            self.assertEqual(replace.call_args.args[1], path)


if __name__ == "__main__":
    logging.basicConfig()
    unittest.main()
