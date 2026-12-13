"""Proof that tools/ram.py can send the memory bus nothing but the writes SignalRGB's and OpenRGB's Kingston Fury drivers
send. Nothing here touches hardware: the driver and the shared lock are replaced by ram.DryRun, which records each
call. The list of what may be sent is written out again below from those two drivers, not taken from ram.py, so a
mistake in ram.py's list can't hide itself.

Run from the repository: .venv\\Scripts\\python.exe -I -m unittest discover -s tests -v
"""
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

import setup_tools  # noqa: E402,F401

import ram  # noqa: E402
from lights import colours  # noqa: E402
from scene import RubyScene  # noqa: E402

SOURCE_STICKS = {0x60, 0x61, 0x62, 0x63}
SOURCE_FIXED = {(0x08, 0x53), (0x08, 0x44), (0x0B, 0x00), (0x09, 0x10), (0x0C, 0x01), (0x20, 0x50)}
SOURCE_COLOURS = range(0x50, 0x74)
SOURCE_ALLOWED_COUNT = 4 * (6 + 36 * 256)
MOST_FRAMES_A_SECOND = 30
BEGIN, END = (0x08, 0x53), (0x08, 0x44)
TRANSFER, SWITCH, IDENTITY = b"ioctl_smbus_xfer", b"ioctl_piix4_port_sel", b"ioctl_identity"
NOT_A_BYTE = (-1, 256, 0x160, 2 ** 64 + 0x60, True, False, 96.0, None, "0x60", b"\x60")
OTHER_PROGRAMS_GIVE_UP_SECONDS = 2.0
LONGEST_HOLD_SECONDS = OTHER_PROGRAMS_GIVE_UP_SECONDS / 4
TIMED_OUT_TRANSFER_SECONDS = 0.067


def source_allows(address, register, value):
    return address in SOURCE_STICKS and ((register, value) in SOURCE_FIXED
                                         or register in SOURCE_COLOURS and value in range(256))


def transfer(address, register, value):
    return [address, 0, register, 2, value, 0, 0, 0, 0]


def audit(events, bracketed=True):
    """Checks a recorded run call by call against the sources, with each stick's writes between a begin and an end
    unless bracketed is False; returns the writes, as (address, register, value)."""
    writes, holding, switch_read, open_stick = [], False, False, None
    for event in events:
        if event == ("lock",):
            assert not holding, "lock taken twice"
            holding, switch_read = True, False
        elif event == ("unlock",):
            assert holding, "lock released without being held"
            assert open_stick is None, f"0x{open_stick:02X} left between begin and end"
            holding, open_stick = False, None
        elif event[0] == IDENTITY:
            assert event[1] == (0,), event
        elif event[0] == SWITCH:
            assert holding and event[1] == (-1,), f"bus switch touched: {event}"
            switch_read = True
        else:
            function, cells = event
            assert function == TRANSFER, f"unknown driver call {event}"
            assert holding, f"sent outside the lock: {event}"
            assert switch_read, f"sent before the bus switch was read: {event}"
            assert len(cells) == 9 and cells[1] == 0 and cells[3] == 2 and not any(cells[5:]), f"not a byte write: {event}"
            address, register, value = cells[0], cells[2], cells[4]
            assert source_allows(address, register, value), f"not in the sources: {event}"
            if not bracketed:
                pass
            elif (register, value) == BEGIN:
                assert open_stick is None, f"begin on 0x{address:02X} inside another bracket"
                open_stick = address
            else:
                assert open_stick == address, f"0x{register:02X} on 0x{address:02X} outside its begin and end"
                if (register, value) == END:
                    open_stick = None
            writes.append((address, register, value))
    assert not holding, "lock still held at the end"
    return writes


def sent(dry_run):
    return [event for event in dry_run.events if event[0] == TRANSFER]


class Flaky(ram.DryRun):
    """A bus on which one register of one stick fails a given number of times."""

    def __init__(self, stick, register, failures):
        super().__init__()
        self.stick, self.register, self.failures = stick, register, failures

    def execute(self, function, cells, out_count):
        status, out = super().execute(function, cells, out_count)
        if function == TRANSFER and (cells[0], cells[2]) == (self.stick, self.register) and self.failures:
            self.failures -= 1
            return 1, out
        return status, out


