"""Tests for the watchdog (tools/watchdog.py): it hears the display's check-ins on the display's standard output and
restarts a display that has stopped checking in."""
import io
import time
import unittest
from unittest import mock

import setup_tools  # noqa: E402,F401
import watchdog  # noqa: E402


class SilentDisplay:
    pid = 4242

    def __init__(self):
        self.killed = False

    def poll(self):
        return 1 if self.killed else None

    def wait(self):
        return 1


class TestCheckIns(unittest.TestCase):
    def test_quiet_until_the_first_check_in_then_counting_from_the_last(self):
        check_ins = watchdog.CheckIns(io.BytesIO(b""))
        self.assertEqual(check_ins.quiet_for(), float("inf"))
        check_ins = watchdog.CheckIns(io.BytesIO(b"\n\n"))
        deadline = time.time() + 2
        while check_ins.quiet_for() > 1 and time.time() < deadline:
            time.sleep(0.01)
        self.assertLess(check_ins.quiet_for(), 1)

    def test_a_display_that_stops_checking_in_is_ended_with_its_children(self):
        display = SilentDisplay()

        def kill(command, **_):
            display.killed = True

        with mock.patch.object(watchdog, "START_SECONDS", 0), mock.patch.object(watchdog, "CHECK_SECONDS", 0.01), \
                mock.patch.object(watchdog.subprocess, "run", side_effect=kill) as run:
            ended = watchdog.supervise(display, watchdog.CheckIns(io.BytesIO(b"")))
        self.assertEqual(run.call_args.args[0], ["taskkill", "/T", "/F", "/PID", "4242"])
        self.assertIn("no check-in", ended)


if __name__ == "__main__":
    unittest.main()
