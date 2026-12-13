#include "dials_core.h"

#include <math.h>
#include <stdio.h>
#include <string.h>

static int failures;
#define CHECK(condition)                                                                                               \
    do {                                                                                                               \
        if (!(condition)) {                                                                                            \
            printf("FAIL %s:%d: %s\n", __FILE__, __LINE__, #condition);                                                \
            failures++;                                                                                                \
        }                                                                                                              \
    } while (0)

#define HEAT "0:f0c078,0.45:faa53c,0.7:ff782d,1:ff3c32"

static int rgb_is(const uint8_t rgb[3], int r, int g, int b)
{
    return rgb[0] == r && rgb[1] == g && rgb[2] == b;
}

static void test_text(void)
{
    Shape s;
    CHECK(parse_shape("T 24 38 50 SemiBold lm ffffffff 00:26", &s));
    CHECK(s.kind == 'T' && s.numbers[0] == 24 && s.numbers[1] == 38 && s.numbers[2] == 50);
    CHECK(strcmp(s.weight, "SemiBold") == 0 && strcmp(s.anchor, "lm") == 0 && s.colour == 0xffffffffu);
    CHECK(strcmp(s.text, "00:26") == 0);
    CHECK(parse_shape("T 10 20 11 Flap lm 999999ff  HALL", &s) && strcmp(s.text, " HALL") == 0);
    CHECK(parse_shape("T 10 20 11 Flap lm 999999ff", &s) && s.text[0] == '\0');
    CHECK(parse_shape("T 689 48 15 Regular rm e4c8c6ff BERLIN  -1\xc2\xb0 / 5\xc2\xb0", &s));
    CHECK(strcmp(s.text, "BERLIN  -1\xc2\xb0 / 5\xc2\xb0") == 0);
    CHECK(!parse_shape("T 24 38 50 SemiBold left ffffffff x", &s));
    CHECK(!parse_shape("T 24 x 50 SemiBold lm ffffffff x", &s));
}

static void test_shapes(void)
{
    Shape s;
    CHECK(parse_shape("B 4 80 396 316 14 260a0aeb", &s) && s.numbers[4] == 14 && s.colour == 0x260a0aebu);
    CHECK(!parse_shape("B 4 80 396 316 14 260a0aeb extra", &s));
    CHECK(!parse_shape("B 4 80 396 316 14 260A0AEB", &s));
    CHECK(parse_shape("M 124 200 100 14 120 300 0.438 260a0aeb " HEAT, &s));
    CHECK(s.kind == 'M' && s.numbers[5] == 300 && fabsf(s.fill - 0.438f) < 1e-6f && s.stop_count == 4);
    CHECK(s.stops[1].position == 0.45f && rgb_is(s.stops[3].rgb, 255, 60, 50) && s.colour == 0x260a0aebu);
    CHECK(parse_shape("M 124 200 100 14 120 300 - 260a0aeb " HEAT, &s) && s.fill < 0);
    CHECK(!parse_shape("M 124 200 100 14 120 300 1.5 260a0aeb " HEAT, &s));
    CHECK(!parse_shape("M 124 200 100 14 120 300 0.5 260a0aeb 0:f0c078,0.45:fac,1:ff3c32", &s));
    CHECK(parse_shape("R 246 126 386 134 0.333 260a0aeb 0:be7d32,1:eeb248 0", &s) && !s.upright && s.stop_count == 2);
    CHECK(parse_shape("R 619 350 629 436 0.5 260a0aeb 0:be7d32,1:eeb248 1", &s) && s.upright);
    CHECK(!parse_shape("R 619 350 629 436 0.5 260a0aeb 0:be7d32,1:eeb248 2", &s));
    CHECK(parse_shape("L e4c8c6ff 1 1 2 3 4 5 6", &s) && s.point_count == 3 && s.points[5] == 6 && s.numbers[0] == 1);
    CHECK(!parse_shape("L e4c8c6ff 1 1 2 3", &s));
    CHECK(parse_shape("P ffffffff 610 345 617 350 610 355", &s) && s.point_count == 3);
    CHECK(parse_shape("G c81020ff 4000 78", &s) && s.colour == 0xc81020ffu && s.numbers[0] == 4000 && s.numbers[1] == 78);
    CHECK(!parse_shape("G c81020ff 4000", &s));
    CHECK(!parse_shape("G c81020ff 4000 78 1", &s));
    CHECK(parse_shape("F 1 396 86 396 300 235 0:ff3c28,1:ffc8a0,2:1e0400", &s) && s.kind == 'F' && s.numbers[0] == 1 &&
          s.numbers[4] == 300 && s.numbers[5] == 235 && s.stop_count == 3 && s.stops[2].rgb[0] == 0x1e);
    CHECK(!parse_shape("F 1 396 86 396 300 235", &s));
    CHECK(!parse_shape("Q 1 2", &s));
    CHECK(!parse_shape("K 150 0 560 80 410", &s));
    CHECK(!parse_shape("", &s));
}


static void test_same_except_fill(void)
{
    Shape a, b;
    parse_shape("M 124 200 100 14 120 300 0.438 260a0aeb " HEAT, &a);
    parse_shape("M 124 200 100 14 120 300 0.9 260a0aeb " HEAT, &b);
    CHECK(same_except_fill(&a, &b));
    parse_shape("M 124 200 78 14 120 300 0.9 260a0aeb " HEAT, &b);
    CHECK(!same_except_fill(&a, &b));
}

static void test_take_same(void)
{
    Shape before[3], shape;
    parse_shape("R 246 126 386 134 0.2 260a0aeb 0:be7d32,1:eeb248 0", &before[0]);
    parse_shape("M 124 200 100 14 120 300 0.4 260a0aeb " HEAT, &before[1]);
    parse_shape("M 124 200 100 14 120 300 0.6 260a0aeb " HEAT, &before[2]);
    parse_shape("M 124 200 100 14 120 300 0.9 260a0aeb " HEAT, &shape);
    CHECK(take_same(before, 3, &shape) == 1);
    CHECK(take_same(before, 3, &shape) == 2);
    CHECK(take_same(before, 3, &shape) == -1);
    parse_shape("R 246 126 386 134 0.7 260a0aeb 0:be7d32,1:eeb248 1", &shape);
    CHECK(take_same(before, 3, &shape) == -1);
}

static void test_colours(void)
{
    Shape s;
    uint8_t rgb[3];
    parse_shape("M 124 200 100 14 120 300 0.438 260a0aeb " HEAT, &s);
    colour_at(s.stops, s.stop_count, 0, rgb);
    CHECK(rgb_is(rgb, 240, 192, 120));
    colour_at(s.stops, s.stop_count, 0.2f, rgb);
    CHECK(rgb_is(rgb, 244, 180, 93));
    colour_at(s.stops, s.stop_count, 0.438f, rgb);
    CHECK(rgb_is(rgb, 250, 166, 62));
    colour_at(s.stops, s.stop_count, 0.85f, rgb);
    CHECK(rgb_is(rgb, 255, 90, 48));
    colour_at(s.stops, s.stop_count, 1, rgb);
    CHECK(rgb_is(rgb, 255, 60, 50));
}

static void test_ring_position(void)
{
    CHECK(ring_position(120, 120, 300) == 0);
    CHECK(fabsf(ring_position(270, 120, 300) - 0.5f) < 1e-6f);
    CHECK(fabsf(ring_position(60, 120, 300) - 1) < 1e-6f);
    CHECK(ring_position(70, 120, 300) == 1);
    CHECK(ring_position(110, 120, 300) == 0);
    CHECK(fabsf(ring_position(-90, 120, 300) - 0.5f) < 1e-6f);
}

/* With --lines: checks every line on standard input, as tools/build_screen.py feeds the PC's sample shapes. */
static int check_lines(void)
{
    char line[1024];
    Shape shape;
    int count = 0, bad = 0;
    while (fgets(line, sizeof line, stdin)) {
        line[strcspn(line, "\r\n")] = '\0';
        count++;
        if (!parse_shape(line, &shape)) {
            printf("cannot read: %s\n", line);
            bad++;
        }
    }
    printf("%d of %d sample shapes read\n", count - bad, count);
    return bad || !count;
}

static int near(float a, float b)
{
    return fabsf(a - b) < 0.001f;
}

static float per_second(float per_ms)
{
    return per_ms * 1000;
}

#define RATE 0.006f

static void test_follower_settles_without_overshoot(void)
{
    Follower f = {0, 0};
    float highest = 0;
    for (int step = 0; step < 100; step++) {
        follow(&f, 1, 20, RATE);
        highest = fmaxf(highest, f.position);
    }
    CHECK(near(f.position, 1) && highest <= 1.0001f && near(per_second(f.speed), 0));
}

static void test_follower_keeps_its_speed_when_the_target_changes(void)
{
    Follower f = {0, 0};
    for (int step = 0; step < 10; step++)
        follow(&f, 1, 20, RATE);
    float before = f.speed;
    follow(&f, -1, 0, RATE);
    CHECK(before > 0 && near(per_second(f.speed), per_second(before)));
    follow(&f, -1, 20, RATE);
    CHECK(f.speed < before && f.speed > 0);
}

static void test_follower_does_not_depend_on_the_frame_rate(void)
{
    Follower many = {0.2f, 0}, one = {0.2f, 0};
    for (int step = 0; step < 50; step++)
        follow(&many, 0.8f, 10, RATE);
    follow(&one, 0.8f, 500, RATE);
    CHECK(near(many.position, one.position) && near(per_second(many.speed), per_second(one.speed)));
}

static void test_glide_starts_gently(void)
{
    Follower one = {0, 0};
    Glide two = {{0, 0}, {0, 0}};
    follow(&one, 1, 30, RATE);
    glide(&two, 1, 30, RATE);
    CHECK(two.shown.speed > 0 && two.shown.speed < one.speed / 4);
}

static void test_glide_settles_without_overshoot(void)
{
    Glide g = {{0, 0}, {0, 0}};
    float highest = 0;
    for (int step = 0; step < 200; step++) {
        glide(&g, 1, 20, RATE);
        highest = fmaxf(highest, g.shown.position);
    }
    CHECK(near(g.shown.position, 1) && highest <= 1.0001f);
}

static void test_glide_does_not_depend_on_the_frame_rate(void)
{
    Glide many = {{0.2f, 0}, {0.2f, 0}}, one = many;
    for (int step = 0; step < 25; step++)
        glide(&many, 0.8f, 20, RATE);
    glide(&one, 0.8f, 500, RATE);
    CHECK(near(many.shown.position, one.shown.position));
}

static void test_numbers_are_found_in_texts(void)
{
    NumberText n;
    CHECK(split_number("1,640 RPM", &n) && near(n.value, 1640) && n.decimals == 0 && n.grouped);
    CHECK(strcmp(n.before, "") == 0 && strcmp(n.after, " RPM") == 0);
    CHECK(split_number("0.05 GHz", &n) && near(n.value, 0.05f) && n.decimals == 2 && !n.grouped);
    CHECK(split_number("BERLIN  -1\xc2\xb0 / 5\xc2\xb0", &n) && near(n.value, -1));
    CHECK(strcmp(n.before, "BERLIN  ") == 0 && strcmp(n.after, "\xc2\xb0 / 5\xc2\xb0") == 0);
    CHECK(!split_number("SSD", &n));
}

static void test_numbers_are_written_back_with_any_value(void)
{
    NumberText n;
    char text[SHAPE_TEXT_BYTES];
    split_number("1,640 RPM", &n);
    write_number(&n, 987.6f, text, sizeof text);
    CHECK(strcmp(text, "988 RPM") == 0);
    write_number(&n, 1234.4f, text, sizeof text);
    CHECK(strcmp(text, "1,234 RPM") == 0);
    split_number("0.05 GHz", &n);
    write_number(&n, 4.856f, text, sizeof text);
    CHECK(strcmp(text, "4.86 GHz") == 0);
    split_number("12\xc2\xb0", &n);
    write_number(&n, -0.3f, text, sizeof text);
    CHECK(strcmp(text, "0\xc2\xb0") == 0);
    write_number(&n, -2.6f, text, sizeof text);
    CHECK(strcmp(text, "-3\xc2\xb0") == 0);
}

static void test_only_a_changed_number_counts(void)
{
    NumberText n;
    CHECK(counts_between("62 W", "70 W", &n) && near(n.value, 70));
    CHECK(counts_between("950 RPM", "1,050 RPM", &n) && n.grouped);
    CHECK(counts_between("1,050 RPM", "950 RPM", &n) && n.grouped);
    CHECK(!counts_between("23:40", "23:41", &n));
    CHECK(!counts_between("62 W", "62 %", &n));
    CHECK(!counts_between("-", "62 W", &n));
}

static FuryEvent event_of(float kind, float from_end)
{
    const float random[3] = {kind, from_end, 0.5f};
    return fury_event(random);
}

static void test_fury_fill_grows_from_its_end_then_cuts_off(void)
{
    FuryEvent fill = event_of(0.1f, 0.9f);
    float first, last, lit, before = 0;
    CHECK(fill.kind == FURY_FILL && !fill.from_end);
    for (float t = 0.1f; t < 1.5f; t += 0.1f) {
        CHECK(fury_light(&fill, t, &first, &last, &lit) && first == 0 && last > before && lit == 1);
        before = last;
    }
    CHECK(near(before, fill.size) || before < fill.size);
    CHECK(fury_light(&fill, fill.seconds - 0.01f, &first, &last, &lit) && lit < 0.2f);
    CHECK(!fury_light(&fill, fill.seconds, &first, &last, &lit));
    CHECK(!fury_light(&fill, -0.1f, &first, &last, &lit));
    FuryEvent mirrored = event_of(0.1f, 0.1f);
    CHECK(mirrored.from_end && fury_light(&mirrored, 1, &first, &last, &lit) && last == 1 && first > 0);
}

static void test_fury_block_fades_in_and_out_on_one_half(void)
{
    FuryEvent block = event_of(0.8f, 0.9f);
    float first, last, lit;
    CHECK(block.kind == FURY_BLOCK);
    CHECK(fury_light(&block, 0.01f, &first, &last, &lit) && lit < 0.2f);
    CHECK(fury_light(&block, 1, &first, &last, &lit) && lit == 1 && first == 0 && last > 0.4f && last < 0.75f);
    CHECK(fury_light(&block, block.seconds - 0.01f, &first, &last, &lit) && lit < 0.1f);
}

static void test_every_fury_event_is_a_bar_from_one_end(void)
{
    for (float kind = 0; kind <= 1; kind += 0.1f) {
        FuryEvent event = event_of(kind, 0.9f);
        float first, last, lit;
        CHECK(event.kind == FURY_FILL || event.kind == FURY_BLOCK);
        CHECK(fury_light(&event, 1, &first, &last, &lit) && first == 0 && last > 0.3f);
    }
}

#define CHART_LINE "C ffdc9628 ffe8beaf 20 300 10 0 0,0,300,0,300,100,0,100 "

static Shape chart_of(const char *values)
{
    char line[600];
    Shape s;
    snprintf(line, sizeof line, CHART_LINE "%s", values);
    CHECK(parse_shape(line, &s));
    return s;
}

static void test_charts_are_read(void)
{
    Shape s;
    CHECK(parse_shape("C ffdc9628 ffe8beaf 20 300 10 1.5 0,0,300,0,300,100,0,100 10,-,90", &s));
    CHECK(s.kind == 'C' && s.colour == 0xffdc9628u && s.line_colour == 0xffe8beafu);
    CHECK(s.numbers[0] == 20 && s.numbers[1] == 300 && s.numbers[2] == 10 && s.numbers[3] == 1.5f);
    CHECK(s.point_count == 4 && s.points[2] == 300 && s.points[5] == 100);
    CHECK(s.value_count == 3 && s.values[0] == 10 && s.values[1] < 0 && s.values[2] == 90);
    CHECK(!parse_shape("C ffdc9628 ffe8beaf 20 300 10 0 0,0,300,0,300 10", &s));
    CHECK(!parse_shape("C ffdc9628 ffe8beaf 20 300 10 0 0,0,300,0 10", &s));
    CHECK(!parse_shape("C ffdc9628 ffe8beaf 20 300 10 0 0,0,300,0,300,100 10,x", &s));
    CHECK(!parse_shape("C ffdc9628 ffe8beaf 20 300 10 0 0,0,300,0,300,100 101", &s));
    CHECK(!parse_shape("C ffdc9628 ffe8beaf 20 300 10 0 0,0,300,0,300,100", &s));
    CHECK(!parse_shape("C ffdc9628 ffe8beaf 20 300 0 0 0,0,300,0,300,100 10", &s));
    CHECK(!parse_shape("C ffdc9628 ffe8beaf 0 300 10 0 0,0,300,0,300,100 10", &s));
    char many[600] = "C ffdc9628 ffe8beaf 20 300 10 0 0,0,300,0,300,100 1";
    for (int i = 0; i < CHART_MAX_VALUES; i++)
        strcat(many, ",1");
    CHECK(!parse_shape(many, &s));
}

static void test_a_chart_keeps_its_item_while_only_its_values_and_age_change(void)
{
    Shape a = chart_of("10,20"), b = chart_of("20,30,40"), c;
    b.numbers[3] = 2.5f;
    CHECK(same_except_values(&a, &b));
    CHECK(parse_shape("C ffdc9628 ffe8beaf 20 300 10 0 0,0,300,0,300,90,0,100 10,20", &c));
    CHECK(!same_except_values(&a, &c));
}

static void test_chart_box_and_speed(void)
{
    Shape s;
    CHECK(parse_shape("C ffdc9628 ffe8beaf 20 300 5 0 5.5,81.5,394.5,81.5,394.5,314.5,5.5,314.5 50", &s));
    Box box = chart_box(&s);
    CHECK(box.left == 5 && box.top == 81 && box.width == 390 && box.height == 234);
    CHECK(near(chart_speed(&s), 389.0f / 300));
}

static void test_chart_line_runs_through_its_values_and_scrolls(void)
{
    Shape s = chart_of("0,100");
    CHECK(near(chart_line_y(&s, 0, 300), 0) && near(chart_line_y(&s, 0, 290), 100));
    CHECK(near(chart_line_y(&s, 0, 295), 50));
    CHECK(near(chart_line_y(&s, 5, 295), 0) && near(chart_line_y(&s, 5, 290), 50));
    CHECK(near(chart_line_y(&s, 5, 299), 0));
    CHECK(isnan(chart_line_y(&s, 5, 284)));
}

static void test_chart_line_never_overshoots(void)
{
    Shape s = chart_of("0,100,100,0");
    for (float x = 270; x <= 300; x += 0.25f) {
        float y = chart_line_y(&s, 0, x);
        CHECK(y >= 0 && y <= 100);
        if (x >= 280 && x <= 290)
            CHECK(near(y, 0));
    }
}

static void test_chart_line_breaks_at_unknown_values(void)
{
    Shape s = chart_of("10,-,90");
    CHECK(isnan(chart_line_y(&s, 0, 295)) && isnan(chart_line_y(&s, 0, 285)));
}

static int alpha_at(const uint8_t *pixels, const Shape *s, int column, int row)
{
    return pixels[((size_t)row * chart_box(s).width + column) * 4 + 3];
}

static void test_chart_fill_line_and_fades(void)
{
    static uint8_t pixels[300 * 100 * 4];
    char values[200] = "50";
    for (int i = 0; i < 30; i++)
        strcat(values, ",50");
    Shape s = chart_of(values);
    draw_chart(&s, 0, pixels);
    const uint8_t *inside = pixels + ((size_t)80 * 300 + 150) * 4;
    CHECK(inside[0] == 0x96 && inside[1] == 0xdc && inside[2] == 0xff && inside[3] == 0x28);
    CHECK(alpha_at(pixels, &s, 150, 20) == 0);
    CHECK(alpha_at(pixels, &s, 150, 49) > 0x28 && alpha_at(pixels, &s, 150, 50) > 0x28);
    CHECK(alpha_at(pixels, &s, 0, 80) == 0 && alpha_at(pixels, &s, 299, 80) == 0);
    for (int column = 1; column <= 20; column++)
        CHECK(alpha_at(pixels, &s, column, 80) >= alpha_at(pixels, &s, column - 1, 80));
    CHECK(alpha_at(pixels, &s, 10, 80) > 5 && alpha_at(pixels, &s, 10, 80) < 0x28);
    CHECK(alpha_at(pixels, &s, 25, 80) == 0x28 && alpha_at(pixels, &s, 275, 80) == 0x28);
}

static void test_a_steep_chart_line_is_even_on_both_sides(void)
{
    static uint8_t pixels[300 * 100 * 4];
    Shape s;
    CHECK(parse_shape("C ffdc9628 ffe8beaf 1 300 10 0 0,0,300,0,300,100,0,100 0,100", &s));
    draw_chart(&s, 0, pixels);
    CHECK(near(chart_line_y(&s, 0, 295.5f), 45));
    int above = alpha_at(pixels, &s, 295, 39), below = alpha_at(pixels, &s, 295, 50);
    CHECK(above > 0x28 && below > above && below - above < 0x30);
}

static void test_texts_swap_softly_unless_they_count_or_stay(void)
{
    CHECK(swaps_softly("21:59", "22:00"));
    CHECK(swaps_softly("STUDY", "WATER LEAK"));
    CHECK(swaps_softly("-", "21.5\xc2\xb0"));
    CHECK(!swaps_softly("50 W", "51 W"));
    CHECK(!swaps_softly("50 W", "50 W"));
}

static void test_meters_sweep_to_full_and_back_after_a_fresh_start(void)
{
    CHECK(fill_target(0.3f, 0) == 1);
    CHECK(fill_target(0.3f, SWEEP_MS - 1) == 1);
    CHECK(fill_target(0.3f, SWEEP_MS) == 0.3f);
    CHECK(fill_target(-1, SWEEP_MS) == 0);
    CHECK(fill_target(0.3f, -1) == 0.3f);
}

static void test_a_chart_says_from_which_row_it_painted(void)
{
    static uint8_t pixels[300 * 100 * 4];
    Shape s = chart_of("50,50,50,50,50,50,50,50,50,50,50,50,50,50,50,50,50,50,50,50,50,50,50,50,50,50,50,50,50,50,50");
    int top = draw_chart(&s, 0, pixels);
    CHECK(top == 49);
    CHECK(alpha_at(pixels, &s, 150, top) > 0);
    for (int column = 0; column < 300; column++)
        for (int row = 0; row < top; row++)
            CHECK(alpha_at(pixels, &s, column, row) == 0);
    Shape unknown = chart_of("-");
    CHECK(draw_chart(&unknown, 0, pixels) == 100);
}

static void test_a_short_chart_fades_in_from_its_oldest_value(void)
{
    static uint8_t pixels[300 * 100 * 4];
    Shape s = chart_of("50,50,50,50,50,50,50,50,50,50");
    draw_chart(&s, 0, pixels);
    CHECK(alpha_at(pixels, &s, 200, 80) == 0);
    CHECK(alpha_at(pixels, &s, 211, 80) < 0x08);
    CHECK(alpha_at(pixels, &s, 240, 80) == 0x28);
}

static void test_chart_is_clipped_to_its_outline(void)
{
    static uint8_t pixels[300 * 100 * 4];
    char line[600] = "C ffdc9628 ffe8beaf 10 300 10 0 40,0,300,0,300,100,0,100,0,40 100";
    for (int i = 0; i < 30; i++)
        strcat(line, ",100");
    Shape s;
    CHECK(parse_shape(line, &s));
    draw_chart(&s, 0, pixels);
    CHECK(alpha_at(pixels, &s, 15, 5) == 0);
    CHECK(alpha_at(pixels, &s, 15, 60) == 0x28);
}

static int flip_shows(const char *from, const char *to, float elapsed_ms, const char *expected, int done)
{
    char shown[SHAPE_TEXT_BYTES];
    int finished = flip_text(from, to, elapsed_ms, shown, sizeof shown);
    if (strcmp(shown, expected) != 0 || finished != done)
        printf("  '%s' to '%s' at %.0f ms shows '%s'%s\n", from, to, elapsed_ms, shown, finished ? ", done" : "");
    return strcmp(shown, expected) == 0 && finished == done;
}

static void test_a_split_flap_letter_steps_through_the_flaps_to_the_new_one(void)
{
    CHECK(flip_shows("A", "C", 0, "A", 0));
    CHECK(flip_shows("A", "C", FLAP_MS, "B", 0));
    CHECK(flip_shows("A", "C", 2 * FLAP_MS, "C", 1));
    CHECK(flip_shows("Z", "A", FLAP_MS, "0", 0));
    CHECK(flip_shows("Z", "A", 11 * FLAP_MS, " ", 0));
    CHECK(flip_shows("Z", "A", 12 * FLAP_MS, "A", 1));
}

static void test_split_flap_letters_start_one_after_another(void)
{
    CHECK(flip_shows("AA", "BB", FLAP_MS, "BA", 0));
    CHECK(flip_shows("AA", "BB", FLAP_STAGGER_MS + FLAP_MS, "BB", 1));
    CHECK(flip_shows("HALL", "HALT", FLAP_MS, "HALL", 0));
    CHECK(flip_shows("HALL", "HALT", 3 * FLAP_STAGGER_MS + FLAP_MS, "HALM", 0));
}

static void test_split_flap_texts_of_other_lengths_and_characters(void)
{
    CHECK(flip_shows("A", "AB", FLAP_STAGGER_MS + FLAP_MS, "AA", 0));
    CHECK(flip_shows("A", "AB", 3000, "AB", 1));
    CHECK(flip_shows("AB", "A", 0, "AB", 0));
    CHECK(flip_shows("AB", "A", 3000, "A", 1));
    CHECK(flip_shows("AB", "", 3000, "", 1));
    CHECK(flip_shows("A", "\xc3\x84", 0, "A", 0));
    CHECK(flip_shows("A", "\xc3\x84", FLAP_MS, "\xc3\x84", 1));
    CHECK(flip_shows("\xc3\x84X", "AX", FLAP_MS, "AX", 1));
    CHECK(flip_shows("a", "b", FLAP_MS, "b", 1));
    CHECK(flip_shows("SAME", "SAME", 0, "SAME", 1));
    char small[3];
    CHECK(flip_text("ABCD", "ABCD", 0, small, sizeof small) && strcmp(small, "AB") == 0);
}

static void test_only_split_flap_texts_flip(void)
{
    Shape hall, garage, plain;
    CHECK(parse_shape("T 10 20 11 " SPLIT_FLAP " lm 999999ff  HALL", &hall));
    CHECK(parse_shape("T 10 20 11 " SPLIT_FLAP " lm 999999ff GARAGE", &garage));
    CHECK(parse_shape("T 10 20 11 Regular lm 999999ff GARAGE", &plain));
    CHECK(flips_between(&hall, &garage));
    CHECK(!flips_between(&hall, &hall));
    CHECK(!flips_between(&hall, &plain));
    CHECK(!flips_between(&plain, &garage));
}

int main(int argc, char **argv)
{
    if (argc == 2 && strcmp(argv[1], "--lines") == 0)
        return check_lines();
    test_text();
    test_shapes();
    test_same_except_fill();
    test_take_same();
    test_colours();
    test_ring_position();
    test_follower_settles_without_overshoot();
    test_follower_keeps_its_speed_when_the_target_changes();
    test_follower_does_not_depend_on_the_frame_rate();
    test_glide_starts_gently();
    test_glide_settles_without_overshoot();
    test_glide_does_not_depend_on_the_frame_rate();
    test_numbers_are_found_in_texts();
    test_numbers_are_written_back_with_any_value();
    test_only_a_changed_number_counts();
    test_fury_fill_grows_from_its_end_then_cuts_off();
    test_fury_block_fades_in_and_out_on_one_half();
    test_every_fury_event_is_a_bar_from_one_end();
    test_charts_are_read();
    test_a_chart_keeps_its_item_while_only_its_values_and_age_change();
    test_chart_box_and_speed();
    test_chart_line_runs_through_its_values_and_scrolls();
    test_chart_line_never_overshoots();
    test_chart_line_breaks_at_unknown_values();
    test_chart_fill_line_and_fades();
    test_a_chart_says_from_which_row_it_painted();
    test_meters_sweep_to_full_and_back_after_a_fresh_start();
    test_texts_swap_softly_unless_they_count_or_stay();
    test_a_split_flap_letter_steps_through_the_flaps_to_the_new_one();
    test_split_flap_letters_start_one_after_another();
    test_split_flap_texts_of_other_lengths_and_characters();
    test_only_split_flap_texts_flip();
    test_a_steep_chart_line_is_even_on_both_sides();
    test_a_short_chart_fades_in_from_its_oldest_value();
    test_chart_is_clipped_to_its_outline();
    puts(failures ? "dials core tests FAILED" : "all dials core tests passed");
    return failures != 0;
}
