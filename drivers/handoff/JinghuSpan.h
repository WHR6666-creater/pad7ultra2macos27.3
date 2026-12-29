/* Arithmetic over a caller-selected window. All fields are byte counts or
 * scalar address observations. Does not select or authorize physical pages. */
#ifndef JINGHU_SPAN_H
#define JINGHU_SPAN_H
#include <stdint.h>
#ifdef __cplusplus
extern "C" {
#endif

typedef struct {
    uint64_t page_bytes, dram_base, dram_bytes, run_base, run_bytes;
    uint64_t window_base, requested_bytes, layout_bytes;
} JhSpanRequest;

typedef struct {
    uint64_t bounded_bytes, trimmed_bytes, head_bytes, low_hold_bytes;
} JhSpanBound;

enum {
    JH_SPAN_OK,
    JH_SPAN_ARGUMENT,
    JH_SPAN_DRAM,
    JH_SPAN_RUN,
    JH_SPAN_SIZE,
    JH_SPAN_LAYOUT
};

/* Inputs and result reside in distinct host buffers. The result bounds
 * one hypothetical geometry only. The local handoff requires 16 KiB
 * alignment of the load address and layout end on both page sizes. The window must still be ranked against
 * the original descriptors. All exclusion and ownership checks still apply.
 * low_hold_bytes is a conservative suffix immediately BELOW window_base
 * that must remain held if the lower aperture would end inside a twig. */
int jh_span_bound(const JhSpanRequest *in, JhSpanBound *out);

#ifdef __cplusplus
}
#endif
#endif