class SwitchUnreadable(ram.DryRun):
    def execute(self, function, cells, out_count):
        status, out = super().execute(function, cells, out_count)
        return (1, [0] * out_count) if function == SWITCH else (status, out)


class Closes(ram.DryRun):
    def __init__(self, **keywords):
        super().__init__(**keywords)
        self.closed = 0

    def close(self):
        self.closed += 1


class LockTaken(ram.DryRun):
    def acquire(self, seconds):
        self.events.append(("lock timed out",))
        return False


class TimedBus(ram.DryRun):
    """A bus on a clock of its own: a good transfer takes good_seconds, a failed one as long as the bus module's 64 ms
    timeout; each transfer fails `failures` times before one works. Every hold of the lock is timed."""

    def __init__(self, good_seconds, failures=0):
        super().__init__()
        self.good_seconds, self.failures = good_seconds, failures
        self.now, self.streak, self.taken, self.holds = 1000.0, 0, None, []

    def execute(self, function, cells, out_count):
        status, out = super().execute(function, cells, out_count)
        if function != TRANSFER:
            return status, out
        if self.streak < self.failures:
            self.streak += 1
            self.now += TIMED_OUT_TRANSFER_SECONDS
            return 1, out
        self.streak = 0
        self.now += self.good_seconds
        return status, out

    def acquire(self, seconds):
        self.taken = self.now
        return super().acquire(seconds)

    def release(self):
        self.holds.append(self.now - self.taken)
        super().release()

    def sleep(self, seconds):
        self.now += seconds


def ruby_frames(count, fps=20):
    """The real scene, concentrated on the RAM's 48 lights alone, so it is busier there than in the room."""
    scene = RubyScene()
    sticks = [[[("ram", light) for light in range(ram.LIGHTS)]]]
    for _ in range(count):
        yield colours("ram", ram.LIGHTS, scene.lit(1 / fps, sticks), scene.base)


def writer(dry_run):
    return ram.Ram(open_bus=lambda: ram.Bus(dry_run, dry_run))


class TestTheList(unittest.TestCase):
    def test_every_address_register_and_value_is_judged_as_the_sources_say(self):
        count = 0
        for address in range(256):
            for register in range(256):
                for value in range(256):
                    verdict = ram.allowed(address, register, value)
                    if verdict != source_allows(address, register, value):
                        self.fail(f"0x{address:02X} 0x{register:02X} 0x{value:02X}: ram.py says {verdict}")
                    count += verdict
        self.assertEqual(count, SOURCE_ALLOWED_COUNT)

    def test_the_driver_boundary_judges_every_combination_the_same_way(self):
        for address in range(256):
            for register in range(256):
                for value in (0x00, 0x01, 0x10, 0x44, 0x50, 0x53, 0xFF):
                    self.assertEqual(ram.permitted(TRANSFER, transfer(address, register, value)),
                                     source_allows(address, register, value), (address, register, value))

    def test_anything_but_a_plain_byte_is_refused(self):
        for good in ((0x60, 0x50, 0x10), (0x63, 0x08, 0x53), (0x61, 0x20, 0x50)):
            for place in range(3):
                for bad in NOT_A_BYTE:
                    attempt = list(good)
                    attempt[place] = bad
                    self.assertFalse(ram.allowed(*attempt), attempt)
                    self.assertFalse(ram.permitted(TRANSFER, transfer(*attempt)), attempt)

    def test_the_settings_chips_and_neighbours_are_refused(self):
        for address in list(range(0x48, 0x60)) + [0x64, 0x67, 0x18, 0x1F, 0x60 + 0x80, 0xE0]:
            for register in range(256):
                self.assertFalse(ram.allowed(address, register, 0), hex(address))


