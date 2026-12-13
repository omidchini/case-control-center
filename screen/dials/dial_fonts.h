#ifndef DIAL_FONTS_H
#define DIAL_FONTS_H

#include "lvgl.h"

typedef struct {
    int size;
    const char *weight;
    const lv_font_t *font;
} DialFont;

extern const DialFont DIAL_FONTS[];
extern const int DIAL_FONT_COUNT;

#endif
