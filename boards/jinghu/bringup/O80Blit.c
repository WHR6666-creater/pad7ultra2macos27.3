#include "O80Blit.h"

/* Buffer sizes are in pixels. Keep all products bounded even on 32-bit hosts. */
static int extent(uint32_t width, uint32_t height, uint32_t pitch, size_t capacity)
{
    return pitch >= width && pitch <= 16384u &&
           (size_t)(height-1u) * pitch + width <= capacity &&
           capacity <= UINTPTR_MAX / sizeof(uint32_t);
}

static int separate(const uint32_t *src, size_t n, uint32_t *dst, size_t m)
{
    uintptr_t a = (uintptr_t)src, b = (uintptr_t)dst;
    if ((a | b) % sizeof(uint32_t) ||
        n > (UINTPTR_MAX-a)/sizeof(uint32_t) || m > (UINTPTR_MAX-b)/sizeof(uint32_t)) return 0;
    return a + n*sizeof(uint32_t) <= b || b + m*sizeof(uint32_t) <= a;
}

static void line(const O80Frame *f, uint32_t y, uint32_t lo, uint32_t hi,
                 const uint32_t *src, uint32_t *dst, O80Copy *result)
{
    src += (size_t)y * f->source_pitch;
    dst += (size_t)y * f->target_pitch;
    for (uint32_t x = lo; x < hi; ++x) dst[x] = src[x];
    result->pixels += hi - lo;
}

int o80_copy_frame(O80Surface *surface, const O80Frame *f, const uint32_t *src,
                   size_t n, uint32_t *dst, size_t m, O80Copy *result)
{
    if (!result) return 0;
    *result = (O80Copy){0};
    if (!surface || !f || !src || !dst || !f->epoch || !f->current ||
        !(f->flags & O80_COPY_READY) || (f->flags & ~7u) ||
        !f->width || !f->height || f->width > 3200 || f->height > 3200 ||
        f->count > O80_RECTS || (f->count && !f->rects) ||
        !extent(f->width, f->height, f->source_pitch, n) ||
        !extent(f->width, f->height, f->target_pitch, m) ||
        !separate(src, n, dst, m)) return 0;

    /* Validate every rectangle before the first write. Sort by left edge once,
     * then union intervals per scanline. Overlaps and duplicate damage cost one copy. */
    uint32_t order[O80_RECTS];
    uint32_t top = f->height, bottom = 0;
    for (uint32_t i = 0; i < f->count; ++i) {
        const O80Rect *r = f->rects + i;
        if (!r->width || !r->height || r->x >= f->width || r->y >= f->height ||
            r->width > f->width - r->x || r->height > f->height - r->y) return 0;
        if (r->y < top) top = r->y;
        if (r->y + r->height > bottom) bottom = r->y + r->height;
        uint32_t j = i;
        while (j && f->rects[order[j-1]].x > r->x) {
            order[j] = order[j-1];
            --j;
        }
        order[j] = i;
    }

    int bound = surface->target == dst && surface->epoch == f->epoch &&
                surface->width == f->width && surface->height == f->height &&
                surface->pitch == f->target_pitch && surface->token;
    if (bound && f->current < surface->token) return 0;
    int incremental = bound && f->previous == surface->token &&
                      (f->flags & O80_DAMAGE_COMPLETE) && !(f->flags & O80_FORCE_REPAINT);
    if (incremental && !f->count && f->current == f->previous) {
        result->kind = O80_SKIP;
        return 1;
    }
    if (!incremental || !f->count || f->current == f->previous) {
        for (uint32_t y = 0; y < f->height; ++y) line(f, y, 0, f->width, src, dst, result);
        result->kind = O80_FULL;
        result->rows = f->height;
    } else {
        result->kind = O80_PARTIAL;
        for (uint32_t y = top; y < bottom; ++y) {
            uint32_t lo = 0, hi = 0;
            for (uint32_t i = 0; i < f->count; ++i) {
                const O80Rect *r = f->rects + order[i];
                if (y < r->y || y >= r->y + r->height) continue;
                if (r->x > hi) {
                    if (hi) line(f, y, lo, hi, src, dst, result);
                    lo = r->x;
                }
                if (hi < r->x + r->width) hi = r->x + r->width;
            }
            if (hi) {
                line(f, y, lo, hi, src, dst, result);
                ++result->rows;
            }
        }
    }
    *surface = (O80Surface){dst, f->epoch, f->current, f->width, f->height, f->target_pitch};
    return 1;
}
