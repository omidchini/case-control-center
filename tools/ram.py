"""SHELVED: DO NOT USE. Writing to the memory bus can corrupt the settings chips on the RAM sticks that the PC reads at
every start; a corrupt one can leave the PC unable to start until the stick is rewritten (OpenRGB issue 4934 collects
such reports for RGB programs). This writer's checks hold only for Kingston Fury DDR5 sticks at 0x60-0x63 on an AMD
chipset bus with the PawnIO and OpenRGB files pinned below; the wear of about 800 writes a second on the sticks' light
controllers is unknown. It was shelved once the RAM's own effect, set through OpenRGB, looked smooth: nothing needs
it. It runs only if settings.json says "ram": "direct", which no example or default does. Kept for the record and
its proofs (AGENTS.md, RAM safety).

The Kingston Fury RAM's 48 lights (4 sticks of 12) written straight over the memory bus the way SignalRGB's plugin
does, instead of through OpenRGB: its driver waits 10 ms after every changed colour byte, so the RAM moved only about
4 times a second while the rest of the room moved 20 times.

What may be written, and nothing else (SignalRGB's "Kingston Hyper Fury Ram.js" and OpenRGB's
KingstonFuryDRAMController):
  - only to the sticks' light controllers at 0x60-0x63, where OpenRGB found them ("PawnIO SMBus PIIX4 0, addresses
    [0x60,0x61,0x62,0x63]"); the settings chips the PC boots from (0x50-0x57) and every other address are refused;
  - register 0x08 with 0x53 (begin) or 0x44 (end); the setup both programs write: 0x0B=0x00, 0x09=0x10 (direct mode),
    0x0C=0x01, 0x20=0x50 (brightness 80); and the 36 colour registers 0x50-0x73 (red, green, blue of light 1 to 12);
  - single-byte writes only: never a read, never a search for devices.

How that is held to: every transfer passes `allowed` when it is asked for and `permitted` right before the driver
call, which also refuses any driver function but the three this needs. A transfer goes out only while this program
holds the lock all SMBus programs on Windows share (OpenRGB and the sensor library too), and only after reading, in
that same hold, that the chipset's bus switch points at port 0, where the sticks are; this program never moves the
switch. One stick's update keeps the lock at most MAX_HOLD_SECONDS plus one transfer and an end, so other programs
never wait long; the sensor library's newer versions send without the lock after waiting 2 s. The driver library and
the bus module (OpenRGB's copy) load only with the fingerprints they were reviewed with. A refused transfer is a bug
in this program, so the writer stops for good and logs it. tests/test_ram.py checks all 16.7 million address, register
and value combinations against the list above.

Usage, as admin: python ram.py checks the real driver without writing anything: it opens PawnIO with the reviewed
files, reads which controller it is on, and reads inside the shared lock which port the bus switch is on.
"""
import ctypes
import hashlib
import logging
import threading
import time
from contextlib import contextmanager
from ctypes import wintypes
from pathlib import Path

STICKS = (0x60, 0x61, 0x62, 0x63)
LIGHTS_PER_STICK = 12
LIGHTS = LIGHTS_PER_STICK * len(STICKS)
APPLY, BEGIN, END = 0x08, 0x53, 0x44
SETUP = ((0x0B, 0x00), (0x09, 0x10), (0x0C, 0x01), (0x20, 0x50))
FIXED = frozenset(((APPLY, BEGIN), (APPLY, END)) + SETUP)
FIRST_COLOUR = 0x50
COLOUR_REGISTERS = range(FIRST_COLOUR, FIRST_COLOUR + 3 * LIGHTS_PER_STICK)

XFER, PORT, IDENTITY = b"ioctl_smbus_xfer", b"ioctl_piix4_port_sel", b"ioctl_identity"
WRITE, BYTE_DATA = 0, 2
XFER_CELLS, XFER_OUT = 9, 5
ASK_PORT, STICKS_PORT = -1, 0
PIIX4, PRIMARY_BASE = int.from_bytes(b"PIIX4", "little"), 0x0B00

LIBRARY = Path(r"C:\Program Files\PawnIO\PawnIOLib.dll")
MODULE = Path(r"C:\Program Files\OpenRGB\SmbusPIIX4.bin")
FINGERPRINTS = {
    LIBRARY: "d71f62627d66983bb9f5b1c269f27bcd8c1b8a46e794377a6330f84c198f4443",
    MODULE: "91f9b4b1c39e3d399ce48477a89d8f6bd3e58a2241064a4daec3a1513dff56e5",
}
LOCK_NAME = "Global\\Access_SMBUS.HTP.Method"
WAIT_OBJECT_0, WAIT_ABANDONED = 0x0, 0x80
LOCK_WAIT_SECONDS = 0.2

