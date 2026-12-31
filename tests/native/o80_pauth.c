/* Deterministic detached CPU records, shared by native and emulated tests. */
#include "O80PAuth.h"

#if defined(O80_LINUX_ENTRY)
void *memset(void *dest, int c, size_t n)
{
    uint8_t *out = dest;
    for (size_t i = 0; i < n; ++i) out[i] = (uint8_t)c;
    return dest;
}
void *memcpy(void *dest, const void *src, size_t n)
{
    uint8_t *out = dest;
    const uint8_t *in = src;
    for (size_t i = 0; i < n; ++i) out[i] = in[i];
    return dest;
}
#else
#include <stdio.h>
#endif

#define CHECK(test) do { if (!(test)) return __LINE__; } while (0)
static void batch(O80PaSample *s, uint32_t phase, uint32_t generation)
{
    for (uint32_t i = 0; i < O80_PA_CPUS; ++i) {
        uint32_t cpu = (i * 3u + 5u) % O80_PA_CPUS;
        s[i].cpu = cpu;
        s[i].mpidr_affinity = 256u * cpu;
        s[i].session = 101;
        s[i].phase = phase;
        s[i].generation = generation;
        s[i].isar1 = ((cpu == 3 ? 1u : 4u) << 4) | (1u << 24);
        s[i].isar2 = 0;
        s[i].mmfr0 = (1u + (cpu & 1u)) << 20;
        s[i].sctlr = (phase != O80_PA_FEATURES) ? 0xc8002000u : 0;
        s[i].context_ready = s[i].switch_test_ok = s[i].call_return_ok = (phase != O80_PA_FEATURES);
    }
}

static int zero_summary(const O80PaSummary *s)
{
    if (s->session || s->generation || s->phase || s->seen || s->min_level ||
        s->address_family || s->generic_family) return 0;
    for (size_t i = 0; i < O80_PA_CPUS; ++i) if (s->features[i]) return 0;
    return 1;
}


#if defined(O80_TRANSFER_SUITE)
int o80_transfer_tests(void);
#endif

