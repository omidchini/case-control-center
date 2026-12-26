/* The parts of the screen's dial program that need no screen: reading the shape lines tools/screen_scene.py sends,
 * and the colour gradients of meters and bars, as layout.py computes them. Tested on Windows by test_dials_core.c. */
#ifndef DIALS_CORE_H
#define DIALS_CORE_H

#include <stddef.h>
#include <stdint.h>

#define SHAPE_TEXT_BYTES 160
#define SHAPE_MAX_POINTS 16
#define SHAPE_MAX_STOPS 4
#define SHAPE_MAX_NUMBERS 6
#define CHART_MAX_VALUES 64

typedef struct {
    float position;
    uint8_t rgb[3];
} Stop;

typedef struct {
    char kind;
    float numbers[SHAPE_MAX_NUMBERS];
    uint32_t colour; /* 0xRRGGBBAA */
    float fill;      /* 0-1, below 0 when unknown */
    Stop stops[SHAPE_MAX_STOPS];
    int stop_count;
    int upright;
    char weight[16];
    char anchor[3];
    float points[SHAPE_MAX_POINTS * 2];
    int point_count;
    char text[SHAPE_TEXT_BYTES];
    uint32_t line_colour;
    float values[CHART_MAX_VALUES]; /* 0-100, oldest first, below 0 when unknown */
    int value_count;
} Shape;

/* Returns 1 and fills the shape for a valid line, 0 for anything else. */
int parse_shape(const char *line, Shape *shape);
int same_except_fill(const Shape *a, const Shape *b);
int same_except_values(const Shape *a, const Shape *b);
/* The first of the shapes that equals this one but for its fill, marked as taken; -1 when none. */
int take_same(Shape *shapes, int count, const Shape *shape);
void colour_at(const Stop *stops, int count, float position, uint8_t rgb[3]);
/* Where an angle lies on a meter's sweep, 0-1; angles in the gap take the nearer end. Degrees clockwise from 3 o'clock. */
float ring_position(float degrees, float start, float sweep);

/* Follows a target like a critically damped spring: it speeds up and slows down smoothly, never overshoots from rest,
 * and keeps its speed when the target changes, so values that come at uneven times still move without a jolt.
 * rate_per_ms sets how fast: about 3 / rate_per_ms ms to get within 5 % of a new target. Speed in units per ms. */
typedef struct {
    float position, speed;
} Follower;

void follow(Follower *follower, float target, float elapsed_ms, float rate_per_ms);

/* Two followers in a row: the shown one chases one that chases the target, so moves also start and end gently.
 * Worked in steps of at most GLIDE_STEP_MS, so the movement is the same at any frame rate. */
typedef struct {
    Follower lead, shown;
} Glide;

#define GLIDE_STEP_MS 5.0f

void glide(Glide *glide, float target, float elapsed_ms, float rate_per_ms);

/* After a fresh start, meters and bars sweep to full for SWEEP_MS and glide back: an instrument check. Their target,
 * since_sweep_ms after the sweep began; an unknown fill (below 0) counts as empty. */
#define SWEEP_MS 1000
float fill_target(float fill, int32_t since_sweep_ms);

/* A text with a number in it, such as "1,640 RPM": what comes before and after its first number, and how that number
 * is written, so the text can be written again with any value while it counts towards a new one. */
typedef struct {
    char before[SHAPE_TEXT_BYTES], after[SHAPE_TEXT_BYTES];
    float value;
    int decimals, grouped;
} NumberText;

/* Returns 1 and fills the parts for a text with a number, 0 for one without. */
int split_number(const char *text, NumberText *parts);
/* Whether a text can count from one to the other: both hold a number and nothing else differs. Fills the parts of the
 * new text, grouping thousands if either does. */
int counts_between(const char *from, const char *to, NumberText *parts);
/* Whether a text changes other than by counting: the old one then fades out as the new one fades in. */
int swaps_softly(const char *before, const char *after);
void write_number(const NumberText *parts, float value, char *text, size_t size);

/* Texts in the split-flap style (the rooms' names, the alerts) change like a split-flap board: each character steps
 * through FLAPS, one every FLAP_MS, until it shows the new one, the characters starting FLAP_STAGGER_MS apart, left to
 * right. A character not among the flaps changes at its first step; a missing one counts as a space. */
#define SPLIT_FLAP "Flap"
#define FLAPS " ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789"
#define FLAP_MS 45
#define FLAP_STAGGER_MS 35
/* Whether a text changes by flipping: both are split-flap texts and their words differ. */
int flips_between(const Shape *before, const Shape *after);
/* Writes what a text flipping from one to the other shows elapsed_ms after it began; returns 1 once that is the new
 * text. */
int flip_text(const char *from, const char *to, float elapsed_ms, char *shown, size_t size);

/* A chart (C line): load over time behind a panel, drawn and scrolled by the screen itself. Its numbers are the fade,
 * the window, the step and the age: the outline spans the last `window` seconds up to its right edge, the newest value
 * lies `age` seconds back from that edge and the older ones `step` seconds apart, so the chart moves on steadily
 * between the PC's lines. A smooth line runs through the values without overshooting them, 100 at the outline's top
 * and 0 at its bottom, held level after the newest value. The fill below it is clipped to the outline and fades in
 * over `fade` pixels from each end, and from the oldest value when the values do not reach back that far. */
enum { CHART_FADE, CHART_WINDOW, CHART_STEP, CHART_AGE };

typedef struct {
    int left, top, width, height;
} Box;

Box chart_box(const Shape *chart);
/* Pixels per second. */
float chart_speed(const Shape *chart);
/* The line's height at x, `later` seconds after the PC sent the chart; NAN where no value is known. */
float chart_line_y(const Shape *chart, float later, float x);
/* Paints the chart into its box, 4 bytes a pixel as LVGL keeps ARGB8888: blue, green, red, alpha. Returns the first
 * row it painted, the box's height when none. */
int draw_chart(const Shape *chart, float later, uint8_t *pixels);

/* The Kingston Fury RAM's light, as a video of it shows frame by frame: bars that fill a strip from one
 * end over 1.5 s and cut off, or sit on about half of it for 2 s with their inner edge creeping, each bar in the next
 * of the scene's colours. Places are 0-1 along a strip. tools/scene.py runs the same for the room lights. */
enum { FURY_FILL = 1, FURY_BLOCK };

typedef struct {
    int kind, from_end;
    float size, seconds;
} FuryEvent;

/* An event picked by three random numbers in 0-1. */
FuryEvent fury_event(const float random[3]);
/* The lit part of the strip at t seconds into the event, first <= last, and its brightness 0-1; returns 0 before the
 * event and once it is over. */
int fury_light(const FuryEvent *event, float t, float *first, float *last, float *brightness);

#endif
