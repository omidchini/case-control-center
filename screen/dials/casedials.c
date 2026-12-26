/*
 * The screen's own dial program: draws the dials that tools/screen_scene.py describes, one shape per line on its
 * standard input and "FRAME" after each set. Meters, bars and polygons (the fan speed arrows) follow their new values
 * with gentle starts and ends (see Glide in dials_core.h), without a jolt however unevenly frames come; so do texts
 * that move. A text whose only change is its number counts to the new one with the same motion, so a number keeps pace
 * with its dial; a split-flap text (the rooms' names, the alerts) flips letter by letter to the new one (see
 * flip_text); any other text change fades the old text out as the new one fades in, in place. Charts scroll on steadily between the PC's lines (see chart_box in dials_core.h). After a fresh start, meters and bars sweep to full and back (see fill_target).
 * caselink starts it and passes the PC's SHOW lines on.
 *
 * It draws on the framebuffer, which lies above the stock picture program's layer and blends by its alpha byte. Until
 * the first frame, and again after STALE_MS without one, it shows the backdrop and WAITING alone rather than old
 * values. It leaves the framebuffer transparent when its input closes or it is told to stop, so the picture program,
 * which caselink resumes then, shows.
 * Under the dials the RAM's Fury light runs along the panels' frame edges as bars, one side at a time, panel after
 * panel, each in the next colour: the screen moves them itself, the PC only says where the edges are.
 * Every REPORT_MS it prints frames per second, its share of one core, its memory, its shape count, how often it
 * built shapes again because their kind or place changed (meters and bars then start from where they stood), the
 * charts' share of one core, its slowest drawing, how many drawings took longer than the panel shows a frame and
 * how many redrew the whole screen.
 *
 * Usage: casedials <backdrop: 800 x 480 pixels, 3 bytes each, red green blue, row by row>
 */
#include "dial_fonts.h"
#include "dials_core.h"
#include "lvgl.h"
#include "src/misc/cache/instance/lv_image_cache.h"

#include <fcntl.h>
#include <linux/fb.h>
#include <math.h>
#include <poll.h>
#include <signal.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/ioctl.h>
#include <time.h>
#include <unistd.h>

#define WIDTH 800
#define HEIGHT 480
#define FRAMEBUFFER "/dev/fb0"
#define MAX_SHAPES 320
#define LINE_BYTES 640
#define GLIDE_RATE 0.0065f
#define STILL_FILL 0.0005f
#define STILL_PIXELS 0.05f
#define CHART_STEP_PIXELS 0.5f
#define SWAP_MS 500
#define STALE_MS 10000
#define REPORT_MS 60000
#define PANEL_FRAME_S (1 / 59.1)
#define LONGEST_WAIT_MS 33
#define BACKGROUND 0x28040a
#define GLOW_WIDTH 120
#define WAITING "T 400 240 24 Regular mm e4c8c6ff waiting for the PC"
#define EDGE_CORE 3.0f
#define EDGE_HALO 12.0f
#define HALO_SHARE 0.4f
#define CASCADE_GAP_MS 1150
#define CASCADE_SPREAD_MS 2100
#define BAR_FADE_IN_S 0.6f
#define PANEL_DELAY_MS 500
#define PANEL_SPREAD_MS 1000

typedef struct Item {
    char line[LINE_BYTES];
    Shape shape;
    lv_obj_t *object;
    lv_obj_t *clip;
    lv_obj_t *inner;
    lv_obj_t *mirror;
    lv_grad_dsc_t gradient;
    lv_grad_dsc_t mirror_gradient;
    lv_image_dsc_t image;
    uint8_t *pixels;
    lv_point_precise_t points[SHAPE_MAX_POINTS];
    float shown;
    Glide fill;
    Glide corners[SHAPE_MAX_POINTS * 2];
    Glide number, at[2];
    float offset[2];
    NumberText counted;
    int counting, flipping;
    char flipped_from[SHAPE_TEXT_BYTES];
    float flipped_ms;
    char showing[SHAPE_TEXT_BYTES];
    float drawn[SHAPE_MAX_POINTS * 2];
    FuryEvent fury;
    uint32_t since;
    int busy, lit;
    float scrolled;
    int redraw, painted_from;
} Item;

static Item items[MAX_SHAPES];
static int item_count;
static char pending[MAX_SHAPES][LINE_BYTES];
static int pending_count;
static lv_image_dsc_t backdrop;
static unsigned frames, rebuilds, slow_drawings, whole_screens;
static long drawn_pixels;
static double chart_seconds, slowest_drawing;
static uint32_t sweep_began;
static volatile sig_atomic_t stopping;

static double seconds_now(void)
{
    struct timespec t;
    clock_gettime(CLOCK_MONOTONIC, &t);
    return t.tv_sec + t.tv_nsec / 1e9;
}

static uint32_t now_ms(void)
{
    struct timespec t;
    clock_gettime(CLOCK_MONOTONIC, &t);
    return (uint32_t)(t.tv_sec * 1000 + t.tv_nsec / 1000000);
}

static int32_t since_ms(const Item *item, uint32_t now)
{
    return (int32_t)(now - item->since);
}

static double cpu_seconds(void)
{
    struct timespec t;
    clock_gettime(CLOCK_PROCESS_CPUTIME_ID, &t);
    return t.tv_sec + t.tv_nsec / 1e9;
}

static long memory_kb(void)
{
    FILE *status = fopen("/proc/self/status", "r");
    char line[128];
    long kb = -1;
    while (status && fgets(line, sizeof line, status))
        if (sscanf(line, "VmRSS: %ld kB", &kb) == 1)
            break;
    if (status)
        fclose(status);
    return kb;
}