PAUSE_SECONDS, RETRIES = 0.003, 4
MAX_HOLD_SECONDS = 0.25
MAX_FPS = 30
REPORT_SECONDS = 60
FAILED_FRAMES_BEFORE_REOPEN, REOPEN_SECONDS = 20, 30


class Refused(Exception):
    """A transfer outside the list above was asked for: a bug in this program."""


class BusUnavailable(Exception):
    """The bus can't be used safely right now (lock taken, switch moved, driver error); nothing was sent."""


class WriteFailed(BusUnavailable):
    """A byte was not acknowledged, after SignalRGB's retries."""


class LockHeldTooLong(WriteFailed):
    """A stick's update ran past MAX_HOLD_SECONDS inside the shared lock and was cut short."""


def allowed(address, register, value):
    """Whether one single-byte write is one of the few this module may send."""
    return (type(address) is int and type(register) is int and type(value) is int and address in STICKS
            and ((register, value) in FIXED or register in COLOUR_REGISTERS and 0 <= value <= 0xFF))


def permitted(function, cells):
    """The last check before the driver: the only calls this module makes, with the only inputs it may give them."""
    if not all(type(cell) is int for cell in cells):
        return False
    if function == XFER:
        return (len(cells) == XFER_CELLS and cells[1] == WRITE and cells[3] == BYTE_DATA and not any(cells[5:])
                and allowed(cells[0], cells[2], cells[4]))
    return (function, cells) in ((PORT, [ASK_PORT]), (IDENTITY, [0]))


def verified(path):
    """The file's bytes, if they are the ones reviewed."""
    data = path.read_bytes()
    if hashlib.sha256(data).hexdigest() != FINGERPRINTS[path]:
        raise BusUnavailable(f"{path} is not the reviewed version; the RAM is left alone until it is reviewed again")
    return data


def registers(colours):
    """The 36 colour bytes of each stick, in OpenRGB's order: light k is light k % 12 of stick k // 12."""
    if len(colours) != LIGHTS or any(len(colour) != 3 for colour in colours):
        raise ValueError(f"{LIGHTS} colours of red, green and blue expected, not {colours}")
    return [[value for colour in colours[first:first + LIGHTS_PER_STICK] for value in colour]
            for first in range(0, LIGHTS, LIGHTS_PER_STICK)]


class PawnIO:
    """The PawnIO driver with the AMD SMBus module, opened the way OpenRGB opens it (i2c_smbus_pawnio.cpp)."""

    def __init__(self):
        verified(LIBRARY)
        library = ctypes.WinDLL(str(LIBRARY))
        for name, arguments in (("pawnio_open", [ctypes.POINTER(wintypes.HANDLE)]),
                                ("pawnio_load", [wintypes.HANDLE, ctypes.c_char_p, ctypes.c_size_t]),
                                ("pawnio_execute", [wintypes.HANDLE, ctypes.c_char_p, ctypes.POINTER(ctypes.c_uint64),
                                                    ctypes.c_size_t, ctypes.POINTER(ctypes.c_uint64), ctypes.c_size_t,
                                                    ctypes.POINTER(ctypes.c_size_t)]),
                                ("pawnio_close", [wintypes.HANDLE])):
            getattr(library, name).argtypes, getattr(library, name).restype = arguments, ctypes.c_long
        self.library, self.handle = library, wintypes.HANDLE()
        module = verified(MODULE)
        status = library.pawnio_open(ctypes.byref(self.handle))
        if status:
            raise BusUnavailable(f"PawnIO did not open (0x{status & 0xFFFFFFFF:08X}); it needs admin")
        status = library.pawnio_load(self.handle, module, len(module))
        if status:
            self.close()
            raise BusUnavailable(f"PawnIO did not load the bus module (0x{status & 0xFFFFFFFF:08X})")

    def execute(self, function, cells, out_count):
        given = (ctypes.c_uint64 * len(cells))(*(cell % 2 ** 64 for cell in cells))
        out, returned = (ctypes.c_uint64 * out_count)(), ctypes.c_size_t()
        status = self.library.pawnio_execute(self.handle, function, given, len(cells), out, out_count,
                                             ctypes.byref(returned))
        return status, list(out)

    def close(self):
        self.library.pawnio_close(self.handle)


