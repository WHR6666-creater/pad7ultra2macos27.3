/* Pure checks over already recorded bytes, independent of the legacy planner. */
#include "JinghuUfsHandoff.h"

static uint64_t jh_uh_be(const uint8_t *p, uint32_t n) {
    uint64_t v = 0;
    for (uint32_t i = 0; i < n; ++i) v = (v << 8) | p[i];
    return v;
}

static uint64_t jh_uh_le(const uint8_t *p, uint32_t n) {
    uint64_t v = 0;
    for (uint32_t i = n; i > 0; --i) v = (v << 8) | p[i-1];
    return v;
}

static uint32_t jh_uh_ranges(const JhUfsHandoffRange *rows, uint32_t n,
                              uint64_t lo, uint64_t hi, uint64_t limit, uint32_t positive) {
    uint32_t hits = 0;
    if (!rows || !n || n > JHUH_MAX_RANGES || lo >= hi) return 0;
    for (uint32_t i = 0; i < n; ++i) {
        const JhUfsHandoffRange r = rows[i];
        if (r.begin >= r.end || r.end > limit || (i && rows[i-1].end > r.begin)) return 0;
        if (positive) {
            if (r.begin <= lo && hi <= r.end) ++hits;
        } else if (r.begin < hi && lo < r.end) return 0;
    }
    return hits == positive ? 1u : 0u;
}

static uint32_t jh_uh_mapped(const JhUfsHandoffSession *s, const JhUfsHandoffPage *pages,
                             uint32_t count) {
    const uint64_t page = s->page;
    if (!pages || count < 2 || count > JHUH_MAX_MAP ||
        (page != 4096 && page != 16384) ||
        (s->address_bits != 32 && s->address_bits != 64) ||
        (s->translation != JHUH_DIRECT && s->translation != JHUH_TRANSLATED)) return 0;
    const uint64_t lease = (count + 2u)*page;
    if (s->lease_start >= s->lease_end || s->lease_start % page ||
        s->lease_end - s->lease_start != lease || (count-1u)*page > 65536) return 0;
    const uint64_t bus = pages[0].bus;
    const uint64_t limit = s->address_bits == 32 ? (1ULL << 32) : UINT64_MAX;
    if (bus < page || bus % page || bus > limit - (lease - page)) return 0;
    for (uint32_t i = 0; i < count; ++i) {
        if (pages[i].physical != s->lease_start + (i+1u)*page ||
            pages[i].bus != bus + i*page) return 0;
    }
    if ((s->translation == JHUH_DIRECT) != (pages[0].physical == bus)) return 0;
    return 1;
}

static uint32_t jh_uh_reply(const JhUfsHandoffSession *s, const JhUfsHandoffEvent *e,
                            uint64_t command_bus) {
    const uint8_t *wire = e->completion;
    const uint8_t *response = e->response;
    const uint32_t legacy = s->mode == JHUH_LEGACY ? 1u : 0u;
    const uint64_t addr = jh_uh_le(wire + (legacy ? 4 : 0), 8);
    const uint8_t *layout = wire + (legacy ? 12 : 8);
    if (jh_uh_le(wire + (legacy ? 0 : 16), 4) != 0 ||
        addr != (legacy ? command_bus : (command_bus | s->qid)) ||
        jh_uh_le(layout, 2) != 128 || jh_uh_le(layout+2, 2) != 128 ||
        jh_uh_le(layout+4, 2) != 1 || jh_uh_le(layout+6, 2) != 256) return 0;
    if (!e->tag || e->tag > 255 || response[0] != 0x21 || response[1] ||
        response[2] != s->lun || response[3] != e->tag) return 0;
    for (uint32_t i = 4; i < 32; ++i)
        if (response[i]) return 0;
    return 1;
}