class TestTheDriverBoundary(unittest.TestCase):
    def test_no_driver_function_but_the_three(self):
        for function in (b"ioctl_clock_freq", b"ioctl_set_sleep_mode", b"ioctl_smbus_index", b"ioctl_smbus_xfer ",
                         b"IOCTL_SMBUS_XFER", "ioctl_smbus_xfer", b"", None):
            self.assertFalse(ram.permitted(function, transfer(0x60, 0x50, 0)), function)
            self.assertFalse(ram.permitted(function, [-1]), function)

    def test_the_bus_switch_is_only_ever_read(self):
        self.assertTrue(ram.permitted(SWITCH, [-1]))
        for cells in ([0], [1], [2], [3], [4], [-2], [], [-1, 0], [2 ** 64 - 1], [True]):
            self.assertFalse(ram.permitted(SWITCH, cells), cells)

    def test_only_single_byte_writes(self):
        self.assertTrue(ram.permitted(TRANSFER, transfer(0x60, 0x50, 7)))
        for change in ({1: 1}, {3: 0}, {3: 1}, {3: 3}, {3: 5}, {3: 6}, {3: 8}, {5: 1}, {8: 0xFF}, {1: False},
                       {3: 2.0}, {5: 0.0}, {8: None}):
            cells = transfer(0x60, 0x50, 7)
            for place, value in change.items():
                cells[place] = value
            self.assertFalse(ram.permitted(TRANSFER, cells), cells)
        for cells in ([0x60, 0, 0x50, 2, 7], [0x60, 0, 0x50, 2, 7, 0, 0, 0], transfer(0x60, 0x50, 7) + [0]):
            self.assertFalse(ram.permitted(TRANSFER, cells), cells)

    def test_identity_only_with_the_input_openrgb_gives(self):
        self.assertTrue(ram.permitted(IDENTITY, [0]))
        for cells in ([1], [False], [0.0], [], [0, 0]):
            self.assertFalse(ram.permitted(IDENTITY, cells), cells)


class TestTheBus(unittest.TestCase):
    def test_only_amds_primary_controller_is_accepted(self):
        for identity in ((int.from_bytes(b"I801", "little"), 0x0B00, 0), (ram.PIIX4, 0x0B20, 0), (0, 0, 0)):
            dry_run = ram.DryRun(identity=identity)
            with self.assertRaises(ram.BusUnavailable):
                ram.Bus(dry_run, dry_run)
            self.assertEqual(dry_run.events, [(IDENTITY, (0,))])

    def test_nothing_is_sent_outside_the_lock(self):
        dry_run = ram.DryRun()
        bus = ram.Bus(dry_run, dry_run)
        with self.assertRaises(ram.Refused):
            bus.write(0x60, 0x50, 0)
        self.assertEqual(sent(dry_run), [])

    def test_the_bus_switch_is_not_even_read_outside_the_lock(self):
        dry_run = ram.DryRun()
        bus = ram.Bus(dry_run, dry_run)
        with self.assertRaises(ram.Refused):
            bus._call(SWITCH, [-1], 1)
        self.assertEqual(dry_run.events, [(IDENTITY, (0,))])

    def test_each_of_the_two_checks_alone_stops_a_write(self):
        for holding, switch_read in ((False, True), (True, False)):
            dry_run = ram.DryRun()
            bus = ram.Bus(dry_run, dry_run)
            bus.holding, bus.on_sticks_port = holding, switch_read
            with self.assertRaises(ram.Refused):
                bus.write(0x60, 0x50, 0)
            self.assertEqual(sent(dry_run), [], (holding, switch_read))

    def test_nothing_is_sent_when_the_bus_switch_is_elsewhere(self):
        for port in (1, 2, 3, 4, -1, 0xFF):
            dry_run = ram.DryRun(port=port)
            bus = ram.Bus(dry_run, dry_run)
            with self.assertRaises(ram.BusUnavailable):
                with bus.held():
                    bus.write(0x60, 0x50, 0)
            self.assertEqual(dry_run.events[1:], [("lock",), (SWITCH, (-1,)), ("unlock",)], port)

    def test_nothing_is_sent_when_the_bus_switch_cannot_be_read(self):
        dry_run = SwitchUnreadable()
        bus = ram.Bus(dry_run, dry_run)
        with self.assertRaisesRegex(ram.BusUnavailable, "could not be read"):
            with bus.held():
                bus.write(0x60, 0x50, 0)
        self.assertEqual(sent(dry_run), [])
        audit(dry_run.events)

    def test_a_wrong_controller_closes_the_driver_and_the_lock(self):
        dry_run = Closes(identity=(0, 0, 0))
        with self.assertRaises(ram.BusUnavailable):
            ram.Bus(dry_run, dry_run)
        self.assertEqual(dry_run.closed, 2)

    def test_nothing_is_sent_when_another_program_holds_the_lock(self):
        dry_run = LockTaken()
        bus = ram.Bus(dry_run, dry_run)
        with self.assertRaises(ram.BusUnavailable):
            with bus.held():
                bus.write(0x60, 0x50, 0)
        self.assertEqual(dry_run.events[1:], [("lock timed out",)])

    def test_the_lock_is_never_taken_twice_and_always_released(self):
        dry_run = ram.DryRun()
        bus = ram.Bus(dry_run, dry_run)
        with self.assertRaises(ram.Refused):
            with bus.held():
                with bus.held():
                    pass
        with self.assertRaises(ram.Refused):
            with bus.held():
                bus.write(0x50, 0x00, 0)
        audit(dry_run.events)
        self.assertEqual(sent(dry_run), [])

    def test_of_every_address_and_register_only_the_listed_reach_the_driver(self):
        dry_run = ram.DryRun()
        bus = ram.Bus(dry_run, dry_run)
        for value in (0x00, 0x44, 0x50, 0x53):
            for address in range(256):
                for register in range(256):
                    with bus.held():
                        try:
                            bus.write(address, register, value)
                        except ram.Refused:
                            pass
        expected = [(TRANSFER, tuple(transfer(address, register, value))) for value in (0x00, 0x44, 0x50, 0x53)
                    for address in range(256) for register in range(256) if source_allows(address, register, value)]
        self.assertEqual(sent(dry_run), expected)
        audit(dry_run.events, bracketed=False)


