"""Turns the dials' fonts (Saira, and Kode Mono for the split-flap room names and alerts, both in the fonts
folder) into LVGL bitmap fonts for the screen's dial program.

Only the sizes and weights the dials use, found by recording layout.draw() with every reading known and once with
alarms, and only printable Latin-1 characters; the icon fonts only the icons layout names. Each glyph is drawn at
twice its size and scaled down, as layout draws its texts, and every digit gets the widest digit's room, as in
layout. The result is a C file in the build folder: the icon fonts are Microsoft's, so it is never committed.

Usage: python screen_fonts.py <output.c>
"""
import datetime
import math
import sys

from PIL import Image, ImageDraw

import layout
import screen_scene
import sensors

CHARACTERS = [*range(0x20, 0x7F), *range(0xA0, 0x100)]
BITS = 4


def calm_values():
    """Every reading known and none alarming, so the chart shows instead of alarms."""
    fans = {f"{fan} rpm": 1000 for fan in sensors.CASE_FANS_BACK_TO_FRONT.values()}
    return {key: 50 for key in sensors.WANTED} | fans | {"pump": 3000, "vram_total": 24576, "vram_used": 4096}


def sample_scenes():
    """Shapes for a calm moment with a chart, rooms and weather, and for one with alerts."""
    now = datetime.datetime(2026, 12, 12, 12, 0)
    history = [(now.timestamp() - age, {"cpu_load": 30 + age % 40, "gpu_load": 60 - age % 50, "cpu_temp": 50 + age % 30,
                                        "gpu_temp": 45 + age % 20}) for age in range(600)]
    home = {"rooms": [["LIVING", 22.5], ["BEDROOM", 21.0], ["ATTIC", 23.0], ["KITCHEN", 22.0], ["HALL", 24.5]],
            "alerts": []}
    calm = screen_scene.scene(calm_values(), history, home, (5.0, "sunny", 1.0, 9.0), now)
    alarm = screen_scene.scene(calm_values() | {"pump": 0, "gpu_hotspot": 110}, [], None, None, now)
    return calm + alarm


def styles():
    return screen_scene.text_styles(sample_scenes())


def glyph(size, weight, code):
    """(advance in 1/16 pixel, box width, box height, x offset, y offset from the baseline, 0-255 pixels)"""
    font, character = layout.font(size, weight), chr(code)
    room = layout.advance(size, weight, character)
    advance = round(room / layout.SCALE * 16)
    left, top, right, bottom = font.getbbox(character, anchor="ls")
    shift = (room - font.getlength(character)) / 2
    left, right = left + shift, right + shift
    left, top = math.floor(left / 2) * 2, math.floor(top / 2) * 2
    right, bottom = math.ceil(right / 2) * 2, math.ceil(bottom / 2) * 2
    if right <= left or bottom <= top:
        return advance, 0, 0, 0, 0, b""
    big = Image.new("L", (right - left, bottom - top))
    ImageDraw.Draw(big).text((shift - left, -top), character, font=font, fill=255, anchor="ls")
    small = big.resize(((right - left) // 2, (bottom - top) // 2), Image.LANCZOS)
    return advance, small.width, small.height, left // 2, -(bottom // 2), small.tobytes()


def packed(pixels):
    nibbles = [value >> 4 for value in pixels] + [0] * (len(pixels) % 2)
    return bytes(high << 4 | low for high, low in zip(nibbles[::2], nibbles[1::2]))


def ranges(codes):
    """(first code, count) for each run of codes in a row."""
    runs = []
    for code in codes:
        if runs and runs[-1][0] + runs[-1][1] == code:
            runs[-1][1] += 1
        else:
            runs.append([code, 1])
    return runs


def font_source(name, size, weight):
    font = layout.font(size, weight)
    ascent, descent = (math.ceil(v / layout.SCALE) for v in font.getmetrics())
    codes = sorted(map(ord, layout.ICON_CHARACTERS[weight])) if weight in layout.ICON_CHARACTERS else CHARACTERS
    bitmap, descriptions = bytearray(), ["{0}"]
    for code in codes:
        advance, width, height, x, y, pixels = glyph(size, weight, code)
        descriptions.append(f"{{.bitmap_index = {len(bitmap)}, .adv_w = {advance}, .box_w = {width}, "
                            f".box_h = {height}, .ofs_x = {x}, .ofs_y = {y}}}")
        bitmap += packed(pixels)
    cmaps, glyph_id = [], 1
    for first, count in ranges(codes):
        cmaps.append(f"{{.range_start = {first:#x}, .range_length = {count}, .glyph_id_start = {glyph_id}, "
                     f".type = LV_FONT_FMT_TXT_CMAP_FORMAT0_TINY}}")
        glyph_id += count
    return f"""
static const uint8_t {name}_bitmap[] = {{{",".join(map(str, bitmap)) or "0"}}};
static const lv_font_fmt_txt_glyph_dsc_t {name}_glyphs[] = {{{",".join(descriptions)}}};
static const lv_font_fmt_txt_cmap_t {name}_cmaps[] = {{{",".join(cmaps)}}};
static const lv_font_fmt_txt_dsc_t {name}_dsc = {{.glyph_bitmap = {name}_bitmap, .glyph_dsc = {name}_glyphs,
    .cmaps = {name}_cmaps, .cmap_num = {len(cmaps)}, .bpp = {BITS}, .bitmap_format = LV_FONT_FMT_TXT_PLAIN}};
static const lv_font_t {name} = {{.get_glyph_dsc = lv_font_get_glyph_dsc_fmt_txt,
    .get_glyph_bitmap = lv_font_get_bitmap_fmt_txt, .line_height = {ascent + descent}, .base_line = {descent},
    .subpx = LV_FONT_SUBPX_NONE, .static_bitmap = 1, .dsc = &{name}_dsc}};
"""


def source():
    found = styles()
    names = [f"font_{size}_{weight.lower()}" for size, weight in found]
    table = ",\n    ".join(f'{{{size}, "{weight}", &{name}}}' for (size, weight), name in zip(found, names))
    return ('#include "lvgl.h"\n#include "dial_fonts.h"\n'
            + "".join(font_source(name, size, weight) for (size, weight), name in zip(found, names))
            + f"\nconst DialFont DIAL_FONTS[] = {{\n    {table}\n}};\nconst int DIAL_FONT_COUNT = {len(found)};\n")


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    with open(sys.argv[1], "w", encoding="utf-8", newline="\n") as output:
        output.write(source())