static void make_transparent(void)
{
    int fb = open(FRAMEBUFFER, O_WRONLY);
    struct fb_fix_screeninfo info;
    if (fb >= 0 && ioctl(fb, FBIOGET_FSCREENINFO, &info) == 0) {
        static const char zeros[4096];
        for (uint32_t left = info.smem_len; left > 0;) {
            ssize_t written = write(fb, zeros, left < sizeof zeros ? left : sizeof zeros);
            if (written <= 0)
                break;
            left -= (uint32_t)written;
        }
    }
    if (fb >= 0)
        close(fb);
}

static lv_color_t rgb_of(uint32_t rgba)
{
    return lv_color_make((uint8_t)(rgba >> 24), (uint8_t)(rgba >> 16), (uint8_t)(rgba >> 8));
}

static lv_opa_t alpha_of(uint32_t rgba)
{
    return (lv_opa_t)(rgba & 0xff);
}

static int32_t px(float value)
{
    return (int32_t)lroundf(value);
}

static const lv_font_t *font_for(int size, const char *weight)
{
    const lv_font_t *nearest = DIAL_FONTS[0].font;
    int distance = 1000;
    for (int i = 0; i < DIAL_FONT_COUNT; i++) {
        int off = abs(DIAL_FONTS[i].size - size) + (strcmp(DIAL_FONTS[i].weight, weight) ? 100 : 0);
        if (off < distance) {
            distance = off;
            nearest = DIAL_FONTS[i].font;
        }
    }
    return nearest;
}

static lv_obj_t *plain(lv_obj_t *(*create)(lv_obj_t *), lv_obj_t *parent)
{
    lv_obj_t *object = create(parent);
    lv_obj_remove_style_all(object);
    lv_obj_set_clickable(object, false);
    lv_obj_set_scrollable(object, false);
    return object;
}

/* Puts a text where its glide has come, when that is another pixel: the screen shows texts only on whole pixels. */
static void move_text(Item *item)
{
    int32_t x = px(item->at[0].shown.position - item->offset[0]);
    int32_t y = px(item->at[1].shown.position - item->offset[1]);
    if (x != lv_obj_get_style_x(item->object, LV_PART_MAIN) || y != lv_obj_get_style_y(item->object, LV_PART_MAIN))
        lv_obj_set_pos(item->object, x, y);
}

static void place_text(Item *item)
{
    const Shape *s = &item->shape;
    const lv_font_t *font = font_for(px(s->numbers[2]), s->weight);
    lv_point_t size;
    lv_text_get_size(&size, item->showing, font, 0, 0, LV_COORD_MAX, LV_TEXT_FLAG_NONE);
    int32_t line = lv_font_get_line_height(font);
    item->offset[0] = s->anchor[0] == 'm' ? size.x / 2.0f : s->anchor[0] == 'r' ? size.x : 0;
    item->offset[1] = s->anchor[1] == 'm'   ? line / 2.0f
                      : s->anchor[1] == 's' ? line - font->base_line
                      : s->anchor[1] == 'd' ? line
                                            : 0;
    lv_obj_set_style_text_font(item->object, font, 0);
    lv_obj_set_style_text_color(item->object, rgb_of(s->colour), 0);
    lv_obj_set_style_text_opa(item->object, alpha_of(s->colour), 0);
    lv_label_set_text(item->object, item->showing);
    move_text(item);
}

static void settle_text(Item *item)
{
    for (int c = 0; c < 2; c++)
        item->at[c] = (Glide){{item->shape.numbers[c], 0}, {item->shape.numbers[c], 0}};
}

/* Glides a text towards its place, resting there once within a hundredth of a pixel; returns whether it moved. */
static int glide_text(Item *item, float elapsed_ms)
{
    int moved = 0;
    for (int c = 0; c < 2; c++) {
        Glide *at = &item->at[c];
        float target = item->shape.numbers[c];
        if (at->shown.position == target && at->lead.position == target)
            continue;
        glide(at, target, elapsed_ms, GLIDE_RATE);
        if (fabsf(at->shown.position - target) < 0.01f && fabsf(at->lead.position - target) < 0.01f)
            *at = (Glide){{target, 0}, {target, 0}};
        moved = 1;
    }
    return moved;
}

static void set_opacity(void *object, int32_t opacity)
{
    lv_obj_set_style_opa(object, (lv_opa_t)opacity, 0);
}

static void delete_faded(lv_anim_t *anim)
{
    lv_obj_delete(anim->var);
}

/* Fades an object in, or out and then away, over SWAP_MS. */
static void fade(lv_obj_t *object, int in)
{
    lv_anim_t anim;
    lv_anim_init(&anim);
    lv_anim_set_var(&anim, object);
    lv_anim_set_exec_cb(&anim, set_opacity);
    lv_anim_set_values(&anim, in ? LV_OPA_TRANSP : LV_OPA_COVER, in ? LV_OPA_COVER : LV_OPA_TRANSP);
    lv_anim_set_duration(&anim, SWAP_MS);
    lv_anim_set_path_cb(&anim, lv_anim_path_ease_in_out);
    if (!in)
        lv_anim_set_completed_cb(&anim, delete_faded);
    set_opacity(object, in ? LV_OPA_TRANSP : LV_OPA_COVER);
    lv_anim_start(&anim);
}

static lv_obj_t *make_label(lv_obj_t *parent)
{
    lv_obj_t *label = lv_label_create(parent);
    lv_obj_set_clickable(label, false);
    return label;
}

