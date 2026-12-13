"""Ask the screen for something over the screen link, without pulling the card. The running screen link
(tools\\screen_link.py) holds the screen's serial port, so this only queues the request in logs\\screen-outbox; the
link sends it within a second, and the screen's answer appears in logs\\screen.log.

  put <file> [name]   send a new version of one of our screen programs (default name: the file's name); the
                      screen checks its sha256 and uses it from the next start: follow with "restart"
  read <path>         fetch a file from the screen into logs\\screen-files, such as /data/case/setup.log
  run <command>       run a shell command on the screen for diagnosis; output lines start with OUT, 20 s at most
  restart             restart the screen link program, to start an updated version
  forget              delete all updated versions; the screen goes back to the card's own
  ping                check that the screen answers
  dials on|off        start or stop the screen's own dial program (it keeps the choice across restarts)

Usage: python screen_send.py put|read|run|restart|forget|ping|dials [arguments]
"""
import base64
import hashlib
import itertools
import re
import sys
import time
from pathlib import Path

OUTBOX = Path(__file__).resolve().parent.parent / "logs" / "screen-outbox"
CHUNK = 384
UPDATE_MAX_BYTES = 4 * 1024 * 1024
NAME = re.compile(r"[a-z0-9_-][a-z0-9_.-]{0,62}")


def put_lines(name, content):
    if not NAME.fullmatch(name) or name == "tries":
        sys.exit(f"{name!r}: the screen takes only plain lowercase names (letters, digits, - _ .)")
    if len(content) > UPDATE_MAX_BYTES:
        sys.exit(f"{len(content):,} bytes: the screen takes at most {UPDATE_MAX_BYTES:,}")
    data = [f"DATA {base64.b64encode(content[i:i + CHUNK]).decode()}" for i in range(0, len(content), CHUNK)]
    return [f"PUT {name} {len(content)} {hashlib.sha256(content).hexdigest()}", *data, "END"]


def queue(lines):
    """Files the request under the time, plus a count for requests within the same clock tick, so they go in order."""
    OUTBOX.mkdir(parents=True, exist_ok=True)
    stamp = time.time_ns()
    for count in itertools.count():
        name = f"{stamp:020d}-{count:04d}"
        try:
            with open(OUTBOX / f"{name}.partial", "x", encoding="utf-8") as partial:
                partial.write("\n".join(lines) + "\n")
        except FileExistsError:
            continue
        if (OUTBOX / f"{name}.txt").exists():
            (OUTBOX / f"{name}.partial").unlink()
            continue
        (OUTBOX / f"{name}.partial").replace(OUTBOX / f"{name}.txt")
        return


def request(arguments):
    what, rest = arguments[0], arguments[1:]
    if what == "put" and 1 <= len(rest) <= 2:
        path = Path(rest[0])
        return put_lines(rest[1] if len(rest) == 2 else path.name, path.read_bytes())
    if what in ("read", "run") and rest:
        return [f"{what.upper()} {' '.join(rest)}"]
    if what in ("restart", "forget", "ping") and not rest:
        return [what.upper()]
    if what == "dials" and rest in (["on"], ["off"]):
        return [f"DIALS {rest[0]}"]
    sys.exit(__doc__)


if __name__ == "__main__":
    if len(sys.argv) < 2:
        sys.exit(__doc__)
    queue(request(sys.argv[1:]))
    print("queued; the screen's answer appears in logs\\screen.log within a few seconds")