int o80_test_main(void)
{
    O80PaSample rows[O80_PA_CPUS];
    O80PaSummary early, online, wake, scratch;
    CHECK(o80_pa_selftest(0) == O80_PA_ARG);
    CHECK(o80_pa_selftest(65537) == O80_PA_ARG);
    CHECK(o80_pa_selftest(65536) == O80_PA_OK);
    batch(rows, O80_PA_FEATURES, 0);
    CHECK(o80_pa_batch(NULL, rows, 10, &early) == O80_PA_OK);
    CHECK(early.seen == O80_PA_MASK && early.min_level == 1 && early.generic_family == 1);
    CHECK(o80_pa_batch(NULL, rows, 9, &scratch) == O80_PA_ARG && zero_summary(&scratch));
    CHECK(o80_pa_batch(NULL, rows, 11, &scratch) == O80_PA_ARG);
    CHECK(o80_pa_batch(NULL, NULL, 10, &scratch) == O80_PA_ARG);
    CHECK(o80_pa_batch(NULL, rows, 10, NULL) == O80_PA_ARG);
    batch(rows, O80_PA_ONLINE, 0);
    CHECK(o80_pa_batch(&early, rows, 10, &online) == O80_PA_OK);
    CHECK(o80_pa_batch(NULL, rows, 10, &scratch) == O80_PA_ORDER);
    batch(rows, O80_PA_RESUME, 1);
    CHECK(o80_pa_batch(&online, rows, 10, &wake) == O80_PA_OK);
    CHECK(o80_pa_batch(&wake, rows, 10, &scratch) == O80_PA_ORDER && zero_summary(&scratch));
    CHECK(o80_pa_batch(&early, rows, 10, &scratch) == O80_PA_ORDER);
    batch(rows, O80_PA_RESUME, 2);
    CHECK(o80_pa_batch(&wake, rows, 10, &scratch) == O80_PA_OK);
    CHECK(scratch.generation == 2);
    CHECK(o80_pa_batch(&scratch, rows, 10, &scratch) == O80_PA_ARG && zero_summary(&scratch));
    scratch = wake;
    scratch.generation = UINT32_MAX;
    CHECK(o80_pa_batch(&scratch, rows, 10, &early) == O80_PA_ORDER);
    scratch = wake;
    scratch.min_level = 4;
    CHECK(o80_pa_batch(&scratch, rows, 10, &early) == O80_PA_STALE);
    for (uint32_t i = 0; i < 10; ++i) {
        for (uint32_t bit = 0; bit < 32; ++bit) {
            batch(rows, O80_PA_RESUME, 2);
            uint64_t flag = 1ULL << bit;
            rows[i].sctlr ^= flag;
            O80PaError e = o80_pa_batch(&wake, rows, 10, &scratch);
            if (bit == 31 || bit == 30 || bit == 27 || bit == 13) {
                CHECK(e == O80_PA_DISABLED && zero_summary(&scratch));
            } else CHECK(e == O80_PA_OK);
        }
#define COLD(change, code) do { \
    batch(rows, O80_PA_FEATURES, 0); change; scratch = wake; \
    CHECK(o80_pa_batch(NULL, rows, 10, &scratch) == code && zero_summary(&scratch)); \
} while (0)
        COLD(rows[i].cpu = UINT32_MAX, O80_PA_TOPOLOGY);
        COLD(rows[i] = rows[(i + 1) % 10], O80_PA_TOPOLOGY);
        COLD(rows[i].mpidr_affinity ^= 1, O80_PA_TOPOLOGY);
        COLD(rows[i].isar1 &= ~0xf0ULL, O80_PA_ADDRESS);
        COLD(rows[i].isar1 |= 0xf0, O80_PA_ADDRESS);
        COLD(rows[i].isar2 |= 0x1000, O80_PA_ADDRESS);
        COLD(rows[i].isar1 &= ~(15ULL << 24), O80_PA_GENERIC);
        COLD(rows[i].isar1 |= 2u << 24, O80_PA_GENERIC);
        COLD(rows[i].isar2 |= 0x100, O80_PA_GENERIC);
        COLD(rows[i].isar1 = (1u << 8) | (1u << 28), O80_PA_HETEROGENEOUS);
        COLD(rows[i].mmfr0 = 0, O80_PA_GRANULE);
        COLD(rows[i].mmfr0 = 3u << 20, O80_PA_GRANULE);
        COLD(rows[i].call_return_ok = 1, O80_PA_ORDER);
        COLD(rows[i].session = 0, O80_PA_STALE);
#undef COLD
#define WARM(change, code) do { \
    batch(rows, O80_PA_RESUME, 2); change; scratch = wake; \
    CHECK(o80_pa_batch(&wake, rows, 10, &scratch) == code && zero_summary(&scratch)); \
} while (0)
        WARM(rows[i].isar1 = (1u << 24) | (2u << 4), O80_PA_STALE);
        WARM(rows[i].generation--, O80_PA_ORDER);
        WARM(rows[i].phase = O80_PA_ONLINE, O80_PA_ORDER);
        WARM(rows[i].session++, O80_PA_STALE);
        WARM(rows[i].context_ready = 0, O80_PA_CONTEXT);
        WARM(rows[i].switch_test_ok = 2, O80_PA_CONTEXT);
        WARM(rows[i].call_return_ok = 0, O80_PA_PROBE);
#undef WARM
    }
    for (uint32_t family = 1; family <= 3; ++family) {
        for (uint32_t level = 1; level <= 6; ++level) {
            batch(rows, O80_PA_FEATURES, 0);
            for (int i = 0; i < 10; ++i) {
                rows[i].isar1 = family == 1 ? (1u << 24) | (level << 4) :
                                family == 2 ? (1u << 28) | (level << 8) : 0;
                rows[i].isar2 = family == 3 ? 0x100u | (level << 12) : 0;
            }
            CHECK(o80_pa_batch(NULL, rows, 10, &scratch) == O80_PA_OK);
            CHECK(scratch.min_level == level && scratch.address_family == family &&
                  scratch.generic_family == family);
        }
    }
#if defined(O80_TRANSFER_SUITE)
    extern int o80_energy_tests(void);
    extern int o80_media_tests(void);
    extern int o80_dual_tests(void);
    CHECK(!o80_transfer_tests());
    CHECK(!o80_energy_tests());
    CHECK(!o80_media_tests());
    CHECK(!o80_dual_tests());
#endif
    return 0;
}

#if !defined(O80_LINUX_ENTRY)
int main(void)
{
    int n = o80_test_main();
    if (n) fprintf(stderr, "pauth test failed at line %d\n", n);
    else puts("PASS pauth 65536 calls, 10 CPUs (synthetic), cold/online/two resumes");
    return n;
}
#endif
