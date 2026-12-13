#include "dials_core.h"

#include <ctype.h>
#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

static const char *skip_spaces(const char *p)
{
    while (*p == ' ')
        p++;
    return p;
}

static const char *word(const char *p, char *out, size_t size)
{
    p = skip_spaces(p);
    size_t length = strcspn(p, " ");
    if (!length || length >= size)
        return NULL;
    memcpy(out, p, length);
    out[length] = '\0';
    return p + length;
}

static const char *number(const char *p, float *out)
{
    char text[24], *end;
    if (!(p = word(p, text, sizeof text)))
        return NULL;
    *out = strtof(text, &end);
    return *end ? NULL : p;
}

static const char *numbers(const char *p, float *out, int count)
{
    for (int i = 0; p && i < count; i++)
        p = number(p, &out[i]);
    return p;
}

static int hex_digits(const char *text, int digits, uint32_t *out)
{
    char *end;
    if ((int)strlen(text) != digits || strspn(text, "0123456789abcdef") != (size_t)digits)
        return 0;
    *out = (uint32_t)strtoul(text, &end, 16);
    return 1;
}

static const char *colour(const char *p, uint32_t *out)
{
    char text[12];
    if (!(p = word(p, text, sizeof text)) || !hex_digits(text, 8, out))
        return NULL;
    return p;
}

static const char *fill(const char *p, float *out)
{
    char text[16], *end;
    if (!(p = word(p, text, sizeof text)))
        return NULL;
    if (strcmp(text, "-") == 0) {
        *out = -1;
        return p;
    }
    *out = strtof(text, &end);
    return *end || *out < 0 || *out > 1 ? NULL : p;
}

static const char *stops(const char *p, Shape *shape)
{
    char text[128];
    if (!(p = word(p, text, sizeof text)))
        return NULL;
    for (char *stop = strtok(text, ","); stop; stop = strtok(NULL, ",")) {
        char *colon = strchr(stop, ':');
        uint32_t rgb;
        if (!colon || shape->stop_count == SHAPE_MAX_STOPS || !hex_digits(colon + 1, 6, &rgb))
            return NULL;
        Stop *s = &shape->stops[shape->stop_count++];
        s->position = strtof(stop, NULL);
        s->rgb[0] = (uint8_t)(rgb >> 16);
        s->rgb[1] = (uint8_t)(rgb >> 8);
        s->rgb[2] = (uint8_t)rgb;
    }
    return shape->stop_count ? p : NULL;
}

/* A comma list of numbers; with unknown_allowed, "-" stands for an unknown one, kept as -1. */
static const char *comma_numbers(const char *p, float *out, int most, int *count, int unknown_allowed)
{
    char text[512];
    if (!(p = word(p, text, sizeof text)))
        return NULL;
    *count = 0;
    for (char *item = strtok(text, ","); item; item = strtok(NULL, ",")) {
        char *end;
        if (*count == most)
            return NULL;
        if (unknown_allowed && strcmp(item, "-") == 0) {
            out[(*count)++] = -1;
            continue;
        }
        out[*count] = strtof(item, &end);
        if (*end || end == item)
            return NULL;
        (*count)++;
    }
    return p;
}

static int chart_is_sound(const Shape *shape, int corners)
{
    for (int i = 0; i < shape->value_count; i++)
        if (shape->values[i] > 100 || (shape->values[i] < 0 && shape->values[i] != -1))
            return 0;
    return corners % 2 == 0 && shape->point_count >= 3 && shape->value_count > 0 && shape->numbers[CHART_FADE] > 0 &&
           shape->numbers[CHART_WINDOW] > 0 && shape->numbers[CHART_STEP] > 0;
}

static const char *points(const char *p, Shape *shape)
{
    float value;
    int count = 0;
    while (*(p = skip_spaces(p))) {
        if (count == SHAPE_MAX_POINTS * 2 || !(p = number(p, &value)))
            return NULL;
        shape->points[count++] = value;
    }
    shape->point_count = count / 2;
    return count >= 4 && count % 2 == 0 ? p : NULL;
}

