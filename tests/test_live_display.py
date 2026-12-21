"""Tests for the live display's picture loop (tools/live_display.py): the pictures switch, the screen link it keeps
running and hands the values to, its check-ins with the watchdog, and its helpers ending with it. Sensors, fans,
lights and the screen are stand-ins."""
import ctypes
import io
import logging
import tempfile
import threading
import time
import unittest
import uuid
from unittest import TestCase
from pathlib import Path
from unittest import mock

from PIL import Image

import setup_tools  # noqa: E402,F401
import live_display  # noqa: E402


class FakeDials:
    def __init__(self):
        self.layer = Image.new("RGBA", (live_display.layout.WIDTH, live_display.layout.HEIGHT))

    def report(self, gaps, seconds):
        pass


class FakeLights:
    def show(self):
        pass


class FakeScreen:
    frame_id = 1

    def __init__(self):
        self.sent = 0

    def show_jpeg(self, jpeg):
        self.sent += 1


class BrokenPipe:
    def write(self, data):
        raise OSError("the pipe is being closed")

    def flush(self):
        pass


class FakeProcess:
    pid = 4242

    def __init__(self, returncode=None, stdin=None):
        self.returncode = returncode
        self.stdin = stdin or io.BytesIO()

    def poll(self):
        return self.returncode

    def wait(self, timeout=None):
        return self.returncode


def run(pictures, processes):
    screen = FakeScreen()
    with mock.patch.object(live_display.screen_link, "pictures_wanted", return_value=pictures), \
            mock.patch.object(live_display.subprocess, "Popen", side_effect=processes), \
            mock.patch.object(live_display, "CHECK_SECONDS", 0.05):
        link = live_display.ScreenLink()
        live_display.show(FakeDials(), FakeLights(), screen, link, 30, 0.3, threading.Event())
    return screen, link


class TestShow(unittest.TestCase):
    def test_pictures_go_to_the_screen_while_switched_on(self):
        screen, _ = run(True, [FakeProcess()])
        self.assertGreater(screen.sent, 3)

    def test_no_pictures_go_to_the_screen_while_switched_off(self):
        screen, _ = run(False, [FakeProcess()])
        self.assertEqual(screen.sent, 0)

    def test_a_screen_link_that_ended_is_started_again(self):
        again = FakeProcess()
        _, link = run(True, [FakeProcess(returncode=1), again])
        self.assertIs(link.process, again)

    def test_stopping_ends_the_screen_link_with_the_python_it_starts(self):
        _, link = run(True, [FakeProcess()])
        with mock.patch.object(live_display.subprocess, "run") as kill:
            link.stop()
        self.assertEqual(kill.call_args.args[0], ["taskkill", "/T", "/F", "/PID", "4242"])


def arrived(stream, line, seconds=2):
    deadline = time.time() + seconds
    while line not in stream.getvalue() and time.time() < deadline:
        time.sleep(0.01)
    return line in stream.getvalue()


class TestHandOver(unittest.TestCase):
    def test_values_go_to_the_screen_link_on_its_standard_input(self):
        process = FakeProcess()
        with mock.patch.object(live_display.subprocess, "Popen", return_value=process) as start:
            link = live_display.ScreenLink()
        link.send('{"values": 1}')
        self.assertTrue(arrived(process.stdin, b'{"values": 1}\n'))
        self.assertEqual(start.call_args.kwargs["stdin"], live_display.subprocess.PIPE)
        self.assertEqual(start.call_args.kwargs["stdout"], live_display.subprocess.DEVNULL)

    def test_a_link_that_ended_gets_the_next_values_once_it_runs_again(self):
        again = FakeProcess()
        with mock.patch.object(live_display.subprocess, "Popen", side_effect=[FakeProcess(1, BrokenPipe()), again]):
            link = live_display.ScreenLink()
            link.send('{"lost": 1}')
            link.keep_running()
        link.send('{"values": 2}')
        self.assertTrue(arrived(again.stdin, b'{"values": 2}\n'))

    def test_check_ins_reach_the_watchdog_and_a_closed_pipe_is_no_error(self):
        pipe = io.BytesIO()
        live_display.check_in_with(pipe)()
        self.assertEqual(pipe.getvalue(), b"\n")
        pipe.close()
        live_display.check_in_with(pipe)()


