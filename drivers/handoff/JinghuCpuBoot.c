/* Host-only bookkeeping. No PSCI invocation, MMIO, timer programming or CPU activation. */
#include "JinghuCpuBoot.h"

int jh_cpu_affinity(uint64_t canonical, uint32_t *packed)
{
    if (!packed) return 0;
    *packed = 0u;
    if (canonical & ~0xff00ffffffULL) return 0;
    *packed = (uint32_t)(canonical & 0xffffffu) | ((uint32_t)(canonical >> 32u) << 24u);
    return 1;
}

int jh_cpu_counter_to_mach(uint64_t raw, uint32_t scaled, uint64_t *ticks)
{
    if (!ticks) return 0;
    *ticks = 0u;
    if (scaled > 1u) return 0;
    /* 38.4 MHz -> 24 MHz. Split the quotient to avoid overflowing a 64-bit intermediate. */
    *ticks = scaled ? (raw / 8u) * 5u + (raw % 8u) * 5u / 8u : raw;
    return 1;
}

int jh_cpu_delay_to_counter(uint32_t ticks, uint32_t scaled, uint32_t *first, uint32_t *rearm)
{
    uint64_t delay;
    if (!first || !rearm || first == rearm) return 0;
    *first = 0u;
    *rearm = 0u;
    if (scaled > 1u || ticks > 0x7fffffffu) return 0;
    delay = scaled ? ((uint64_t)ticks * 8u + 4u) / 5u : ticks;
    *rearm = delay > 0x7fffffffu ? 1u : 0u;
    *first = *rearm ? 0x7fffffffu : (uint32_t)delay;
    return 1;
}

static int matches(const jh_platform *expected, const jh_platform *observed, const jh_cpu_clock *clock)
{
    static const uint32_t ppis[4] = {13, 14, 11, 10};
    if (!expected || !observed || !clock || clock->boot_cpu >= 10u ||
        clock->counter_hz != 38400000u || clock->scaled > 1u ||
        clock->mach_hz != (clock->scaled ? 24000000u : clock->counter_hz)) return 0;
    for (uint32_t i = 0; i < 4u; ++i)
        if (clock->timer_ppi[i] != ppis[i]) return 0;
    if (observed->gicd != expected->gicd || observed->gicd_size != expected->gicd_size ||
        observed->gicr != expected->gicr || observed->gicr_size != expected->gicr_size ||
        observed->stride != expected->stride || observed->virtual_ppi != expected->virtual_ppi ||
        observed->virtual_ppi != ppis[2] || !observed->gicd || !observed->gicr ||
        observed->stride != 262144u || observed->gicd_size != 65536u) return 0;
    for (uint32_t i = 0; i < 10u; ++i)
        if (observed->mpidr[i] != expected->mpidr[i] || observed->mpidr[i] != (uint64_t)i * 256u) return 0;
    return 1;
}

int jh_cpu_boot_check(const jh_platform *expected, const jh_platform *observed, const jh_cpu_clock *clock,
                      const jh_cpu_boot_row *rows, size_t count, jh_cpu_routing *out)
{
    static const uint32_t clusters[10] = {0, 0, 1, 1, 2, 2, 2, 2, 3, 3};
    jh_cpu_sample samples[10];
    uint32_t cpu_mask = 0u, gicr_mask = 0u;
    if (!out) return 0;
    out->cpu_mask = out->gicr_mask = 0u;
    for (uint32_t i = 0; i < 10u; ++i) out->slot_by_cpu[i] = out->cpu_by_slot[i] = 0u;
    if (!rows || count != 10u || !matches(expected, observed, clock)) return 0;
    for (uint32_t i = 0; i < 10u; ++i) {
        const jh_cpu_boot_row *r = &rows[i];
        const uint32_t cpu = r->cpu_index;
        const uint32_t slot = r->gicr_slot;
        uint32_t packed;
        if (cpu >= 10u || slot >= 10u || (cpu_mask & (1u << cpu)) || (gicr_mask & (1u << slot))) return 0;
        if (r->cluster != clusters[cpu] || r->online != 1u || r->timer_seen != 1u || r->failure ||
            r->secondary_step != (cpu == clock->boot_cpu ? 0u : 7u)) return 0;
        if (r->sample.affinity != observed->mpidr[cpu] || r->sample.frequency != clock->counter_hz ||
            !jh_cpu_affinity(r->sample.affinity, &packed) || r->gicr_affinity != packed ||
            r->gicr_last != (slot == 9u ? 1u : 0u)) return 0;
        samples[i] = r->sample;
        cpu_mask |= 1u << cpu;
        gicr_mask |= 1u << slot;
    }
    if (cpu_mask != 1023u || gicr_mask != 1023u || !jh_platform_check(observed, samples, count)) return 0;
    for (uint32_t i = 0; i < 10u; ++i) {
        out->slot_by_cpu[rows[i].cpu_index] = rows[i].gicr_slot;
        out->cpu_by_slot[rows[i].gicr_slot] = rows[i].cpu_index;
    }
    out->cpu_mask = cpu_mask;
    out->gicr_mask = gicr_mask;
    return 1;
}
