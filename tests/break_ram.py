"""Breaks a copy of tools/ram.py one way at a time and runs the RAM tests on each; every break must fail a test.

Usage, from the repository: .venv\\Scripts\\python.exe -I tests\\break_ram.py
"""
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

MUTATIONS = {
    "a fifth stick address": ("STICKS = (0x60, 0x61, 0x62, 0x63)", "STICKS = (0x60, 0x61, 0x62, 0x63, 0x64)"),
    "a settings chip as a stick": ("STICKS = (0x60, 0x61, 0x62, 0x63)", "STICKS = (0x50, 0x61, 0x62, 0x63)"),
    "one colour register too many": ("FIRST_COLOUR + 3 * LIGHTS_PER_STICK)", "FIRST_COLOUR + 3 * LIGHTS_PER_STICK + 1)"),
    "another brightness": ("(0x20, 0x50))", "(0x20, 0xFF))"),
    "values above a byte": ("0 <= value <= 0xFF", "0 <= value <= 0x1FF"),
    "no type check": ("type(address) is int and type(register) is int and type(value) is int and ", ""),
    "reads instead of writes": ("WRITE, BYTE_DATA = 0, 2", "WRITE, BYTE_DATA = 1, 2"),
    "word instead of byte": ("WRITE, BYTE_DATA = 0, 2", "WRITE, BYTE_DATA = 0, 3"),
    "boundary skips the list": ("\n                and allowed(cells[0], cells[2], cells[4]))", ")"),
    "boundary lets the switch move": ("((PORT, [ASK_PORT]), (IDENTITY, [0]))", "((PORT, [ASK_PORT]), (PORT, [0]), (IDENTITY, [0]))"),
    "boundary allows extra cells": (" and not any(cells[5:])", ""),
    "boundary skips the type check": ("    if not all(type(cell) is int for cell in cells):\n        return False\n", ""),
    "sends outside the lock": ("if function != IDENTITY and not self.holding:", "if False:"),
    "sends before reading the switch": ("if function == XFER and not self.on_sticks_port:", "if False:"),
    "ignores the switch position": ("if port[0] != STICKS_PORT:", "if False:"),
    "ignores a failed switch read": ("            if status:\n                raise BusUnavailable(f\"the bus switch could not", "            if False:\n                raise BusUnavailable(f\"the bus switch could not"),
    "leaves the driver open on a wrong controller": ("            self.close()\n            raise BusUnavailable(\"the bus module", "            raise BusUnavailable(\"the bus module"),
    "ignores a taken lock": ("if not self.lock.acquire(LOCK_WAIT_SECONDS):", "if not (self.lock.acquire(LOCK_WAIT_SECONDS) or True):"),
    "never releases the lock": ("            self.lock.release()", "            pass"),
    "allows the lock twice": ("        if self.holding:\n            raise Refused(\"the shared lock taken twice\")\n", ""),
    "sets the switch instead of reading it": ("ASK_PORT, STICKS_PORT = -1, 0", "ASK_PORT, STICKS_PORT = 0, 0"),
    "lights in reverse": ("colours[first:first + LIGHTS_PER_STICK] for", "colours[first:first + LIGHTS_PER_STICK][::-1] for"),
    "skips the controller check": ("if status or identity[:2] != [PIIX4, PRIMARY_BASE]:", "if status:"),
    "skips the fingerprint": ("if hashlib.sha256(data).hexdigest() != FINGERPRINTS[path]:", "if False:"),
    "fewer retries": ("PAUSE_SECONDS, RETRIES = 0.003, 4", "PAUSE_SECONDS, RETRIES = 0.003, 1"),
    "keeps stale state after a failure": ("                known[:] = [None] * len(known)\n", ""),
    "no end after a failure": ("                self._write(address, APPLY, END, deadline, closing=True)\n                raise",
                               "                raise"),
    "goes on after a refusal": ("            self.stopped = True\n", ""),
    "no frame cap": ("MAX_FPS = 30", "MAX_FPS = 300"),
    "resends unchanged bytes": (" if value != known]", "]"),
    "reopens at once": ("self.failed_frames % FAILED_FRAMES_BEFORE_REOPEN == 0", "self.failed_frames % FAILED_FRAMES_BEFORE_REOPEN == 1"),
    "accepts malformed frames": ("    if len(colours) != LIGHTS or any(len(colour) != 3 for colour in colours):\n", "    if False:\n"),
    "no hold limit": ("MAX_HOLD_SECONDS = 0.25", "MAX_HOLD_SECONDS = 1000"),
    "no end once the hold limit is reached": ("(attempt or not closing)", "True"),
    "another lock name": ('HTP.Method"', 'HTP.Methods"'),
    "a timed-out lock counts as taken": ("in (WAIT_OBJECT_0, WAIT_ABANDONED)", "in (WAIT_OBJECT_0, WAIT_ABANDONED, 0x102)"),
    "the library is told one cell too many": ("given, len(cells), out, out_count,", "given, len(cells) + 1, out, out_count,"),
    "the library is told the sizes swapped": ("given, len(cells), out, out_count,", "given, out_count, out, len(cells),"),
    "the windows lock is never released": ("self.kernel32.ReleaseMutex(self.handle)", "pass"),
}


def main(repository=Path(__file__).resolve().parent.parent):
    source = (repository / "tools" / "ram.py").read_text(encoding="utf-8")
    python = repository / ".venv" / "Scripts" / "python.exe"
    survived = []
    for name, (old, new) in MUTATIONS.items():
        if source.count(old) != 1:
            print(f"BAD MUTATION {name}: found {source.count(old)} times")
            survived.append(name)
            continue
        with tempfile.TemporaryDirectory() as folder:
            copy = Path(folder)
            shutil.copytree(repository / "tools", copy / "tools", ignore=shutil.ignore_patterns("__pycache__"))
            shutil.copytree(repository / "tests", copy / "tests", ignore=shutil.ignore_patterns("__pycache__"))
            (copy / "tools" / "ram.py").write_text(source.replace(old, new), encoding="utf-8")
            run = subprocess.run([str(python), "-I", "-m", "unittest", "discover", "-s", "tests", "-f"], cwd=copy,
                                 capture_output=True, text=True, timeout=300)
        caught = run.returncode != 0
        failed = next((line for line in run.stderr.splitlines() if line.startswith(("FAIL:", "ERROR:"))), "")
        print(f"{'caught  ' if caught else 'SURVIVED'} {name}: {failed}")
        if not caught:
            survived.append(name)
    print(f"\n{len(MUTATIONS) - len(survived)} of {len(MUTATIONS)} breaks caught; survived: {survived or 'none'}")
    return 1 if survived else 0


if __name__ == "__main__":
    sys.exit(main())
