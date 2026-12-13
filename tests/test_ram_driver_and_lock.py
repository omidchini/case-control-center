"""Proof for the two layers test_ram.py replaces with ram.DryRun: the calls into PawnIOLib.dll and the Windows lock.
Nothing here touches hardware or the shared bus lock.

- The real PawnIO class (its argtypes, cell packing and sizes) runs against a stand-in PawnIOLib made of ctypes
  callbacks, so every call crosses a real ctypes boundary and is recorded exactly as the C library would receive it.
- The real SharedLock runs on real Windows mutexes, under a private name made up for each test, never the shared one.

Run from the repository: .venv\\Scripts\\python.exe -I -m unittest discover -s tests -v
"""
import ctypes
import random
import threading
import time
import unittest
import uuid
from ctypes import wintypes
from pathlib import Path
from unittest import mock

from setup_tools import TOOLS  # noqa: E402

import ram  # noqa: E402

OPENRGB = Path(r"C:\Program Files\OpenRGB\OpenRGB.exe")
SHARED_LOCK = "Global\\Access_SMBUS.HTP.Method"
HANDLE = 0x1234
TRANSFER, SWITCH, IDENTITY = b"ioctl_smbus_xfer", b"ioctl_piix4_port_sel", b"ioctl_identity"
FAILED = -0x3FFFFFFF

OPEN = ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.POINTER(wintypes.HANDLE))
LOAD = ctypes.WINFUNCTYPE(ctypes.c_long, wintypes.HANDLE, ctypes.c_char_p, ctypes.c_size_t)
EXECUTE = ctypes.WINFUNCTYPE(ctypes.c_long, wintypes.HANDLE, ctypes.c_char_p, ctypes.POINTER(ctypes.c_uint64),
                             ctypes.c_size_t, ctypes.POINTER(ctypes.c_uint64), ctypes.c_size_t,
                             ctypes.POINTER(ctypes.c_size_t))
CLOSE = ctypes.WINFUNCTYPE(ctypes.c_long, wintypes.HANDLE)


class StandInLibrary:
    """Stands in for PawnIOLib.dll: records every call as the C side receives it, and answers like the bus module."""

    def __init__(self, port=0):
        self.calls, self.port, self.holding = [], port, None
        self.pawnio_open, self.pawnio_load = OPEN(self._open), LOAD(self._load)
        self.pawnio_execute, self.pawnio_close = EXECUTE(self._execute), CLOSE(self._close)

    def _open(self, handle):
        handle[0] = HANDLE
        self.calls.append(("open",))
        return 0

    def _load(self, handle, blob, size):
        self.calls.append(("load", handle, size))
        return 0

    def _execute(self, handle, name, given, given_count, out, out_count, returned):
        self.calls.append(("execute", handle, name, [given[i] for i in range(given_count)], out_count, self.holding))
        values = {IDENTITY: [ram.PIIX4, ram.PRIMARY_BASE, 0x790B], SWITCH: [self.port]}.get(name, [0] * out_count)
        for i in range(min(out_count, len(values))):
            out[i] = values[i]
        returned[0] = out_count
        return 0

    def _close(self, handle):
        self.calls.append(("close", handle))
        return 0

    def executed(self):
        return [call[1:] for call in self.calls if call[0] == "execute"]


class StandInLock:
    """Tells the stand-in library which hold of the lock, if any, each call falls in."""

    def __init__(self, library):
        self.library, self.holds = library, 0

    def acquire(self, seconds):
        self.holds += 1
        self.library.holding = self.holds
        return True

    def release(self):
        self.library.holding = None

    def close(self):
        pass


def driver_on(library):
    """The real PawnIO class, with ctypes handing it the stand-in instead of the real PawnIOLib.dll."""
    real = ctypes.WinDLL
    with mock.patch.object(ram.ctypes, "WinDLL",
                           side_effect=lambda name, *rest, **keywords: library if "PawnIO" in str(name)
                           else real(name, *rest, **keywords)):
        return ram.PawnIO()


def bus_on(library):
    return ram.Bus(driver_on(library), StandInLock(library))


