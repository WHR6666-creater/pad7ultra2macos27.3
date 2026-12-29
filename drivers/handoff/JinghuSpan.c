/* Independent bounded-window arithmetic. Never modifies a descriptor or a
 * boot argument. No pointer is obtained from the numeric input addresses. */
#include "JinghuSpan.h"

#define JH_SPAN_MIB (1ULL << 20)
#define JH_SPAN_STEP (2ULL * JH_SPAN_MIB)
#define JH_SPAN_ALIGN 16384ULL
#define JH_SPAN_FLOOR (256ULL * JH_SPAN_MIB)
#define JH_SPAN_LIMIT (16384ULL * JH_SPAN_MIB)

int jh_span_bound(const JhSpanRequest *in, JhSpanBound *out)
{
    uint64_t p, base, limit, stop, size, reserve, head, twig, lower;
    if (!out)
        return JH_SPAN_ARGUMENT;
    out->bounded_bytes = 0;
    out->trimmed_bytes = 0;
    out->head_bytes = 0;
    out->low_hold_bytes = 0;
    if (!in)
        return JH_SPAN_ARGUMENT;
    p = in->page_bytes;
    if (p != 4096 && p != 16384)
        return JH_SPAN_ARGUMENT;
    if (!in->dram_bytes || (in->dram_base | in->dram_bytes) % p ||
        in->dram_bytes > UINT64_MAX - in->dram_base)
        return JH_SPAN_DRAM;
    limit = in->dram_base + in->dram_bytes;
    base = in->window_base;
    if (!in->run_bytes || (in->run_base | in->run_bytes) % 4096 ||
        in->run_base < in->dram_base || in->run_base >= limit ||
        in->run_bytes > limit - in->run_base || base < in->run_base || !base || base % JH_SPAN_ALIGN)
        return JH_SPAN_RUN;
    stop = in->run_base + in->run_bytes;
    if (base >= stop)
        return JH_SPAN_RUN;
    size = in->requested_bytes;
    if (size < JH_SPAN_FLOOR || size > JH_SPAN_LIMIT || size % JH_SPAN_STEP ||
        size > UINT64_MAX - base)
        return JH_SPAN_SIZE;
    if (size > limit - base)
        size = (limit - base) / JH_SPAN_STEP * JH_SPAN_STEP;
    if (size < JH_SPAN_FLOOR)
        return JH_SPAN_SIZE;
    if (!in->layout_bytes || in->layout_bytes > size - 32 * JH_SPAN_MIB ||
        (base + in->layout_bytes) % JH_SPAN_ALIGN)
        return JH_SPAN_LAYOUT;
    reserve = size / 64;
    if (reserve < 32 * JH_SPAN_MIB)
        reserve = 32 * JH_SPAN_MIB;
    /* Both inputs to this sum are bounded by JH_SPAN_LIMIT. */
    head = (in->layout_bytes + reserve + JH_SPAN_ALIGN - 1) / JH_SPAN_ALIGN * JH_SPAN_ALIGN;
    if (head > size || head > stop - base)
        return JH_SPAN_LAYOUT;
    twig = p * (p / 8);
    lower = base - (base % twig);
    if (lower < in->dram_base)
        lower = in->dram_base;
    out->bounded_bytes = size;
    out->trimmed_bytes = in->requested_bytes - size;
    out->head_bytes = head;
    out->low_hold_bytes = base - lower;
    return JH_SPAN_OK;
}