uint32_t jh_ufs_handoff_check(const JhUfsHandoffSession *s,
    const JhUfsHandoffRange *eligible, uint32_t eligible_count,
    const JhUfsHandoffRange *denied, uint32_t denied_count,
    const JhUfsHandoffRange *protected_lba, uint32_t protected_count,
    const JhUfsHandoffPage *pages, uint32_t page_count,
    const JhUfsHandoffEvent *events, uint32_t event_count,
    JhUfsHandoffSummary *out) {
    const JhUfsHandoffSummary empty = {0};
    if (!out) return JHUH_ARGUMENT;
    *out = empty;
    if (!s || !events || event_count < 2 || event_count > JHUH_MAX_EVENTS) return JHUH_ARGUMENT;
    if (!s->epoch || !s->media || s->lun > 3 || !s->handoff_ns ||
        s->handoff_ns >= s->lease_ns || s->lease_ns >= s->release_ns ||
        (s->takeover_ns && s->release_ns >= s->takeover_ns)) return JHUH_SESSION;
    if (!s->depth || !s->queues || s->qid >= s->queues ||
        s->sq_first >= s->depth || s->cq_first >= s->depth) return JHUH_QUEUE;
    if (s->mode == JHUH_LEGACY) {
        if (s->queues != 1 || s->depth > 32 || s->sq_first != s->cq_first) return JHUH_QUEUE;
    } else if (s->mode == JHUH_MCQ) {
        if (s->queues > 16 || s->depth > 64) return JHUH_QUEUE;
    } else return JHUH_QUEUE;
    if (!jh_uh_mapped(s, pages, page_count)) return JHUH_TRANSLATION;
    if (!jh_uh_ranges(eligible, eligible_count, s->lease_start, s->lease_end, UINT64_MAX, 1) ||
        !jh_uh_ranges(denied, denied_count, s->lease_start, s->lease_end, UINT64_MAX, 0))
        return JHUH_DMA;
    uint64_t prev = s->lease_ns, token = 0, total = 0, last = 0;
    for (uint32_t i = 0; i < event_count; ++i) {
        const JhUfsHandoffEvent *e = &events[i];
        if (e->request_token <= token || e->completion_token != e->request_token ||
            e->index != i+1u || e->epoch != s->epoch || e->media != s->media ||
            e->lun != s->lun || e->direction != JHUH_FROM_DEVICE ||
            e->op != (uint32_t)(i ? JHUH_READ : JHUH_CAPACITY)) return JHUH_SESSION;
        const uint32_t step = s->mode == JHUH_MCQ ? i : 0;
        if (e->qid != s->qid || e->sq_slot != (s->sq_first+step)%s->depth ||
            e->cq_slot != (s->cq_first+step)%s->depth) return JHUH_QUEUE;
        if (prev >= e->prepared_ns || e->prepared_ns >= e->submitted_ns ||
            e->submitted_ns >= e->completed_ns || e->completed_ns >= e->checked_ns ||
            e->checked_ns >= s->release_ns) return JHUH_ORDER;
        prev = e->checked_ns;
        token = e->request_token;
        if (e->data_bus != pages[1].bus || e->guards_match != 1 ||
            e->finished != 1 || !jh_uh_reply(s, e, pages[0].bus)) return JHUH_COMPLETION;
        if (e->received_bytes != e->requested_bytes) return JHUH_LENGTH;
        if (i == 0) {
            if (e->lba || e->blocks || e->received_bytes != 32) return JHUH_CAPACITY_ERROR;
            last = jh_uh_be(s->capacity16, 8);
            if (last < 8 || last >= (1ULL << 27) || jh_uh_be(s->capacity16+8, 4) != 4096)
                return JHUH_CAPACITY_ERROR;
            for (uint32_t j = 12; j < 32; ++j)
                if (s->capacity16[j]) return JHUH_CAPACITY_ERROR;
            if (!s->slice_first || s->slice_first >= s->slice_end || s->slice_end > last ||
                !jh_uh_ranges(protected_lba, protected_count, s->slice_first, s->slice_end, last+1, 0) ||
                protected_count < 2 || protected_lba[0].begin != 0 ||
                protected_lba[protected_count-1u].end != last+1 ||
                s->first_read < s->slice_first || s->first_read >= s->slice_end ||
                !s->requested_blocks || s->requested_blocks > s->slice_end - s->first_read)
                return JHUH_SLICE;
        } else {
            if (!e->blocks || e->blocks > 16 || e->blocks > s->requested_blocks - total ||
                e->lba != s->first_read + total || e->requested_bytes != e->blocks * 4096u ||
                e->requested_bytes > (page_count-1u)*s->page) return JHUH_LENGTH;
            total += e->blocks;
        }
    }
    if (total != s->requested_blocks) return JHUH_LENGTH;
    out->capacity_bytes = (last+1)*4096;
    out->read_bytes = total*4096;
    out->protected_bytes = s->lease_end - s->lease_start;
    out->read_count = event_count-1u;
    out->map_pages = page_count;
    return JHUH_OK;
}
