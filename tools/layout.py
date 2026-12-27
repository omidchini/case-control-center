"""Draws the dials, bars and text once per second, and the still background they are laid over.

Everything is drawn at twice the screen size and scaled down, which smooths the edges of the dials.
"""
import functools
import math
import os
from pathlib import Path

from PIL import Image, ImageChops, ImageDraw, ImageFont

from sensors import CASE_FANS_BACK_TO_FRONT, CPU_THREADS

WIDTH, HEIGHT = 800, 480
SCALE = 2
FONTS = Path(os.environ.get("WINDIR", "C:/Windows")) / "Fonts"
FONT, FLAP_FONT = (str(Path(__file__).resolve().parent.parent / "fonts" / name) for name in ("Saira.ttf", "KodeMono.ttf"))
ICON_FONTS = {"Icons": str(FONTS / "SegoeIcons.ttf"), "Symbols": str(FONTS / "seguisym.ttf")}
DIGITS = "0123456789"
LOAD_ICON, POWER_ICON, CLOCK_ICON, MEMORY_ICON = "\uec49", "\ue945", "\ue916", "\ue964"
ROW_ICONS = {"POWER": POWER_ICON, "CLOCK": CLOCK_ICON, "RAM": MEMORY_ICON, "VRAM": MEMORY_ICON}
SUN, CLOUD, SUN_AND_CLOUD, MOON, FOG = "\u2600", "\u2601", "\u26c5", "\U0001f319", "\U0001f32b"
RAIN, SNOW, LIGHTNING, STORM, WARNING = "\U0001f327", "\U0001f328", "\U0001f329", "\u26c8", "\u26a0"
SIREN = "\U0001f6a8"
WEATHER_ICONS = {"sunny": SUN, "clear-night": MOON, "partlycloudy": SUN_AND_CLOUD, "cloudy": CLOUD, "fog": FOG,
                 "rainy": RAIN, "pouring": RAIN, "snowy": SNOW, "snowy-rainy": SNOW, "hail": STORM,
                 "lightning": LIGHTNING, "lightning-rainy": STORM, "windy": CLOUD, "windy-variant": CLOUD,
                 "exceptional": WARNING}
ICON_CHARACTERS = {"Icons": (LOAD_ICON, POWER_ICON, CLOCK_ICON, MEMORY_ICON),
                   "Symbols": tuple(sorted({*WEATHER_ICONS.values(), WARNING, SIREN}))}
ROW_ICON_SIZE, LOAD_ICON_SIZE, WEATHER_ICON_SIZE = 18, 16, 32
WHITE, GREY, TRACK, LINE = (255, 255, 255, 255), (228, 200, 198, 255), (38, 6, 3, 235), (255, 255, 255, 45)
MINOR_TICK = (228, 200, 198, 120)
ONGOING, HELD = (255, 70, 50, 255), (255, 225, 90, 255)
ALERT_LOOKS = {"safety": (ONGOING, SIREN), "held": (HELD, WARNING), "house": (WHITE, "")}
MARK_COLOURS = ((150, 125, 122, 255), (255, 180, 40, 255), WHITE)
HEAT = ((0.0, (245, 190, 95)), (0.45, (250, 160, 55)), (0.7, (255, 115, 45)), (1.0, (255, 55, 45)))
USE = ((0.0, (175, 110, 40)), (0.45, (235, 170, 70)), (0.75, (255, 210, 150)), (1.0, (255, 243, 230)))
DIAL_START, DIAL_SWEEP = 120, 300
BIG_RADIUS = 100
CHIPS, CHIP_DIAL_Y, CHIP_TEMPERATURES = (("CPU", 124), ("GPU", 524)), 200, (20, 100)
POWER, CLOCK_MHZ = {"CPU": (0, 150), "GPU": (0, 400)}, {"CPU": (0, 5400), "GPU": (0, 3000)}
CHIP_ROWS_TOP, CHIP_ROW_SPACING = 100, 52
THERMOMETER_SCALE, THERMOMETER_GRID = (20, 100), (40, 60, 80, 100)
THERMOMETERS = (("SSD 1", "ssd_1_temp", 80), ("SSD 2", "ssd_2_temp", 80), ("RAM", "ram_temp", 60),
                ("SYSTEM", "system_temp", 80), ("VRM", "vrm_temp", 100), ("CHIPSET", "chipset_temp", 80),
                ("SOCKET", "socket_temp", 80))
