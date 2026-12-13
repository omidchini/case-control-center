"""Keeps the live display running, since it now also steers the case fans: starts it, and restarts it when it exits or
stops checking in for QUIET_LIMIT_SECONDS (a line on its standard output after each sensor reading and fan setting,
heard here in memory).

The scheduled task 'Case control center' starts this in place of live_display.py. Restarts come quickly at first and slower
when the display keeps failing, so a lasting fault doesn't make it flap. Writes logs\\watchdog.log.
When the watchdog ends, also when the task is stopped, the display notices through its standard input and stops
cleanly after its current picture.
"""
import logging
import logging.handlers
import subprocess
import sys
import threading
import time
from pathlib import Path

TOOLS = Path(__file__).resolve().parent
LOGS = TOOLS.parent / "logs"
START_SECONDS, QUIET_LIMIT_SECONDS, CHECK_SECONDS = 60, 30, 2
RESTART_DELAYS = (2, 5, 15, 60, 300)
STEADY_SECONDS = 600
CREATE_NO_WINDOW = 0x8000000


class CheckIns:
    """The display's check-ins, one line each on the pipe that is its standard output."""

    def __init__(self, pipe):
        self.last = None
        threading.Thread(target=self._hear, args=(pipe,), daemon=True).start()

    def _hear(self, pipe):
        for _ in pipe:
            self.last = time.monotonic()

    def quiet_for(self):
        return float("inf") if self.last is None else time.monotonic() - self.last


def supervise(display, check_ins):
    """Waits until the display exits, or kills it once it has stopped checking in; returns how it ended."""
    started = time.monotonic()
    while display.poll() is None:
        time.sleep(CHECK_SECONDS)
        if time.monotonic() - started >= START_SECONDS and check_ins.quiet_for() >= QUIET_LIMIT_SECONDS:
            subprocess.run(["taskkill", "/T", "/F", "/PID", str(display.pid)], capture_output=True,
                           creationflags=CREATE_NO_WINDOW)
            display.wait()
            return f"stopped by the watchdog: no check-in for {QUIET_LIMIT_SECONDS} s"
    return f"exited with code {display.returncode}"


def main():
    failures = 0
    while True:
        started = time.monotonic()
        display = subprocess.Popen([sys.executable, "live_display.py", "--stop-with-watchdog"], cwd=TOOLS,
                                   stdin=subprocess.PIPE, stdout=subprocess.PIPE)
        logging.info("display started, process %s", display.pid)
        ended = supervise(display, CheckIns(display.stdout))
        failures = 0 if time.monotonic() - started >= STEADY_SECONDS else failures + 1
        delay = RESTART_DELAYS[min(failures, len(RESTART_DELAYS) - 1)]
        logging.warning("display %s; restarting in %s s", ended, delay)
        time.sleep(delay)


if __name__ == "__main__":
    LOGS.mkdir(exist_ok=True)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s",
                        handlers=[logging.handlers.RotatingFileHandler(LOGS / "watchdog.log", maxBytes=200_000,
                                                                       backupCount=1, encoding="utf-8")])
    try:
        main()
    except BaseException:
        logging.exception("watchdog stopped")
        raise