static int at_end(const char *p)
{
    return p && *skip_spaces(p) == '\0';
}

int parse_shape(const char *line, Shape *shape)
{
    memset(shape, 0, sizeof *shape);
    shape->kind = line[0];
    if (!line[0] || line[1] != ' ')
        return 0;
    const char *p = line + 1;
    char flag[4];
    switch (shape->kind) {
    case 'T':
        p = numbers(p, shape->numbers, 3);
        p = p ? word(p, shape->weight, sizeof shape->weight) : NULL;
        p = p ? word(p, shape->anchor, sizeof shape->anchor) : NULL;
        p = p ? colour(p, &shape->colour) : NULL;
        if (!p || (*p != ' ' && *p) || strlen(p + (*p == ' ')) >= SHAPE_TEXT_BYTES)
            return 0;
        strcpy(shape->text, p + (*p == ' '));
        return strlen(shape->anchor) == 2;
    case 'B':
        p = numbers(p, shape->numbers, 5);
        return at_end(p ? colour(p, &shape->colour) : NULL);
    case 'M':
        p = numbers(p, shape->numbers, 6);
        p = p ? fill(p, &shape->fill) : NULL;
        p = p ? colour(p, &shape->colour) : NULL;
        return at_end(p ? stops(p, shape) : NULL);
    case 'R':
        p = numbers(p, shape->numbers, 4);
        p = p ? fill(p, &shape->fill) : NULL;
        p = p ? colour(p, &shape->colour) : NULL;
        p = p ? stops(p, shape) : NULL;
        p = p ? word(p, flag, sizeof flag) : NULL;
        shape->upright = p && strcmp(flag, "1") == 0;
        return at_end(p) && (shape->upright || strcmp(flag, "0") == 0);
    case 'L':
        p = colour(p, &shape->colour);
        p = p ? number(p, &shape->numbers[0]) : NULL;
        return at_end(p ? points(p, shape) : NULL);
    case 'P':
        p = colour(p, &shape->colour);
        return at_end(p ? points(p, shape) : NULL);
    case 'G':
        p = colour(p, &shape->colour);
        return at_end(p ? numbers(p, shape->numbers, 2) : NULL);
    case 'F':
        p = numbers(p, shape->numbers, 6);
        return at_end(p ? stops(p, shape) : NULL);
    case 'C': {
        int corners = 0;
        p = colour(p, &shape->colour);
        p = p ? colour(p, &shape->line_colour) : NULL;
        p = p ? numbers(p, shape->numbers, 4) : NULL;
        p = p ? comma_numbers(p, shape->points, SHAPE_MAX_POINTS * 2, &corners, 0) : NULL;
        p = p ? comma_numbers(p, shape->values, CHART_MAX_VALUES, &shape->value_count, 1) : NULL;
        shape->point_count = corners / 2;
        return at_end(p) && chart_is_sound(shape, corners);
    }
    default:
        return 0;
    }
}

int same_except_fill(const Shape *a, const Shape *b)
{
    Shape first = *a, second = *b;
    first.fill = second.fill = 0;
    return memcmp(&first, &second, sizeof first) == 0;
}

int same_except_values(const Shape *a, const Shape *b)
{
    Shape first = *a, second = *b;
    memset(first.values, 0, sizeof first.values);
    memset(second.values, 0, sizeof second.values);
    first.value_count = second.value_count = 0;
    first.numbers[CHART_AGE] = second.numbers[CHART_AGE] = 0;
    return memcmp(&first, &second, sizeof first) == 0;
}

void colour_at(const Stop *stops, int count, float position, uint8_t rgb[3])
{
    for (int i = 0; i + 1 < count; i++) {
        if (position <= stops[i + 1].position) {
            float mix = (position - stops[i].position) / (stops[i + 1].position - stops[i].position);
            for (int c = 0; c < 3; c++)
                rgb[c] = (uint8_t)lroundf(stops[i].rgb[c] + (stops[i + 1].rgb[c] - stops[i].rgb[c]) * mix);
            return;
        }
    }
    memcpy(rgb, stops[count - 1].rgb, 3);
}