VALUE_Y, GAUGE_TOP, GAUGE_BOTTOM, LABEL_Y = 334, 350, 436, 456
THERMOMETERS_LEFT, THERMOMETER_SPACING = 252, 50
BULB_Y, TUBE_TOP = GAUGE_BOTTOM - 8, GAUGE_TOP + 4
FANS_LEFT, FAN_SPACING, FAN_RPM_TOP = 600, 52, 2000
THREADS_LEFT, THREAD_WIDTH, THREAD_GAP, CORE_GAP = 38, 7, 1, 6
GAUGE_GRID = (0.25, 0.5, 0.75, 1)
CHART_SECONDS, CHART_STEP_SECONDS, CHART_INSET, CHART_FADE = 300, 5, 1.5, 32
CHART_STEPS = CHART_SECONDS // CHART_STEP_SECONDS + 2
CHART_KEYS, HISTORY_KEYS = ("cpu_load", "gpu_load"), ("cpu_load", "gpu_load", "cpu_temp", "gpu_temp")
MARK_LENGTH, MARK_WIDTH = 6, 7
CHART_FILL, CHART_LINE = (255, 220, 150, 40), (255, 232, 190, 175)
STRIP_EDGE, STRIP_GAP, ROOM_NAME_Y, ROOM_VALUE_Y = 24, 20, 26, 50
ALERT_NAME_Y, ALERT_DETAIL_Y, ALERT_SIZE, ALERT_ICON_SIZE, ALERT_ICON_GAP = 27, 51, 18, 32, 10
ROOMS_PER_PAGE, PAGE_SECONDS, ROOMS_CLEAR_SECONDS, ALERT_CLEAR_SECONDS = 4, 8, 2, 3
SPLIT_FLAP, FLAPS = "Flap", " ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789"
BACKGROUND, GLOW, DOTS = (40, 6, 3), (205, 22, 10), (120, 26, 14)
FRAME, ACCENT, PANEL_TOP, PANEL_BOTTOM = (245, 44, 22), (255, 88, 55), (126, 18, 8), (72, 10, 5)
PANELS = ((4, 80, 396, 316), (404, 80, 796, 316), (4, 322, 796, 474))
BIG_CUT, SMALL_CUT, DOT_SPACING = 16, 6, 16
PUMP_ALARM_RPM, HOT_SPOT_ALARM_DEGREES = 1000, 100
FAN_ALARM_RPM, FAN_ALARM_DUTY = 200, 30


@functools.lru_cache(maxsize=None)
def font(size, weight):
    """Saira in that weight; for the split-flap style Kode Mono, a monospace font of the same squared look, with
    capitals as tall as Saira's; or one of the icon fonts when the weight names one."""
    if weight in ICON_FONTS:
        return ImageFont.truetype(ICON_FONTS[weight], size * SCALE)
    if weight == SPLIT_FLAP:
        return ImageFont.truetype(FLAP_FONT, round(size * SCALE * capital_height(FONT) / capital_height(FLAP_FONT)))
    loaded = ImageFont.truetype(FONT, size * SCALE)
    loaded.set_variation_by_name(weight)
    return loaded


def capital_height(path):
    """The height of an H at size 100."""
    _, top, _, bottom = ImageFont.truetype(path, 100).getbbox("H", anchor="ls")
    return bottom - top


@functools.lru_cache(maxsize=None)
def advance(size, weight, character):
    """The room a character takes at the doubled size. Every digit takes the widest digit's, so numbers hold still as
    they change, and every character of the split-flap style the widest flap's, so a flipping name keeps its cells;
    the screen's fonts are made the same way."""
    loaded = font(size, weight)
    if weight == SPLIT_FLAP:
        return max(loaded.getlength(flap) for flap in FLAPS)
    if character in DIGITS:
        return max(loaded.getlength(digit) for digit in DIGITS)
    return loaded.getlength(character)


@functools.lru_cache(maxsize=None)
def ring(radius, width, palette, start, sweep):
    """The whole arc in the palette's colours, at the doubled size; a pie-slice mask cuts it to the share shown."""
    size = 2 * radius * SCALE
    image = Image.new("RGBA", (size, size))
    draw = ImageDraw.Draw(image)
    for step in range(math.ceil(sweep)):
        draw.arc((0, 0, size - 1, size - 1), start + step, min(start + step + 1.5, start + sweep),
                 fill=colour_at(palette, step / sweep), width=width * SCALE)
    return image


def shown(value, unit, digits=0):
    return "-" if value is None else f"{round(value, digits) + 0.0:,.{digits}f}{unit}"


def share(value, low, high):
    return None if value is None else min(max((value - low) / (high - low), 0.0), 1.0)


def percent(value):
    return share(value, 0, 100)


def smooth(share):
    share = min(max(share, 0), 1)
    return share * share * (3 - 2 * share)


def colour_at(palette, position):
    for (start, low), (end, high) in zip(palette, palette[1:]):
        if position <= end:
            mix = (position - start) / (end - start)
            return tuple(round(a + (b - a) * mix) for a, b in zip(low, high)) + (255,)
    return palette[-1][1] + (255,)


def point(centre, radius, degrees):
    return (centre[0] + radius * math.cos(math.radians(degrees)),
            centre[1] + radius * math.sin(math.radians(degrees)))


def scaled(*values):
    return [round(value * SCALE) for value in values]


