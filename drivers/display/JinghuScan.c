#include "JinghuScan.h"
#include <stddef.h>

/* One day maximum span and 8192 entries keep scaled products in uint64_t.
 * Thresholds are host evidence quality rules, not hardware specifications. */
int jh_scan_series(const JhScanSample *rows, uint32_t count, uint32_t mode_hz,
                   JhScanStats *out)
{
    JhScanStats s = {0};
    uint32_t i;
    if (out == NULL) return -1;
    *out = s;
    if (rows == NULL || count == 0u || count > 8192u ||
        (mode_hz != 0u && mode_hz != 60u && mode_hz != 90u && mode_hz != 120u))
        return -1;
    s.samples = 1u;
    for (i = 1u; i < count; ++i) {
        const JhScanSample *a = rows + i - 1u;
        const JhScanSample *b = rows + i;
        uint64_t dt, scale;
        uint32_t gap;
        if (b->serial == a->serial) {
            if (b->t_ns != a->t_ns || b->frame != a->frame) return -1;
            ++s.duplicates;
            continue;
        }
        if (b->serial < a->serial || b->t_ns <= a->t_ns || b->frame < a->frame ||
            ((a->frame == 0u) != (b->frame == 0u))) return -1;
        s.elapsed_ns = b->t_ns - rows[0].t_ns;
        if (s.elapsed_ns > 86400000000000ULL) return -1;
        dt = b->t_ns - a->t_ns;
        gap = b->serial - a->serial - 1u;
        s.missing += gap;
        if (gap == 0u && b->frame != 0u && b->frame == a->frame)
            ++s.repeated_frames;
        if (dt > s.longest_interval_ns) s.longest_interval_ns = dt;
        scale = dt * mode_hz;
        if (mode_hz != 0u && (scale < 900000000ULL || scale > 1100000000ULL))
            ++s.off_period;
        ++s.samples;
    }
    if (s.samples > 1u) {
        uint64_t steps = s.samples - 1u;
        uint64_t observed = s.elapsed_ns * mode_hz;
        if (s.elapsed_ns == 0u) return -1;
        s.rate_millihz = (steps * 1000000000000ULL + s.elapsed_ns / 2u) / s.elapsed_ns;
        if (mode_hz != 0u && steps >= mode_hz && s.duplicates == 0u &&
            s.missing == 0u && s.off_period == 0u &&
            observed >= steps * 980000000ULL && observed <= steps * 1020000000ULL)
            s.cadence_match = 1u;
    }
    *out = s;
    return 0;
}