float ring_position(float degrees, float start, float sweep)
{
    float offset = fmodf(degrees - start, 360);
    if (offset < 0)
        offset += 360;
    if (offset <= sweep)
        return offset / sweep;
    return offset - sweep < 360 - offset ? 1 : 0;
}

int take_same(Shape *shapes, int count, const Shape *shape)
{
    for (int i = 0; i < count; i++)
        if (shapes[i].kind && same_except_fill(&shapes[i], shape)) {
            shapes[i].kind = 0;
            return i;
        }
    return -1;
}

void follow(Follower *f, float target, float elapsed_ms, float rate_per_ms)
{
    float away = f->position - target, push = f->speed + rate_per_ms * away, fade = expf(-rate_per_ms * elapsed_ms);
    f->position = target + (away + push * elapsed_ms) * fade;
    f->speed = (f->speed - rate_per_ms * push * elapsed_ms) * fade;
}

static int digit(char c)
{
    return isdigit((unsigned char)c);
}

int split_number(const char *text, NumberText *parts)
{
    const char *start = text;
    while (*start && !digit(*start))
        start++;
    if (!*start)
        return 0;
    int negative = start > text && start[-1] == '-';
    double value = 0;
    const char *end = start;
    parts->grouped = parts->decimals = 0;
    for (;; end++) {
        if (digit(*end))
            value = value * 10 + (*end - '0');
        else if (*end == ',' && digit(end[1]))
            parts->grouped = 1;
        else
            break;
    }
    if (*end == '.' && digit(end[1]))
        for (double unit = 0.1; digit(*++end); unit /= 10, parts->decimals++)
            value += (*end - '0') * unit;
    snprintf(parts->before, sizeof parts->before, "%.*s", (int)(start - text - negative), text);
    snprintf(parts->after, sizeof parts->after, "%s", end);
    parts->value = (float)(negative ? -value : value);
    return 1;
}

int counts_between(const char *from, const char *to, NumberText *parts)
{
    NumberText earlier;
    if (!split_number(from, &earlier) || !split_number(to, parts))
        return 0;
    parts->grouped |= earlier.grouped;
    return strcmp(earlier.before, parts->before) == 0 && strcmp(earlier.after, parts->after) == 0;
}

void write_number(const NumberText *parts, float value, char *text, size_t size)
{
    double scale = pow(10, parts->decimals), rounded = round(value * scale) / scale;
    char plain[48], written[64];
    snprintf(plain, sizeof plain, "%.*f", parts->decimals, fabs(rounded));
    size_t whole = strcspn(plain, "."), at = 0;
    for (size_t i = 0; i < whole; i++) {
        if (parts->grouped && i > 0 && (whole - i) % 3 == 0)
            written[at++] = ',';
        written[at++] = plain[i];
    }
    snprintf(written + at, sizeof written - at, "%s", plain + whole);
    snprintf(text, size, "%s%s%s%s", parts->before, rounded < 0 ? "-" : "", written, parts->after);
}

#define CHART_MAX_WIDTH 1024

static float clamp01(float value)
{
    return fminf(fmaxf(value, 0), 1);
}

static float smooth(float share)
{
    share = clamp01(share);
    return share * share * (3 - 2 * share);
}

static void outline_bounds(const Shape *s, float *left, float *top, float *right, float *bottom)
{
    *left = *right = s->points[0];
    *top = *bottom = s->points[1];
    for (int i = 1; i < s->point_count; i++) {
        *left = fminf(*left, s->points[2 * i]);
        *right = fmaxf(*right, s->points[2 * i]);
        *top = fminf(*top, s->points[2 * i + 1]);
        *bottom = fmaxf(*bottom, s->points[2 * i + 1]);
    }
}

