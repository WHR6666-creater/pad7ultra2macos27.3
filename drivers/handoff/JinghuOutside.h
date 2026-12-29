/* Read-only arithmetic on detached local records. No mapping, access or allocation. */
#ifndef JINGHU_OUTSIDE_H
#define JINGHU_OUTSIDE_H
#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

#define JH_OUTSIDE_SLOTS 64U
#define JH_OUTSIDE_MANAGED_MAX 8192U

/* Bytes in [start,start+size). These numbers are never converted to pointers. */
typedef struct {
    uint64_t start, size;
} JhOutsideSpan;

typedef struct {
    uint64_t page_size, kernel_pa, dram_base, dram_bytes;
    uint64_t enabled, adopted_pages, refused_pages, reported_increment_bytes;
    uint64_t has_report_limit, report_limit_mib;
} JhOutsideRecord;

typedef struct {
    uint64_t raw_bytes, ignored_bytes, held_or_disabled_bytes, eligible_bytes;
    uint64_t aperture_bytes, adopted_bytes, refused_bytes, reported_increment_bytes;
    uint64_t run_count;
    JhOutsideSpan runs[JH_OUTSIDE_SLOTS]; /* eligible, not necessarily adopted */
} JhOutsideSummary;

typedef enum {
    JH_OUTSIDE_OK, JH_OUTSIDE_ARGUMENT, JH_OUTSIDE_DRAM, JH_OUTSIDE_WIRE,
    JH_OUTSIDE_HELD, JH_OUTSIDE_CAPACITY, JH_OUTSIDE_APERTURE,
    JH_OUTSIDE_MANAGED, JH_OUTSIDE_COUNTS, JH_OUTSIDE_REPORT
} JhOutsideStatus;

/* Arrays are independent, sorted, non-overlapping local copies, with a non-null
   pointer for every nonempty array. Wire and managed must consist of whole pages.
   Caller validates provenance first and gives a separate writable output buffer.
   On any error a non-null output is cleared, including every unused slot. */
JhOutsideStatus jh_outside_account(const JhOutsideRecord *record,
                                    const JhOutsideSpan *wire, uint32_t wire_count,
                                    const JhOutsideSpan *held, uint32_t held_count,
                                    const JhOutsideSpan *managed, uint32_t managed_count,
                                    JhOutsideSummary *out);

#ifdef __cplusplus
}
#endif
#endif
