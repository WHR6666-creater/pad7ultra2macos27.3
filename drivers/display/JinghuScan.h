#ifndef JINGHU_SCAN_H
#define JINGHU_SCAN_H

#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

/* Already exported records from one epoch; monotonic unwrapped serials only.
 * frame is a normalized presentation serial, or zero for an unlinked stream.
 * No device calls, register reads, timer setup or memory mapping. */
typedef struct {
    uint64_t t_ns;
    uint32_t serial, frame;
} JhScanSample;

typedef struct {
    uint64_t elapsed_ns, rate_millihz, longest_interval_ns;
    uint32_t samples, duplicates, missing, repeated_frames;
    uint32_t off_period, cadence_match;
} JhScanStats;

/* mode_hz: 0 for rate-only, else 60/90/120. The caller must establish
 * physical scan provenance; timing alone never identifies the source.
 * 0 = valid input, -1 = invalid with zero result. */
int jh_scan_series(const JhScanSample *rows, uint32_t count, uint32_t mode_hz,
                   JhScanStats *out);

#ifdef __cplusplus
}
#endif

#endif