/* Leaves the old label to fade out and fades a new one in at its place in the drawing order. */
static void swap_label(Item *item)
{
    lv_obj_t *old = item->object;
    item->object = make_label(lv_obj_get_parent(old));
    lv_obj_move_to_index(item->object, lv_obj_get_index(old));
    fade(old, 0);
    fade(item->object, 1);
}

/* Shows the text as it is, ready to count from its number when only that changes. */
static void show_text_as_is(Item *item)
{
    strcpy(item->showing, item->shape.text);
    item->counting = item->flipping = 0;
    float value = split_number(item->shape.text, &item->counted) ? item->counted.value : 0;
    item->number = (Glide){{value, 0}, {value, 0}};
}

/* Counts the number one step on; once it reads as the new text's number, shows that text itself. Returns whether the
 * text shown changed. */
static int count(Item *item, float elapsed_ms)
{
    char now[SHAPE_TEXT_BYTES], goal[SHAPE_TEXT_BYTES];
    glide(&item->number, item->counted.value, elapsed_ms, GLIDE_RATE);
    write_number(&item->counted, item->number.shown.position, now, sizeof now);
    write_number(&item->counted, item->counted.value, goal, sizeof goal);
    if (strcmp(now, goal) == 0)
        show_text_as_is(item);
    else if (strcmp(now, item->showing) != 0)
        strcpy(item->showing, now);
    else
        return 0;
    return 1;
}

/* Starts flipping from what the text shows now, so a flip cut short by a newer text goes on from where it stood. */
static void start_flip(Item *item)
{
    strcpy(item->flipped_from, item->showing);
    item->flipped_ms = 0;
    item->counting = 0;
    item->flipping = 1;
}

/* Flips the text on by a frame; once it shows the new text, shows that itself. Returns whether the text shown
 * changed. */
static int flip(Item *item, float elapsed_ms)
{
    char now[SHAPE_TEXT_BYTES];
    item->flipped_ms += elapsed_ms;
    if (flip_text(item->flipped_from, item->shape.text, item->flipped_ms, now, sizeof now))
        show_text_as_is(item);
    else if (strcmp(now, item->showing) != 0)
        strcpy(item->showing, now);
    else
        return 0;
    return 1;
}

static void place_box(Item *item)
{
    const float *n = item->shape.numbers;
    lv_obj_set_pos(item->object, px(n[0]), px(n[1]));
    lv_obj_set_size(item->object, LV_MAX(1, px(n[2] - n[0])), LV_MAX(1, px(n[3] - n[1])));
    lv_obj_set_style_radius(item->object, px(n[4]), 0);
    lv_obj_set_style_bg_color(item->object, rgb_of(item->shape.colour), 0);
    lv_obj_set_style_bg_opa(item->object, alpha_of(item->shape.colour), 0);
}

/* Lines and polygons get an object just around their points, so a change redraws only that part of the screen. */
static void place_points(Item *item, const float *at, int32_t margin)
{
    const Shape *s = &item->shape;
    float left = at[0], top = at[1], right = left, bottom = top;
    for (int i = 1; i < s->point_count; i++) {
        left = fminf(left, at[2 * i]);
        right = fmaxf(right, at[2 * i]);
        top = fminf(top, at[2 * i + 1]);
        bottom = fmaxf(bottom, at[2 * i + 1]);
    }
    int32_t x = px(left) - margin, y = px(top) - margin;
    for (int i = 0; i < s->point_count; i++) {
        item->points[i].x = px(at[2 * i]) - x;
        item->points[i].y = px(at[2 * i + 1]) - y;
    }
    lv_obj_set_pos(item->object, x, y);
    lv_obj_set_size(item->object, px(right) - x + margin + 1, px(bottom) - y + margin + 1);
}

static void place_line(Item *item)
{
    int32_t width = LV_MAX(1, px(item->shape.numbers[0]));
    place_points(item, item->shape.points, width);
    lv_line_set_points(item->object, item->points, (uint32_t)item->shape.point_count);
    lv_obj_set_style_line_width(item->object, width, 0);
    lv_obj_set_style_line_color(item->object, rgb_of(item->shape.colour), 0);
    lv_obj_set_style_line_opa(item->object, alpha_of(item->shape.colour), 0);
    lv_obj_set_style_line_rounded(item->object, true, 0);
}

static void draw_polygon(lv_event_t *event)
{
    Item *item = lv_event_get_user_data(event);
    lv_area_t area;
    lv_obj_get_coords(item->object, &area);
    lv_draw_triangle_dsc_t triangle;
    lv_draw_triangle_dsc_init(&triangle);
    triangle.color = rgb_of(item->shape.colour);
    triangle.opa = alpha_of(item->shape.colour);
    for (int i = 1; i + 1 < item->shape.point_count; i++) {
        const lv_point_precise_t *corners[3] = {&item->points[0], &item->points[i], &item->points[i + 1]};
        for (int c = 0; c < 3; c++) {
            triangle.p[c].x = area.x1 + corners[c]->x;
            triangle.p[c].y = area.y1 + corners[c]->y;
        }
        lv_draw_triangle(lv_event_get_layer(event), &triangle);
    }
}

static void place_polygon(Item *item)
{
    for (int c = 0; c < 2 * item->shape.point_count; c++)
        item->drawn[c] = item->corners[c].shown.position;
    place_points(item, item->drawn, 0);
    lv_obj_invalidate(item->object);
}

static void set_corners(Item *item)
{
    for (int c = 0; c < 2 * item->shape.point_count; c++)
        item->corners[c] = (Glide){{item->shape.points[c], 0}, {item->shape.points[c], 0}};
}

