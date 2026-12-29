/* Freestanding DarwinBoot v2 to ARM64 boot_args consistency check. No map, allocator or I/O. */
#include "JinghuBoot.h"

#define MIB 1048576ULL
#define BLOCK (32 * MIB)
#define GRANULE 16384ULL
#define MAX_SLOTS 64U

typedef struct
{
    const uint8_t *bytes;
    size_t len;
} Slice;
typedef struct
{
    Slice size, floor, excluded, outside, dram, capacity;
} Tables;

static uint32_t get32(const uint8_t *p)
{
    return (uint32_t)p[0] | ((uint32_t)p[1] << 8) | ((uint32_t)p[2] << 16) | ((uint32_t)p[3] << 24);
}
static uint64_t get64(const uint8_t *p)
{
    return get32(p) | ((uint64_t)get32(p + 4) << 32);
}
static int zeros(const uint8_t *p, size_t n)
{
    size_t i;
    for (i = 0; i < n; i++)
        if (p[i])
            return 0;
    return 1;
}
static int tag(const uint8_t *p, size_t n, const char *s, int pad)
{
    size_t i;
    for (i = 0; i < n && s[i]; ++i)
        if (p[i] != (uint8_t)s[i])
            return 0;
    return i < n && (pad || i + 1 == n) && zeros(p + i, n - i);
}
static int in_ranges(uint64_t lo, uint64_t hi, const JhBootSpan *allow, size_t n)
{
    size_t i;
    if (lo == hi)
        return 1;
    for (i = 0; i < n; ++i)
        if (allow[i].start <= lo && hi <= allow[i].end)
            return 1;
    return 0;
}
/* Minimal canonical projection, exact names, bounded values. No recursion. */
static int decode(const uint8_t *b, size_t n, Tables *t)
{
    unsigned node, i;
    size_t cursor = 0;
    for (node = 0; node < 2; ++node)
    {
        uint32_t nprops;
        int named = 0;
        if (n - cursor < 8)
            return 0;
        nprops = get32(b + cursor);
        if (nprops != (node ? 7U : 1U) || get32(b + cursor + 4) != (node ? 0U : 1U))
            return 0;
        cursor += 8;
        for (i = 0; i < nprops; ++i)
        {
            const uint8_t *k = b + cursor;
            size_t len, pad;
            Slice *dst = 0;
            if (n - cursor < 36)
                return 0;
            len = get32(k + 32);
            cursor += 36;
            pad = (4 - (len & 3U)) & 3U;
            if (!len || len > n - cursor || pad > n - cursor - len || !zeros(b + cursor + len, pad))
                return 0;
            if (tag(k, 32, "name", 1))
            {
                if (named || !tag(b + cursor, len, node ? "chosen" : "device-tree", 0))
                    return 0;
                named = 1;
            }
            else
            {
                if (!node)
                    return 0;
                if (tag(k, 32, "darwinboot-memory-size", 1))
                    dst = &t->size;
                if (tag(k, 32, "darwinboot-memory-floor", 1))
                    dst = &t->floor;
                if (tag(k, 32, "darwinboot-memory-excluded", 1))
                    dst = &t->excluded;
                if (tag(k, 32, "darwinboot-memory-outside", 1))
                    dst = &t->outside;
                if (tag(k, 32, "dram-base", 1))
                    dst = &t->dram;
                if (tag(k, 32, "dram-size", 1))
                    dst = &t->capacity;
                if (!dst || dst->bytes)
                    return 0;
                dst->bytes = b + cursor;
                dst->len = len;
            }
            cursor += len + pad;
        }
        if (!named)
            return 0;
    }
    return cursor == n && t->size.len == 8 && t->floor.len == 8 && t->dram.len == 8 && t->capacity.len == 8 &&
           t->excluded.len && t->outside.len;
}
static int window_ok(uint64_t x)
{
    return x >= 256 * MIB && x <= 16384 * MIB && x % (2 * MIB) == 0;
}
/* Partial EFI pages are never counted at the XNU page size. */
static int whole_run(uint64_t lo, uint64_t hi, const JhBootSpan *allow, size_t n, uint64_t page, uint64_t *sum)
{
    uint64_t left, right;
    if (lo > hi || lo > UINT64_MAX - (page - 1u))
        return 0;
    left = (lo + page - 1u) & ~(page - 1u);
    right = hi & ~(page - 1u);
    if (left >= right)
        return 1;
    if (!in_ranges(left, right, allow, n))
        return 0;
    *sum += right - left;
    return 1;
}
/* Check the complement, not merely a matching total. A moved hole is unsafe
   even if MemorySizeActual and all scalar checks would have been unchanged. */
static int ranges(Slice s, const JhBootSpan *a, size_t n, int external, uint64_t start, uint64_t limit,
                  uint64_t head_end, uint64_t window_end, uint64_t page, uint64_t *total, uint64_t *whole)
{
    size_t i;
    uint64_t prev = start;
    int padding = 0;
    if (s.len % 16 || s.len > MAX_SLOTS * 16)
        return 0;
    for (i = 0; i < s.len; i += 16)
    {
        uint64_t lo = get64(s.bytes + i), len = get64(s.bytes + i + 8);
        if (!lo && !len)
        {
            padding = 1;
            continue;
        }
        if (!len || padding || lo < prev || lo > limit || len > limit - lo || (lo % 4096) || (len % 4096))
            return 0;
        if (external)
        {
            if ((lo < window_end && lo + len > head_end) || len < MIB || (lo % 65536) || (len % 65536) ||
                !in_ranges(lo, lo + len, a, n))
                return 0;
        }
        else if (lo < head_end || !whole_run(prev, lo, a, n, page, whole))
            return 0;
        prev = lo + len;
        *total += len;
    }
    return external || whole_run(prev, limit, a, n, page, whole);
}

