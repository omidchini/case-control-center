"""The case control center's main program: reads the sensors, steers the case fans when settings.json asks for it,
runs the room lights (lights.py) and hands the values to the screen link once a second; as a fallback it can also
send the dials as pictures at every step of the lights.

Usage, as admin (the sensors need it): python live_display.py [--fps N] [--seconds N]
  --fps sets the lights' steps and pictures per second, capped at 30, the highest rate tested as pictures: about
  120 pictures per second froze the screen's display program until the screen was replugged. --seconds ends the run.

Normally the scheduled task 'Case control center' starts it hidden at Windows start (see the README). It writes events,
warnings and errors to logs\\live-display.log, each line through to the disk at once; with the readings on
(tools\\screen_switch.py readings on) also a line of readings every 10 seconds, each value's lowest and highest, and
a line of its own timings once a minute there, and with the detailed logs on (tools\\screen_switch.py log on) those
lines plus every new picture's number, size and sending time to logs\\pictures.log. It waits for the screen when it
is unplugged or the PC sleeps.
The weather place, Home Assistant's address and rooms, and the Govee bars' address come from settings.json.
"""
import argparse
import collections
import ctypes
from ctypes import wintypes
import io
import logging
import logging.handlers
import os
import queue
import subprocess
import sys
import threading
import time
from datetime import datetime
from pathlib import Path

import usb.core

import layout
from fans import STEER, CaseFans
from lights import Lights
from screen import Screen
import screen_link
from sensors import CASE_FANS_BACK_TO_FRONT, Sensors
from watchdog import CREATE_NO_WINDOW
from home import Home
from weather import Weather

JPEG_QUALITY = 85
VALUES_EVERY_SECONDS, STOP_SECONDS = 1, 5
MAX_FPS = 30
RECONNECT_SECONDS = 5
REPORT_SECONDS = 60
READINGS_SECONDS = 10
CHECK_SECONDS = 5
LOG = Path(__file__).resolve().parent.parent / "logs" / "live-display.log"
LOG_BYTES, LOG_BACKUPS = 5_000_000, 3
PICTURES_LOG = LOG.with_name("pictures.log")
PICTURES_LOG_BYTES, PICTURES_LOG_BACKUPS = 5_000_000, 3
PICTURES = logging.getLogger("pictures")
ABOVE_NORMAL_PRIORITY_CLASS = 0x8000
ONE_DISPLAY = "Local\\case-control-center-display"
LAST_DISPLAY_WAIT_SECONDS = 30
WAIT_TIMEOUT = 0x102
JOB_EXTENDED_LIMITS, KILL_ON_JOB_CLOSE, BREAKAWAY_OK = 9, 0x2000, 0x800


class Timer:
    """How often a step ran, with its average and longest time, for the log."""

    def __init__(self):
        self.count, self.total, self.longest = 0, 0.0, 0.0

    def add(self, seconds):
        self.count, self.total, self.longest = self.count + 1, self.total + seconds, max(self.longest, seconds)

    def __str__(self):
        average = self.total / self.count if self.count else 0.0
        return f"{average * 1000:.0f} ms average, {self.longest * 1000:.0f} ms longest"


class Spans:
    """Each value's lowest and highest reading since the last readings line, so no peak between two lines is lost."""

    def __init__(self):
        self.lows, self.highs = {}, {}

    def add(self, values):
        for key, value in values.items():
            if value is not None:
                self.lows[key] = min(value, self.lows.get(key, value))
                self.highs[key] = max(value, self.highs.get(key, value))

    def shown(self, key, unit, digits=0):
        if key not in self.lows:
            return "-"
        low, high = (layout.shown(ends[key], "", digits) for ends in (self.lows, self.highs))
        return f"{low}{unit}" if low == high else f"{low}–{high}{unit}"