class Canvas:
    def __init__(self):
        self.image = Image.new("RGBA", (WIDTH * SCALE, HEIGHT * SCALE))
        self.draw = ImageDraw.Draw(self.image)

    def finish(self):
        return self.image.convert("RGBa").resize((WIDTH, HEIGHT), Image.LANCZOS).convert("RGBA")

    def box(self, left, top, right, bottom, fill, radius=14):
        self.draw.rounded_rectangle(scaled(left, top, right, bottom), radius * SCALE, fill=fill)

    def text(self, xy, text, size, fill=WHITE, anchor="la", weight="SemiBold"):
        """One character at a time in the room advance() gives it, as the screen places them."""
        loaded = font(size, weight)
        x, y = xy[0] * SCALE, xy[1] * SCALE
        x -= {"l": 0, "m": 0.5, "r": 1}[anchor[0]] * self.text_width(text, size, weight) * SCALE
        for character in text:
            room = advance(size, weight, character)
            self.draw.text((x + (room - loaded.getlength(character)) / 2, y), character, font=loaded, fill=fill,
                           anchor="l" + anchor[1])
            x += room

    def text_width(self, text, size, weight="SemiBold"):
        return sum(advance(size, weight, character) for character in text) / SCALE


    def dot(self, centre, diameter, fill):
        self.draw.ellipse(scaled(centre[0] - diameter / 2, centre[1] - diameter / 2,
                                 centre[0] + diameter / 2, centre[1] + diameter / 2), fill=fill)

    def meter(self, centre, radius, width, filled, palette, start=DIAL_START, sweep=DIAL_SWEEP):
        """An arc with round ends, filled clockwise in the palette's colours up to the filled share."""
        middle = radius - width / 2
        bounds = scaled(centre[0] - radius, centre[1] - radius, centre[0] + radius, centre[1] + radius)
        self.draw.arc(bounds, start, start + sweep, fill=TRACK, width=width * SCALE)
        for angle in (start, start + sweep):
            self.dot(point(centre, middle, angle), width, TRACK)
        if not filled:
            return
        end = start + sweep * filled
        colours = ring(radius, width, palette, start, sweep)
        mask = Image.new("L", colours.size)
        ImageDraw.Draw(mask).pieslice((0, 0, colours.width - 1, colours.height - 1), start, end, fill=255)
        self.image.paste(colours, bounds[:2], ImageChops.multiply(mask, colours.getchannel("A")))
        self.dot(point(centre, middle, start), width, colour_at(palette, 0))
        self.dot(point(centre, middle, end), width, colour_at(palette, filled))

    def ticks(self, centre, radius, count, length):
        for tick in range(count + 1):
            angle = DIAL_START + DIAL_SWEEP * tick / count
            major = tick % 2 == 0
            inner, outer = point(centre, radius, angle), point(centre, radius + length * (1 if major else 0.5), angle)
            self.draw.line(scaled(*inner, *outer), fill=GREY if major else MINOR_TICK, width=SCALE * (2 if major else 1))

    def chart(self, outline, values, age):
        """A load chart as the screen paints it: its line over a faint fill, clipped to the outline and fading in over
        CHART_FADE pixels from each end, and from the oldest value."""
        xs = [x for x, _ in outline]
        left, right, bottom = min(xs), max(xs), max(y for _, y in outline)
        oldest = right - (age + (len(values) - 1) * CHART_STEP_SECONDS) * (right - left) / CHART_SECONDS
        start, width = max(left, oldest), self.image.width
        layer = Image.new("RGBA", self.image.size)
        draw, run = ImageDraw.Draw(layer), []
        for column in range(width + 1):
            x = column / SCALE
            y = chart_line_y(outline, values, age, x) if left <= x <= right else None
            if y is not None:
                run.append((x, y))
            if run and (y is None or column == width):
                below = [(run[-1][0], bottom), (run[0][0], bottom)]
                draw.polygon(scaled(*(v for corner in run + below for v in corner)), fill=CHART_FILL)
                draw.line(scaled(*(v for corner in run for v in corner)), fill=CHART_LINE, width=SCALE)
                run = []
        fade = Image.new("L", (width, 1))
        fade.putdata([round(255 * smooth((x / SCALE - start) / CHART_FADE) * smooth((right - x / SCALE) / CHART_FADE))
                      for x in range(width)])
        mask = Image.new("L", self.image.size)
        ImageDraw.Draw(mask).polygon(scaled(*(v for corner in outline for v in corner)), fill=255)
        mask = ImageChops.multiply(mask, fade.resize(self.image.size, Image.NEAREST))
        layer.putalpha(ImageChops.multiply(layer.getchannel("A"), mask))
        self.image.alpha_composite(layer)

    def bar(self, left, top, right, bottom, filled, palette, upright=False):
        """A rounded bar filled in the palette's colours, from the left, or from the bottom when upright."""
        self.box(left, top, right, bottom, TRACK, min(right - left, bottom - top) / 2)
        if not filled:
            return
        width, height = size = (round((right - left) * SCALE), round((bottom - top) * SCALE))
        length = height if upright else width
        colours = [colour_at(palette, step / length) for step in range(length)]
        strip = Image.new("RGBA", (1, length) if upright else (length, 1))
        strip.putdata(colours[::-1] if upright else colours)
        mask = Image.new("L", size)
        shown_part = (0, height - 1 - round(height * filled), width - 1, height - 1) if upright \
            else (0, 0, round(width * filled), height - 1)
        ImageDraw.Draw(mask).rounded_rectangle(shown_part, min(size) / 2, fill=255)
        self.image.paste(strip.resize(size), scaled(left, top), mask)


