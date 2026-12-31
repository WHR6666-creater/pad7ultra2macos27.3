/* SPDX-License-Identifier: MIT */
#ifndef O80_COLOR_H
#define O80_COLOR_H
#include <stddef.h>
#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

enum { O80_XRGB8 = 1, O80_XBGR8, O80_XRGB10, O80_XBGR10, O80_KNOTS = 17 };
typedef struct {
    uint64_t revision;
    uint32_t build_id, measured;
    uint16_t channel[3][O80_KNOTS]; /* R,G,B. Input grid 0,64,...,960,1023 */
} O80ColorCurve;

typedef struct {
    uint64_t revision;
    uint32_t build_id, source, target, x, y, dither;
} O80Color;

/* Same SDR encoding on both sides. Native coordinates, pre-composited RGB
 * words with a reserved high field. No PQ, HDR, alpha or color-space guessing.
 * revision=0 requires no LUT. Never pass framebuffer MMIO or DMA buffers. */
int o80_convert_row(const O80Color *p, const O80ColorCurve *curve,
                    const uint32_t *source, size_t pixels, uint32_t *target, size_t capacity);
#ifdef __cplusplus
}
#endif
#endif