static void describe_image(Item *item, int width, int height)
{
    item->image.header.magic = LV_IMAGE_HEADER_MAGIC;
    item->image.header.cf = LV_COLOR_FORMAT_ARGB8888;
    item->image.header.w = (uint32_t)width;
    item->image.header.h = (uint32_t)height;
    item->image.header.stride = (uint32_t)width * 4;
    item->image.data_size = (uint32_t)width * height * 4;
    item->image.data = item->pixels;
}

/* The meter's colours all round, by angle; the arc's own mask, round ends included, cuts out what shows. */
static void make_ring(Item *item)
{
    const Shape *s = &item->shape;
    int size = 2 * px(s->numbers[2]);
    item->pixels = malloc((size_t)size * size * 4);
    if (!item->pixels)
        return;
    for (int y = 0; y < size; y++)
        for (int x = 0; x < size; x++) {
            float degrees = atan2f(y + 0.5f - size / 2.0f, x + 0.5f - size / 2.0f) * 180 / (float)M_PI;
            uint8_t rgb[3], *pixel = item->pixels + ((size_t)y * size + x) * 4;
            colour_at(s->stops, s->stop_count, ring_position(degrees, s->numbers[4], s->numbers[5]), rgb);
            pixel[0] = rgb[2];
            pixel[1] = rgb[1];
            pixel[2] = rgb[0];
            pixel[3] = 0xff;
        }
    describe_image(item, size, size);
}

static void make_gradient(Item *item)
{
    const Shape *s = &item->shape;
    lv_color_t colours[SHAPE_MAX_STOPS];
    uint8_t fractions[SHAPE_MAX_STOPS];
    for (int i = 0; i < s->stop_count; i++) {
        const Stop *stop = &s->stops[s->upright ? s->stop_count - 1 - i : i];
        colours[i] = lv_color_make(stop->rgb[0], stop->rgb[1], stop->rgb[2]);
        fractions[i] = (uint8_t)lroundf((s->upright ? 1 - stop->position : stop->position) * 255);
    }
    lv_grad_init_stops(&item->gradient, colours, NULL, fractions, s->stop_count);
    if (s->upright)
        lv_grad_vertical_init(&item->gradient);
    else
        lv_grad_horizontal_init(&item->gradient);
}

static void set_fill(Item *item, float fill)
{
    const Shape *s = &item->shape;
    item->shown = fill;
    if (s->kind == 'M') {
        lv_obj_set_style_arc_opa(item->object, fill > 0 ? LV_OPA_COVER : LV_OPA_TRANSP, LV_PART_INDICATOR);
        lv_arc_set_angles(item->object, px(s->numbers[4]), px(s->numbers[4] + s->numbers[5] * fill));
        return;
    }
    int32_t width = px(s->numbers[2] - s->numbers[0]), height = px(s->numbers[3] - s->numbers[1]);
    if (fill <= 0) {
        lv_obj_set_hidden(item->clip, true);
        return;
    }
    lv_obj_set_hidden(item->clip, false);
    if (s->upright) {
        int32_t shown = LV_MAX(1, px(height * fill));
        lv_obj_set_pos(item->clip, px(s->numbers[0]), px(s->numbers[1]) + height - shown);
        lv_obj_set_size(item->clip, width, shown);
        lv_obj_set_pos(item->inner, 0, shown - height);
    } else {
        lv_obj_set_pos(item->clip, px(s->numbers[0]), px(s->numbers[1]));
        lv_obj_set_size(item->clip, LV_MAX(1, px(width * fill)), height);
        lv_obj_set_pos(item->inner, 0, 0);
    }
}

/* A chart is a picture of its own, painted again as it scrolls on by CHART_STEP_PIXELS or gets new values; only the
 * rows it paints, now or before, are drawn again on the screen. */
static void make_chart(Item *item)
{
    Box box = chart_box(&item->shape);
    item->object = plain(lv_image_create, lv_screen_active());
    lv_obj_set_pos(item->object, box.left, box.top);
    item->pixels = malloc((size_t)box.width * box.height * 4);
    if (!item->pixels)
        return;
    describe_image(item, box.width, box.height);
    item->since = now_ms();
    item->painted_from = draw_chart(&item->shape, 0, item->pixels);
    lv_image_set_src(item->object, &item->image);
}

static void scroll_chart(Item *item, uint32_t now)
{
    float later = since_ms(item, now) / 1000.0f, scrolled = later * chart_speed(&item->shape);
    if (!item->pixels || (!item->redraw && fabsf(scrolled - item->scrolled) < CHART_STEP_PIXELS))
        return;
    Box box = chart_box(&item->shape);
    double began = seconds_now();
    int painted_from = draw_chart(&item->shape, later, item->pixels);
    chart_seconds += seconds_now() - began;
    int from = painted_from < item->painted_from ? painted_from : item->painted_from;
    lv_area_t changed = {box.left, box.top + from, box.left + box.width - 1, box.top + box.height - 1};
    lv_image_cache_drop(&item->image);
    if (from < box.height)
        lv_obj_invalidate_area(item->object, &changed);
    item->painted_from = painted_from;
    item->scrolled = scrolled;
    item->redraw = 0;
}

