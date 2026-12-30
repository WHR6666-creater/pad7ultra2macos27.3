/* Copy normalized 32-bit pixels between independent, ordinary CPU buffers.
 * Never pass a framebuffer address, DMA-in-flight memory or a device register. */
#ifndef O80_BLIT_H
#define O80_BLIT_H
#include <stdint.h>
#include <stddef.h>
#ifdef __cplusplus
extern "C" {
#endif

enum {
    O80_RECTS = 32, O80_COPY_READY = 1, O80_DAMAGE_COMPLETE = 2,
    O80_FORCE_REPAINT = 4, O80_SKIP = 1, O80_PARTIAL, O80_FULL
};
typedef struct { uint32_t x, y, width, height; } O80Rect;
typedef struct {
    uint64_t epoch, previous, current;
    uint32_t width, height, source_pitch, target_pitch; /* pitches in pixels */
    uint32_t flags, count;
    const O80Rect *rects; /* half-open ranges in native surface coordinates */
} O80Frame;

typedef struct {
    const uint32_t *target;
    uint64_t epoch, token;
    uint32_t width, height, pitch;
} O80Surface;
typedef struct {
    uint64_t pixels;
    uint32_t kind, rows;
} O80Copy;

/* Reset the surface at buffer invalidation. Use a fresh non-zero epoch after
 * modeset, rotation, colour change, resume or buffer reuse. Content tokens are
 * immutable and ordered within an epoch. An absent damage history forces a
 * full repaint. Do not suppress presentation fences, IRQs or vblank events.
 * Metadata, state, result and both pixel arrays must have disjoint lifetimes
 * in memory and callers must serialize access to each destination. */
int o80_copy_frame(O80Surface *surface, const O80Frame *f, const uint32_t *src,
                   size_t src_pixels, uint32_t *dst, size_t dst_pixels, O80Copy *result);
#ifdef __cplusplus
}
#endif
#endif
