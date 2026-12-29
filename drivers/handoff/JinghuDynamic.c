/* Host-only O80 dynamic Bank1 upper-bound verifier. */
#include "JinghuDynamic.h"

static uint64_t read_le64(const uint8_t *p) {
    uint64_t value = 0;
    for (size_t i = 0; i < 8; ++i) {
        value |= (uint64_t)p[i] << (i * 8u);
    }
    return value;
}

int jh_dynamic_validate(const jh_dynamic_policy *policy, const jh_dynamic_range observed[3],
                        const jh_dynamic_range *fixed, size_t count,
                        const uint8_t *handoff, size_t length, uint32_t checks,
                        uint32_t page, uint64_t *main_end) {
    const uint64_t gib = 1ULL << 30;
    const uint64_t sizes[3] = {3 * gib, 8 * gib, gib};
    const uint64_t guard = 8192;
    if (!main_end) return JHD_INPUT;
    *main_end = 0;
    if (!policy || !observed || (count && !fixed) || count > 32 ||
        !handoff || length != 32 || (page != 4096 && page != 16384)) return JHD_INPUT;
    if (checks != JHD_REQUIRED) return JHD_SOURCE;
    uint64_t total = 0;
    for (size_t i = 0; i < 3; ++i) {
        const jh_dynamic_range r = policy->bank[i];
        if (r.begin >= r.end || r.end - r.begin != sizes[i] ||
            (r.begin & 16383u) != 0 || (i && policy->bank[i-1].end > r.begin) ||
            observed[i].begin != r.begin || observed[i].end != r.end) return JHD_SHAPE;
        total += r.end - r.begin;
    }
    const uint64_t start = policy->main_start;
    if (start < observed[1].begin || start - observed[1].begin != (192ULL << 20))
        return JHD_SHAPE;
    uint64_t cap = observed[1].end - guard;
    for (size_t i = 0; i < count; ++i) {
        const jh_dynamic_range r = fixed[i];
        int found = 0;
        if (r.begin >= r.end) return JHD_RANGE;
        for (size_t j = 0; j < 3; ++j) {
            if (observed[j].begin <= r.begin && r.end <= observed[j].end) found = 1;
        }
        if (!found || (r.begin < start && r.end > start)) return JHD_RANGE;
        if (start <= r.begin && r.begin < cap) cap = r.begin;
    }
    cap &= ~4095ULL;
    if (cap <= start || cap - start <= (256ULL << 20)) return JHD_RANGE;
    if (read_le64(handoff) != 0x314d41524e59444fULL ||
        read_le64(handoff + 8) != cap || read_le64(handoff + 16) != total ||
        read_le64(handoff + 24) != sizes[1]) return JHD_MISMATCH;
    *main_end = cap & ~((uint64_t)page - 1);
    return JHD_OK;
}