/* Where the outline crosses the upright line at x; 0 when x misses it. */
static int outline_span(const Shape *s, float x, float *top, float *bottom)
{
    int found = 0;
    for (int i = 0; i < s->point_count; i++) {
        const float *a = &s->points[2 * i], *b = &s->points[2 * ((i + 1) % s->point_count)];
        if (a[0] == b[0] || x < fminf(a[0], b[0]) || x > fmaxf(a[0], b[0]))
            continue;
        float y = a[1] + (b[1] - a[1]) * (x - a[0]) / (b[0] - a[0]);
        *top = found ? fminf(*top, y) : y;
        *bottom = found ? fmaxf(*bottom, y) : y;
        found = 1;
    }
    return found && *bottom > *top;
}

Box chart_box(const Shape *chart)
{
    float left, top, right, bottom;
    outline_bounds(chart, &left, &top, &right, &bottom);
    int x = (int)floorf(left), y = (int)floorf(top);
    return (Box){x, y, (int)ceilf(right) - x, (int)ceilf(bottom) - y};
}

float chart_speed(const Shape *chart)
{
    float left, top, right, bottom;
    outline_bounds(chart, &left, &top, &right, &bottom);
    return (right - left) / chart->numbers[CHART_WINDOW];
}

/* A point's slope: the harmonic mean of the rises on either side, 0 at a peak or dip, the one rise at an end. */
static float slope(const float *values, int count, int k)
{
    int before = k > 0 && values[k - 1] >= 0, after = k + 1 < count && values[k + 1] >= 0;
    float rise_in = before ? values[k] - values[k - 1] : 0, rise_out = after ? values[k + 1] - values[k] : 0;
    if (!before || !after)
        return before ? rise_in : rise_out;
    return rise_in * rise_out > 0 ? 2 * rise_in * rise_out / (rise_in + rise_out) : 0;
}

/* The value at a place among the values, counted in steps from the oldest: a cubic through each pair with those
 * slopes, which turns smoothly and never overshoots; the newest value held after it. */
static float value_at(const Shape *s, float place)
{
    const float *v = s->values;
    int last = s->value_count - 1;
    if (place < 0)
        return NAN;
    if (place >= last)
        return v[last] >= 0 ? v[last] : NAN;
    int k = (int)place;
    float t = place - k, t2 = t * t, t3 = t2 * t;
    if (v[k] < 0 || v[k + 1] < 0)
        return NAN;
    float value = (2 * t3 - 3 * t2 + 1) * v[k] + (t3 - 2 * t2 + t) * slope(v, last + 1, k) +
                  (3 * t2 - 2 * t3) * v[k + 1] + (t3 - t2) * slope(v, last + 1, k + 1);
    return fminf(fmaxf(value, 0), 100);
}

float chart_line_y(const Shape *chart, float later, float x)
{
    float left, top, right, bottom;
    outline_bounds(chart, &left, &top, &right, &bottom);
    float seconds_back = (right - x) / chart_speed(chart) - chart->numbers[CHART_AGE] - later;
    float value = value_at(chart, chart->value_count - 1 - seconds_back / chart->numbers[CHART_STEP]);
    return bottom - (bottom - top) * value / 100;
}

static float distance_to_segment(float x, float y, float ax, float ay, float bx, float by)
{
    float dx = bx - ax, dy = by - ay, length = dx * dx + dy * dy;
    float t = length > 0 ? clamp01(((x - ax) * dx + (y - ay) * dy) / length) : 0;
    return hypotf(x - ax - t * dx, y - ay - t * dy);
}

/* How far a pixel's centre lies from the line, which joins the line's heights at the column centres. */
static float distance_to_line(const float *line, int c, float x, float y)
{
    float nearest = fabsf(y - line[c]);
    for (int side = -1; side <= 1; side += 2)
        if (!isnan(line[c + side]))
            nearest = fminf(nearest, distance_to_segment(x, y, x, line[c], x + side, line[c + side]));
    return nearest;
}