class DiskLog(logging.handlers.RotatingFileHandler):
    """A rotating log that pushes every line through to the disk at once, so the lines before a sudden restart
    survive it instead of dying in Windows' write cache."""

    def flush(self):
        with self.lock:
            super().flush()
            if self.stream:
                os.fsync(self.stream.fileno())


class Dials:
    """Reads the sensors, steers the case fans and redraws the dials once a second in the background, so the lights
    never wait for it. Checks in with the watchdog after each fan setting and publishes the values for the screen's own
    dials (see screen_link.py), both in memory."""

    def __init__(self, publish, check_in):
        self.publish, self.check_in = publish, check_in
        self.sensors = Sensors()
        self.case_fans = CaseFans(self.sensors) if STEER else None
        if not STEER:
            logging.info("case fans left to the BIOS: settings.json's fans don't ask for steering")
        self.weather, self.home = Weather(), Home()
        self.reading, self.drawing = Timer(), Timer()
        self.spans, self.noted_at = Spans(), time.perf_counter()
        self.values = {}
        self.history = collections.deque(maxlen=layout.CHART_STEPS * layout.CHART_STEP_SECONDS)
        self.layer = self.redraw()
        self.stopping = threading.Event()
        self.drawer = threading.Thread(target=self._keep_drawing, daemon=True)
        self.drawer.start()

    def stop(self):
        """Ends the background reading before the fans are parked, so no later reading puts them back on their curve."""
        self.stopping.set()
        self.drawer.join(STOP_SECONDS)
        if self.drawer.is_alive():
            logging.warning("reading the sensors is still busy after %s s; parking the fans anyway", STOP_SECONDS)
        if self.case_fans:
            self.case_fans.park()

    def redraw(self):
        started = self.drawn_at = time.perf_counter()
        self.values = self.sensors.read()
        self.spans.add(self.values)
        if self.case_fans:
            self.case_fans.steer(self.values)
        self.check_in()
        read = time.perf_counter()
        self.history.append(layout.remembered(self.values, time.time()))
        weather, home = self.weather.current(), self.home.current()
        layer = layout.draw(self.values, self.history, home, weather, datetime.now())
        try:
            self.publish(screen_link.values_text(self.values, home, weather))
        except (TypeError, ValueError):
            logging.exception("handing the values to the screen's own dials failed")
        self.reading.add(read - started)
        self.drawing.add(time.perf_counter() - read)
        return layer

    def _keep_drawing(self):
        while not self.stopping.wait(max(0.0, VALUES_EVERY_SECONDS - (time.perf_counter() - self.drawn_at))):
            try:
                self.layer = self.redraw()
                self.note_readings_when_due()
            except Exception:
                logging.exception("reading the sensors or drawing the dials failed")

    def note_readings_when_due(self):
        if time.perf_counter() - self.noted_at >= READINGS_SECONDS:
            self.note_readings()

    def note_readings(self):
        span = self.spans.shown
        case_fans = ", ".join(f"{place.lower()} {span(fan + ' rpm', ' rpm')} at {span(fan + ' duty', ' %')}"
                              for place, fan in CASE_FANS_BACK_TO_FRONT.items())
        logging.log(readings_level(),
                    "readings of the last %.0f s, lowest to highest: CPU load %s, busiest core %s, clock %s, "
                    "power %s, %s, core %s, fan %s at %s; GPU load %s, clock %s, power %s, %s, hot spot %s; "
                    "pump %s; case fans %s; board: 12 V supply %s, 5 V supply %s, system %s, VRM %s, PCIe x1 %s; "
                    "hottest memory stick %s",
                    time.perf_counter() - self.noted_at,
                    span("cpu_load", " %"), span("cpu_busiest_core", " %"), span("cpu_clock", " MHz"),
                    span("cpu_power", " W"), span("cpu_temp", " °C"), span("cpu_core_voltage", " V", 3),
                    span("cpu_fan", " rpm"), span("cpu_fan_duty", " %"), span("gpu_load", " %"),
                    span("gpu_clock", " MHz"),
                    span("gpu_power", " W"), span("gpu_temp", " °C"), span("gpu_hotspot", " °C"),
                    span("pump", " rpm"), case_fans, span("supply_12v", " V", 2), span("supply_5v", " V", 2),
                    span("system_temp", " °C"), span("vrm_temp", " °C"), span("pcie_temp", " °C"),
                    span("ram_hottest_temp", " °C"))
        self.spans, self.noted_at = Spans(), time.perf_counter()

    def report(self, gaps, seconds):
        logging.log(readings_level(),
                    "last %.0f s: %.1f frames per second, gap between frames %s; reading sensors %s; drawing dials %s",
                    seconds, gaps.count / seconds, gaps, self.reading, self.drawing)
        self.reading, self.drawing = Timer(), Timer()