def chamfered(left, top, right, bottom):
    """A panel's outline, its top left and bottom right corners cut deep and the other two lightly."""
    return [(left + BIG_CUT, top), (right - SMALL_CUT, top), (right, top + SMALL_CUT), (right, bottom - BIG_CUT),
            (right - BIG_CUT, bottom), (left + SMALL_CUT, bottom), (left, bottom - SMALL_CUT), (left, top + BIG_CUT)]


def edge_glow(size):
    """Strongest at the left and right edges, a little at the top and bottom."""
    width, height = 80, 48
    mask = Image.new("L", (width, height))
    mask.putdata([round(255 * min(1.0, (abs(x / (width - 1) - 0.5) * 2) ** 5 * 0.85
                                  + (abs(y / (height - 1) - 0.5) * 2) ** 8 * 0.25))
                  for y in range(height) for x in range(width)])
    return mask.resize(size, Image.BICUBIC)


def slanted(draw, x, y, length, lean=1, height=4):
    draw.polygon(scaled(x, y + height, x + height * lean, y, x + length + height * lean, y, x + length, y + height),
                 fill=ACCENT)


def accents(draw, left, top, right, bottom):
    """Thick slanted pieces on the frame's top left and bottom right edges, with a row of hatch marks."""
    length = min(70, (right - left) / 5)
    slanted(draw, left + BIG_CUT + 14, top - 2, length)
    slanted(draw, left + BIG_CUT + 22 + length, top - 2, 16)
    slanted(draw, right - BIG_CUT - 20 - length, bottom - 2, length, lean=-1)
    for mark in range(5):
        slanted(draw, right - BIG_CUT - 80 - length + mark * 9, bottom - 2, 5)


@functools.lru_cache(maxsize=None)
def backdrop():
    """Dark red with a brighter glow at the sides, a faint dot grid, and a red frame with cut corners around each group
    of dials. Still: anything moving is a shape the screen draws."""
    size = (WIDTH * SCALE, HEIGHT * SCALE)
    image = Image.composite(Image.new("RGB", size, GLOW), Image.new("RGB", size, BACKGROUND), edge_glow(size))
    draw = ImageDraw.Draw(image)
    for y in range(6, HEIGHT, DOT_SPACING):
        for x in range(8, WIDTH, DOT_SPACING):
            draw.rectangle(scaled(x, y, x + 0.5, y + 0.5), fill=DOTS)
    shading = Image.new("RGBA", (1, size[1]))
    shading.putdata([colour_at(((0, PANEL_TOP), (1, PANEL_BOTTOM)), y / (size[1] - 1)) for y in range(size[1])])
    shading = shading.resize(size)
    for panel in PANELS:
        outline = [value for corner in chamfered(*panel) for value in corner]
        mask = Image.new("L", size)
        ImageDraw.Draw(mask).polygon(scaled(*outline), fill=255)
        image.paste(shading, (0, 0), mask)
        draw.line(scaled(*outline, *outline[:2]), fill=FRAME, width=3, joint="curve")
        accents(draw, *panel)
    return image.resize((WIDTH, HEIGHT), Image.LANCZOS)


def weather_block(canvas, weather):
    """Outside temperature, an icon for the sky and today's high over its low, at the right; returns its left edge."""
    if not weather:
        canvas.text((WIDTH - STRIP_EDGE, 38), "NO WEATHER YET", 15, GREY, "rm", "Regular")
        return WIDTH - STRIP_EDGE - canvas.text_width("NO WEATHER YET", 15, "Regular")
    outside, condition, low, high = weather
    icon = WEATHER_ICONS.get(condition, WARNING)
    temperature = shown(outside, "°")
    x = WIDTH - STRIP_EDGE
    canvas.text((x, 38), temperature, 40, anchor="rm")
    x -= canvas.text_width(temperature, 40) + 12
    canvas.text((x, 38), icon, WEATHER_ICON_SIZE, GREY, "rm", "Symbols")
    x -= canvas.text_width(icon, WEATHER_ICON_SIZE, "Symbols") + 12
    canvas.text((x, 28), shown(high, "°"), 15, GREY, "rm", "Regular")
    canvas.text((x, 48), shown(low, "°"), 15, GREY, "rm", "Regular")
    return x - max(canvas.text_width(shown(value, "°"), 15, "Regular") for value in (high, low))


