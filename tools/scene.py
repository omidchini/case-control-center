"""The room lights' scenes. Each takes the room as pieces, each one or more rows of neighbouring lights in order, and
gives the lights now off its base colour as {light: (glow, colour)}, glow the share 0-1 of the way from the base to that colour.

FuryScene (the default) copies the Kingston Fury RAM's own light, as a video of it shows frame by frame: on a red between dark and full, bars that fill a piece from one end over 1.5 s and cut off, or sit on about half
of it for 2 s with their inner edge creeping, each bar in the next of full red, warm white and dark, the RAM's other
colours. Like the RAM's four sticks one after another, each bar runs through the pieces in turn, a fraction of a
second apart; on a piece of several rows, the keyboard's six, it runs along one row picked at random.
screen/dials/dials_core.c runs the same bars along the case screen's panel frames; keep the two alike.

RubyScene: every light a deep red at a tenth, glistening as two neighbouring lights briefly brighten to full or a
single one dims to 2 %, and now and then one flashes warm white like a star. Bright glints take two lights and stay
red.

Levels are LED power, which the eye sees far from evenly: by the CIE lightness formula 2 % looks 16 % as bright, a
tenth 38 %, 30 % 62 % and half 76 %, so against a half-bright base full red barely showed. Drifting stripes came
first, but even thin ones lit several lights of a case strip at once and read as the strip pulsing rather than a
stripe passing, so the scene became single lights. The colours were picked by eye on the LEDs: pure red
looked pinkish, and at half brightness 2 to 8 of 255 green looked orange. The little green and blue that make ruby
on a screen turned the LEDs pink.
"""
import math
import random
from dataclasses import dataclass

RUBY, BRIGHT, DARK, STAR = (25, 1, 0), (255, 2, 0), (5, 0, 0), (255, 150, 60)
GLINTS, GLINTS_PER_LIGHT_SECOND, GLINT_SECONDS = ((BRIGHT, 2), (DARK, 1)), 0.31, (0.625, 1.75)
STARS_PER_SECOND, STAR_SECONDS, RISE = 1.55, 1.75, 0.3
FILL, BLOCK = 1, 2
FILL_SHARE = 0.57
FURY_GROW, FURY_HOLD, FURY_CUT = 1.5, 0.3, 0.08
BLOCK_RISE, BLOCK_STAY, BLOCK_FALL, BLOCK_CREEP = 0.12, 2.0, 0.25, 0.1
FURY_BASE = (60, 1, 0)
FURY_COLOURS = (BRIGHT, STAR, DARK)
CASCADE_SECONDS, PIECE_DELAY_SECONDS = (2.0, 4.0), (0.2, 0.6)


@dataclass
class FuryEvent:
    kind: int
    from_end: bool
    size: float
    seconds: float


def fury_event(random_shares):
    """An event picked by three random numbers in 0-1, as fury_event() in dials_core.c."""
    kind, end, size = random_shares
    if kind < FILL_SHARE:
        return FuryEvent(FILL, end < 0.5, 0.6 + 0.4 * size, FURY_GROW + FURY_HOLD + FURY_CUT)
    return FuryEvent(BLOCK, end < 0.5, 0.4 + 0.2 * size, BLOCK_RISE + BLOCK_STAY + BLOCK_FALL)


def fury_light(event, t):
    """(first, last, brightness): the lit part of a piece, 0-1 along it, t seconds into the event, as fury_light() in
    dials_core.c; None before the event and once it is over."""
    if not 0 <= t < event.seconds:
        return None
    start, lit = 0.0, 1.0
    if event.kind == FILL:
        growing = 1 - min(t / FURY_GROW, 1)
        end = event.size * (1 - growing * growing)
        if t > FURY_GROW + FURY_HOLD:
            lit = 1 - (t - FURY_GROW - FURY_HOLD) / FURY_CUT
    else:
        end = event.size + BLOCK_CREEP * t / event.seconds
        lit = min(t / BLOCK_RISE, 1, (event.seconds - t) / BLOCK_FALL)
    if event.from_end:
        start, end = 1 - end, 1 - start
    return max(start, 0), min(end, 1), min(max(lit, 0), 1)


