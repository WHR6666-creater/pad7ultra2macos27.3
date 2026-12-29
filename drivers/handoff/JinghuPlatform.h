/* O80 inspection adapter. Pointers refer only to caller-supplied snapshots. */
#ifndef JINGHU_PLATFORM_H
#define JINGHU_PLATFORM_H
#include <stdint.h>
#include <stddef.h>

#ifdef __cplusplus
extern "C" {
#endif

typedef struct {
    uint64_t affinity, tick_before, tick_after;
    uint32_t frequency, intid, ipi;
} jh_cpu_sample;
typedef struct {
    uint64_t mpidr[10];
    uint64_t gicd, gicd_size, gicr, gicr_size, stride;
    uint32_t virtual_ppi;
} jh_platform;
int jh_platform_check(const jh_platform *d, const jh_cpu_sample *s, size_t n);
int jh_log_read(const uint8_t *snapshot, size_t n, uint8_t *dst, size_t cap, size_t *used);

#ifdef __cplusplus
}
#endif
#endif