def strip_turn(pages, alerts, now):
    """The page of rooms the strip shows, None for none, the alert in its place, None when none is open, and whether
    that shows. Turns take PAGE_SECONDS. Open alerts come in between the pages, one at a time; each turn then starts
    with neither, until the last turn's letters have flipped away; an alert's longer texts take longer."""
    turn, seconds = divmod(now.timestamp(), PAGE_SECONDS)
    turn = int(turn)
    if not alerts:
        return turn % pages if pages else None, None, False
    if not pages:
        return None, alerts[turn % len(alerts)], True
    alerts_turn = turn % 2 == 1
    clear = seconds < (ROOMS_CLEAR_SECONDS if alerts_turn else ALERT_CLEAR_SECONDS)
    page = None if alerts_turn or clear else turn // 2 % pages
    return page, alerts[(turn - 1) // 2 % len(alerts)], alerts_turn and not clear


def flap_text(canvas, x, y, text, cells, size, fill):
    """A split-flap text in the middle of that many letter cells around x, so the next text flips in the same place;
    returns where its first letter starts."""
    padding = " " * ((cells - len(text)) // 2)
    left = x - canvas.text_width(" " * cells, size, SPLIT_FLAP) / 2
    canvas.text((left, y), padding + text, size, fill, "lm", SPLIT_FLAP)
    return left + canvas.text_width(padding, size, SPLIT_FLAP)


def rooms(canvas, left, right, measured, pages, page):
    """A page of rooms at a time, each in a place of its own: a page turn flips every name to the next page's, letter
    by letter in fixed cells, while the temperatures count; a short page leaves its last places blank, no page all."""
    per_page = math.ceil(len(measured) / pages)
    first = len(measured) if page is None else page * per_page
    longest = max(len(name) for name, _ in measured)
    for slot in range(per_page):
        x = left + (right - left) / per_page * (slot + 0.5)
        name = value = ""
        if first + slot < len(measured):
            name, degrees = measured[first + slot]
            value = shown(degrees, "°", 1)
        flap_text(canvas, x, ROOM_NAME_Y, name, longest, 11, GREY)
        canvas.text((x, ROOM_VALUE_Y), value, 22, anchor="mm")


def open_alert(canvas, left, right, alert, shows):
    """An alert's name over its detail; a safety one in red with a siren left of its name while it lasts, in yellow
    with a warning sign once it is only held. A long detail list shortens to its worst item, then goes. While it does
    not show, its places stay, blank and in its colour, so its letters flip in and away."""
    name, detail, severity = alert or ("", "", "house")
    x, (colour, icon) = (left + right) / 2, ALERT_LOOKS[severity]
    icon_room = max(canvas.text_width(sign, ALERT_ICON_SIZE, "Symbols") for sign in (SIREN, WARNING)) + ALERT_ICON_GAP
    cells = int((right - left - 2 * icon_room) / canvas.text_width(" ", ALERT_SIZE, SPLIT_FLAP))
    detail = next(shorter for shorter in (detail, detail.split(",")[0], "") if len(shorter) <= cells)
    if not shows:
        name = detail = ""
    first_letter = flap_text(canvas, x, ALERT_NAME_Y, name.upper(), cells, ALERT_SIZE, colour)
    flap_text(canvas, x, ALERT_DETAIL_Y, detail.upper(), cells, ALERT_SIZE, GREY)
    canvas.text((first_letter - ALERT_ICON_GAP, ALERT_NAME_Y), icon if shows else "", ALERT_ICON_SIZE, colour, "rm",
                "Symbols")


def header(canvas, home, weather, alerts, now):
    """Clock at the left, weather at the right; in between, rooms and open alerts in turn."""
    canvas.text((STRIP_EDGE, 38), f"{now:%H:%M}", 50, anchor="lm")
    left = STRIP_EDGE + canvas.text_width("00:00", 50) + STRIP_GAP
    right = weather_block(canvas, weather) - STRIP_GAP
    measured = home["rooms"] if home else []
    pages = math.ceil(len(measured) / ROOMS_PER_PAGE)
    page, alert, alert_shows = strip_turn(pages, alerts, now)
    if pages:
        rooms(canvas, left, right, measured, pages, page)
    open_alert(canvas, left, right, alert, alert_shows)


def chart_outline(panel):
    """A chart's outline: its panel's, just inside the frame."""
    left, top, right, bottom = panel
    return chamfered(left + CHART_INSET, top + CHART_INSET, right - CHART_INSET, bottom - CHART_INSET)


def remembered(values, moment):
    """One row of the history the chart and the marks are drawn from: the chips' loads and temperatures, and what
    each of their bars shows, by chip and row."""
    bars = {(name, label): filled for name, _ in CHIPS for label, _, filled, _ in chip_rows(values, name)}
    return moment, {key: values[key] for key in HISTORY_KEYS} | bars


def recent(history, key, now):
    """The value's lowest, average and highest over the chart's window; None when none is known."""
    known = [row[key] for moment, row in history if now - moment <= CHART_SECONDS and row.get(key) is not None]
    return (min(known), sum(known) / len(known), max(known)) if known else None


def chart_values(history, key, now):
    """The load's average per CHART_STEP_SECONDS, oldest first and None where unknown, reaching one step past the
    chart's window, and how many seconds ago the newest step's middle lies (below 0 while it still lies ahead)."""
    newest, loads = int(now // CHART_STEP_SECONDS), {}
    for moment, row in history:
        step = int(moment // CHART_STEP_SECONDS)
        if row.get(key) is not None and newest - CHART_STEPS < step <= newest:
            loads.setdefault(step, []).append(min(max(row[key], 0), 100))
    values = [sum(loads[step]) / len(loads[step]) if step in loads else None
              for step in range(newest - CHART_STEPS + 1, newest + 1)]
    while len(values) > 1 and values[0] is None:
        values.pop(0)
    return values, now - (newest + 0.5) * CHART_STEP_SECONDS


def chart_slope(values, k):
    """A point's slope: the harmonic mean of the rises on either side, 0 at a peak or dip, the one rise at an end."""
    before, after = k > 0 and values[k - 1] is not None, k + 1 < len(values) and values[k + 1] is not None
    rise_in = values[k] - values[k - 1] if before else 0
    rise_out = values[k + 1] - values[k] if after else 0
    if not (before and after):
        return rise_in if before else rise_out
    return 2 * rise_in * rise_out / (rise_in + rise_out) if rise_in * rise_out > 0 else 0


def chart_value_at(values, place):
    """The value at a place among the values, counted in steps from the oldest: a cubic through each pair with those
    slopes, which turns smoothly and never overshoots; the newest value held after it."""
    last = len(values) - 1
    if place < 0:
        return None
    if place >= last:
        return values[last]
    k = int(place)
    if values[k] is None or values[k + 1] is None:
        return None
    t = place - k
    value = ((2 * t ** 3 - 3 * t ** 2 + 1) * values[k] + (t ** 3 - 2 * t ** 2 + t) * chart_slope(values, k)
             + (3 * t ** 2 - 2 * t ** 3) * values[k + 1] + (t ** 3 - t ** 2) * chart_slope(values, k + 1))
    return min(max(value, 0), 100)


def chart_line_y(outline, values, age, x, later=0, step=CHART_STEP_SECONDS, window=CHART_SECONDS):
    """The chart line's height at x, later seconds after the values were taken; None where no value is known. The
    screen computes the same (dials_core.c), 100 at the outline's top and 0 at its bottom."""
    xs, ys = [corner[0] for corner in outline], [corner[1] for corner in outline]
    left, top, right, bottom = min(xs), min(ys), max(xs), max(ys)
    seconds_back = (right - x) * window / (right - left) - age - later
    value = chart_value_at(values, len(values) - 1 - seconds_back / step)
    return None if value is None else bottom - (bottom - top) * value / 100


def usage_chart(canvas, history, now):
    """CPU and GPU load over the last five minutes, faintly behind their panels, 100 % at the panel's top. The screen
    paints the charts itself and scrolls them on steadily between the PC's lines."""
    for key, panel in zip(CHART_KEYS, PANELS):
        values, age = chart_values(history, key, now)
        canvas.chart(chart_outline(panel), values, age)


def mark(canvas, tip, back, fill):
    """A small arrow from its back to its tip, MARK_WIDTH wide at the back."""
    length = math.dist(tip, back)
    across = ((back[1] - tip[1]) / length * MARK_WIDTH / 2, (tip[0] - back[0]) / length * MARK_WIDTH / 2)
    corners = (tip, (back[0] + across[0], back[1] + across[1]), (back[0] - across[0], back[1] - across[1]))
    canvas.draw.polygon(scaled(*(v for corner in corners for v in corner)), fill=fill)


def ring_marks(canvas, centre, edge, shares, outside):
    """Small arrows at a meter's edge, from outside or inside it: where its value was lowest, on average and highest."""
    back = edge + MARK_LENGTH if outside else edge - MARK_LENGTH
    for filled, fill in zip(shares, MARK_COLOURS):
        angle = DIAL_START + DIAL_SWEEP * filled
        mark(canvas, point(centre, edge, angle), point(centre, back, angle), fill)


def chip_dial(canvas, centre, name, temperature, load, recent_temperatures, recent_loads):
    """The chip's temperature and load meters; recent: their lowest, average and highest over the chart's window."""
    canvas.ticks(centre, BIG_RADIUS + 4, 8, 8)
    canvas.meter(centre, BIG_RADIUS, 14, share(temperature, *CHIP_TEMPERATURES), HEAT)
    canvas.meter(centre, BIG_RADIUS - 22, 7, percent(load), USE)
    if recent_temperatures:
        ring_marks(canvas, centre, BIG_RADIUS, [share(v, *CHIP_TEMPERATURES) for v in recent_temperatures], True)
    if recent_loads:
        ring_marks(canvas, centre, BIG_RADIUS - 22 - 7, [percent(v) for v in recent_loads], False)
    canvas.text((centre[0], centre[1] - 10), shown(temperature, "°"), 54, anchor="mm", weight="Bold")
    widest = canvas.text_width(LOAD_ICON, LOAD_ICON_SIZE, "Icons") + 6 + canvas.text_width("100 %", 16)
    canvas.text((centre[0] - widest / 2, centre[1] + 32), LOAD_ICON, LOAD_ICON_SIZE, GREY, "lm", "Icons")
    canvas.text((centre[0] + widest / 2, centre[1] + 32), shown(load, " %"), 16, GREY, "rm")
    canvas.text((centre[0], centre[1] + BIG_RADIUS * 0.86), name, 20, GREY, "mm")


def gigabytes(used, total):
    return shown(used, " GB", 1), None if None in (used, total) else share(used, 0, total)


def chip_rows(values, name):
    key = name.lower()
    power, clock = values[f"{key}_power"], values[f"{key}_clock"]
    if name == "CPU":
        used, available = values["ram_used"], values["ram_available"]
        memory = ("RAM", *gigabytes(used, None if None in (used, available) else used + available), USE)
    else:
        used, total = values["vram_used"], values["vram_total"]
        memory = ("VRAM", *gigabytes(used and used / 1024, total and total / 1024), USE)
    return [("POWER", shown(power, " W"), share(power, *POWER[name]), HEAT),
            ("CLOCK", shown(clock and clock / 1000, " GHz", 2), share(clock, *CLOCK_MHZ[name]), USE), memory,
            ("FAN", shown(values[f"{key}_fan"], " RPM"), percent(values[f"{key}_fan_duty"]), USE)]


def fan_icon(canvas, centre, size, fill):
    """Three curved blades round a hub: the icon fonts have no fan."""
    blade = ((0.12, -30), (0.3, -42), (0.5, -26), (0.5, 8), (0.3, 16), (0.12, 30))
    for turn in (0, 120, 240):
        outline = [point(centre, size * reach, turn + angle) for reach, angle in blade]
        canvas.draw.polygon(scaled(*[value for corner in outline for value in corner]), fill=fill)
    canvas.dot(centre, size * 0.22, fill)


def chip_bars(canvas, left, right, rows, recent_shares):
    """Each row an icon, its value and a bar, with marks below it where it was lowest, on average and highest over the
    chart's window; the icon and the unit say what it is, RAM or VRAM by the panel."""
    for row, ((label, value, filled, palette), shares) in enumerate(zip(rows, recent_shares)):
        y = CHIP_ROWS_TOP + row * CHIP_ROW_SPACING
        icon_middle = y + 8
        if label in ROW_ICONS:
            canvas.text((left, icon_middle), ROW_ICONS[label], ROW_ICON_SIZE, GREY, "lm", "Icons")
        else:
            fan_icon(canvas, (left + ROW_ICON_SIZE / 2, icon_middle), ROW_ICON_SIZE, GREY)
        canvas.text((right, y - 4), value, 22, anchor="ra")
        canvas.bar(left, y + 26, right, y + 34, filled, palette)
        for low_to_high, fill in zip(shares or (), MARK_COLOURS):
            x = left + (right - left) * low_to_high
            mark(canvas, (x, y + 34), (x, y + 34 + MARK_LENGTH), fill)


def threads(canvas, values):
    """The load of each of the CPU's threads, the two of a core side by side, on the fans' scale."""
    cores, pair = CPU_THREADS // 2, 2 * THREAD_WIDTH + THREAD_GAP
    right = THREADS_LEFT + cores * pair + (cores - 1) * CORE_GAP
    grid(canvas, THREADS_LEFT - 4, right + 4, [gauge_y(level) for level in GAUGE_GRID])
    percent_scale(canvas, THREADS_LEFT - 10)
    for core in range(cores):
        for side in (0, 1):
            left = THREADS_LEFT + core * (pair + CORE_GAP) + side * (THREAD_WIDTH + THREAD_GAP)
            load = values[f"cpu_thread_{2 * core + side + 1}"]
            canvas.bar(left, GAUGE_TOP, left + THREAD_WIDTH, GAUGE_BOTTOM, percent(load), USE, upright=True)
    canvas.text(((THREADS_LEFT + right) / 2, LABEL_Y), "THREADS", 11, GREY, "mm", "Regular")


def gauge_y(level):
    return GAUGE_BOTTOM - (GAUGE_BOTTOM - GAUGE_TOP) * level


def percent_scale(canvas, x):
    for level in (1, 0.5, 0):
        canvas.text((x, gauge_y(level)), f"{level * 100:g}", 10, GREY, "rm", "Regular")
    canvas.text((x, LABEL_Y), "%", 10, GREY, "rm", "Regular")


def grid(canvas, left, right, heights):
    for y in heights:
        canvas.box(left, y, right, y + 0.5, LINE, 0)


def thermometers(canvas, values):
    columns = [THERMOMETERS_LEFT + column * THERMOMETER_SPACING for column in range(len(THERMOMETERS))]
    heights = [BULB_Y - (BULB_Y - TUBE_TOP) * share(degrees, *THERMOMETER_SCALE) for degrees in THERMOMETER_GRID]
    grid(canvas, columns[0] - 20, columns[-1] + 20, heights)
    for degrees, y in zip(THERMOMETER_GRID, heights):
        canvas.text((columns[0] - 24, y), str(degrees), 10, GREY, "rm", "Regular")
    canvas.text((columns[0] - 24, LABEL_Y), "°C", 10, GREY, "rm", "Regular")
    for x, (label, key, limit) in zip(columns, THERMOMETERS):
        thermometer(canvas, x, label, values[key], limit)


def thermometer(canvas, x, label, temperature, limit):
    """Height on the shared scale, so tubes compare; the tube runs through the heat colours from the bulb's up, to
    reach red at the part's own limit. The bulb goes on last, over the tube's rounded end."""
    low, high = THERMOMETER_SCALE
    reach = (limit - low) / (high - low)
    canvas.box(x - 4, GAUGE_TOP, x + 4, BULB_Y, TRACK, 4)
    canvas.dot((x, BULB_Y), 16, TRACK)
    filled = share(temperature, low, high)
    if filled:
        canvas.bar(x - 2, TUBE_TOP, x + 2, BULB_Y, filled, tuple((at * reach, rgb) for at, rgb in HEAT), upright=True)
    canvas.dot((x, BULB_Y), 10, HEAT[0][1])
    canvas.text((x, VALUE_Y), shown(temperature, "°"), 15, anchor="mm")
    canvas.text((x, LABEL_Y), label, 11, GREY, "mm", "Regular")


def fan_gauges(canvas, values):
    if not CASE_FANS_BACK_TO_FRONT:
        return
    columns = [FANS_LEFT + 24 + column * FAN_SPACING for column in range(len(CASE_FANS_BACK_TO_FRONT))]
    right = columns[-1] + 24
    grid(canvas, FANS_LEFT + 6, right - 6, [gauge_y(level) for level in GAUGE_GRID])
    percent_scale(canvas, FANS_LEFT)
    for level in (1, 0.5, 0):
        canvas.text((right, gauge_y(level)), f"{FAN_RPM_TOP * level / 1000:g}k" if level else "0", 10, GREY, "lm",
                    "Regular")
    canvas.text((right, LABEL_Y), "RPM", 10, GREY, "lm", "Regular")
    for x, (position, fan) in zip(columns, CASE_FANS_BACK_TO_FRONT.items()):
        rpm, setting = values[f"{fan} rpm"], values[f"{fan} duty"]
        canvas.bar(x - 5, GAUGE_TOP, x + 5, GAUGE_BOTTOM, share(rpm, 0, FAN_RPM_TOP), USE, upright=True)
        if setting is not None:
            y = gauge_y(percent(setting))
            canvas.draw.polygon(scaled(x - 14, y - 5, x - 7, y, x - 14, y + 5), fill=WHITE)
        canvas.text((x, VALUE_Y), shown(rpm, ""), 15, anchor="mm")
        canvas.text((x, LABEL_Y), position, 10, GREY, "mm", "Regular")


def alarms(values):
    """This PC's readings that only matter when something is wrong, as alerts: (name, detail, "safety")."""
    pump, hot_spot = values["pump"], values["gpu_hotspot"]
    found = []
    if pump is not None and pump < PUMP_ALARM_RPM:
        found.append(("PUMP", shown(pump, " RPM"), "safety"))
    if hot_spot is not None and hot_spot >= HOT_SPOT_ALARM_DEGREES:
        found.append(("GPU HOT SPOT", shown(hot_spot, "°"), "safety"))
    for position, fan in CASE_FANS_BACK_TO_FRONT.items():
        rpm, duty = values[f"{fan} rpm"], values[f"{fan} duty"]
        if rpm is not None and duty is not None and duty >= FAN_ALARM_DUTY and rpm < FAN_ALARM_RPM:
            found.append((f"{position} FAN STOPPED", "", "safety"))
    return found


def draw(values, history, home, weather, now):
    """history: remembered rows once a second, for the chart and the marks; home: rooms and alerts from home.Home."""
    canvas, moment = Canvas(), now.timestamp()
    usage_chart(canvas, history, moment)
    header(canvas, home, weather, alarms(values) + [tuple(alert) for alert in (home or {}).get("alerts", [])], now)
    for name, x in CHIPS:
        temperature, load = f"{name.lower()}_temp", f"{name.lower()}_load"
        chip_dial(canvas, (x, CHIP_DIAL_Y), name, values[temperature], values[load],
                  recent(history, temperature, moment), recent(history, load, moment))
        rows = chip_rows(values, name)
        chip_bars(canvas, x + 122, x + 262, rows, [recent(history, (name, label), moment) for label, *_ in rows])
    threads(canvas, values)
    thermometers(canvas, values)
    fan_gauges(canvas, values)
    return canvas.finish()