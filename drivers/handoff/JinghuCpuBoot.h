/* O80 CPU, redistributor and timer checks on already detached observations. */
#ifndef JINGHU_CPU_BOOT_H
#define JINGHU_CPU_BOOT_H
#include "JinghuPlatform.h"
#ifdef __cplusplus
extern "C" {
#endif

typedef struct {
    jh_cpu_sample sample;
    uint32_t cpu_index, cluster, gicr_slot, gicr_affinity, gicr_last;
    uint32_t online, secondary_step, failure, timer_seen;
} jh_cpu_boot_row;

typedef struct {
    uint32_t boot_cpu, counter_hz, mach_hz, scaled, timer_ppi[4];
} jh_cpu_clock;

typedef struct {
    uint32_t cpu_mask, gicr_mask, slot_by_cpu[10], cpu_by_slot[10];
} jh_cpu_routing;

/* MPIDR affinity is canonical and has no non-affinity bits. No register access occurs. */
int jh_cpu_affinity(uint64_t canonical, uint32_t *packed);
int jh_cpu_counter_to_mach(uint64_t raw, uint32_t scaled, uint64_t *ticks);
int jh_cpu_delay_to_counter(uint32_t ticks, uint32_t scaled, uint32_t *first, uint32_t *rearm);
int jh_cpu_boot_check(const jh_platform *expected, const jh_platform *observed, const jh_cpu_clock *clock,
                      const jh_cpu_boot_row *rows, size_t count, jh_cpu_routing *out);

#ifdef __cplusplus
}
#endif
#endif