/* Moves meters, bars, polygons and texts on towards their latest values and places, and charts on in time. */
static void follow_values(float elapsed_ms, uint32_t now)
{
    for (int i = 0; i < item_count; i++) {
        Item *item = &items[i];
        if (item->shape.kind == 'M' || item->shape.kind == 'R') {
            glide(&item->fill, fill_target(item->shape.fill, (int32_t)(now - sweep_began)), elapsed_ms, GLIDE_RATE);
            float fill = LV_CLAMP(0.0f, item->fill.shown.position, 1.0f);
            if (fabsf(fill - item->shown) > STILL_FILL)
                set_fill(item, fill);
        } else if (item->shape.kind == 'P') {
            int moved = 0;
            for (int c = 0; c < 2 * item->shape.point_count; c++) {
                glide(&item->corners[c], item->shape.points[c], elapsed_ms, GLIDE_RATE);
                moved |= fabsf(item->corners[c].shown.position - item->drawn[c]) > STILL_PIXELS;
            }
            if (moved)
                place_polygon(item);
        } else if (item->shape.kind == 'T') {
            if ((item->counting && count(item, elapsed_ms)) || (item->flipping && flip(item, elapsed_ms)))
                place_text(item);
            if (glide_text(item, elapsed_ms))
                move_text(item);
        } else if (item->shape.kind == 'C') {
            scroll_chart(item, now);
        }
    }
}

static void pulse_glow(void *item, int32_t opacity)
{
    Item *glow = item;
    lv_obj_set_style_bg_opa(glow->object, (lv_opa_t)opacity, 0);
    lv_obj_set_style_bg_opa(glow->mirror, (lv_opa_t)opacity, 0);
}

static lv_obj_t *glow_strip(lv_grad_dsc_t *gradient, lv_color_t colour, int32_t height, int from_left)
{
    lv_color_t colours[2] = {colour, colour};
    lv_opa_t opacities[2] = {from_left ? LV_OPA_COVER : LV_OPA_TRANSP, from_left ? LV_OPA_TRANSP : LV_OPA_COVER};
    uint8_t fractions[2] = {0, 255};
    lv_grad_init_stops(gradient, colours, opacities, fractions, 2);
    lv_grad_horizontal_init(gradient);
    lv_obj_t *strip = plain(lv_obj_create, lv_screen_active());
    lv_obj_set_pos(strip, from_left ? 0 : WIDTH - GLOW_WIDTH, 0);
    lv_obj_set_size(strip, GLOW_WIDTH, height);
    lv_obj_set_style_bg_grad(strip, gradient, 0);
    lv_obj_set_style_bg_opa(strip, LV_OPA_TRANSP, 0);
    return strip;
}

/* The backdrop's side glow above the panels brightens and fades once a period, up to the colour's alpha: a test of
 * moving backgrounds. */
static void make_glow(Item *item)
{
    lv_color_t colour = rgb_of(item->shape.colour);
    int32_t height = px(item->shape.numbers[1]);
    item->object = glow_strip(&item->gradient, colour, height, 1);
    item->mirror = glow_strip(&item->mirror_gradient, colour, height, 0);
    uint32_t half = (uint32_t)LV_MAX(100, px(item->shape.numbers[0] / 2));
    lv_anim_t pulse;
    lv_anim_init(&pulse);
    lv_anim_set_var(&pulse, item);
    lv_anim_set_exec_cb(&pulse, pulse_glow);
    lv_anim_set_values(&pulse, 0, alpha_of(item->shape.colour));
    lv_anim_set_duration(&pulse, half);
    lv_anim_set_reverse_duration(&pulse, half);
    lv_anim_set_repeat_count(&pulse, LV_ANIM_REPEAT_INFINITE);
    lv_anim_set_path_cb(&pulse, lv_anim_path_ease_in_out);
    lv_anim_start(&pulse);
}

static lv_obj_t *glow_box(void)
{
    lv_obj_t *box = plain(lv_obj_create, lv_screen_active());
    lv_obj_set_style_radius(box, LV_RADIUS_CIRCLE, 0);
    lv_obj_set_hidden(box, true);
    return box;
}

/* A frame edge's Fury light with its halo below it, dark until a bar runs along it. */
static void make_light(Item *item)
{
    item->mirror = glow_box();
    item->object = glow_box();
}

static void place_glowing(lv_obj_t *box, float x0, float y0, float x1, float y1, float thickness, lv_opa_t opacity)
{
    float half = thickness / 2;
    int32_t left = px(fminf(x0, x1) - half), top = px(fminf(y0, y1) - half);
    lv_obj_set_pos(box, left, top);
    lv_obj_set_size(box, LV_MAX(1, px(fmaxf(x0, x1) + half) - left), LV_MAX(1, px(fmaxf(y0, y1) + half) - top));
    lv_obj_set_style_bg_opa(box, opacity, 0);
    lv_obj_set_hidden(box, false);
}

/* Lights the stretch from (x0, y0) to (x1, y1) up to the edge's opacity. */
static void light_up(Item *item, float x0, float y0, float x1, float y1, float brightness)
{
    float peak = item->shape.numbers[5] * brightness;
    place_glowing(item->object, x0, y0, x1, y1, EDGE_CORE, (lv_opa_t)peak);
    place_glowing(item->mirror, x0, y0, x1, y1, EDGE_HALO, (lv_opa_t)(peak * HALO_SHARE));
    item->lit = 1;
}

static void colour_light(Item *item, const Stop *stop)
{
    lv_color_t colour = lv_color_make(stop->rgb[0], stop->rgb[1], stop->rgb[2]);
    lv_obj_set_style_bg_color(item->object, colour, 0);
    lv_obj_set_style_bg_color(item->mirror, colour, 0);
}