class SharedLock:
    """The lock every SMBus program on Windows takes around its transfers."""

    def __init__(self):
        self.kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        self.kernel32.CreateMutexW.argtypes = [ctypes.c_void_p, wintypes.BOOL, wintypes.LPCWSTR]
        self.kernel32.CreateMutexW.restype = wintypes.HANDLE
        self.kernel32.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
        self.kernel32.WaitForSingleObject.restype = wintypes.DWORD
        self.kernel32.ReleaseMutex.argtypes = self.kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
        self.handle = self.kernel32.CreateMutexW(None, False, LOCK_NAME)
        if not self.handle:
            raise BusUnavailable(f"the shared bus lock could not be opened ({ctypes.get_last_error()})")

    def acquire(self, seconds):
        return self.kernel32.WaitForSingleObject(self.handle, round(seconds * 1000)) in (WAIT_OBJECT_0, WAIT_ABANDONED)

    def release(self):
        self.kernel32.ReleaseMutex(self.handle)

    def close(self):
        self.kernel32.CloseHandle(self.handle)


class DryRun:
    """Stands in for the driver and the lock: touches no hardware, records every call, answers like the real ones."""

    def __init__(self, port=STICKS_PORT, identity=(PIIX4, PRIMARY_BASE, 0)):
        self.port, self.identity, self.events = port, list(identity), []

    def execute(self, function, cells, out_count):
        self.events.append((function, tuple(cells)))
        return 0, {IDENTITY: self.identity, PORT: [self.port]}.get(function, [0] * out_count)

    def acquire(self, seconds):
        self.events.append(("lock",))
        return True

    def release(self):
        self.events.append(("unlock",))

    def close(self):
        pass


class Bus:
    """The only way to the memory bus: single-byte writes from the list above, inside the shared lock, on port 0."""

    def __init__(self, driver, lock):
        self.driver, self.lock, self.holding, self.on_sticks_port = driver, lock, False, False
        status, identity = self._call(IDENTITY, [0], 3)
        if status or identity[:2] != [PIIX4, PRIMARY_BASE]:
            self.close()
            raise BusUnavailable("the bus module is not on AMD's primary SMBus controller")

    def _call(self, function, cells, out_count):
        if not permitted(function, cells):
            raise Refused(f"{function.decode()} {cells}")
        if function != IDENTITY and not self.holding:
            raise Refused(f"{function.decode()} outside the shared lock")
        if function == XFER and not self.on_sticks_port:
            raise Refused("a write before the bus switch was read as port 0")
        return self.driver.execute(function, cells, out_count)

    @contextmanager
    def held(self):
        """Holds the shared lock, and checks the bus switch points at the sticks' port before anything is sent."""
        if self.holding:
            raise Refused("the shared lock taken twice")
        if not self.lock.acquire(LOCK_WAIT_SECONDS):
            raise BusUnavailable("another program held the shared bus lock")
        try:
            self.holding = True
            status, port = self._call(PORT, [ASK_PORT], 1)
            if status:
                raise BusUnavailable(f"the bus switch could not be read (0x{status & 0xFFFFFFFF:08X})")
            if port[0] != STICKS_PORT:
                raise BusUnavailable(f"the bus switch is on port {port[0]}, not the sticks' port {STICKS_PORT}")
            self.on_sticks_port = True
            yield
        finally:
            self.holding = self.on_sticks_port = False
            self.lock.release()

    def write(self, address, register, value):
        """Whether the byte was acknowledged."""
        status, _ = self._call(XFER, [address, WRITE, register, BYTE_DATA, value, 0, 0, 0, 0], XFER_OUT)
        return status == 0

    def close(self):
        self.driver.close()
        self.lock.close()


def connect():
    driver = PawnIO()
    try:
        lock = SharedLock()
    except Exception:
        driver.close()
        raise
    return Bus(driver, lock)