class TestTheCheck(unittest.TestCase):
    def test_the_check_reads_the_switch_and_writes_nothing(self):
        dry_run = ram.DryRun()
        self.assertIn("nothing was written", ram.check(lambda: ram.Bus(dry_run, dry_run)))
        self.assertEqual(dry_run.events, [(IDENTITY, (0,)), ("lock",), (SWITCH, (-1,)), ("unlock",)])

    def test_the_check_fails_loudly_when_the_switch_is_elsewhere(self):
        dry_run = ram.DryRun(port=2)
        with self.assertRaises(ram.BusUnavailable):
            ram.check(lambda: ram.Bus(dry_run, dry_run))
        self.assertEqual(sent(dry_run), [])


class TestTheFiles(unittest.TestCase):
    def test_a_file_loads_only_with_its_reviewed_fingerprint(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "module.bin"
            path.write_bytes(b"reviewed")
            with mock.patch.dict(ram.FINGERPRINTS, {path: ram.hashlib.sha256(b"reviewed").hexdigest()}):
                self.assertEqual(ram.verified(path), b"reviewed")
                path.write_bytes(b"changed")
                with self.assertRaises(ram.BusUnavailable):
                    ram.verified(path)

    def test_an_unreviewed_driver_library_is_never_loaded(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "PawnIOLib.dll"
            path.write_bytes(b"changed")
            with mock.patch.dict(ram.FINGERPRINTS, {path: "0" * 64}), mock.patch.object(ram, "LIBRARY", path), \
                    mock.patch.object(ram.ctypes, "WinDLL", side_effect=AssertionError("loaded")):
                with self.assertRaises(ram.BusUnavailable):
                    ram.PawnIO()

    @unittest.skipUnless(ram.LIBRARY.exists() and ram.MODULE.exists(), "PawnIO or OpenRGB not installed")
    def test_the_installed_files_are_the_reviewed_ones(self):
        for path in (ram.LIBRARY, ram.MODULE):
            ram.verified(path)


@mock.patch.object(ram.time, "sleep", lambda seconds: None)
class TestTheWriter(unittest.TestCase):
    def test_lights_land_on_the_registers_openrgb_uses(self):
        dry_run = ram.DryRun()
        frame = [(light, 100 + light, 200 + light) for light in range(ram.LIGHTS)]
        writer(dry_run).frame(frame)
        colour_writes = [write for write in audit(dry_run.events) if write[1] in SOURCE_COLOURS]
        self.assertEqual(len(colour_writes), ram.LIGHTS * 3)
        for address, register, value in colour_writes:
            light = 12 * (address - 0x60) + (register - 0x50) // 3
            self.assertEqual(value, frame[light][(register - 0x50) % 3], (hex(address), hex(register)))

    def test_setup_once_then_only_changed_bytes(self):
        dry_run = ram.DryRun()
        sticks = writer(dry_run)
        frame = [(25, 1, 0)] * ram.LIGHTS
        sticks.frame(frame)
        writes = audit(dry_run.events)
        for address in sorted(SOURCE_STICKS):
            setup = [(register, value) for stick, register, value in writes if stick == address][:6]
            self.assertEqual(setup, [BEGIN, (0x0B, 0x00), (0x09, 0x10), (0x0C, 0x01), (0x20, 0x50), END])
        dry_run.events.clear()
        sticks.frame(frame)
        self.assertEqual(sent(dry_run), [])
        changed = list(frame)
        changed[13] = (255, 2, 0)
        sticks.frame(changed)
        self.assertEqual(audit(dry_run.events), [(0x61, *BEGIN), (0x61, 0x53, 255), (0x61, 0x54, 2), (0x61, *END)])

    def test_a_failing_byte_is_tried_five_times_then_its_stick_is_rewritten(self):
        dry_run = Flaky(0x61, 0x55, failures=5)
        sticks = writer(dry_run)
        frame = [(25, 1, 0)] * ram.LIGHTS
        with self.assertLogs(level="WARNING"):
            sticks.frame(frame)
        attempts = [event for event in sent(dry_run) if event[1][0] == 0x61 and event[1][2] == 0x55]
        self.assertEqual(len(attempts), 5)
        audit(dry_run.events)
        dry_run.events.clear()
        sticks.frame(frame)
        writes = audit(dry_run.events)
        self.assertEqual({address for address, _, _ in writes}, {0x61, 0x62, 0x63})
        self.assertEqual(len([write for write in writes if write[0] == 0x61 and write[1] in SOURCE_COLOURS]), 36)

    def test_a_refused_write_stops_the_writer_for_good(self):
        dry_run = ram.DryRun()
        sticks = writer(dry_run)
        broken = [(25, 1, 0)] * ram.LIGHTS
        broken[5] = (256, 1, 0)
        with self.assertLogs(level="CRITICAL"):
            sticks.frame(broken)
        self.assertTrue(sticks.stopped)
        self.assertNotIn(256, [event[1][4] for event in sent(dry_run)])
        before = len(dry_run.events)
        sticks.frame([(25, 1, 0)] * ram.LIGHTS)
        self.assertEqual(len(dry_run.events), before)
        audit(dry_run.events, bracketed=False)

    def test_bus_trouble_skips_frames_then_waits_before_opening_again(self):
        opened = []

        def open_bus():
            opened.append(ram.DryRun(port=2))
            return ram.Bus(opened[-1], opened[-1])

        sticks = ram.Ram(open_bus=open_bus)
        frame = [(25, 1, 0)] * ram.LIGHTS
        now = [1000.0]
        with mock.patch.object(ram.time, "monotonic", lambda: now[0]), self.assertLogs(level="WARNING"):
            for _ in range(ram.FAILED_FRAMES_BEFORE_REOPEN + 5):
                sticks.frame(frame)
            self.assertEqual(len(opened), 1)
            now[0] += ram.REOPEN_SECONDS
            sticks.frame(frame)
        self.assertEqual(len(opened), 2)
        self.assertEqual([event for dry_run in opened for event in sent(dry_run)], [])

    def test_an_unavailable_driver_is_tried_again_later(self):
        tries = []

        def open_bus():
            tries.append(1)
            raise ram.BusUnavailable("PawnIO did not open")

        sticks = ram.Ram(open_bus=open_bus)
        with self.assertLogs(level="WARNING"):
            for _ in range(5):
                sticks.frame([(25, 1, 0)] * ram.LIGHTS)
        self.assertEqual(len(tries), 1)
        self.assertFalse(sticks.stopped)

    def test_malformed_frames_are_turned_away(self):
        sticks = writer(ram.DryRun())
        for frame in ([(25, 1, 0)] * 47, [(25, 1, 0)] * 47 + [(25, 1, 0, 0)], [(25, 1)] * ram.LIGHTS):
            with self.assertRaises(ValueError):
                sticks.show(frame)
        self.assertIsNone(sticks.latest)

    def test_the_ruby_scene_sends_only_listed_writes(self):
        dry_run = ram.DryRun()
        sticks = writer(dry_run)
        for frame in ruby_frames(3000):
            sticks.frame(frame)
        writes = audit(dry_run.events)
        self.assertFalse(sticks.stopped)
        self.assertGreater(len(writes), 1000)


class TestTheHold(unittest.TestCase):
    """How long one stick's update keeps the shared lock. Every other bus program waits for it, and the sensor library's
    newer versions (BlackSharp's lock from 2026-07-16 on) give up after 2 s and send anyway without checking that they
    got the lock (RAMSPDToolkit's I2CSMBusXfer), so a hold that long would let two programs drive the bus at once."""

    def run_frames(self, bus, count=3):
        sticks = writer(bus)
        with mock.patch.object(ram.time, "monotonic", lambda: bus.now), mock.patch.object(ram.time, "sleep", bus.sleep):
            for number in range(count):
                sticks.frame([(number, 255 - number, number)] * ram.LIGHTS)
        self.assertFalse(sticks.stopped)

    def assert_each_hold_ends_with_an_end(self, events):
        audit(events, bracketed=False)
        last = None
        for event in events:
            if event == ("lock",):
                last = None
            elif event[0] == TRANSFER:
                last = (event[1][2], event[1][4])
            elif event == ("unlock",) and last is not None:
                self.assertEqual(last, END)

    def test_a_dead_bus_keeps_the_lock_only_briefly(self):
        bus = TimedBus(good_seconds=0.001, failures=float("inf"))
        with self.assertLogs(level="WARNING"):
            self.run_frames(bus)
        self.assert_each_hold_ends_with_an_end(bus.events)
        self.assertLess(max(bus.holds), LONGEST_HOLD_SECONDS)

    def test_bytes_that_fail_four_times_keep_the_lock_only_briefly(self):
        bus = TimedBus(good_seconds=0.001, failures=4)
        with mock.patch.object(ram.logging, "warning"):
            self.run_frames(bus)
        self.assert_each_hold_ends_with_an_end(bus.events)
        self.assertLess(max(bus.holds), LONGEST_HOLD_SECONDS)

    def test_a_slow_healthy_bus_still_gets_whole_updates(self):
        bus = TimedBus(good_seconds=0.005)
        with self.assertNoLogs(level="WARNING"):
            self.run_frames(bus)
        writes = audit(bus.events)
        self.assertEqual(len([write for write in writes if write[1] in SOURCE_COLOURS]), 3 * 4 * 36)
        self.assertLess(max(bus.holds), LONGEST_HOLD_SECONDS)


class TestThePace(unittest.TestCase):
    @mock.patch.object(ram, "PAUSE_SECONDS", 0)
    def test_no_more_than_max_fps_frames_a_second(self):
        """Without the 3 ms pauses, so only the cap holds the writer back."""
        dry_run = ram.DryRun()
        sticks = writer(dry_run).start()
        stop = time.monotonic() + 1.0
        shown = 0
        while time.monotonic() < stop:
            shown += 1
            sticks.show([(shown % 256, 0, 0)] * ram.LIGHTS)
            time.sleep(0.001)
        sticks.stopped = True
        sticks.frame_ready.set()
        time.sleep(0.1)
        begins = [event for event in sent(dry_run) if (event[1][2], event[1][4]) == BEGIN and event[1][0] == 0x60]
        self.assertLessEqual(len(begins), MOST_FRAMES_A_SECOND + 2)
        self.assertGreater(len(begins), 5)


if __name__ == "__main__":
    unittest.main()