static void darken(Item *item)
{
    if (!item->lit)
        return;
    lv_obj_set_hidden(item->object, true);
    lv_obj_set_hidden(item->mirror, true);
    item->lit = 0;
}

static float random_share(void)
{
    return (float)rand() / (float)RAND_MAX;
}

/* One Fury bar on one side of every panel, panel after panel either way round, as it runs over the RAM's sticks one
 * after another, in the next of the edges' colours; an edge still busy with the last one sits it out. */
static void start_cascade(uint32_t now)
{
    static unsigned cascades;
    float random[3];
    for (int i = 0; i < 3; i++)
        random[i] = random_share();
    FuryEvent event = fury_event(random);
    int side = rand() % 4, backwards = rand() % 2;
    uint32_t at = now;
    cascades++;
    for (int i = 0; i < item_count; i++) {
        Item *edge = &items[backwards ? item_count - 1 - i : i];
        if (edge->shape.kind != 'F' || (int)edge->shape.numbers[0] != side || edge->busy)
            continue;
        colour_light(edge, &edge->shape.stops[cascades % (unsigned)edge->shape.stop_count]);
        edge->fury = event;
        edge->since = at;
        edge->busy = 1;
        at += PANEL_DELAY_MS + (uint32_t)(rand() % PANEL_SPREAD_MS);
    }
}

static void animate_edge(Item *item, uint32_t now)
{
    const float *n = item->shape.numbers;
    float first, last, brightness, t = since_ms(item, now) / 1000.0f;
    if (item->busy && fury_light(&item->fury, t, &first, &last, &brightness)) {
        brightness *= fminf(t / BAR_FADE_IN_S, 1);
        light_up(item, n[1] + (n[3] - n[1]) * first, n[2] + (n[4] - n[2]) * first, n[1] + (n[3] - n[1]) * last,
                 n[2] + (n[4] - n[2]) * last, brightness);
        return;
    }
    if (since_ms(item, now) >= 0)
        item->busy = 0;
    darken(item);
}

static void animate_background(uint32_t now)
{
    static uint32_t next_cascade;
    if ((int32_t)(now - next_cascade) >= 0) {
        start_cascade(now);
        next_cascade = now + CASCADE_GAP_MS + (uint32_t)(rand() % CASCADE_SPREAD_MS);
    }
    for (int i = 0; i < item_count; i++)
        if (items[i].shape.kind == 'F')
            animate_edge(&items[i], now);
}

static void make_meter(Item *item)
{
    const Shape *s = &item->shape;
    int32_t radius = px(s->numbers[2]), width = px(s->numbers[3]);
    item->object = plain(lv_arc_create, lv_screen_active());
    lv_obj_remove_style(item->object, NULL, LV_PART_KNOB);
    lv_obj_set_pos(item->object, px(s->numbers[0]) - radius, px(s->numbers[1]) - radius);
    lv_obj_set_size(item->object, 2 * radius, 2 * radius);
    lv_arc_set_bg_angles(item->object, px(s->numbers[4]), px(s->numbers[4] + s->numbers[5]));
    lv_obj_set_style_arc_width(item->object, width, LV_PART_MAIN);
    lv_obj_set_style_arc_color(item->object, rgb_of(s->colour), LV_PART_MAIN);
    lv_obj_set_style_arc_opa(item->object, alpha_of(s->colour), LV_PART_MAIN);
    lv_obj_set_style_arc_rounded(item->object, true, LV_PART_MAIN);
    make_ring(item);
    lv_obj_set_style_arc_width(item->object, width, LV_PART_INDICATOR);
    lv_obj_set_style_arc_rounded(item->object, true, LV_PART_INDICATOR);
    if (item->pixels)
        lv_obj_set_style_arc_image_src(item->object, &item->image, LV_PART_INDICATOR);
    else
        lv_obj_set_style_arc_color(item->object, rgb_of(s->colour), LV_PART_INDICATOR);
}

static void make_bar(Item *item)
{
    const float *n = item->shape.numbers;
    int32_t width = px(n[2] - n[0]), height = px(n[3] - n[1]);
    item->object = plain(lv_obj_create, lv_screen_active());
    lv_obj_set_pos(item->object, px(n[0]), px(n[1]));
    lv_obj_set_size(item->object, width, height);
    lv_obj_set_style_radius(item->object, LV_RADIUS_CIRCLE, 0);
    lv_obj_set_style_bg_color(item->object, rgb_of(item->shape.colour), 0);
    lv_obj_set_style_bg_opa(item->object, alpha_of(item->shape.colour), 0);
    item->clip = plain(lv_obj_create, lv_screen_active());
    lv_obj_set_style_radius(item->clip, LV_RADIUS_CIRCLE, 0);
    lv_obj_set_style_clip_corner(item->clip, true, 0);
    item->inner = plain(lv_obj_create, item->clip);
    lv_obj_set_size(item->inner, width, height);
    make_gradient(item);
    lv_obj_set_style_bg_opa(item->inner, LV_OPA_COVER, 0);
    lv_obj_set_style_bg_grad(item->inner, &item->gradient, 0);
}

static void create(Item *item, float start)
{
    switch (item->shape.kind) {
    case 'T':
        item->object = make_label(lv_screen_active());
        show_text_as_is(item);
        settle_text(item);
        place_text(item);
        break;
    case 'B':
        item->object = plain(lv_obj_create, lv_screen_active());
        place_box(item);
        break;
    case 'M':
        make_meter(item);
        break;
    case 'R':
        make_bar(item);
        break;
    case 'L':
        item->object = plain(lv_line_create, lv_screen_active());
        place_line(item);
        break;
    case 'P':
        item->object = plain(lv_obj_create, lv_screen_active());
        lv_obj_add_event_cb(item->object, draw_polygon, LV_EVENT_DRAW_MAIN, item);
        set_corners(item);
        place_polygon(item);
        break;
    case 'G':
        make_glow(item);
        break;
    case 'F':
        make_light(item);
        break;
    case 'C':
        make_chart(item);
        break;
    }
    if (item->shape.kind == 'M' || item->shape.kind == 'R') {
        item->fill = (Glide){{start, 0}, {start, 0}};
        set_fill(item, start);
    }
}

