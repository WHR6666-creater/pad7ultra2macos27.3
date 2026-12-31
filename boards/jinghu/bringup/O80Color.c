/* SPDX-License-Identifier: MIT */
#include "O80Color.h"
#include "O80Panel.h"

static int curve_ok(const O80Color *p, const O80ColorCurve *c)
{
    if (!c) return p->revision == 0u;
    if (!p->revision || p->revision != c->revision || p->build_id != c->build_id ||
        c->measured != 1u) return 0;
    for (unsigned i = 0; i < 3u; ++i) {
        if (c->channel[i][0] != 0u || c->channel[i][O80_KNOTS-1] > 1023u) return 0;
        for (uint32_t j = 1; j < O80_KNOTS; ++j)
            if (c->channel[i][j] < c->channel[i][j-1u]) return 0;
    }
    return 1;
}

static uint32_t lookup(uint32_t value, unsigned color, const O80ColorCurve *c)
{
    if (!c) return value;
    uint32_t lo = value >> 6, width = lo < 15u ? 64u : 63u;
    uint32_t a = c->channel[color][lo], b = c->channel[color][lo+1u];
    return a + ((b-a)*(value & 63u) + width/2u)/width;
}

static uint32_t narrow(uint32_t x, uint32_t threshold, int dither)
{
    uint32_t numerator = x*255u;
    if (!dither) return (numerator + 511u)/1023u;
    return numerator/1023u + ((numerator%1023u)*32u > (2u*threshold + 1u)*1023u);
}

int o80_convert_row(const O80Color *p, const O80ColorCurve *c,
                    const uint32_t *source, size_t pixels, uint32_t *target, size_t capacity)
{
    static const uint8_t pattern[16] = {0, 8, 2, 10, 12, 4, 14, 6, 3, 11, 1, 9, 15, 7, 13, 5};
    if (!p || !source || !target || !pixels || pixels > capacity || p->x >= 3200u ||
        pixels > 3200u - p->x || p->y >= 2136u || !o80_panel_variant(p->build_id) ||
        p->source < O80_XRGB8 || p->source > O80_XBGR10 || p->target < O80_XRGB8 ||
        p->target > O80_XBGR8 || p->dither > 1u || !curve_ok(p, c)) return 0;
    uintptr_t a = (uintptr_t)source, b = (uintptr_t)target;
    size_t bytes = pixels * sizeof(*source);
    if (((a|b) & 3u) || a > UINTPTR_MAX-bytes || b > UINTPTR_MAX-bytes ||
        (a != b && a < b+bytes && b < a+bytes)) return 0;
    unsigned bits = p->source >= O80_XRGB10 ? 10u : 8u;
    unsigned red = (p->source == O80_XRGB8 || p->source == O80_XRGB10) ? 2u : 0u;
    uint32_t mask = (1u << bits) - 1u;
    for (uint32_t i = 0; i < pixels; ++i) {
        uint32_t value = source[i], output = 0xff000000u;
        unsigned index = (p->y & 3u)*4u + ((p->x + i) & 3u);
        for (unsigned j = 0; j < 3u; ++j) {
            uint32_t x = (value >> ((red ? 2u-j : j)*bits)) & mask;
            if (bits == 10u || c != NULL) {
                if (bits == 8u) x = (x*1023u+127u)/255u;
                x = narrow(lookup(x, j, c), pattern[index], p->dither && bits == 10u);
            }
            output |= x << (8u*(p->target == O80_XRGB8 ? 2u-j : j));
        }
        target[i] = output;
    }
    return 1;
}