def readings_level():
    """Kept on disk while the readings are on, to track down sudden restarts; else only with the detailed logs."""
    return logging.INFO if screen_link.readings_wanted() else logging.DEBUG


class ScreenLink:
    """Runs the screen link (screen_link.py), which carries the values to the screen's own dials, alongside the
    display, and starts it again when it ends; hands it the values on its standard input, so they never touch the
    disk. The watchdog ends it with the display."""

    def __init__(self):
        self.waiting = queue.Queue(maxsize=1)
        self.process = self._start()
        threading.Thread(target=self._hand_over, daemon=True).start()

    @staticmethod
    def _start():
        """Its standard output stays off the watchdog's pipe, where only the display checks in."""
        return subprocess.Popen([sys.executable, "screen_link.py"], cwd=Path(__file__).resolve().parent,
                                stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, creationflags=CREATE_NO_WINDOW)

    def send(self, text):
        """Keeps only the newest values: a busy or restarting link misses a second, and never holds up the fans."""
        try:
            self.waiting.get_nowait()
        except queue.Empty:
            pass
        self.waiting.put_nowait(text)

    def _hand_over(self):
        while True:
            text = self.waiting.get()
            try:
                self.process.stdin.write(text.encode("utf-8") + b"\n")
                self.process.stdin.flush()
            except (OSError, ValueError):
                pass

    def keep_running(self):
        if self.process.poll() is not None:
            logging.warning("screen link exited with code %s; starting it again", self.process.returncode)
            self.process = self._start()

    def stop(self):
        """Ends the whole tree: the project's python.exe starts the real Python as a child, which holds the port."""
        subprocess.run(["taskkill", "/T", "/F", "/PID", str(self.process.pid)], capture_output=True,
                       creationflags=CREATE_NO_WINDOW)
        self.process.wait(STOP_SECONDS)


def connect():
    waiting = False
    while True:
        try:
            screen = Screen()
        except Exception as error:
            if not waiting:
                logging.warning("%s; trying again every %s seconds", error, RECONNECT_SECONDS)
                waiting = True
            time.sleep(RECONNECT_SECONDS)
            continue
        if (screen.width, screen.height) != (layout.WIDTH, layout.HEIGHT):
            raise SystemExit(f"the layout is for {layout.WIDTH} x {layout.HEIGHT}, "
                             f"the screen is {screen.width} x {screen.height}")
        logging.info("screen connected")
        return screen


def picture(layer):
    image = layout.backdrop().copy()
    image.paste(layer, (0, 0), layer)
    jpeg = io.BytesIO()
    image.save(jpeg, "JPEG", quality=JPEG_QUALITY)
    return jpeg.getvalue()


def check_in_with(pipe):
    """One line on the watchdog's pipe per fan setting: the watchdog restarts the display once they stop."""
    def check_in():
        try:
            pipe.write(b"\n")
            pipe.flush()
        except (OSError, ValueError):
            pass
    return check_in


def watchdog_gone():
    """Set once the pipe the watchdog holds on standard input closes, which happens however the watchdog ends. The
    display then stops between pictures: a picture cut off halfway left the screen black until its power was cut."""
    gone = threading.Event()
    threading.Thread(target=lambda: (sys.stdin.buffer.read(), gone.set()), daemon=True).start()
    return gone