static void destroy(Item *item)
{
    lv_anim_delete(item, NULL);
    if (item->mirror)
        lv_obj_delete(item->mirror);
    if (item->clip)
        lv_obj_delete(item->clip);
    if (item->object)
        lv_obj_delete(item->object);
    if (item->pixels) {
        lv_image_cache_drop(&item->image);
        free(item->pixels);
    }
    memset(item, 0, sizeof *item);
}

/* Whether a new shape can take over an item's objects, keeping its place in the drawing order. */
static int fits(const Item *item, const Shape *shape)
{
    if (item->shape.kind != shape->kind)
        return 0;
    if (shape->kind == 'C')
        return same_except_values(&item->shape, shape);
    return !strchr("MRGF", shape->kind) || same_except_fill(&item->shape, shape);
}

static void update(Item *item, const Shape *shape)
{
    int corners_changed = shape->point_count != item->shape.point_count;
    int flips = flips_between(&item->shape, shape);
    int counts = !flips && shape->kind == 'T' && counts_between(item->shape.text, shape->text, &item->counted);
    int swaps = !flips && shape->kind == 'T' && swaps_softly(item->shape.text, shape->text);
    item->shape = *shape;
    switch (shape->kind) {
    case 'T':
        if (flips)
            start_flip(item);
        else if (counts)
            item->counting = 1;
        else
            show_text_as_is(item);
        if (swaps) {
            swap_label(item);
            settle_text(item);
        }
        place_text(item);
        break;
    case 'B':
        place_box(item);
        break;
    case 'L':
        place_line(item);
        break;
    case 'P':
        if (corners_changed) {
            set_corners(item);
            place_polygon(item);
        }
        break;
    case 'C':
        item->since = now_ms();
        item->redraw = 1;
        break;
    }
}

static void destroy_from(int first)
{
    for (int i = first; i < item_count; i++)
        destroy(&items[i]);
}

/* Applies the frame's shapes: in place while each fits the item at its position; from the first that does not, the
 * rest is built again, which keeps the drawing order. A text built again fades out where it was. */
static void apply_frame(void)
{
    static Shape shapes[MAX_SHAPES], before[MAX_SHAPES];
    static float fills[MAX_SHAPES];
    static lv_obj_t *leaving[MAX_SHAPES];
    static const char *lines[MAX_SHAPES];
    int count = 0, keep = -1, replaced = 0;
    for (int i = 0; i < pending_count; i++) {
        if (!parse_shape(pending[i], &shapes[count])) {
            printf("ignored a shape: %.60s\n", pending[i]);
            continue;
        }
        lines[count] = pending[i];
        if (keep < 0 && (count >= item_count || !fits(&items[count], &shapes[count])))
            keep = count;
        count++;
    }
    if (keep < 0)
        keep = count;
    for (int i = keep; i < item_count; i++) {
        int fades = items[i].shape.kind == 'T';
        before[replaced] = items[i].shape;
        fills[replaced] = items[i].shown;
        leaving[replaced++] = fades ? items[i].object : NULL;
        if (fades)
            items[i].object = NULL;
    }
    destroy_from(keep);
    for (int i = 0; i < keep; i++)
        if (strcmp(items[i].line, lines[i]) != 0)
            update(&items[i], &shapes[i]);
    for (int i = keep; i < count; i++) {
        items[i].shape = shapes[i];
        int earlier = take_same(before, replaced, &shapes[i]);
        create(&items[i], earlier < 0 ? 0 : fills[earlier]);
        if (earlier < 0 && shapes[i].kind == 'T')
            fade(items[i].object, 1);
    }
    for (int i = 0; i < replaced; i++)
        if (leaving[i] && before[i].kind)
            fade(leaving[i], 0);
        else if (leaving[i])
            lv_obj_delete(leaving[i]);
    if (replaced)
        rebuilds++;
    item_count = count;
    for (int i = 0; i < count; i++)
        strcpy(items[i].line, lines[i]);
}

static void clear_items(void)
{
    destroy_from(0);
    item_count = 0;
}

static void load_backdrop(const char *path)
{
    size_t count = (size_t)WIDTH * HEIGHT, size = count * 3;
    uint8_t *pixels = malloc(count * 4);
    FILE *file = fopen(path, "rb");
    size_t got = pixels && file ? fread(pixels, 1, size, file) : 0;
    if (file)
        fclose(file);
    lv_obj_t *screen = lv_screen_active();
    lv_obj_set_style_bg_color(screen, lv_color_hex(BACKGROUND), 0);
    lv_obj_set_style_bg_opa(screen, LV_OPA_COVER, 0);
    if (got != size) {
        printf("no backdrop at %s, plain background\n", path);
        free(pixels);
        return;
    }
    /* In the screen's own four bytes a pixel, so drawing it is a plain copy, from the last pixel back to the first. */
    for (size_t i = count; i-- > 0;) {
        uint8_t red = pixels[3 * i], green = pixels[3 * i + 1], blue = pixels[3 * i + 2];
        pixels[4 * i] = blue;
        pixels[4 * i + 1] = green;
        pixels[4 * i + 2] = red;
        pixels[4 * i + 3] = 0xff;
    }
    backdrop.header.magic = LV_IMAGE_HEADER_MAGIC;
    backdrop.header.cf = LV_COLOR_FORMAT_XRGB8888;
    backdrop.header.w = WIDTH;
    backdrop.header.h = HEIGHT;
    backdrop.header.stride = WIDTH * 4;
    backdrop.data_size = (uint32_t)(count * 4);
    backdrop.data = pixels;
    lv_obj_t *image = lv_image_create(screen);
    lv_image_set_src(image, &backdrop);
    lv_obj_set_pos(image, 0, 0);
}