def lights_of(piece):
    return [light for row in piece for light in row]


def covered(light, count, first, last):
    """How much of a light, one of count along a piece, the stretch from first to last covers, 0-1."""
    return max(0.0, min(last, (light + 1) / count) - max(first, light / count)) * count


class FuryScene:
    """Its base sits between the dark and the bright bars, as on the RAM; ruby's base made the dark bars hard to tell
    from it."""
    base = FURY_BASE

    def __init__(self, rng=None):
        self.rng = rng or random.Random()
        self.time = 0.0
        self.next_cascade = 0.0
        self.cascades = 0
        self.running = {}

    def lit(self, seconds, pieces):
        self.time += seconds
        if self.time >= self.next_cascade:
            self._cascade(pieces)
            self.next_cascade = self.time + self.rng.uniform(*CASCADE_SECONDS)
        found = {}
        for piece in pieces:
            event, start, colour, row = self.running.get(tuple(lights_of(piece)), (None, 0, None, 0))
            span = fury_light(event, self.time - start) if event else None
            if not span:
                continue
            first, last, brightness = span
            lights = piece[row]
            for number, light in enumerate(lights):
                glow = min(covered(number, len(lights), first, last), 1) * brightness
                if glow > 0:
                    found[light] = glow, colour
        return found

    def _cascade(self, pieces):
        """One bar through all the pieces in turn, in the next colour, along one row of each; a piece still busy with
        the last one sits this one out."""
        event = fury_event([self.rng.random() for _ in range(3)])
        colour = FURY_COLOURS[self.cascades % len(FURY_COLOURS)]
        self.cascades += 1
        at = self.time
        for piece in pieces:
            key = tuple(lights_of(piece))
            busy, start, _, _ = self.running.get(key, (None, 0, None, 0))
            if busy and self.time - start < busy.seconds:
                continue
            row = self.rng.randrange(len(piece)) if len(piece) > 1 else 0
            self.running[key] = event, at, colour, row
            at += self.rng.uniform(*PIECE_DELAY_SECONDS)


class RubyScene:
    base = RUBY

    def __init__(self):
        self.rng = random.Random()
        self.time = 0.0
        self.shining = []

    def lit(self, seconds, pieces):
        """Each glint or star lands on a light picked at random from all the room's lights, a bright glint also on the
        next one, so every light glistens as often as any other."""
        lights = [light for piece in pieces for light in lights_of(piece)]
        self.step(seconds, len(lights))
        found = {}
        for pick, glow, colour, size in self.twinkles() if lights else ():
            first = min(int(pick * len(lights)), len(lights) - size)
            for light in lights[first:first + size]:
                if glow > found.get(light, (0,))[0]:
                    found[light] = glow, colour
        return found

    def step(self, seconds, lights):
        """Moves the scene on by seconds, for a room of that many lights: glints come per light, stars per room."""
        self.time += seconds
        for _ in range(self._poisson(GLINTS_PER_LIGHT_SECOND * lights * seconds)):
            self._add(self.rng.uniform(*GLINT_SECONDS), *self.rng.choice(GLINTS))
        for _ in range(self._poisson(STARS_PER_SECOND * seconds)):
            self._add(STAR_SECONDS, STAR, 1)
        self.shining = [moment for moment in self.shining if self.time - moment[0] < moment[1]]

    def twinkles(self):
        """(pick, glow, colour, size) for each glint and star now shining: pick is a random share the lights turn into
        a light, size how many lights from there it covers, glow how far they have gone from ruby towards the colour."""
        return [(pick, self._glow(born, length), colour, size) for born, length, pick, colour, size in self.shining]

    def _add(self, length, colour, size):
        self.shining.append((self.time, length, self.rng.random(), colour, size))

    def _poisson(self, mean):
        count, threshold, product = 0, math.exp(-mean), self.rng.random()
        while product > threshold:
            count, product = count + 1, product * self.rng.random()
        return count

    def _glow(self, born, length):
        age = (self.time - born) / length
        return min(age / RISE, 1) * (1 - age)


SCENES = {"fury": FuryScene, "ruby": RubyScene}
