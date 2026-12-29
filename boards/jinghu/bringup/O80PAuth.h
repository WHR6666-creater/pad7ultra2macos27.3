/* O80 CPU evidence only. No system register writes, key material or addresses of devices. */
#ifndef O80_PAUTH_H
#define O80_PAUTH_H

#include <stddef.h>
#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

enum { O80_PA_CPUS = 10, O80_PA_MASK = 1023 };
typedef enum {
    O80_PA_OK, O80_PA_ARG, O80_PA_ORDER, O80_PA_TOPOLOGY, O80_PA_ADDRESS,
    O80_PA_GENERIC, O80_PA_GRANULE, O80_PA_HETEROGENEOUS, O80_PA_DISABLED,
    O80_PA_CONTEXT, O80_PA_STALE, O80_PA_PROBE
} O80PaError;

typedef enum { O80_PA_FEATURES = 1, O80_PA_ONLINE = 2, O80_PA_RESUME = 3 } O80PaPhase;

typedef struct {
    uint64_t mpidr_affinity;
    uint64_t isar1, isar2, mmfr0, sctlr;
    uint64_t session;  /* a local trace index, no personal identifier */
    uint32_t generation, cpu, phase;
    uint32_t context_ready, switch_test_ok, call_return_ok;
} O80PaSample;

typedef struct {
    uint64_t session;
    uint32_t generation, phase, seen, min_level, address_family, generic_family;
    uint32_t features[O80_PA_CPUS];
} O80PaSummary;

/* One batch must contain all ten cores. A failed transition always clears next. */
O80PaError o80_pa_batch(const O80PaSummary *previous, const O80PaSample *samples,
                        size_t count, O80PaSummary *next);

/* Typed callbacks exercise the real compiler ABI on a platform with an initialized context. */
typedef uint32_t (*O80PaCallback)(uint32_t value);
O80PaError o80_pa_selftest(uint32_t repetitions);

#ifdef __cplusplus
}
#endif
#endif