def wait_for_the_last_display(name=ONE_DISPLAY, seconds=LAST_DISPLAY_WAIT_SECONDS):
    """Waits until a display started earlier has parked the fans and ended: one that opened the sensors while the
    last one was still parking found none of the board's fan sensors. Holds the lock until this process ends."""
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.CreateMutexW.restype = wintypes.HANDLE
    kernel32.CreateMutexW.argtypes = (wintypes.LPVOID, wintypes.BOOL, wintypes.LPCWSTR)
    kernel32.WaitForSingleObject.restype = wintypes.DWORD
    kernel32.WaitForSingleObject.argtypes = (wintypes.HANDLE, wintypes.DWORD)
    lock = kernel32.CreateMutexW(None, False, name)
    if not lock:
        logging.warning("could not make the one-display lock, error %s", ctypes.get_last_error())
        return lock
    started = time.monotonic()
    if kernel32.WaitForSingleObject(lock, int(seconds * 1000)) == WAIT_TIMEOUT:
        logging.warning("the last display still runs after %s s; starting anyway", seconds)
    elif time.monotonic() - started >= 0.1:
        logging.info("waited %.1f s for the last display to end", time.monotonic() - started)
    return lock


def main(fps, seconds, stopping, check_in):
    wait_for_the_last_display()
    link = ScreenLink()
    try:
        dials = Dials(link.send, check_in)
        try:
            show(dials, Lights(), connect(), link, fps, seconds, stopping)
        finally:
            dials.stop()
    finally:
        link.stop()


def show(dials, lights, screen, link, fps, seconds, stopping):
    """Steps the lights fps times a second and, while "screen": {"pictures": ...} in settings.json is on, sends the
    screen the current picture at each step; the screen's own dials draw over them. At one picture a second the
    screen's picture program leaked memory until Linux killed it after about 36 minutes; at 20 a second it ran for
    hours."""
    start = reported = previous = checked = time.perf_counter()
    gaps, shown, jpeg, pictures = Timer(), None, None, screen_link.pictures_wanted() is not False
    while (seconds is None or time.perf_counter() - start < seconds) and not stopping.is_set():
        tick = time.perf_counter()
        gaps.add(tick - previous)
        previous = tick
        lights.show()
        if tick - checked >= CHECK_SECONDS:
            link.keep_running()
            logging.getLogger().setLevel(detail_level())
            wanted = screen_link.pictures_wanted()
            if wanted is not None and wanted != pictures:
                logging.info("pictures to the screen %s", "on" if wanted else "off")
                pictures = wanted
            checked = tick
        if tick - reported >= REPORT_SECONDS:
            dials.report(gaps, tick - reported)
            gaps, reported = Timer(), tick
        if pictures:
            layer = dials.layer
            new = layer is not shown
            if new:
                jpeg, shown = picture(layer), layer
            try:
                sending = time.perf_counter()
                screen.show_jpeg(jpeg)
                if new:
                    PICTURES.debug("picture %s: %s bytes, sent in %.1f ms", screen.frame_id, f"{len(jpeg):,}",
                                  (time.perf_counter() - sending) * 1000)
            except usb.core.USBError as error:
                logging.warning("screen lost: %s", error)
                screen.close()
                screen = connect()
        time.sleep(max(0.0, 1 / fps - (time.perf_counter() - tick)))
    dials.report(gaps, time.perf_counter() - reported)


def raise_priority():
    """The scheduled task starts programs below normal priority, where a busy CPU stalled the display for seconds."""
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.GetCurrentProcess.restype = wintypes.HANDLE
    kernel32.SetPriorityClass.argtypes = (wintypes.HANDLE, wintypes.DWORD)
    if not kernel32.SetPriorityClass(kernel32.GetCurrentProcess(), ABOVE_NORMAL_PRIORITY_CLASS):
        logging.warning("could not raise the priority, error %s", ctypes.get_last_error())