@unittest.skipUnless(ram.LIBRARY.exists() and ram.MODULE.exists(), "PawnIO or OpenRGB not installed")
class TestTheDriverCalls(unittest.TestCase):
    def run_frames(self, frames=40, **library):
        library = StandInLibrary(**library)
        bus = bus_on(library)
        sticks = ram.Ram(open_bus=lambda: bus)
        rng = random.Random(7)
        with mock.patch.object(ram.time, "sleep", lambda seconds: None):
            for _ in range(frames):
                sticks.frame([tuple(rng.randrange(256) for _ in range(3)) for _ in range(ram.LIGHTS)])
        self.assertFalse(sticks.stopped)
        return library

    def test_the_argument_types_are_pawniolib_hs(self):
        library = StandInLibrary()
        driver_on(library)
        cells = ctypes.POINTER(ctypes.c_uint64)
        self.assertEqual(library.pawnio_execute.argtypes, [wintypes.HANDLE, ctypes.c_char_p, cells, ctypes.c_size_t,
                                                           cells, ctypes.c_size_t, ctypes.POINTER(ctypes.c_size_t)])
        self.assertEqual(library.pawnio_open.argtypes, [ctypes.POINTER(wintypes.HANDLE)])
        self.assertEqual(library.pawnio_load.argtypes, [wintypes.HANDLE, ctypes.c_char_p, ctypes.c_size_t])
        self.assertEqual(library.pawnio_close.argtypes, [wintypes.HANDLE])

    def test_the_whole_reviewed_module_is_loaded(self):
        library = StandInLibrary()
        driver_on(library)
        self.assertEqual(library.calls, [("open",), ("load", HANDLE, ram.MODULE.stat().st_size)])

    def test_every_call_the_library_receives_is_on_the_list(self):
        executed = self.run_frames().executed()
        self.assertGreater(len([call for call in executed if call[1] == TRANSFER]), 1000)
        for handle, function, cells, out_count, holding in executed:
            self.assertEqual(handle, HANDLE)
            if function == IDENTITY:
                self.assertEqual((cells, out_count, holding), ([0], 3, None))
            elif function == SWITCH:
                self.assertEqual((cells, out_count), ([2 ** 64 - 1], 1))
                self.assertIsNotNone(holding)
            else:
                self.assertEqual(function, TRANSFER)
                self.assertEqual((len(cells), out_count), (9, 5))
                self.assertEqual((cells[1], cells[3], cells[5:]), (0, 2, [0, 0, 0, 0]))
                self.assertTrue(ram.allowed(cells[0], cells[2], cells[4]), cells)
                self.assertIsNotNone(holding)

    def test_each_hold_reads_the_switch_before_its_first_transfer(self):
        read = set()
        for _, function, _, _, holding in self.run_frames().executed():
            if function == SWITCH:
                read.add(holding)
            elif function == TRANSFER:
                self.assertIn(holding, read)

    def test_a_switch_on_another_port_lets_no_transfer_through(self):
        with self.assertLogs(level="WARNING"):
            library = self.run_frames(frames=5, port=2)
        self.assertEqual([call for call in library.executed() if call[1] == TRANSFER], [])

    def test_the_check_reaches_the_library_with_two_reads_and_closes(self):
        library = StandInLibrary()
        ram.check(open_bus=lambda: bus_on(library))
        self.assertEqual([call[1] for call in library.executed()], [IDENTITY, SWITCH])
        self.assertEqual(library.calls[-1], ("close", HANDLE))


class TestTheWindowsLock(unittest.TestCase):
    def setUp(self):
        patcher = mock.patch.object(ram, "LOCK_NAME", f"Local\\case-control-center-test-{uuid.uuid4()}")
        patcher.start()
        self.addCleanup(patcher.stop)

    @staticmethod
    def in_another_thread(work):
        result = []
        thread = threading.Thread(target=lambda: result.append(work()))
        thread.start()
        thread.join()
        return result[0]

    def test_the_name_is_the_one_the_other_bus_programs_use(self):
        source = (TOOLS / "ram.py").read_text(encoding="utf-8")
        self.assertEqual(source.count('LOCK_NAME = "Global\\\\Access_SMBUS.HTP.Method"'), 1)
        if OPENRGB.exists():
            self.assertIn(SHARED_LOCK.encode("ascii"), OPENRGB.read_bytes())

    def test_a_lock_held_elsewhere_is_not_taken(self):
        holder = ram.SharedLock()
        self.assertTrue(holder.acquire(0.2))
        started = time.monotonic()
        self.assertFalse(self.in_another_thread(lambda: ram.SharedLock().acquire(0.2)))
        self.assertGreaterEqual(time.monotonic() - started, 0.15)
        holder.release()
        self.assertTrue(self.in_another_thread(lambda: ram.SharedLock().acquire(0.2)))

    def test_an_abandoned_lock_counts_as_taken(self):
        self.in_another_thread(lambda: ram.SharedLock().acquire(0.2))
        self.assertTrue(ram.SharedLock().acquire(0.2))

    def test_a_closed_lock_is_not_taken(self):
        lock = ram.SharedLock()
        lock.close()
        self.assertFalse(lock.acquire(0.2))


if __name__ == "__main__":
    unittest.main()