static void take_line(const char *line, int *frame_ready)
{
    if (strcmp(line, "FRAME") == 0)
        *frame_ready = 1;
    else if (pending_count < MAX_SHAPES && strlen(line) < LINE_BYTES)
        strcpy(pending[pending_count++], line);
}

/* Reads what has arrived, up to the end of a frame, keeping the rest for later; returns 0 once the input closed. */
static int read_input(int *frame_ready)
{
    static char buffer[16384];
    static size_t used;
    for (;;) {
        char *end;
        while ((end = memchr(buffer, '\n', used))) {
            *end = '\0';
            take_line(buffer, frame_ready);
            size_t line = (size_t)(end - buffer) + 1;
            memmove(buffer, end + 1, used - line);
            used -= line;
            if (*frame_ready)
                return 1;
        }
        if (used == sizeof buffer)
            used = 0;
        ssize_t count = read(0, buffer + used, sizeof buffer - used);
        if (count == 0)
            return 0;
        if (count < 0)
            return 1;
        used += (size_t)count;
    }
}

static void count_drawn(lv_event_t *event)
{
    const lv_area_t *area = lv_event_get_param(event);
    drawn_pixels += lv_area_get_size(area);
}

static void count_frame(lv_event_t *event)
{
    (void)event;
    frames++;
    whole_screens += drawn_pixels >= (long)WIDTH * HEIGHT;
    drawn_pixels = 0;
}

static void stop(int signal_number)
{
    (void)signal_number;
    stopping = 1;
}

int main(int argc, char **argv)
{
    if (argc != 2) {
        puts("usage: casedials <backdrop>");
        return 2;
    }
    setvbuf(stdout, NULL, _IOLBF, 0);
    srand(now_ms());
    signal(SIGTERM, stop);
    signal(SIGINT, stop);
    fcntl(0, F_SETFL, O_NONBLOCK);
    lv_init();
    lv_tick_set_cb(now_ms);
    lv_display_t *display = lv_linux_fbdev_create();
    if (lv_linux_fbdev_set_file(display, FRAMEBUFFER) != LV_RESULT_OK) {
        puts("cannot open " FRAMEBUFFER);
        return 1;
    }
    lv_display_add_event_cb(display, count_drawn, LV_EVENT_FLUSH_START, NULL);
    lv_display_add_event_cb(display, count_frame, LV_EVENT_RENDER_READY, NULL);
    load_backdrop(argv[1]);
    printf("ready, %d fonts\n", DIAL_FONT_COUNT);

    static Item waiting;
    parse_shape(WAITING, &waiting.shape);
    create(&waiting, 0);
    int open = 1;
    uint32_t last_frame = 0, report = now_ms(), followed = now_ms();
    double cpu_at_report = cpu_seconds();
    while (open && !stopping) {
        int frame_ready = 0;
        open = read_input(&frame_ready);
        if (frame_ready) {
            if (!item_count)
                sweep_began = now_ms();
            apply_frame();
            pending_count = 0;
            last_frame = now_ms();
            lv_obj_set_hidden(waiting.object, true);
            continue;
        }
        if (item_count && now_ms() - last_frame > STALE_MS) {
            clear_items();
            lv_obj_set_hidden(waiting.object, false);
            puts("no frame for 10 s: waiting for the PC");
        }
        uint32_t moment = now_ms();
        follow_values((float)(moment - followed), moment);
        animate_background(moment);
        followed = moment;
        unsigned frames_before = frames;
        double began = seconds_now();
        uint32_t wait = lv_timer_handler();
        if (frames != frames_before) {
            double took = seconds_now() - began;
            slowest_drawing = fmax(slowest_drawing, took);
            slow_drawings += took > PANEL_FRAME_S;
        }
        struct pollfd input = {0, POLLIN, 0};
        poll(&input, 1, (int)LV_MIN(wait, LONGEST_WAIT_MS));
        uint32_t now = now_ms();
        if (now - report >= REPORT_MS) {
            double cpu = cpu_seconds();
            printf("%.1f frames per second, %.0f%% of one core, memory %ld kB, %d shapes, built again %u times, "
                   "charts %.0f%% of one core, slowest drawing %.1f ms, %u drawings over %.1f ms, %u of the whole screen\n",
                   frames * 1000.0 / (now - report), (cpu - cpu_at_report) * 100000.0 / (now - report), memory_kb(),
                   item_count, rebuilds, chart_seconds * 100000.0 / (now - report), slowest_drawing * 1000,
                   slow_drawings, PANEL_FRAME_S * 1000, whole_screens);
            frames = rebuilds = slow_drawings = whole_screens = 0;
            chart_seconds = slowest_drawing = 0;
            report = now;
            cpu_at_report = cpu;
        }
    }
    lv_display_delete(display);
    make_transparent();
    puts(stopping ? "stopped" : "input closed");
    return 0;
}
