/* Offline O80 policy. Never map an address or publish memory descriptors.
 * The caller owns disjoint buffers and supplies validated *values*, not MMIO.
 * Every interval uses bytes, with an exclusive end. */
#ifndef JINGHU_DYNAMIC_H
#define JINGHU_DYNAMIC_H
#include <stdint.h>
#include <stddef.h>

#ifdef __cplusplus
extern "C" {
#endif


typedef struct { uint64_t begin, end; } jh_dynamic_range;

typedef struct {
    jh_dynamic_range bank[3]; /* trusted, ordered extraction of the 12 GiB table */
    uint64_t main_start;
} jh_dynamic_policy;

enum jh_dynamic_checks {
    JHD_FRESH_FDT = 1,       /* independent trace, no cached/default result */
    JHD_SAME_CAPTURE = 2,    /* identity, source and firmware agree */
    JHD_OWNERS_RESOLVED = 4, /* no unresolved allocations */
    JHD_REQUIRED = JHD_FRESH_FDT | JHD_SAME_CAPTURE | JHD_OWNERS_RESOLVED
};

enum jh_dynamic_result { JHD_OK, JHD_INPUT, JHD_SOURCE, JHD_SHAPE, JHD_RANGE, JHD_MISMATCH };

/* Validate only the upper bound of the Bank1 main descriptor. Never grants
 * permission. Intersect with source ownership, EFI and all exclusions next.
 * fixed[] contains all enabled direct reserved children with reg, in physical
 * units. The caller checks 2+2 cell encoding, number of tuples and identity.
 * handoff is exactly one copied little-endian ODYNRAM1 record. */
int jh_dynamic_validate(const jh_dynamic_policy *policy, const jh_dynamic_range observed[3],
                        const jh_dynamic_range *fixed, size_t count,
                        const uint8_t *handoff, size_t length, uint32_t checks,
                        uint32_t page, uint64_t *main_end);

#ifdef __cplusplus
}
#endif
#endif