class JobBasicLimits(ctypes.Structure):
    _fields_ = [("per_process_user_time", ctypes.c_int64), ("per_job_user_time", ctypes.c_int64),
                ("flags", wintypes.DWORD), ("minimum_working_set", ctypes.c_size_t),
                ("maximum_working_set", ctypes.c_size_t), ("active_processes", wintypes.DWORD),
                ("affinity", ctypes.c_size_t), ("priority_class", wintypes.DWORD), ("scheduling_class", wintypes.DWORD)]


class JobExtendedLimits(ctypes.Structure):
    _fields_ = [("basic", JobBasicLimits), ("io_counters", ctypes.c_uint64 * 6), ("memory", ctypes.c_size_t * 4)]


def end_helpers_with_this_process():
    """Puts this process in a Windows job that ends every program it starts as soon as it ends, however it ends: a
    display that crashed left its screen link holding the screen's port. Programs started with
    CREATE_BREAKAWAY_FROM_JOB, as OpenRGB is, stay outside. The job stays open until this process ends."""
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.CreateJobObjectW.restype = wintypes.HANDLE
    kernel32.GetCurrentProcess.restype = wintypes.HANDLE
    kernel32.SetInformationJobObject.argtypes = (wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD)
    kernel32.AssignProcessToJobObject.argtypes = (wintypes.HANDLE, wintypes.HANDLE)
    job, limits = kernel32.CreateJobObjectW(None, None), JobExtendedLimits()
    limits.basic.flags = KILL_ON_JOB_CLOSE | BREAKAWAY_OK
    if not (job and kernel32.SetInformationJobObject(job, JOB_EXTENDED_LIMITS, ctypes.byref(limits),
                                                     ctypes.sizeof(limits))
            and kernel32.AssignProcessToJobObject(job, kernel32.GetCurrentProcess())):
        logging.warning("the screen link may outlive this display: no job, error %s", ctypes.get_last_error())


def detail_level():
    return logging.DEBUG if screen_link.logging_wanted() else logging.INFO


def start_logging():
    LOG.parent.mkdir(exist_ok=True)
    handlers = [DiskLog(LOG, maxBytes=LOG_BYTES, backupCount=LOG_BACKUPS, encoding="utf-8")]
    if sys.stderr:
        handlers.append(logging.StreamHandler())
    logging.basicConfig(level=detail_level(), format="%(asctime)s %(levelname)s %(message)s", handlers=handlers)
    pictures = logging.handlers.RotatingFileHandler(PICTURES_LOG, maxBytes=PICTURES_LOG_BYTES,
                                                    backupCount=PICTURES_LOG_BACKUPS, encoding="utf-8", delay=True)
    pictures.setFormatter(logging.Formatter("%(asctime)s %(message)s"))
    PICTURES.addHandler(pictures)
    PICTURES.propagate = False


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--fps", type=float, default=20)
    parser.add_argument("--seconds", type=float)
    parser.add_argument("--stop-with-watchdog", action="store_true",
                        help="check in with the watchdog on standard output; stop between pictures once its pipe on "
                             "standard input closes")
    arguments = parser.parse_args()
    if not 0 < arguments.fps <= MAX_FPS:
        parser.error(f"--fps must be above 0 and at most {MAX_FPS}")
    start_logging()
    raise_priority()
    end_helpers_with_this_process()
    logging.info("live display starting at %s frames per second", arguments.fps)
    try:
        stopping = watchdog_gone() if arguments.stop_with_watchdog else threading.Event()
        watched = arguments.stop_with_watchdog and sys.stdout
        main(arguments.fps, arguments.seconds, stopping, check_in_with(sys.stdout.buffer) if watched else lambda: None)
        if stopping.is_set():
            logging.info("live display stopped after its last picture: the watchdog has ended")
    except BaseException:
        logging.exception("live display stopped")
        raise