static void paint(uint8_t *pixel, const Shape *chart, float line_share, float fill_share)
{
    float alpha = line_share + fill_share * (1 - line_share);
    if (alpha <= 0)
        return;
    for (int channel = 0; channel < 3; channel++) {
        int shift = 8 * (channel + 1);
        float line = (chart->line_colour >> shift) & 0xff, fill = (chart->colour >> shift) & 0xff;
        pixel[channel] = (uint8_t)lroundf((line * line_share + fill * fill_share * (1 - line_share)) / alpha);
    }
    pixel[3] = (uint8_t)lroundf(alpha * 255);
}

int draw_chart(const Shape *chart, float later, uint8_t *pixels)
{
    static float heights[CHART_MAX_WIDTH + 2];
    float *line = heights + 1;
    Box box = chart_box(chart);
    int top_row = box.height;
    memset(pixels, 0, (size_t)box.width * box.height * 4);
    if (box.width > CHART_MAX_WIDTH)
        return top_row;
    float left, top, right, bottom;
    outline_bounds(chart, &left, &top, &right, &bottom);
    float oldest = right - (chart->numbers[CHART_AGE] + later + (chart->value_count - 1) * chart->numbers[CHART_STEP]) *
                               chart_speed(chart);
    float start = fmaxf(left, oldest), fade = chart->numbers[CHART_FADE];
    float fill_alpha = (chart->colour & 0xff) / 255.0f, line_alpha = (chart->line_colour & 0xff) / 255.0f;
    for (int c = -1; c <= box.width; c++)
        line[c] = chart_line_y(chart, later, box.left + c + 0.5f);
    for (int c = 0; c < box.width; c++) {
        float x = box.left + c + 0.5f, span_top, span_bottom;
        float faded = smooth((x - start) / fade) * smooth((right - x) / fade);
        if (isnan(line[c]) || faded <= 0 || !outline_span(chart, x, &span_top, &span_bottom))
            continue;
        float highest = line[c], lowest = line[c];
        for (int side = -1; side <= 1; side += 2)
            if (!isnan(line[c + side])) {
                highest = fminf(highest, line[c + side]);
                lowest = fmaxf(lowest, line[c + side]);
            }
        int first = (int)fmaxf(0, floorf(highest - 1 - box.top));
        int last = (int)fminf(box.height - 1, ceilf(span_bottom - box.top));
        if (first <= last && first < top_row)
            top_row = first;
        uint8_t fill[4] = {0};
        paint(fill, chart, 0, fill_alpha * faded);
        for (int r = first; r <= last; r++) {
            float y = box.top + r + 0.5f;
            uint8_t *pixel = pixels + ((size_t)r * box.width + c) * 4;
            if (y >= lowest + 1 && y + 0.5f - span_top >= 1 && span_bottom - y + 0.5f >= 1) {
                memcpy(pixel, fill, sizeof fill);
                continue;
            }
            float inside = clamp01(y + 0.5f - span_top) * clamp01(span_bottom - y + 0.5f) * faded;
            if (inside <= 0)
                continue;
            float near = clamp01(1 - distance_to_line(line, c, x, y)), below = clamp01(y + 0.5f - line[c]);
            paint(pixel, chart, near * line_alpha * inside, below * fill_alpha * inside);
        }
    }
    return top_row;
}

#define FURY_GROW 1.5f
#define FURY_HOLD 0.3f
#define FURY_CUT 0.08f
#define BLOCK_RISE 0.12f
#define BLOCK_STAY 2.0f
#define BLOCK_FALL 0.25f
#define BLOCK_CREEP 0.1f
#define FILL_SHARE 0.57f

FuryEvent fury_event(const float random[3])
{
    FuryEvent event = {0};
    event.from_end = random[1] < 0.5f;
    if (random[0] < FILL_SHARE) {
        event.kind = FURY_FILL;
        event.size = 0.6f + 0.4f * random[2];
        event.seconds = FURY_GROW + FURY_HOLD + FURY_CUT;
    } else {
        event.kind = FURY_BLOCK;
        event.size = 0.4f + 0.2f * random[2];
        event.seconds = BLOCK_RISE + BLOCK_STAY + BLOCK_FALL;
    }
    return event;
}

