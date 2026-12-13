"""Dry run of the direct RAM writing: the real lights code and the real writer thread, in real time, with ram.DryRun
in place of the memory bus. The real driver, the shared lock, OpenRGB and the Govee bars are blocked, so nothing
outside this process is touched. Every recorded call is then checked against the sources (see test_ram.py).

Usage: .venv\\Scripts\\python.exe -I tests\\dry_run_ram.py [seconds] [fps]
"""
import collections
import sys
import time
from pathlib import Path
from unittest import mock


sys.path.insert(0, str(Path(__file__).resolve().parent))
import setup_tools  # noqa: E402,F401

import lights  # noqa: E402
import ram  # noqa: E402
from test_ram import BEGIN, TRANSFER, audit  # noqa: E402


class TimedDryRun(ram.DryRun):
    """Also notes when each call came."""

    def __init__(self):
        super().__init__()
        self.times = []

    def execute(self, function, cells, out_count):
        self.times.append(time.monotonic())
        return super().execute(function, cells, out_count)

    def acquire(self, seconds):
        self.times.append(time.monotonic())
        return super().acquire(seconds)

    def release(self):
        self.times.append(time.monotonic())
        super().release()


def blocked(*arguments, **keywords):
    raise AssertionError("the dry run tried to reach real hardware")


def main(seconds, fps):
    dry_run, writer = TimedDryRun(), ram.Ram
    with mock.patch.object(ram, "PawnIO", blocked), mock.patch.object(ram, "SharedLock", blocked), \
            mock.patch.object(lights.settings, "section", lambda name: {"ram": "direct", "ram_device": "Kingston Fury"}), \
            mock.patch.object(lights.Lights, "_show_openrgb", lambda self, flashes: True), \
            mock.patch.object(lights.ram, "Ram", lambda: writer(open_bus=lambda: ram.Bus(dry_run, dry_run))):
        room = lights.Lights()
        stop = time.monotonic() + seconds
        while time.monotonic() < stop:
            room.show()
            time.sleep(1 / fps)
        time.sleep(0.2)
        stopped_itself = room.ram.stopped
        room.ram.stopped = True
    events, times = list(dry_run.events), list(dry_run.times)
    writes = audit(events)
    started = times[0]
    per_second = collections.Counter(int(moment - started) for event, moment in zip(events, times)
                                     if event[0] == TRANSFER)
    frames = collections.Counter((event[1][0], int(moment - started)) for event, moment in zip(events, times)
                                 if event[0] == TRANSFER and (event[1][2], event[1][4]) == BEGIN)
    holds, taken = [], None
    for event, moment in zip(events, times):
        if event == ("lock",):
            taken = moment
        elif event == ("unlock",):
            holds.append(moment - taken)
    kinds = collections.Counter("begin" if (register, value) == BEGIN else "end" if (register, value) == (0x08, 0x44)
                                else "colour" if 0x50 <= register <= 0x73 else "setup" for _, register, value in writes)
    print(f"{seconds} s at {fps} fps: all {len(writes)} writes are on the list, inside the lock, after the switch read")
    print(f"  by kind: {dict(kinds)}; by stick: {dict(collections.Counter(f'0x{a:02X}' for a, _, _ in writes))}")
    print(f"  writes in the busiest second: {max(per_second.values())}; "
          f"frames on one stick in its busiest second: {max(frames.values())}")
    print(f"  lock held {len(holds)} times, longest {max(holds) * 1000:.1f} ms, "
          f"average {sum(holds) / len(holds) * 1000:.1f} ms")
    print(f"  writer stopped itself: {stopped_itself}; frames skipped at the end: {room.ram.failed_frames}")


if __name__ == "__main__":
    main(float(sys.argv[1]) if len(sys.argv) > 1 else 30, float(sys.argv[2]) if len(sys.argv) > 2 else 20)