CRASHING_DISPLAY = """
import os, subprocess, sys
import setup_tools
import lights, live_display
live_display.end_helpers_with_this_process()
sleeper = [sys.executable, "-c", "import time; time.sleep(20)"]
helper = subprocess.Popen(sleeper)
outside = subprocess.Popen(sleeper, creationflags=lights.DETACHED_PROCESS | lights.CREATE_BREAKAWAY_FROM_JOB)
print(helper.pid, outside.pid, flush=True)
sys.stdin.readline()
os._exit(3)
"""
SYNCHRONIZE, PROCESS_TERMINATE = 0x100000, 0x1


class TestHelpersEndWithTheDisplay(unittest.TestCase):
    """A display that crashed left its screen link running: the link kept the screen's port, so the next display's
    link could not reach the screen and it showed "waiting for the PC" until the old link was stopped by hand."""

    def test_a_crashed_display_takes_its_helpers_along_but_not_a_program_started_outside_its_job(self):
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel32.OpenProcess.restype = ctypes.c_void_p
        display = live_display.subprocess.Popen([live_display.sys.executable, "-c", CRASHING_DISPLAY],
                                                cwd=Path(__file__).resolve().parent, stdin=live_display.subprocess.PIPE,
                                                stdout=live_display.subprocess.PIPE, text=True)
        helper, outside = (ctypes.c_void_p(kernel32.OpenProcess(SYNCHRONIZE | PROCESS_TERMINATE, False, int(pid)))
                           for pid in display.stdout.readline().split())
        display.stdin.write("crash\n")
        display.stdin.close()
        display.wait(30)
        display.stdout.close()
        try:
            self.assertEqual(kernel32.WaitForSingleObject(helper, 5000), 0, "the helper outlived the display")
            self.assertEqual(kernel32.WaitForSingleObject(outside, 0), live_display.WAIT_TIMEOUT)
        finally:
            for process in helper, outside:
                kernel32.TerminateProcess(process, 1)
                kernel32.CloseHandle(process)


def hold_the_display_lock(name, held, let_go):
    """Stands in for a display still parking the fans: holds the lock until let_go is set."""
    handle = live_display.wait_for_the_last_display(name, 1)
    held.set()
    let_go.wait(5)
    ctypes.windll.kernel32.ReleaseMutex(handle)
    ctypes.windll.kernel32.CloseHandle(handle)


class TestOneDisplayAtATime(unittest.TestCase):
    """Two displays at once (a restart while the old one still parked the fans) left the new one without the board's
    fan sensors, so the case fans stayed parked."""

    def test_a_new_display_waits_until_the_last_one_has_ended(self):
        name, held, let_go, started = f"Local\\case-control-center-test-{uuid.uuid4()}", threading.Event(), \
            threading.Event(), time.monotonic()
        threading.Thread(target=hold_the_display_lock, args=(name, held, let_go), daemon=True).start()
        self.assertTrue(held.wait(2))
        threading.Timer(0.4, let_go.set).start()
        live_display.wait_for_the_last_display(name, 5)
        self.assertGreaterEqual(time.monotonic() - started, 0.35)

    def test_a_display_that_never_ends_holds_up_the_next_one_only_for_a_while(self):
        name, held, let_go = f"Local\\case-control-center-test-{uuid.uuid4()}", threading.Event(), threading.Event()
        threading.Thread(target=hold_the_display_lock, args=(name, held, let_go), daemon=True).start()
        self.assertTrue(held.wait(2))
        started = time.monotonic()
        with self.assertLogs(level="WARNING"):
            live_display.wait_for_the_last_display(name, 0.3)
        self.assertLess(time.monotonic() - started, 2)
        let_go.set()

    def test_the_display_waits_for_the_last_one_before_it_opens_the_sensors(self):
        order = []
        with mock.patch.object(live_display, "wait_for_the_last_display", lambda: order.append("wait")), \
                mock.patch.object(live_display, "ScreenLink", lambda: order.append("link") or mock.Mock()), \
                mock.patch.object(live_display, "Dials", lambda *_: order.append("sensors") or mock.Mock()), \
                mock.patch.object(live_display, "Lights"), mock.patch.object(live_display, "connect"), \
                mock.patch.object(live_display, "show"):
            live_display.main(20, 1, threading.Event(), lambda: None)
        self.assertEqual(order, ["wait", "link", "sensors"])


def logged(dials, write, readings):
    with mock.patch.object(live_display.screen_link, "readings_wanted", return_value=readings), \
            TestCase().assertLogs(level=logging.DEBUG) as logs:
        write()
    return logs.records[0]