class Ram:
    """Moves the sticks to the latest colours given, in a thread of its own, at most MAX_FPS times a second; each stick
    gets only its changed bytes, between a begin and an end, with SignalRGB's 3 ms pauses and retries."""

    def __init__(self, open_bus=connect):
        self.open_bus, self.bus, self.known, self.set_up = open_bus, None, {}, False
        self.latest, self.frame_ready = None, threading.Event()
        self.stopped, self.failed_frames, self.reopen_at = False, 0, 0.0

    def start(self):
        threading.Thread(target=self._run, daemon=True).start()
        return self

    def show(self, colours):
        registers(colours)
        self.latest = colours
        self.frame_ready.set()

    def _run(self):
        frames, longest, reported = 0, 0.0, time.monotonic()
        while not self.stopped:
            self.frame_ready.wait()
            self.frame_ready.clear()
            started = time.monotonic()
            self.frame(self.latest)
            frames, longest = frames + 1, max(longest, time.monotonic() - started)
            if started - reported >= REPORT_SECONDS:
                logging.info("ram: %.1f frames a second, longest %.0f ms", frames / (started - reported), longest * 1000)
                frames, longest, reported = 0, 0.0, started
            time.sleep(max(0.0, started + 1 / MAX_FPS - time.monotonic()))

    def frame(self, colours):
        """One step: opens the bus when due, sets the sticks up once, then sends each its changed bytes."""
        if self.stopped or not self.bus and time.monotonic() < self.reopen_at:
            return
        try:
            if not self.bus:
                self.bus, self.set_up = self.open_bus(), False
                self.known = {address: [None] * len(COLOUR_REGISTERS) for address in STICKS}
            if not self.set_up:
                for address in STICKS:
                    self._send(address, SETUP)
                self.set_up = True
                logging.info("ram: writing the Kingston Fury sticks directly")
            for address, values in zip(STICKS, registers(colours)):
                changed = [(FIRST_COLOUR + number, value) for number, (value, known)
                           in enumerate(zip(values, self.known[address])) if value != known]
                if changed:
                    self._send(address, changed)
        except (BusUnavailable, OSError) as reason:
            self._failed(reason)
            return
        except Exception:
            logging.critical("ram: stopped writing the RAM for good", exc_info=True)
            self.stopped = True
            self._close()
            return
        if self.failed_frames:
            logging.info("ram: works again after %s skipped frames", self.failed_frames)
            self.failed_frames = 0

    def _send(self, address, writes):
        """One begin ... end on one stick, inside one hold of the shared lock, cut short after MAX_HOLD_SECONDS: other
        programs wait for the lock, and newer versions of the sensor library send without it after 2 s."""
        known = self.known[address]
        with self.bus.held():
            deadline = time.monotonic() + MAX_HOLD_SECONDS
            try:
                self._write(address, APPLY, BEGIN, deadline)
                time.sleep(PAUSE_SECONDS)
                for register, value in writes:
                    self._write(address, register, value, deadline)
                    if register in COLOUR_REGISTERS:
                        known[register - FIRST_COLOUR] = value
            except WriteFailed:
                known[:] = [None] * len(known)
                self._write(address, APPLY, END, deadline, closing=True)
                raise
            self._write(address, APPLY, END, deadline, closing=True)
            time.sleep(PAUSE_SECONDS)

    def _write(self, address, register, value, deadline, closing=False):
        """One byte, with SignalRGB's retries while the hold has time left; an end always gets its first try."""
        for attempt in range(1 + RETRIES):
            if time.monotonic() > deadline and (attempt or not closing):
                raise LockHeldTooLong(f"0x{address:02X} gave up on register 0x{register:02X} after "
                                      f"{MAX_HOLD_SECONDS * 1000:.0f} ms in the shared bus lock")
            if attempt:
                time.sleep(PAUSE_SECONDS)
            if self.bus.write(address, register, value):
                return
        raise WriteFailed(f"0x{address:02X} did not take register 0x{register:02X} in {1 + RETRIES} tries")

    def _failed(self, reason):
        if not self.failed_frames:
            logging.warning("ram: frame skipped: %s", reason)
        self.failed_frames += 1
        if not self.bus or self.failed_frames % FAILED_FRAMES_BEFORE_REOPEN == 0:
            logging.warning("ram: %s frames in a row skipped, trying again in %s s", self.failed_frames,
                            REOPEN_SECONDS)
            self._close()
            self.reopen_at = time.monotonic() + REOPEN_SECONDS

    def _close(self):
        if self.bus:
            self.bus.close()
        self.bus = None


def check(open_bus=connect):
    """Opens the bus and reads the bus switch inside the shared lock; writes nothing."""
    bus = open_bus()
    try:
        with bus.held():
            pass
    finally:
        bus.close()
    return (f"PawnIO opened the reviewed files on AMD's primary SMBus controller (0x{PRIMARY_BASE:04X}) and the bus switch "
            f"is on port {STICKS_PORT}, where the sticks are; nothing was written")


if __name__ == "__main__":
    print(check())
