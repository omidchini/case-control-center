"""The dials as a list of shapes for the screen's own dial program (screen/dials), instead of a picture.

layout.draw() stays the one description of the dials: it runs here with a Recorder in place of its Canvas, which
notes every text, box, meter, bar, line and polygon in screen pixels, one line each. The screen draws them with LVGL
and moves meters and bars smoothly from their last fill to the new one.

Line formats (numbers in screen pixels, colours rrggbbaa, fills 0-1 or - when unknown, stops position:rrggbb,...):
  T x y size weight anchor colour text   (text may be empty; in the weight layout.SPLIT_FLAP a changed text flips
                                         letter by letter, as on a split-flap board)
  B left top right bottom radius colour
  M x y radius width start sweep fill track-colour stops
  R left top right bottom fill track-colour stops upright
  L colour width x y x y ...      (long lines come in pieces of LINE_POINTS points)
  P colour x y x y ...
  G colour milliseconds height    (first, under all: the side glow above the panels pulses once in this time;
                                   GLOW_PULSE_SECONDS = 0 leaves it out)
  F side x y x y opacity stops    (under the dials: one straight edge of a panel's frame, side 0-3 clockwise from
                                   the top, from the first point to the second; the screen runs the RAM's Fury bars
                                   along the edges of one side, panel after panel, up to the opacity 0-255, each bar
                                   in the next of the stops' colours, numbered from 0)
"""

import layout

LINE_POINTS = 16
GLOW_PULSE_SECONDS, GLOW_PULSE_PEAK = 6, 110
FURY_OPACITY = 235
FURY_COLOURS = ((255, 60, 40), (255, 200, 160))


def number(value):
    return f"{round(value, 1):g}"


def colour(fill):
    return "".join(f"{part:02x}" for part in (tuple(fill) + (255,))[:4])


def fill_level(share):
    return "-" if share is None else f"{share:.3f}"


def stops(palette):
    return ",".join(f"{position:g}:{colour(rgb)[:6]}" for position, rgb in palette)


def pairs(flat):
    return [flat[i:i + 2] for i in range(0, len(flat), 2)]


class Shapes:
    """Stands in for the ImageDraw that layout calls directly for ticks and fan markers."""

    def __init__(self, lines):
        self.lines = lines

    def line(self, xy, fill, width=1, joint=None):
        points = [number(v / layout.SCALE) for v in xy]
        step = LINE_POINTS * 2
        for start in range(0, max(len(points) - 2, 1), step - 2):
            piece = points[start:start + step]
            self.lines.append(f"L {colour(fill)} {number(width / layout.SCALE)} {' '.join(piece)}")

    def polygon(self, xy, fill):
        self.lines.append(f"P {colour(fill)} {' '.join(number(v / layout.SCALE) for v in xy)}")


class Recorder(layout.Canvas):
    def __init__(self):
        self.lines = []
        self.draw = Shapes(self.lines)

    def add(self, kind, *fields):
        self.lines.append(" ".join([kind, *(number(f) if isinstance(f, (int, float)) else f for f in fields)]))

    def finish(self):
        return self.lines

    def box(self, left, top, right, bottom, fill, radius=14):
        self.add("B", left, top, right, bottom, radius, colour(fill))

    def text(self, xy, text, size, fill=layout.WHITE, anchor="la", weight="SemiBold"):
        self.add("T", *xy, size, weight, anchor, colour(fill), text)


    def dot(self, centre, diameter, fill):
        x, y = centre
        self.box(x - diameter / 2, y - diameter / 2, x + diameter / 2, y + diameter / 2, fill, diameter / 2)

    def meter(self, centre, radius, width, filled, palette, start=layout.DIAL_START, sweep=layout.DIAL_SWEEP):
        self.add("M", *centre, radius, width, start, sweep, fill_level(filled), colour(layout.TRACK), stops(palette))

    def chart(self, outline, values, age):
        corners = ",".join(number(v) for corner in outline for v in corner)
        known = ",".join("-" if v is None else number(v) for v in values)
        self.add("C", colour(layout.CHART_FILL), colour(layout.CHART_LINE), layout.CHART_FADE, layout.CHART_SECONDS,
                 layout.CHART_STEP_SECONDS, age, corners, known)

    def bar(self, left, top, right, bottom, filled, palette, upright=False):
        self.add("R", left, top, right, bottom, fill_level(filled), colour(layout.TRACK), stops(palette),
                 "1" if upright else "0")


def background():
    """Each panel's straight frame edges, one side after the other, the panels in order on each side: bright red and
    warm white bars in turn, as the RAM's bars over its dim red. No dark bar: over the red frame it reads as the frame
    vanishing."""
    colours = stops(enumerate(FURY_COLOURS))
    edges = []
    for side in range(4):
        for panel in layout.PANELS:
            corners = layout.chamfered(*panel)
            start, end = corners[2 * side], corners[2 * side + 1]
            edges.append(f"F {side} {' '.join(number(v) for v in (*start, *end))} {FURY_OPACITY} {colours}")
    return edges


def scene(values, history, home, weather, now):
    """The shapes layout.draw() would paint for these values, in drawing order."""
    painter = layout.Canvas
    layout.Canvas = Recorder
    try:
        shapes = layout.draw(values, history, home, weather, now)
    finally:
        layout.Canvas = painter
    above_panels = min(panel[1] for panel in layout.PANELS) - 2
    pulse = ([f"G {colour(layout.GLOW + (GLOW_PULSE_PEAK,))} {GLOW_PULSE_SECONDS * 1000} {above_panels}"]
             if GLOW_PULSE_SECONDS else [])
    return pulse + background() + shapes


def text_styles(lines):
    """The (size, weight) pairs the texts use, for the screen's fonts."""
    return sorted({(int(fields[3]), fields[4]) for fields in (line.split(" ", 7) for line in lines) if fields[0] == "T"})
