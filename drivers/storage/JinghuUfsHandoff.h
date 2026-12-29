/* O80 file-only UFS witness checker. Numeric PA and bus observations are
 * never pointers. Does not emit requests, descriptor tables or DMA mappings. */
#ifndef JINGHU_UFS_HANDOFF_H
#define JINGHU_UFS_HANDOFF_H
#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

enum { JHUH_LEGACY = 1, JHUH_MCQ = 2, JHUH_DIRECT = 1, JHUH_TRANSLATED = 2,
       JHUH_CAPACITY = 1, JHUH_READ = 2, JHUH_FROM_DEVICE = 1,
       JHUH_MAX_EVENTS = 65, JHUH_MAX_RANGES = 8192, JHUH_MAX_MAP = 17 };
enum { JHUH_OK, JHUH_ARGUMENT, JHUH_SESSION, JHUH_QUEUE, JHUH_DMA, JHUH_TRANSLATION,
       JHUH_CAPACITY_ERROR, JHUH_SLICE, JHUH_ORDER, JHUH_COMPLETION, JHUH_LENGTH };

typedef struct { uint64_t begin, end; } JhUfsHandoffRange;
typedef struct { uint64_t physical, bus; } JhUfsHandoffPage;

typedef struct {
    uint64_t epoch, media, handoff_ns, lease_ns, release_ns, takeover_ns;
    uint64_t slice_first, slice_end, first_read, requested_blocks;
    uint64_t lease_start, lease_end;
    uint32_t page, address_bits, translation, lun, mode, queues, depth, qid;
    uint32_t sq_first, cq_first;
    uint8_t capacity16[32];
} JhUfsHandoffSession;

typedef struct {
    uint64_t epoch, media, prepared_ns, submitted_ns, completed_ns, checked_ns;
    uint64_t lba, data_bus, request_token, completion_token;
    uint32_t index, op, direction, lun, tag, qid, sq_slot, cq_slot;
    uint32_t blocks, requested_bytes, received_bytes, finished, guards_match;
    uint8_t completion[20]; /* selected post-completion fields, not a command */
    uint8_t response[32];   /* detached success UPIU only */
} JhUfsHandoffEvent;

typedef struct {
    uint64_t capacity_bytes, read_bytes, protected_bytes;
    uint32_t read_count, map_pages;
} JhUfsHandoffSummary;

/* All intervals are half-open. Caller provides disjoint, immutable arrays.
 * eligible = validated spans of exactly one bank. denied = exclusions plus
 * later managed pages. protected_lba = explicit non-delegated media ranges.
 * Only a zero status permits reading the arithmetic summary, never media.
 * Caller verifies external record digests, identity and log provenance. */
uint32_t jh_ufs_handoff_check(const JhUfsHandoffSession *s,
    const JhUfsHandoffRange *eligible, uint32_t eligible_count,
    const JhUfsHandoffRange *denied, uint32_t denied_count,
    const JhUfsHandoffRange *protected_lba, uint32_t protected_count,
    const JhUfsHandoffPage *pages, uint32_t page_count,
    const JhUfsHandoffEvent *events, uint32_t event_count,
    JhUfsHandoffSummary *out);

#ifdef __cplusplus
}
#endif
#endif