int fury_light(const FuryEvent *event, float t, float *first, float *last, float *brightness)
{
    if (t < 0 || t >= event->seconds)
        return 0;
    float lit = 1, from = 0, to;
    switch (event->kind) {
    case FURY_FILL: {
        float growing = 1 - fminf(t / FURY_GROW, 1);
        to = event->size * (1 - growing * growing);
        if (t > FURY_GROW + FURY_HOLD)
            lit = 1 - (t - FURY_GROW - FURY_HOLD) / FURY_CUT;
        break;
    }
    case FURY_BLOCK:
        to = event->size + BLOCK_CREEP * t / event->seconds;
        lit = fminf(fminf(t / BLOCK_RISE, 1), (event->seconds - t) / BLOCK_FALL);
        break;
    default:
        return 0;
    }
    if (event->from_end) {
        float near_end = 1 - to;
        to = 1 - from;
        from = near_end;
    }
    *first = fmaxf(from, 0);
    *last = fminf(to, 1);
    *brightness = fminf(fmaxf(lit, 0), 1);
    return 1;
}

void glide(Glide *g, float target, float elapsed_ms, float rate_per_ms)
{
    int steps = (int)ceilf(elapsed_ms / GLIDE_STEP_MS);
    for (int step = 0; step < steps; step++) {
        follow(&g->lead, target, elapsed_ms / steps, rate_per_ms);
        follow(&g->shown, g->lead.position, elapsed_ms / steps, rate_per_ms);
    }
}

float fill_target(float fill, int32_t since_sweep_ms)
{
    return since_sweep_ms >= 0 && since_sweep_ms < SWEEP_MS ? 1 : fmaxf(fill, 0);
}

int swaps_softly(const char *before, const char *after)
{
    NumberText unused;
    return strcmp(before, after) != 0 && !counts_between(before, after, &unused);
}

int flips_between(const Shape *before, const Shape *after)
{
    return before->kind == 'T' && after->kind == 'T' && strcmp(before->weight, SPLIT_FLAP) == 0 &&
           strcmp(after->weight, SPLIT_FLAP) == 0 && strcmp(before->text, after->text) != 0;
}

static size_t character_bytes(const char *text)
{
    size_t bytes = *text ? 1 : 0;
    while (bytes && ((unsigned char)text[bytes] & 0xC0) == 0x80)
        bytes++;
    return bytes;
}

int flip_text(const char *from, const char *to, float elapsed_ms, char *shown, size_t size)
{
    const int flaps = (int)strlen(FLAPS);
    const char *target = to;
    size_t used = 0;
    int done = 1;
    for (int place = 0; *from || *to; place++) {
        size_t from_bytes = character_bytes(from), to_bytes = character_bytes(to);
        int steps = (int)fmaxf(0, floorf((elapsed_ms - place * FLAP_STAGGER_MS) / FLAP_MS));
        const char *old = from_bytes ? from : " ", *new = to_bytes ? to : " ";
        const char *old_flap = from_bytes <= 1 ? strchr(FLAPS, *old) : NULL;
        const char *new_flap = to_bytes <= 1 ? strchr(FLAPS, *new) : NULL;
        const char *showing = new;
        size_t bytes = to_bytes ? to_bytes : 1;
        if (old_flap && new_flap) {
            int distance = (int)((new_flap - old_flap + flaps) % flaps);
            showing = &FLAPS[(old_flap - FLAPS + (steps < distance ? steps : distance)) % flaps];
            done &= steps >= distance;
        } else if (steps < 1 && !(from_bytes == to_bytes && memcmp(from, to, to_bytes) == 0)) {
            showing = old;
            bytes = from_bytes ? from_bytes : 1;
            done = 0;
        }
        if (used + bytes < size) {
            memcpy(shown + used, showing, bytes);
            used += bytes;
        }
        from += from_bytes;
        to += to_bytes;
    }
    if (done)
        return snprintf(shown, size, "%s", target), 1;
    shown[used] = '\0';
    return 0;
}
