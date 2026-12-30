/* O80 capacity accounting on detached copies. Do not infer RAM from an address envelope. */
#include "O80Capacity.h"

#define GIB (UINT64_C(1) << 30)
#define MAIN_START UINT64_C(0x10c000000)
#define GUARD UINT64_C(8192)

static uint64_t read64(const uint8_t *p)
{
    uint64_t v = 0;
    for (unsigned i = 0; i < 8; ++i) v |= (uint64_t)p[i] << (8u * i);
    return v;
}

O80CapacityStatus o80_capacity_review(const O80Inventory *in, uint64_t session, O80Capacity *out)
{
    O80Capacity empty = {0};
    if (!out) return O80_CAP_INPUT;
    *out = empty;
    if (!in || in->fixed_count > O80_FIXED_LIMIT || (in->fixed_count && !in->fixed))
        return O80_CAP_INPUT;
    if (!session || in->session != session || in->checks != O80_INVENTORY_REQUIRED ||
        !((in->ram_gib == 12 && in->storage_gb == 512) ||
          (in->ram_gib == 16 && in->storage_gb == 1024))) return O80_CAP_IDENTITY;

    /* Only the original Bank0 and base addresses have been characterized.
     * Try different observed splits between Bank1 and Bank2 on the larger SKU.
     * Never assume where the extra 4 GiB went, and never offer Bank2. */
    const JhBootSpan *b = in->bank;
    if (b[0].start || b[0].end != 3*GIB || b[1].start != 4*GIB ||
        b[1].end < 12*GIB || b[1].end > 16*GIB || b[2].start != 32*GIB ||
        b[2].end < 33*GIB || b[2].end > 37*GIB ||
        (b[1].end | b[2].end) % 16384u) return O80_CAP_GEOMETRY;
    const uint64_t total = in->ram_gib * GIB;
    const uint64_t main_size = b[1].end - b[1].start;
    const uint64_t high = b[2].end - b[2].start;
    if (b[0].end + main_size + high != total) return O80_CAP_GEOMETRY;

    uint64_t cap = b[1].end - GUARD;
    for (uint32_t i = 0; i < in->fixed_count; ++i) {
        JhBootSpan r = in->fixed[i];
        unsigned found = 0;
        for (unsigned j = 0; j < 3; ++j)
            if (r.start >= b[j].start && r.end <= b[j].end) ++found;
        if (found != 1 || r.start >= r.end ||
            (r.start < MAIN_START && r.end > MAIN_START)) return O80_CAP_FIXED;
        if (r.start >= MAIN_START && r.start < cap) cap = r.start;
    }
    cap &= ~UINT64_C(4095);
    if (cap <= MAIN_START + GIB/4) return O80_CAP_TOO_SMALL;
    const uint8_t *p = in->handoff;
    if (read64(p) != UINT64_C(0x314d41524e59444f) || read64(p+8) != cap ||
        read64(p+16) != total || read64(p+24) != main_size) return O80_CAP_HANDOFF;
    out->installed = total;
    out->main_end_4k = cap;
    out->main_end_16k = cap & ~UINT64_C(16383);
    out->high_excluded = high;
    return O80_CAP_OK;
}