def dials_reading(*readings):
    """Dials that have read the given values, one set a second, without sensors or a screen."""
    dials = live_display.Dials.__new__(live_display.Dials)
    dials.reading, dials.drawing = live_display.Timer(), live_display.Timer()
    dials.spans, dials.noted_at = live_display.Spans(), time.perf_counter()
    for values in readings:
        dials.spans.add(values)
    return dials


class TestReadingsLine(unittest.TestCase):
    """The minute line was a snapshot of the second it was written: the reset on 2026-12-19 came up to a minute after
    the last one, with nothing on the 59 seconds between lines or on the board's voltages."""

    def line(self, *readings):
        dials = dials_reading(*readings)
        return logged(dials, lambda: dials.note_readings(), True).getMessage()

    def test_each_value_shows_its_lowest_and_highest_reading_since_the_last_line(self):
        line = self.line({"cpu_power": 31.2, "supply_12v": 12.031}, {"cpu_power": 132.4, "supply_12v": 11.948},
                         {"cpu_power": 88.0, "supply_12v": 12.0})
        self.assertIn("power 31\u2013132 W", line)
        self.assertIn("12 V supply 11.95\u201312.03 V", line)

    def test_a_steady_value_shows_once_and_a_missing_one_as_a_dash(self):
        line = self.line({"cpu_temp": 44.2, "ram_hottest_temp": None}, {"cpu_temp": 43.9, "ram_hottest_temp": None})
        self.assertIn(", 44 \u00b0C,", line)
        self.assertIn("hottest memory stick -", line)

    def test_the_core_voltage_and_the_hottest_memory_stick_are_in_the_line(self):
        line = self.line({"cpu_core_voltage": 1.196, "supply_5v": 5.02, "ram_hottest_temp": 46.5})
        self.assertIn("core 1.196 V", line)
        self.assertIn("5 V supply 5.02 V", line)
        self.assertIn("hottest memory stick 46 \u00b0C", line)

    def test_a_line_starts_the_next_span_afresh(self):
        dials = dials_reading({"cpu_power": 132.0})
        logged(dials, dials.note_readings, True)
        dials.spans.add({"cpu_power": 31.0})
        self.assertIn("power 31 W", logged(dials, dials.note_readings, True).getMessage())

    def test_the_readings_line_comes_every_ten_seconds(self):
        self.assertEqual(live_display.READINGS_SECONDS, 10)
        dials = dials_reading({"cpu_power": 31.0})
        dials.noted_at -= live_display.READINGS_SECONDS
        with mock.patch.object(dials, "note_readings") as note:
            dials.note_readings_when_due()
        note.assert_called_once_with()

    def test_the_readings_line_is_kept_while_readings_are_on_and_detail_only_while_off(self):
        self.assertEqual(logged(dials_reading(), dials_reading().note_readings, True).levelno, logging.INFO)
        self.assertEqual(logged(dials_reading(), dials_reading().note_readings, False).levelno, logging.DEBUG)


class TestMinuteLine(unittest.TestCase):
    def level(self, readings):
        dials = dials_reading()
        return logged(dials, lambda: dials.report(live_display.Timer(), 60), readings).levelno

    def test_the_minute_line_is_always_kept_while_readings_are_on(self):
        self.assertEqual(self.level(True), logging.INFO)

    def test_the_minute_line_comes_only_with_the_detailed_logs_while_readings_are_off(self):
        self.assertEqual(self.level(False), logging.DEBUG)

    def test_the_minute_line_holds_the_display_s_own_timings_and_leaves_the_readings_to_their_line(self):
        dials = dials_reading({"cpu_power": 31.0})
        line = logged(dials, lambda: dials.report(live_display.Timer(), 60), True).getMessage()
        self.assertIn("frames per second", line)
        self.assertNotIn("CPU", line)


class TestDiskLog(unittest.TestCase):
    def test_every_line_reaches_the_disk_at_once(self):
        with tempfile.TemporaryDirectory() as folder:
            log = live_display.DiskLog(Path(folder) / "live-display.log", maxBytes=1000, backupCount=1, encoding="utf-8")
            try:
                with mock.patch.object(live_display.os, "fsync") as fsync:
                    log.emit(logging.makeLogRecord({"msg": "the last line before a reset"}))
                fsync.assert_called_once_with(log.stream.fileno())
            finally:
                log.close()


if __name__ == "__main__":
    unittest.main()
