/* Independent endpoint sweep. Membership must hold over the whole target page.
 * A sorted scratch array is unnecessary. <=2N passes, each scans at most N records. */
#include "JinghuMemory.h"

static int append_run(uint64_t lo, uint64_t hi, uint32_t bank, uint32_t page,
                      jh_span *runs, size_t cap, size_t *count) {
    uint64_t mask = (uint64_t)page - 1;
    if (lo > UINT64_MAX - mask) return JH_OK;
    lo = (lo + mask) & ~mask;
    hi &= ~mask;
    if (lo >= hi) return JH_OK;
    if (*count >= cap) return JH_FULL;
    runs[*count].begin = lo;
    runs[*count].end = hi;
    runs[*count].kind = bank;
    ++*count;
    return JH_OK;
}

int jh_plan(const jh_span *items, size_t n, uint32_t page, jh_span *runs,
            size_t capacity, size_t *used) {
    uint64_t pos = UINT64_MAX, first = 0;
    uint32_t prev = JH_HELD;
    size_t count = 0;
    if (!used) return JH_MEMORY_INVALID;
    *used = 0;
    if (!items || !runs || !n || n > JH_MAX_RECORDS ||
        (page != 4096 && page != 16384)) return JH_MEMORY_INVALID;
    for (size_t i = 0; i < n; ++i) {
        if (items[i].begin >= items[i].end || items[i].kind > JH_HELD) return JH_MEMORY_INVALID;
        if (items[i].begin < pos) pos = items[i].begin;
    }
    for (;;) {
        uint64_t next = UINT64_MAX;
        uint32_t flags = 0;
        for (size_t i = 0; i < n; ++i) {
            const jh_span *r = &items[i];
            if (r->end <= pos) continue;
            if (r->begin <= pos) {
                flags |= 1u << r->kind;
                if (r->end < next) next = r->end;
            } else if (r->begin < next) {
                next = r->begin;
            }
        }
        const uint32_t banks = flags & 7u;
        if ((banks & (banks - 1u)) ||
            ((flags & (1u << JH_CONVENTIONAL)) && (flags & (1u << JH_RESTRICTED))))
            return JH_CONFLICT;
        uint32_t bank = JH_HELD;
        if ((flags & (1u << JH_CONVENTIONAL)) && !(flags & (1u << JH_HELD))) {
            if (banks == 1u) bank = JH_RAM0;
            if (banks == 2u) bank = JH_RAM1;
        }
        if (bank != prev) {
            if (prev != JH_HELD) {
                int rc = append_run(first, pos, prev, page, runs, capacity, &count);
                if (rc) return rc;
            }
            first = pos;
            prev = bank;
        }
        if (pos == UINT64_MAX) break;
        pos = next;
    }
    *used = count;
    return count ? JH_OK : JH_EMPTY;
}
