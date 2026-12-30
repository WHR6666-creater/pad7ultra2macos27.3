/* Numeric evidence about one detached O80 capture. No MMIO, boot or storage I/O. */
#ifndef O80_CAPACITY_H
#define O80_CAPACITY_H
#include "JinghuBoot.h"
#ifdef __cplusplus
extern "C" {
#endif

enum {
    O80_SKU_CONFIRMED = 1, O80_FDT_FRESH = 2, O80_NO_FALLBACK = 4,
    O80_POOLS_SETTLED = 8, O80_SAME_BOOT = 16, O80_INVENTORY_REQUIRED = 31,
    O80_FIXED_LIMIT = 32
};

typedef struct {
    uint64_t session;
    uint32_t ram_gib, storage_gb;  /* paired retail labels. Not a UFS address limit */
    uint32_t checks, fixed_count;
    JhBootSpan bank[3];            /* observed FDT tuples, in physical address order */
    const JhBootSpan *fixed;       /* all enabled direct fixed reservations */
    uint8_t handoff[32];           /* one complete ODYNRAM1 record, little endian */
} O80Inventory;

typedef struct {
    uint64_t installed, main_end_4k, main_end_16k, high_excluded;
} O80Capacity;

typedef enum {
    O80_CAP_OK, O80_CAP_INPUT, O80_CAP_IDENTITY, O80_CAP_GEOMETRY,
    O80_CAP_FIXED, O80_CAP_TOO_SMALL, O80_CAP_HANDOFF
} O80CapacityStatus;

/* The caller supplies separately verified evidence, including the capture identity.
 * This checks consistency and an upper bound only. It cannot grant ownership. */
O80CapacityStatus o80_capacity_review(const O80Inventory *in, uint64_t session, O80Capacity *out);
#ifdef __cplusplus
}
#endif
#endif
