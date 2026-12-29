/* Strict compatibility check for detached observations; no PAC fallback mode. */
#include "O80PAuth.h"

#define FIELD(word, bit) ((uint32_t)(((word) >> (bit)) & 15u))
#define ENABLES ((1ULL << 31) | (1ULL << 30) | (1ULL << 27) | (1ULL << 13))

static O80PaError decode(const O80PaSample *s, uint32_t *shape)
{
    const uint32_t apa = FIELD(s->isar1, 4), api = FIELD(s->isar1, 8), apa3 = FIELD(s->isar2, 12);
    const uint32_t gpa = FIELD(s->isar1, 24), gpi = FIELD(s->isar1, 28), gpa3 = FIELD(s->isar2, 8);
    const uint32_t granule = FIELD(s->mmfr0, 20);
    const uint32_t level = apa | api | apa3;
    const uint32_t addr = (apa ? 1u : 0u) + (api ? 2u : 0u) + (apa3 ? 3u : 0u);
    const uint32_t generic = (gpa ? 1u : 0u) + (gpi ? 2u : 0u) + (gpa3 ? 3u : 0u);
    if (!level || level > 6u || (apa && api) || (apa && apa3) || (api && apa3))
        return O80_PA_ADDRESS;
    if (!generic || (gpa | gpi | gpa3) != 1u || (gpa && gpi) || (gpa && gpa3) || (gpi && gpa3))
        return O80_PA_GENERIC;
    if (granule != 1u && granule != 2u)
        return O80_PA_GRANULE;
    *shape = level | (addr << 4) | (generic << 8) | (granule << 12);
    return O80_PA_OK;
}

static int valid_summary(const O80PaSummary *s)
{
    uint32_t lowest = 7;
    if (!s->session || s->seen != O80_PA_MASK ||
        s->phase < O80_PA_FEATURES || s->phase > O80_PA_RESUME ||
        (s->phase == O80_PA_RESUME ? !s->generation : s->generation != 0) ||
        !s->address_family || s->address_family > 3 ||
        !s->generic_family || s->generic_family > 3)
        return 0;
    for (uint32_t c = 0; c < O80_PA_CPUS; ++c) {
        uint32_t shape = s->features[c], level = shape & 15u;
        if (!level || level > 6 || FIELD(shape, 4) != s->address_family ||
            FIELD(shape, 8) != s->generic_family || (shape >> 12) < 1 || (shape >> 12) > 2)
            return 0;
        if (level < lowest) lowest = level;
    }
    return lowest == s->min_level;
}

O80PaError o80_pa_batch(const O80PaSummary *previous, const O80PaSample *samples,
                        size_t count, O80PaSummary *next)
{
    O80PaSummary tmp = {0};
    if (!next) return O80_PA_ARG;
    *next = tmp;
    if (!samples || count != O80_PA_CPUS || previous == next) return O80_PA_ARG;
    if (previous && !valid_summary(previous)) return O80_PA_STALE;
    if (previous && previous->generation == UINT32_MAX) return O80_PA_ORDER;
    tmp.phase = !previous ? O80_PA_FEATURES :
                previous->phase == O80_PA_FEATURES ? O80_PA_ONLINE : O80_PA_RESUME;
    tmp.session = previous ? previous->session : samples[0].session;
    if (!tmp.session) return O80_PA_STALE;
    if (tmp.phase == O80_PA_RESUME) tmp.generation = previous->generation + 1u;
    tmp.min_level = 7;
    for (size_t i = 0; i < count; ++i) {
        const O80PaSample *s = samples + i;
        uint32_t idx = s->cpu, shape = 0;
        if (s->session != tmp.session) return O80_PA_STALE;
        if (s->generation != tmp.generation || s->phase != tmp.phase) return O80_PA_ORDER;
        if (idx >= O80_PA_CPUS || s->mpidr_affinity != (uint64_t)idx * 256u ||
            (tmp.seen & (1u << idx))) return O80_PA_TOPOLOGY;
        O80PaError error = decode(s, &shape);
        if (error != O80_PA_OK) return error;
        /* Preserve per-core differences in feature level. Never union heterogeneous capabilities. */
        if (previous && shape != previous->features[idx]) return O80_PA_STALE;
        if (i && (tmp.address_family != FIELD(shape, 4) ||
                  tmp.generic_family != FIELD(shape, 8))) return O80_PA_HETEROGENEOUS;
        tmp.address_family = FIELD(shape, 4);
        tmp.generic_family = FIELD(shape, 8);
        if ((shape & 15u) < tmp.min_level) tmp.min_level = shape & 15u;
        if (tmp.phase == O80_PA_FEATURES) {
            if (s->context_ready || s->switch_test_ok || s->call_return_ok) return O80_PA_ORDER;
        } else {
            if ((s->sctlr & ENABLES) != ENABLES) return O80_PA_DISABLED;
            if (s->context_ready != 1 || s->switch_test_ok != 1) return O80_PA_CONTEXT;
            if (s->call_return_ok != 1) return O80_PA_PROBE;
        }
        tmp.seen |= 1u << idx;
        tmp.features[idx] = shape;
    }
    if (!valid_summary(&tmp)) return O80_PA_TOPOLOGY;
    *next = tmp;
    return O80_PA_OK;
}

#if defined(_MSC_VER) && !defined(__clang__)
#define O80_NOINLINE __declspec(noinline)
#else
#define O80_NOINLINE __attribute__((noinline))
#endif

static O80_NOINLINE uint32_t add_three(uint32_t x) { return x + 3u; }
static O80_NOINLINE uint32_t add_five(uint32_t x) { return x + 5u; }

static O80_NOINLINE uint32_t dispatch(O80PaCallback fn, uint32_t value)
{
    return fn(value) + 7u;
}

O80PaError o80_pa_selftest(uint32_t repetitions)
{
    if (!repetitions || repetitions > 65536u) return O80_PA_ARG;
    for (uint32_t i = 0; i < repetitions; ++i) {
        O80PaCallback volatile fn = (i & 1u) ? add_three : add_five;
        if (dispatch(fn, i) != i + ((i & 1u) ? 10u : 12u)) return O80_PA_PROBE;
    }
    return O80_PA_OK;
}