JhBootStatus jh_boot_review(const uint8_t *b, size_t len, const uint8_t *view, size_t view_len, const JhBootObserved *o,
                            const JhBootSpan *a, size_t n, JhBootSummary *out)
{
    JhBootSummary v = {0};
    JhGopLayout layout;
    Tables t = {0};
    size_t i;
    uint64_t va, pa, top, delta, reserve, tree, last = 0;
    if (!out)
        return JH_BOOT_ARGUMENT;
    *out = v;
    if (!b || !view || !o || !a || len != 1152 || view_len > 4096 || !n || n > 1024 ||
        (o->page_size != 4096 && o->page_size != 16384) || o->automatic > 1 || !o->low_end ||
        o->low_end > o->main_start || o->main_start >= o->main_end)
        return JH_BOOT_ARGUMENT;
    for (i = 0; i < n; ++i)
    {
        if (a[i].end <= a[i].start || (i && last >= a[i].start) || (a[i].start % o->page_size) ||
            (a[i].end % o->page_size) ||
            !(a[i].end <= o->low_end || (a[i].start >= o->main_start && a[i].end <= o->main_end)))
            return JH_BOOT_SPAN;
        last = a[i].end;
    }
    if (get32(b) != 0x00020002U || !zeros(b + 4, 4) || !zeros(b + 88, 8) || !zeros(b + 1132, 12))
        return JH_BOOT_ABI;
    if (!zeros(b + 108, 1024))
        return JH_BOOT_REDACTION;
    va = get64(b + 8);
    pa = get64(b + 16);
    v.window = get64(b + 24);
    top = get64(b + 32);
    if (!va || va != o->kernel_va || pa != o->kernel_pa || top != o->top_pa || !window_ok(v.window) ||
        v.window != o->expected_window || pa < o->main_start || pa > o->main_end || v.window > o->main_end - pa ||
        v.window > UINT64_MAX - va || top <= pa || top - pa > v.window - BLOCK || (va % BLOCK) != (pa % BLOCK) ||
        pa % GRANULE || top % GRANULE)
        return JH_BOOT_MEMORY;
    reserve = v.window / 64;
    if (reserve < BLOCK)
        reserve = BLOCK;
    v.head = (top - pa + reserve + GRANULE - 1) & ~(GRANULE - 1);
    if (v.head > v.window || pa + v.head != o->allocation_end || !in_ranges(pa, pa + v.head, a, n))
        return JH_BOOT_MEMORY;
    if (o->kernel_end_va <= va || o->kernel_end_va - va > top - pa || o->tree_length != get32(b + 104) ||
        o->tree_length < view_len || o->tree_length > 2 * MIB || o->tree_length % 4)
        return JH_BOOT_TREE;
    delta = ((o->kernel_end_va - va + GRANULE - 1) & ~(GRANULE - 1)) + GRANULE;
    tree = get64(b + 96);
    if (tree < va || tree - va != delta || delta > top - pa || o->tree_length > top - pa - delta)
        return JH_BOOT_TREE;
    v.tree_pa = pa + delta;
    if (jh_gop_validate(&o->gop, &layout) != JH_GOP_OK || o->gop.format != 1 ||
        !((o->gop.width == 3200 && o->gop.height == 2136) || (o->gop.width == 2136 && o->gop.height == 3200)) ||
        get64(b + 40) != o->gop.base || get64(b + 48) != 1 || get64(b + 56) != layout.pitch_bytes ||
        get64(b + 64) != o->gop.width || get64(b + 72) != o->gop.height || get64(b + 80) != 32)
        return JH_BOOT_VIDEO;
    for (i = 0; i < n; ++i)
        if (a[i].start < layout.end_exclusive && o->gop.base < a[i].end)
            return JH_BOOT_VIDEO;
    v.video_bytes = layout.required_bytes;
    if (!decode(view, view_len, &t) || o->excluded_slots > 64 || o->outside_slots > 64 ||
        get64(t.dram.bytes) != o->dram_base || get64(t.capacity.bytes) != o->dram_bytes || o->dram_base > pa ||
        o->dram_bytes > UINT64_MAX - o->dram_base || o->dram_base + o->dram_bytes < pa + v.window ||
        o->dram_base % o->page_size || o->dram_bytes % o->page_size || t.excluded.len != 16U * o->excluded_slots ||
        t.outside.len != 16U * o->outside_slots || !window_ok(get64(t.size.bytes)) ||
        (!o->automatic && get64(t.size.bytes) != v.window) || get64(t.floor.bytes) > pa)
        return JH_BOOT_TABLE;
    if (!ranges(t.excluded, a, n, 0, pa, pa + v.window, pa + v.head, 0, o->page_size, &v.excluded,
                &v.whole_page_bytes) ||
        !ranges(t.outside, a, n, 1, 0, o->main_end, pa, pa + v.window, o->page_size, &v.outside, &v.whole_page_bytes))
        return JH_BOOT_COVERAGE;
    v.actual = v.window - v.excluded;
    if (get64(b + 1144) != v.actual)
        return JH_BOOT_MEMORY;
    *out = v;
    return JH_BOOT_OK;
}
